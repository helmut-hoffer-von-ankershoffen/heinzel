# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Verify a genuine core release and its complete distributions before an isolated PyPI upload.

`checkout TAG [ROOT]` is the one release source check of every workflow that builds, signs or publishes a Core
release (ADR 0114): the tag's shape, the checkout at the exact tag, the release source rule, the release title and
the project version. `--on-main` admits only a commit on `main`: Release iOS, which runs on `main` without the base
rule, takes no release-branch stamp. The workflows run it with the runner's own `python3` before any other tooling,
so this command must load on Python 3.9 (no `match`, no `tomllib` at import time).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from configparser import ConfigParser
from configparser import Error as ConfigError
from email.parser import BytesParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from types import ModuleType

try:
    import tomllib
except ImportError:  # a runner's Python before 3.11: `checkout` reads the version by its exact line pair
    tomllib = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc([1-9][0-9]*))?")
"""A release tag: the final vX.Y.Z or its release candidate vX.Y.ZrcN (N from 1); nothing else is ever uploaded."""
ARTIFACT_COUNT = 2
MAX_MANIFEST_BYTES = 64 * 1024
COMMIT = re.compile(r"[0-9a-f]{40}")
RELEASE_RULE = ROOT / "src/heinzel/heads/_release_source.py"
"""The release source rule of the installed clients (ADR 0114); standard library only, so it loads by path here."""
PROJECT_LINES = re.compile(r'^name = "heinzel"\nversion = "([^"\n]*)"$', re.MULTILINE)
"""The project name and version as the release stamp writes them (`PROJECT_VERSION` of the release source rule)."""
FLOOR = "e2126fe51404c6862856308af6663a5c452c48d0"
"""The oldest base of a release-branch stamp: the `main` commit that taught the clients the release source rule.

Without a floor a stamp on any old `main` commit would give old code a new version number (review F3 of that change).
"""
DIFF_RECORD = re.compile(r":(100644|100755) \1 ([0-9a-f]{40}) ([0-9a-f]{40}) ([A-Z])[0-9]*")
NOTIFIER = "heinzel/modules/system/notify/macos/HeinzelNotifier.app/Contents/MacOS/notifier"
REQUIRED = (
    "_heinzel_launcher.py",
    "heinzel/__init__.py",
    "heinzel/CHANGELOG.md",
    "heinzel/heads/web/static/index.html",
    NOTIFIER,
)
CONSOLE_SCRIPTS = {
    "heinzel": "_heinzel_launcher:main",
    "hz": "_heinzel_launcher:cli",
    "hz-install": "_heinzel_launcher:install",
}


class ReleaseError(ValueError):
    """The source or distributions are not a verifiable core release."""


class _EntryParser(ConfigParser):
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def version_for(tag: str) -> str:
    """Only exact release tags, final vX.Y.Z or release candidate vX.Y.ZrcN, are registry release candidates.

    Raises:
        ReleaseError: If the tag is not an exact release tag.
    """
    if not TAG.fullmatch(tag):
        msg = (
            "Use a genuine release tag, vX.Y.Z or vX.Y.ZrcN; branch, other pre-release and arbitrary ref uploads "
            "are refused."
        )
        raise ReleaseError(msg)
    return tag[1:]


def _sibling(name: str) -> ModuleType:
    """`scripts/NAME.py`: `release_stage` is the one answer to "candidate or release?", `release_chain` reads GitHub.

    Raises:
        ReleaseError: It cannot be loaded.
    """
    spec = importlib.util.spec_from_file_location(f"_heinzel_{name}", ROOT / f"scripts/{name}.py")
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = f"scripts/{name}.py cannot be loaded."
        raise ReleaseError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def verify_promotion(tag: str, commit: str, release: dict[str, object]) -> int:
    """The promotion run that made this candidate a release, bound to its commit and wheel (`promoted_by`).

    Raises:
        ReleaseError: The record on the release was not written by one, or cannot be read.
    """
    stages, chain = _sibling("release_stage"), _sibling("release_chain")
    version = version_for(tag)
    try:
        record = chain.fetch(f"https://github.com/{REPOSITORY}/releases/download/{tag}/{stages.PROMOTION}")
        if hashlib.sha256(record).hexdigest() != chain.asset_digest(release, stages.PROMOTION):
            msg = f"{stages.PROMOTION} differs from its digest on GitHub"
            raise ReleaseError(msg)
        run: int = stages.promoted_by(
            chain.get,
            chain.download_artifact,
            record,
            version=version,
            commit=commit,
            wheel=chain.asset_digest(release, f"heinzel-{version}-py3-none-any.whl"),
            operators=os.environ.get("RELEASE_OPERATORS", ""),
        )
    except (ValueError, RuntimeError, LookupError, TypeError, zipfile.BadZipFile) as error:
        msg = f"{tag} was not promoted by a promotion run: {error}"
        raise ReleaseError(msg) from error
    return run


