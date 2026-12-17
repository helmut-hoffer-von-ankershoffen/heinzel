#!/usr/bin/env python3
# ruff: noqa: T201 - standalone script run by macOS packaging; it reports on stderr
"""Sign, notarize and staple the verified Electron archive for release (ADR 0172).

  sign-electron.py SOURCE OUTPUT --version X.Y.Z --commit SHA --team TEAM --keychain-profile NAME [--keychain PATH]
                   [--entitlements FILE] [--budget SECONDS] [--pending DIR] [--resume DIR]

SOURCE holds the ad-hoc sealed archive and its desktop-artifact-manifest.json (the candidate's promoted bytes or the
tag's build). The archive must match its manifest. Every nested Mach-O file, framework and helper app is signed inside
out with the Developer ID identity, the hardened runtime and a secure timestamp; the main app gets only the
entitlements of apple/distribution/Electron.entitlements, every helper app only those of Electron-helper.entitlements.
The signature, team, runtime flag and entitlements are checked before the
app is submitted with apple/scripts/notary.py. A wait past --budget exits 75 after copying the signed zip and the
submission record to --pending; --resume DIR continues with those bytes and that submission. After Accepted the
ticket is stapled, Gatekeeper and the seal are checked on the app and on its extracted archive, and OUTPUT gets the
notarized archive with a fresh desktop-artifact-manifest.json of the same schema.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import plistlib
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_heinzel_notary", HERE / "notary.py")
if _SPEC is None or _SPEC.loader is None:
    msg = "cannot load apple/scripts/notary.py"
    raise ImportError(msg)
notary = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = notary
_SPEC.loader.exec_module(notary)

APP = "Heinzelmaennchen.app"
BUNDLE_ID = "org.heinzelmaennchen.desktop"
ENTITLEMENTS = HERE.parent / "distribution" / "Electron.entitlements"
HELPER_ENTITLEMENTS = HERE.parent / "distribution" / "Electron-helper.entitlements"
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")  # final or candidate
SHA = re.compile(r"[0-9a-f]{40}")
TEAM = re.compile(r"[A-Z0-9]{10}")
MACHO = frozenset(
    bytes.fromhex(magic) for magic in ("feedface", "feedfacf", "cefaedfe", "cffaedfe", "cafebabe", "bebafeca")
)
BUNDLES = (".app", ".framework")
CODESIGN = "/usr/bin/codesign"
DITTO = "/usr/bin/ditto"
TAR = "/usr/bin/tar"
SPCTL = "/usr/sbin/spctl"
XCRUN = "/usr/bin/xcrun"
TAR_FLAGS = ["--format=pax", "--no-mac-metadata", "--no-xattrs", "--no-acls", "--no-fflags"]
TIMEOUT = 600


class Outcome(Protocol):
    """One finished command (notary.Result)."""

    rc: int
    out: str
    err: str


class SigningError(Exception):
    """The release cannot be signed or notarized; the message says why."""


def must(result: Outcome, what: str) -> Outcome:
    """The result of a command that has to succeed.

    Raises:
        SigningError: The command failed.
    """
    if result.rc:
        msg = f"{what} exited {result.rc}: {(result.err or result.out).strip()[-300:]}"
        raise SigningError(msg)
    return result


def manifest_for(version: str, commit: str, archive: Path) -> dict[str, Any]:
    """The desktop manifest of one archive, the schema desktop-bind-release-assets checks."""
    return {
        "schema": 1,
        "version": version,
        "commit": commit,
        "platform": "darwin",
        "arch": "arm64",
        "archive": {"name": archive.name, "sha256": notary.digest(archive), "size": archive.stat().st_size},
    }


def source_archive(source: Path, version: str, commit: str) -> Path:
    """The verified source archive: exactly what its manifest names, for this version and commit.

    Raises:
        SigningError: The manifest or the archive differs.
    """
    archive = source / f"heinzel-desktop-{version}-darwin-arm64.tar.gz"
    try:
        manifest = json.loads((source / "desktop-artifact-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = "the source desktop manifest is unreadable"
        raise SigningError(msg) from exc
    if archive.is_symlink() or not archive.is_file() or manifest != manifest_for(version, commit, archive):
        msg = "the source Electron archive differs from its manifest, version or commit"
        raise SigningError(msg)
    return archive


def is_macho(path: Path) -> bool:
    """A regular file that starts with a Mach-O or universal magic."""
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return stream.read(4) in MACHO


def main_executable(bundle: Path) -> Path | None:
    """The executable a bundle's own signature covers."""
    if bundle.suffix == ".framework":
        return bundle / "Versions" / "A" / bundle.stem
    info = bundle / "Contents" / "Info.plist"
    try:
        name = plistlib.loads(info.read_bytes()).get("CFBundleExecutable")
    except (OSError, plistlib.InvalidFileException):
        return None
    return bundle / "Contents" / "MacOS" / str(name) if name else None