def is_candidate(tag: str) -> bool:
    """Whether the tag names itself a release candidate (vX.Y.ZrcN); a plain number's stage is `release_stage`'s.

    Raises:
        ReleaseError: If the tag is not an exact release tag.
    """
    version_for(tag)
    return "rc" in tag


def _git_bytes(root: Path, *arguments: str) -> bytes:
    executable = shutil.which("git")
    if executable is None:
        msg = "git is required to verify the release source."
        raise ReleaseError(msg)
    try:
        return subprocess.run(  # noqa: S603 - fixed git commands; tag is strictly validated
            [executable, *arguments], cwd=root, check=True, capture_output=True, timeout=15
        ).stdout
    except subprocess.CalledProcessError as error:
        msg = "The exact tag, checked-out commit and origin/main ancestry could not be verified."
        raise ReleaseError(msg) from error


def _git(root: Path, *arguments: str) -> str:
    return _git_bytes(root, *arguments).decode().strip()


def _release_rule() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_heinzel_release_source", RELEASE_RULE)
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = "The release source rule cannot be loaded."
        raise ReleaseError(msg)
    rule = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rule)
    return rule


def _exact_ref(root: Path, ref: str) -> str:
    """The object a full ref name points at, or "" when that exact ref is absent (no tag or branch stands in)."""
    try:
        return _git(root, "show-ref", "--verify", "--hash", ref)
    except ReleaseError:
        return ""


def verify_source_rule(root: Path, tag: str, commit: str) -> str:
    """The release source rule (ADR 0114): the tagged commit is on origin/main, or one release-branch stamp.

    A stamp has exactly one parent, that parent is on origin/main at or after FLOOR, `origin/release/TAG` points at
    the stamp, the tag is annotated, and the stamp modifies only the release files with exactly the bytes the release
    stamp writes from the parent's. Returns the stamp's parent (the base the base rule judges), or "" for a commit on
    origin/main.

    Raises:
        ReleaseError: Neither case holds.
    """
    main = _exact_ref(root, "refs/remotes/origin/main")
    if not main:
        msg = "The exact tag, checked-out commit and origin/main ancestry could not be verified: no origin/main."
        raise ReleaseError(msg)
    try:
        _git(root, "merge-base", "--is-ancestor", commit, main)
    except ReleaseError:
        pass
    else:
        return ""
    if _git(root, "cat-file", "-t", _exact_ref(root, f"refs/tags/{tag}") or "-") != "tag":
        msg = "The tag fails the release source rule: off origin/main, only an annotated tag names a stamp."
        raise ReleaseError(msg)
    rule = _release_rule()
    try:
        branch = _exact_ref(root, f"refs/remotes/origin/release/{tag}")
        rule.check_release_ref({"name": f"release/{tag}", "commit": {"sha": branch}}, tag, commit)
        parent = rule.sole_parent(
            {"parents": [{"sha": sha} for sha in _git(root, "rev-list", "--parents", "-n", "1", commit).split()[1:]]}
        )
        _git(root, "merge-base", "--is-ancestor", parent, main)
        try:
            _git(root, "merge-base", "--is-ancestor", FLOOR, parent)
        except ReleaseError as error:
            msg = f"The tag fails the release source rule: the stamp's base is older than {FLOOR[:9]}."
            raise ReleaseError(msg) from error
        records = _git(
            root,
            "diff-tree",
            "-r",
            "--raw",
            "-z",
            "--no-abbrev",
            "--no-renames",
            "--ignore-submodules=none",
            parent,
            commit,
        ).split("\0")
        if records[-1] or len(records) % 2 != 1:
            msg = "The stamp's change cannot be read in full."
            raise ReleaseError(msg)
        pairs = [(records[index], records[index + 1]) for index in range(0, len(records) - 1, 2)]
        changes = [(name, DIFF_RECORD.fullmatch(record)) for record, name in pairs]
        rule.check_scope([(name, bool(match and match[4] == "M")) for name, match in changes], version_for(tag))
        rule.check_files(
            {
                name: (_git_bytes(root, "cat-file", "blob", match[2]), _git_bytes(root, "cat-file", "blob", match[3]))
                for name, match in changes
                if match
            },
            version_for(tag),
        )
    except rule.ReleaseSourceError as error:
        msg = f"The tag fails the release source rule (origin/main ancestry, or a release-branch stamp): {error}"
        raise ReleaseError(msg) from error
    return str(parent)


def project_identity(text: str) -> tuple[object, object]:
    """The project name and version of a `pyproject.toml`; without a TOML parser, only from their one exact line pair.

    Raises:
        ReleaseError: Python has no TOML parser and the file does not hold exactly one such pair.
    """
    if tomllib is not None:
        project = tomllib.loads(text).get("project", {})
        return project.get("name"), project.get("version")
    found = PROJECT_LINES.findall(text)
    if len(found) != 1:
        msg = "The tag and core project name/version disagree."
        raise ReleaseError(msg)
    return "heinzel", found[0]


def verify_checkout(root: Path, tag: str) -> str:
    """Bind the exact tag, the release source rule, reviewed release title and project identity.

    Raises:
        ReleaseError: If any source identity disagrees.
    """
    version = version_for(tag)
    named = _exact_ref(root, f"refs/tags/{tag}")  # the exact ref: no branch or longer ref name stands in for the tag
    commit = _git(root, "rev-parse", "--verify", f"{named}^{{commit}}") if COMMIT.fullmatch(named) else ""
    if not COMMIT.fullmatch(commit) or _git(root, "rev-parse", "HEAD") != commit:
        msg = "HEAD is not the exact peeled version tag; check out refs/tags/vX.Y.Z."
        raise ReleaseError(msg)
    verify_source_rule(root, tag, commit)
    title = _git(root, "log", "-1", "--format=%s")
    if not re.fullmatch(rf"chore\(release\): {re.escape(tag)}(?: \(#[0-9]+\))?", title):
        msg = "The tag is not a reviewed release commit."
        raise ReleaseError(msg)
    if project_identity((root / "pyproject.toml").read_text(encoding="utf-8")) != ("heinzel", version):
        msg = "The tag and core project name/version disagree."
        raise ReleaseError(msg)
    return commit


NOT_GENUINE = (
    "Publish and verify the genuine GitHub release before authorizing its PyPI upload; a final release "
    "must not be a pre-release, and a release candidate must be one."
)


def verify_source(root: Path, tag: str, release: dict[str, object]) -> str:
    """Bind the reviewed checkout to the genuine published GitHub release.

    Raises:
        ReleaseError: If the source or published release identity disagrees.
    """
    commit = verify_checkout(root, tag)
    stages = _sibling("release_stage")
    try:
        origin = stages.BRANCH if verify_source_rule(root, tag, commit) else stages.MAIN
        candidate = stages.stage(tag, origin, release) == stages.CANDIDATE
    except stages.StageError as error:
        msg = f"{NOT_GENUINE} ({error})"
        raise ReleaseError(msg) from error
    if candidate and not is_candidate(tag):
        msg = f"{tag} is still a candidate: a plain number reaches PyPI only by its promotion to Stable."
        raise ReleaseError(msg)
    if (
        release.get("tag_name") != tag
        or release.get("draft") is not False
        or release.get("prerelease") is not candidate
        or not isinstance(release.get("published_at"), str)
        or release.get("html_url") != f"https://github.com/{REPOSITORY}/releases/tag/{tag}"
    ):
        raise ReleaseError(NOT_GENUINE)
    if origin == stages.BRANCH and not candidate:
        verify_promotion(tag, commit, release)
    return commit


def _metadata(data: bytes, version: str) -> None:
    metadata = BytesParser().parsebytes(data)
    if metadata.get_all("Name") != ["heinzel"] or metadata.get_all("Version") != [version]:
        msg = "The distribution metadata is not the exact core release."
        raise ReleaseError(msg)