def signing_order(app: Path) -> list[Path]:
    """Everything to sign, inside out: loose Mach-O files, then nested bundles deepest first, the app last."""
    bundles: list[Path] = []
    files: list[Path] = []
    for root, dirs, names in os.walk(app):
        here = Path(root)
        for name in dirs:
            path = here / name
            if not path.is_symlink() and path.suffix in BUNDLES:
                bundles.append(path)
        files += [here / name for name in names if is_macho(here / name)]
    covered = {exe for exe in (main_executable(bundle) for bundle in [*bundles, app]) if exe is not None}
    loose = [path for path in files if path not in covered]
    depth = lambda path: len(path.relative_to(app).parts)  # noqa: E731 - a sort key
    return sorted(loose, key=depth, reverse=True) + sorted(bundles, key=depth, reverse=True) + [app]


def sign(
    app: Path, team: str, keychain: str, entitlements: tuple[Path, Path], run: Callable[[Sequence[str], float], Outcome]
) -> None:
    """Sign every piece of code with the Developer ID identity and the hardened runtime."""
    identity = "Developer ID Application"
    base = [CODESIGN, "--force", "--timestamp", "--options", "runtime", "--sign", identity]
    if keychain:
        base += ["--keychain", keychain]
    for path in signing_order(app):
        extra = ["--entitlements", str(entitlements[path != app])] if path.suffix == ".app" else []
        must(run([*base, *extra, str(path)], TIMEOUT), f"codesign {path.relative_to(app.parent)}")
    print(f"signed {APP} for team {team} with the hardened runtime", file=sys.stderr)


def check_signature(
    app: Path, team: str, entitlements: tuple[Path, Path], run: Callable[[Sequence[str], float], Outcome]
) -> None:
    """The app and every helper app carry the release team's Developer ID, the runtime flag and only our entitlements.

    Raises:
        SigningError: Any of them does not.
    """
    must(run([CODESIGN, "--verify", "--deep", "--strict", "--verbose=2", str(app)], TIMEOUT), "codesign --verify")
    main_app, helper = (plistlib.loads(path.read_bytes()) for path in entitlements)
    for bundle in [path for path in signing_order(app) if path.suffix == ".app"]:
        details = must(run([CODESIGN, "-dv", "--verbose=4", str(bundle)], TIMEOUT), "codesign -dv")
        text = details.err + details.out
        if (
            "Authority=Developer ID Application:" not in text
            or f"TeamIdentifier={team}" not in text
            or not re.search(r"flags=0x[0-9a-f]+\([^)]*\bruntime\b", text)
        ):
            msg = f"{bundle.name} lacks the release team's Developer ID signature with the hardened runtime"
            raise SigningError(msg)
        signed = must(run([CODESIGN, "-d", "--entitlements", "-", "--xml", str(bundle)], TIMEOUT), "codesign -d")
        try:
            found = plistlib.loads(signed.out.encode()) if signed.out.strip() else {}
        except plistlib.InvalidFileException as exc:
            msg = f"unreadable entitlements of {bundle.name}"
            raise SigningError(msg) from exc
        expected, name = (main_app, entitlements[0].name) if bundle == app else (helper, entitlements[1].name)
        if found != expected:
            msg = f"{bundle.name} is signed with entitlements other than {name}: {sorted(found)}"
            raise SigningError(msg)


def check_identity(app: Path, version: str) -> None:
    """The bundle is the Heinzel Electron app of this version.

    Raises:
        SigningError: It is not.
    """
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException) as exc:
        msg = f"no readable {APP} in the archive"
        raise SigningError(msg) from exc
    if info.get("CFBundleIdentifier") != BUNDLE_ID or info.get("CFBundleShortVersionString") != version:
        msg = "the Electron bundle identity does not match the release"
        raise SigningError(msg)


def check_notarized(app: Path, run: Callable[[Sequence[str], float], Outcome]) -> None:
    """Seal, stapled ticket and Gatekeeper's verdict, which never launches the app.

    Raises:
        SigningError: Any of them fails.
    """
    must(run([CODESIGN, "--verify", "--deep", "--strict", "--verbose=2", str(app)], TIMEOUT), "codesign --verify")
    must(run([XCRUN, "stapler", "validate", str(app)], TIMEOUT), "stapler validate")
    verdict = must(run([SPCTL, "--assess", "--type", "execute", "-vv", str(app)], TIMEOUT), "spctl --assess")
    if "source=Notarized Developer ID" not in verdict.err + verdict.out:
        msg = "Gatekeeper does not see a notarized Developer ID app"
        raise SigningError(msg)