def _console_scripts(archive: zipfile.ZipFile, version: str) -> None:
    try:
        entries = archive.read(f"heinzel-{version}.dist-info/entry_points.txt").decode("utf-8")
        parser = _EntryParser(interpolation=None, strict=True)
        parser.read_string(entries)
        commands = dict(parser.items("console_scripts", raw=True))
    except (KeyError, UnicodeError, ConfigError) as error:
        msg = "The wheel does not provide the expected console scripts."
        raise ReleaseError(msg) from error
    if parser.defaults() or commands != CONSOLE_SCRIPTS:
        msg = "The wheel does not provide the expected console scripts."
        raise ReleaseError(msg)


def _wheel(path: Path, version: str) -> None:
    if path.name != f"heinzel-{version}-py3-none-any.whl":
        msg = "Expected exactly the core's universal wheel for this version."
        raise ReleaseError(msg)
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or any(name not in names for name in REQUIRED):
            msg = "The wheel has duplicate paths or lacks the browser app, notifier, changelog or core package."
            raise ReleaseError(msg)
        metadata = f"heinzel-{version}.dist-info/METADATA"
        if metadata not in names:
            msg = "The core wheel metadata is missing."
            raise ReleaseError(msg)
        _metadata(archive.read(metadata), version)
        _console_scripts(archive, version)
        if not stat.S_ISREG(archive.getinfo("_heinzel_launcher.py").external_attr >> 16):
            msg = "The packaged launcher must be a regular file."
            raise ReleaseError(msg)
        if any(stat.S_IFMT(archive.getinfo(name).external_attr >> 16) not in {0, stat.S_IFREG} for name in REQUIRED):
            msg = "Required wheel payloads must be regular files."
            raise ReleaseError(msg)
        if not (archive.getinfo(NOTIFIER).external_attr >> 16) & 0o111:
            msg = "The packaged notifier is not executable."
            raise ReleaseError(msg)
        if not archive.read(NOTIFIER).startswith(b"\xca\xfe\xba\xbe"):
            msg = "The packaged notifier is not the universal macOS executable."
            raise ReleaseError(msg)
        if any(not archive.read(name) for name in REQUIRED):
            msg = "A required packaged payload is empty."
            raise ReleaseError(msg)


def _sdist(path: Path, version: str) -> None:
    prefix = f"heinzel-{version}/"
    if path.name != f"heinzel-{version}.tar.gz":
        msg = "Expected exactly the core source distribution for this version."
        raise ReleaseError(msg)
    with tarfile.open(path, "r:gz") as archive:
        names = archive.getnames()
        required = [f"{prefix}src/{name}" for name in REQUIRED if name != "heinzel/CHANGELOG.md"]
        required += [f"{prefix}CHANGELOG.md", f"{prefix}PKG-INFO", f"{prefix}pyproject.toml"]
        if len(names) != len(set(names)) or any(name not in names for name in required):
            msg = "The source distribution is incomplete or contains duplicate paths."
            raise ReleaseError(msg)
        for name in required:
            member = archive.getmember(name)
            stream = archive.extractfile(member) if member.isfile() else None
            if stream is None:
                msg = "Required source payloads must be nonempty regular files."
                raise ReleaseError(msg)
            with stream:
                data = stream.read()
            if not data:
                msg = "Required source payloads must be nonempty regular files."
                raise ReleaseError(msg)
            if name.endswith("/PKG-INFO"):
                _metadata(data, version)
            elif name.endswith("/pyproject.toml") and project_identity(data.decode()) != ("heinzel", version):
                msg = "The source distribution project identity disagrees with the release."
                raise ReleaseError(msg)


def verify_artifacts(directory: Path, tag: str, commit: str) -> dict[str, object]:
    """Accept just the complete core wheel and sdist, returning their immutable identity and digests.

    Raises:
        ReleaseError: If filenames, metadata, packaged payloads or source identity are wrong.
    """
    version = version_for(tag)
    if not COMMIT.fullmatch(commit):
        msg = "The verified source commit is required."
        raise ReleaseError(msg)
    files = sorted(directory.iterdir())
    if len(files) != ARTIFACT_COUNT or any(path.is_symlink() or not path.is_file() for path in files):
        msg = "The PyPI artifact directory must contain only one core wheel and one source distribution."
        raise ReleaseError(msg)
    wheel = next((path for path in files if path.suffix == ".whl"), None)
    sdist = next((path for path in files if path.name.endswith(".tar.gz")), None)
    if wheel is None or sdist is None:
        msg = "Both the core wheel and source distribution are required."
        raise ReleaseError(msg)
    _wheel(wheel, version)
    _sdist(sdist, version)
    return {
        "schema": 1,
        "project": "heinzel",
        "version": version,
        "commit": commit,
        "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files},
    }


def producer_manifest(directory: Path, tag: str, commit: str) -> dict[str, object]:
    """Bind the distribution digests to the official producer's exact invocation.

    Raises:
        ReleaseError: If this is not an official final release producer invocation.
    """
    manifest = verify_artifacts(directory, tag, commit)
    source_ref = os.environ["GITHUB_REF"]
    workflow = (
        ".github/workflows/release-tag.yml" if source_ref == "refs/heads/main" else ".github/workflows/publish.yml"
    )
    if (
        os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_SHA"] != commit
        or source_ref not in {"refs/heads/main", f"refs/tags/{tag}"}
        or os.environ["GITHUB_WORKFLOW_REF"] != f"{REPOSITORY}/{workflow}@{source_ref}"
    ):
        msg = "The artifacts were not built by an official release producer."
        raise ReleaseError(msg)
    run_id, attempt = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
    if not re.fullmatch(r"[1-9][0-9]*", run_id) or not re.fullmatch(r"[1-9][0-9]*", attempt):
        msg = "The exact producer invocation is required."
        raise ReleaseError(msg)
    manifest["producer"] = {
        "run_id": int(run_id),
        "attempt": int(attempt),
        "source_ref": source_ref,
        "workflow": workflow,
    }
    return manifest