def release(
    args: argparse.Namespace,
    run: Callable[[Sequence[str], float], Outcome] = notary.run_command,
    clock: Callable[[], float] | None = None,
    sleep: Callable[[float], None] | None = None,
) -> int:
    """The whole step; 0 published to OUTPUT, 75 notarization still pending.

    Raises:
        SigningError: A check failed.
        notary.NotaryError: Notarization cannot continue.
    """
    if not VERSION.fullmatch(args.version) or not SHA.fullmatch(args.commit) or not TEAM.fullmatch(args.team):
        msg = "expected X.Y.Z or X.Y.ZrcN, a full commit SHA and a ten-character team"
        raise SigningError(msg)
    source = source_archive(args.source, args.version, args.commit)
    creds = notary.credentials(args.keychain_profile, args.keychain)
    stage = Path(tempfile.mkdtemp(prefix="heinzel-electron-"))
    try:
        app = stage / APP
        zipped, record = stage / "notarize.zip", stage / "notary.json"
        if args.resume:
            for name in ("notarize.zip", "notary.json"):
                shutil.copyfile(args.resume / name, stage / name)
            must(run([DITTO, "-x", "-k", str(zipped), str(stage)], TIMEOUT), "ditto -x")
            check_identity(app, args.version)
        else:
            must(run([TAR, "-xzf", str(source), "-C", str(stage)], TIMEOUT), "tar -x")
            check_identity(app, args.version)
            sign(app, args.team, args.keychain, (args.entitlements, args.helper_entitlements), run)
        check_signature(app, args.team, (args.entitlements, args.helper_entitlements), run)
        if not args.resume:
            must(run([DITTO, "-c", "-k", "--keepParent", str(app), str(zipped)], TIMEOUT), "ditto -c")
        submission = notary.submit(zipped, record, creds, run)
        timing = {key: value for key, value in (("clock", clock), ("sleep", sleep)) if value is not None}
        code = int(notary.wait(record, creds, args.budget, run=run, **timing))
        if code == notary.PENDING and args.pending:
            args.pending.mkdir(parents=True, exist_ok=True)
            for name in ("notarize.zip", "notary.json"):
                shutil.copyfile(stage / name, args.pending / name)
        if code:
            return code
        must(run([XCRUN, "stapler", "staple", str(app)], TIMEOUT), "stapler staple")
        check_notarized(app, run)
        args.output.mkdir(parents=True, exist_ok=False)
        archive = args.output / source.name
        must(run([TAR, *TAR_FLAGS, "-czf", str(archive), "-C", str(stage), APP], TIMEOUT), "tar -c")
        unpacked = stage / "verified"
        unpacked.mkdir()
        must(run([TAR, "-xzf", str(archive), "-C", str(unpacked)], TIMEOUT), "tar -x of the release archive")
        check_signature(unpacked / APP, args.team, (args.entitlements, args.helper_entitlements), run)
        check_notarized(unpacked / APP, run)
        manifest = manifest_for(args.version, args.commit, archive)
        (args.output / "desktop-artifact-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        line = (
            f"Electron v{args.version} ({args.commit}), candidate archive SHA-256 {notary.digest(source)}, "
            f"notarized archive SHA-256 {manifest['archive']['sha256']}, notary submission {submission} Accepted. "
            "Developer ID, hardened runtime, entitlements, ticket and Gatekeeper verified on the extracted app."
        )
        print(line, file=sys.stderr)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
        return 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def parser() -> argparse.ArgumentParser:
    """The command line."""
    cmd = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cmd.add_argument("source", type=Path)
    cmd.add_argument("output", type=Path)
    cmd.add_argument("--version", required=True)
    cmd.add_argument("--commit", required=True)
    cmd.add_argument("--team", required=True)
    cmd.add_argument("--keychain-profile", required=True)
    cmd.add_argument("--keychain", default="")
    cmd.add_argument("--entitlements", type=Path, default=ENTITLEMENTS)
    cmd.add_argument("--helper-entitlements", type=Path, default=HELPER_ENTITLEMENTS)
    cmd.add_argument("--budget", type=float, default=1500)
    cmd.add_argument("--pending", type=Path)
    cmd.add_argument("--resume", type=Path)
    return cmd


def main(argv: Sequence[str] | None = None) -> int:
    """Run the step and turn a refusal into exit 1."""
    try:
        return release(parser().parse_args(argv))
    except (SigningError, notary.NotaryError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