def verify_producer(manifest: dict, tag: str, commit: str, run: dict, branch: dict) -> None:
    """Verify the signed producer identity against the current official Actions run.

    Raises:
        ReleaseError: If the producer is incomplete, substituted or outside protected main.
    """
    producer = manifest.get("producer", {})
    source_ref = producer.get("source_ref")
    workflow = (
        ".github/workflows/release-tag.yml" if source_ref == "refs/heads/main" else ".github/workflows/publish.yml"
    )
    if (
        branch.get("name") != "main"
        or branch.get("protected") is not True
        or manifest.get("commit") != commit
        or manifest.get("version") != version_for(tag)
        or source_ref not in {"refs/heads/main", f"refs/tags/{tag}"}
        or producer.get("workflow") != workflow
        or type(producer.get("run_id")) is not int
        or type(producer.get("attempt")) is not int
        or producer["run_id"] <= 0
        or producer["attempt"] <= 0
        or run.get("id") != producer["run_id"]
        or run.get("run_attempt") != producer["attempt"]
        or run.get("repository", {}).get("full_name") != REPOSITORY
        or run.get("head_sha") != commit
        or run.get("path") != workflow
        or run.get("head_branch") != source_ref.removeprefix("refs/heads/").removeprefix("refs/tags/")
        or run.get("event") not in ({"push", "workflow_dispatch"} if source_ref == "refs/heads/main" else {"push"})
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        msg = "The official protected-main producer run does not match the release."
        raise ReleaseError(msg)


def verify_assets(release: dict, directory: Path, tag: str, manifest: dict) -> None:
    """Bind downloaded asset names, GitHub identities and SHA256 to the signed manifest.

    Raises:
        ReleaseError: If an asset is missing, replaced, ambiguous or changed.
    """
    version = version_for(tag)
    expected = {f"heinzel-{version}-py3-none-any.whl", f"heinzel-{version}.tar.gz", "artifact-manifest.json"}
    if {path.name for path in directory.iterdir()} != expected:
        msg = "The downloaded release must contain only the signed manifest and exact core distributions."
        raise ReleaseError(msg)
    assets = release.get("assets", [])
    for name in expected:
        matching = [asset for asset in assets if asset.get("name") == name]
        path = directory / name
        if (
            len(matching) != 1
            or path.is_symlink()
            or not path.is_file()
            or matching[0].get("browser_download_url")
            != f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
            or type(matching[0].get("id")) is not int
            or matching[0]["id"] <= 0
            or matching[0].get("digest") != f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"
            or (
                name != "artifact-manifest.json"
                and matching[0]["digest"] != f"sha256:{manifest.get('files', {}).get(name)}"
            )
        ):
            msg = "Published release assets are missing, substituted or have changed digests."
            raise ReleaseError(msg)


def verify_provenance(proofs: list, manifest: dict, name: str, digest: str) -> None:
    """Apply exact invocation policy to gh's cryptographically verified SLSA statements.

    Raises:
        ReleaseError: If verified provenance is not this exact official invocation and subject.
    """
    producer = manifest["producer"]
    invocation = f"https://github.com/{REPOSITORY}/actions/runs/{producer['run_id']}/attempts/{producer['attempt']}"
    for proof in proofs:
        result = proof.get("verificationResult", {})
        certificate = result.get("signature", {}).get("certificate", {})
        statement = result.get("statement", {})
        predicate = statement.get("predicate", {})
        definition = predicate.get("buildDefinition", {})
        workflow = definition.get("externalParameters", {}).get("workflow", {})
        if (
            statement.get("predicateType") == "https://slsa.dev/provenance/v1"
            and certificate.get("runInvocationURI") == invocation
            and certificate.get("buildConfigURI")
            == f"https://github.com/{REPOSITORY}/{producer['workflow']}@{producer['source_ref']}"
            and certificate.get("buildConfigDigest") == manifest["commit"]
            and certificate.get("runnerEnvironment") == "github-hosted"
            and isinstance(result.get("verifiedTimestamps"), list)
            and result["verifiedTimestamps"]
            and predicate.get("runDetails", {}).get("metadata", {}).get("invocationId") == invocation
            and workflow
            == {
                "repository": f"https://github.com/{REPOSITORY}",
                "path": producer["workflow"],
                "ref": producer["source_ref"],
            }
            and definition.get("internalParameters", {}).get("github", {}).get("runner_environment") == "github-hosted"
            and any(
                subject.get("name") == name and subject.get("digest") == {"sha256": digest}
                for subject in statement.get("subject", [])
            )
        ):
            return
    msg = "Verified provenance does not bind the exact release asset and producer invocation."
    raise ReleaseError(msg)


def _gh(*arguments: str) -> object:
    executable = shutil.which("gh")
    if executable is None:
        msg = "gh is required for cryptographic release verification."
        raise ReleaseError(msg)
    result = subprocess.run([executable, *arguments], check=True, capture_output=True, text=True, timeout=60)  # noqa: S603 - fixed gh commands and validated release identities
    return json.loads(result.stdout)


def verify_remote_tag(root: Path, tag: str, commit: str) -> None:
    """Reject a tag moved since checkout or while its release artifacts were verified.

    Raises:
        ReleaseError: If the current remote tag does not peel to the authorized source.
    """
    refs = dict(
        line.split()[::-1]
        for line in _git(
            root, "ls-remote", "--tags", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"
        ).splitlines()
    )
    if refs.get(f"refs/tags/{tag}^{{}}", refs.get(f"refs/tags/{tag}")) != commit:
        msg = "The remote version tag changed from the authorized release source."
        raise ReleaseError(msg)


def upload_names(tag: str, source_ref: str = "") -> set[str]:
    """The distributions PyPI gets: a candidate's wheel alone, a final's wheel and source distribution (ADR 0114).

    A candidate is an rc by its name, or a plain number built at its own tag (`source_ref` of the signed manifest),
    which only a promotion brings here. Nothing installs a candidate from its sdist, which is three quarters of its
    size; the GitHub release keeps it.
    """
    version = version_for(tag)
    wheel = f"heinzel-{version}-py3-none-any.whl"
    return {wheel} if is_candidate(tag) or source_ref == f"refs/tags/{tag}" else {wheel, f"heinzel-{version}.tar.gz"}


def keep_back(dist: Path, tag: str, source_ref: str = "") -> None:
    """Move the verified distributions that PyPI does not get out of the upload directory `dist`."""
    for path in sorted(dist.iterdir()):
        if path.name not in upload_names(tag, source_ref):
            path.rename(dist.parent / path.name)


def _asset_identity(release: dict) -> dict:
    # Download counters may legitimately change; source and asset identity must remain unchanged.
    fields = ("id", "tag_name", "draft", "prerelease", "published_at", "html_url")
    asset_fields = ("id", "name", "digest", "size", "state", "browser_download_url", "created_at", "updated_at")
    return {
        **{key: release.get(key) for key in fields},
        "assets": [{key: asset.get(key) for key in asset_fields} for asset in release.get("assets", [])],
    }


def core_files(tag: str) -> tuple[str, str]:
    """The names of the core's wheel and source distribution of `tag`, computed, never read from a manifest."""
    version = version_for(tag)
    return f"heinzel-{version}-py3-none-any.whl", f"heinzel-{version}.tar.gz"


def source_ref(manifest: dict, tag: str) -> str:
    """The ref the release was built from: main or its own tag, one of these two words and not the manifest's text.

    Raises:
        ReleaseError: The manifest names another one.
    """
    for ref in ("refs/heads/main", f"refs/tags/{exact_tag(tag)}"):
        if manifest["producer"].get("source_ref") == ref:
            return ref
    msg = "The release was built from another ref than main or its own tag."
    raise ReleaseError(msg)


def verify_file(path: Path, manifest: dict, commit: str, tag: str) -> str:
    """The sha256 of `path`, once Publish's provenance covers it: this commit, this producer run and this very name.

    Raises:
        ReleaseError: It does not.
    """
    proof = _gh(
        "attestation",
        "verify",
        str(path),
        "--repo",
        REPOSITORY,
        "--signer-workflow",
        f"{REPOSITORY}/.github/workflows/publish.yml",
        "--signer-digest",
        commit,
        "--source-digest",
        commit,
        "--source-ref",
        source_ref(manifest, tag),
        "--deny-self-hosted-runners",
        "--format",
        "json",
    )
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    verify_provenance(proof, manifest, path.name, digest)
    return digest


def verify_signed(directory: Path, tag: str, published: dict, commit: str) -> dict:
    """Verify the downloaded manifest, wheel and source distribution against GitHub, the producer and provenance.

    Reads only: nothing is built, signed or moved. Returns the signed manifest.

    Raises:
        ReleaseError: If any producer, provenance, asset or manifest check fails.
    """
    manifest_path = directory / "artifact-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file() or manifest_path.stat().st_size > MAX_MANIFEST_BYTES:
        msg = "The signed release manifest is missing or unsafe."
        raise ReleaseError(msg)
    try:
        manifest = json.loads(manifest_path.read_bytes())
    except ValueError as error:
        msg = "The signed release manifest is invalid."
        raise ReleaseError(msg) from error
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"schema", "project", "version", "commit", "files", "producer"}
        or type(manifest.get("schema")) is not int
        or manifest["schema"] != 1
        or manifest.get("project") != "heinzel"
        or not isinstance(manifest.get("files"), dict)
        or not isinstance(manifest.get("producer"), dict)
    ):
        msg = "The signed release manifest has an unsupported identity or schema."
        raise ReleaseError(msg)
    producer = manifest.get("producer", {})
    run_id = producer.get("run_id")
    if type(run_id) is not int or run_id <= 0:
        msg = "The exact official producer run is required."
        raise ReleaseError(msg)
    run = _gh("api", f"repos/{REPOSITORY}/actions/runs/{run_id}")
    branch = _gh("api", f"repos/{REPOSITORY}/branches/main")
    verify_producer(manifest, tag, commit, run, branch)
    verify_assets(published, directory, tag, manifest)
    files = manifest.get("files", {})
    if set(files) != set(core_files(tag)):
        msg = "The signed manifest must contain exactly the core wheel and source distribution."
        raise ReleaseError(msg)
    for name in ("artifact-manifest.json", *core_files(tag)):
        verify_file(directory / name, manifest, commit, tag)
    return manifest


def promote(directory: Path, tag: str, root: Path = ROOT) -> None:
    """Reverify the genuine signed GitHub bytes without rebuilding, and stage only core distributions.

    Every signed distribution is verified; `dist` then holds what PyPI gets (`upload_names`).

    Raises:
        ReleaseError: If any source, producer, provenance, asset or payload check fails.
    """
    version_for(tag)
    published = _gh("api", f"repos/{REPOSITORY}/releases/tags/{tag}")
    commit = verify_source(root, tag, published)
    verify_remote_tag(root, tag, commit)
    manifest = verify_signed(directory, tag, published, commit)
    producer = manifest["producer"]
    dist = directory / "dist"
    dist.mkdir()
    for name in core_files(tag):  # `verify_signed` found exactly these in the manifest
        (directory / name).rename(dist / name)
    actual = verify_artifacts(dist, tag, commit)
    if manifest != {**actual, "producer": producer}:
        msg = "The signed release manifest differs from the verified distributions."
        raise ReleaseError(msg)
    # Re-read GitHub metadata after verification; asset replacement during retrieval must not be accepted.
    refreshed = _gh("api", f"repos/{REPOSITORY}/releases/tags/{tag}")
    verify_remote_tag(root, tag, commit)
    if _asset_identity(refreshed) != _asset_identity(published):
        msg = "The published release changed during promotion."
        raise ReleaseError(msg)
    keep_back(dist, tag, source_ref(manifest, tag))


def exact_tag(argument: str) -> str:
    """The release tag an argument names, written again from its numbers.

    Raises:
        ReleaseError: The argument is not an exact release tag.
    """
    final, _, candidate = version_for(argument).partition("rc")
    try:
        major, minor, patch = (int(part) for part in final.split("."))
        return f"v{major}.{minor}.{patch}" + (f"rc{int(candidate)}" if candidate else "")
    except ValueError as error:
        msg = "A release tag number has too many digits."
        raise ReleaseError(msg) from error


def inside(argument: str) -> Path:
    """The real path an argument names, which must lie in the working directory (the workflows pass such paths).

    Raises:
        ReleaseError: The path leaves the working directory.
    """
    base = os.path.realpath(os.getcwd())  # noqa: PTH109 - one string form for the prefix check
    real = os.path.realpath(argument)
    if real != base and not real.startswith(base + os.sep):
        msg = "Paths must lie in the working directory."
        raise ReleaseError(msg)
    return Path(real)


def _checkout(rest: list[str], *, on_main: bool) -> None:
    tag = exact_tag(rest[0])
    root = inside(rest[1]) if len(rest) > 1 else ROOT
    commit = verify_checkout(root, tag)
    if on_main and verify_source_rule(root, tag, commit):
        msg = "This job takes only a release commit on origin/main; a release-branch stamp is refused."
        raise ReleaseError(msg)
    print(f"commit={commit}")


def _source(rest: list[str]) -> None:
    release = json.loads(inside(rest[1]).read_text(encoding="utf-8"))
    if not isinstance(release, dict):
        msg = "Expected GitHub release metadata."
        raise ReleaseError(msg)
    print(f"commit={verify_source(ROOT, exact_tag(rest[0]), release)}")


def _manifest(command: str, rest: list[str]) -> None:
    build = producer_manifest if command == "producer" else verify_artifacts
    result = build(inside(rest[2]), exact_tag(rest[0]), rest[1])
    inside(rest[3]).write_text(json.dumps(result, sort_keys=True) + "\n", encoding="utf-8")


ARGUMENTS = {"checkout": (1, 2), "source": (2,), "promote": (2,), "producer": (4,), "artifacts": (4,)}
"""Each command and how many arguments it takes."""


def main(arguments: list[str]) -> int:
    """Verify source or artifacts; output is a job result or the artifact manifest.

    Raises:
        ReleaseError: If the release does not meet the publishing boundary.
    """
    command, rest = (arguments[0], arguments[1:]) if arguments else ("", [])
    on_main = command == "checkout" and rest[-1:] == ["--on-main"]
    rest = rest[:-1] if on_main else rest
    if len(rest) not in ARGUMENTS.get(command, ()):
        print(
            "Usage: pypi_release.py checkout TAG [ROOT] [--on-main] | source TAG RELEASE.json | "
            "promote TAG DIRECTORY | {artifacts,producer} TAG COMMIT DIST MANIFEST.json",
            file=sys.stderr,
        )
        return 2
    if command == "checkout":
        _checkout(rest, on_main=on_main)
    elif command == "promote":
        promote(inside(rest[1]), exact_tag(rest[0]))
    elif command == "source":
        _source(rest)
    else:
        _manifest(command, rest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
