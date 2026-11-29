# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The iOS app of an accepted Core release on TestFlight, from CI (ADR 0172): one build per release version.

  release_testflight.py --version X.Y.Z --revision SHA --checkout DIR --work DIR --notes FILE [--wait SECONDS]

Runs on a hosted macOS runner inside apple/scripts/testflight-release, which provides the Apple Distribution
identity, the two App Store provisioning profiles and the App Store Connect key (ASC_ENV_FILE). All App Store
Connect calls go through the tag's apple/scripts/testflight.

1. The tag's pyproject.toml version must be X.Y.Z; signing comes from the tag's ExportOptions-testflight.plist.
2. A live (not failed, not expired) build of X.Y.Z is confirmed, never uploaded again; every build of it failed: a
   person decides; none: the next build number above every build App Store Connect holds is archived, checked with
   widget_configuration.py and uploaded.
3. Processing is awaited for at most --wait seconds: VALID, in the internal group (assigned once if automatic
   distribution has not added it after a grace period) and IN_BETA_TESTING. Then What to Test is set from the release
   notes. A failure exits 1; a rerun of the job resumes from App Store Connect's state.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

ROW = re.compile(
    r"^(?P<short>\S+) \((?P<build>[0-9]+)\) (?P<state>[A-Z_]+) expired=(?P<expired>True|False) "
    r"(?P<group>in-group|NOT-in-group) id=(?P<id>\S+)$"
)
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")
TESTFLIGHT = "apple/scripts/testflight"
VERIFIER = "apple/scripts/widget_configuration.py"
EXPORT_OPTIONS = "apple/distribution/ExportOptions-testflight.plist"
PROJECT = "apple/Heinzel.xcodeproj"
DONE = "VALID"
BAD = frozenset({"FAILED", "INVALID"})
BETA_OK = "IN_BETA_TESTING"
BETA_BAD = frozenset({"MISSING_EXPORT_COMPLIANCE", "PROCESSING_EXCEPTION", "EXPIRED", "INVALID"})
POLL_SECONDS = 30
GROUP_GRACE_SECONDS = 120  # automatic distribution usually adds a VALID build within this window


class IosError(Exception):
    """The TestFlight step cannot finish; the message says why."""


class GroupRefusedError(IosError):
    """App Store Connect refused the manual internal-group assignment while automatic distribution adds the build."""


GROUP_REFUSAL = re.compile(r"POST /v1/betaGroups/[^/\s]+/relationships/builds: HTTP 422\s+")


def group_refusal(text: str) -> bool:
    """Whether `text` is exactly the one App Store Connect error of that race (0.9.55 build 34, bead yia89)."""
    match = GROUP_REFUSAL.match(text.strip())
    if match is None:
        return False
    try:
        body = json.loads(text.strip()[match.end() :])
    except json.JSONDecodeError:
        return False
    errors = body.get("errors") if isinstance(body, dict) else None
    if not isinstance(errors, list) or len(errors) != 1 or not isinstance(errors[0], dict):
        return False
    return (errors[0].get("code"), errors[0].get("title"), errors[0].get("detail")) == (
        "ENTITY_UNPROCESSABLE",
        "Builds cannot be assigned to this internal group.",
        "Cannot add internal group to a build.",
    )


@dataclass
class Outcome:
    """One finished command."""

    rc: int
    out: str = ""
    err: str = ""


@dataclass
class Result:
    """What the step did."""

    version: str
    build: str = ""
    uploaded: bool = False
    state: str = ""
    in_group: bool = False
    beta: str = ""
    steps: list[str] = field(default_factory=list)


def run_command(argv: Sequence[str], timeout: float, cwd: Path | None = None) -> Outcome:
    """Run one command without a shell."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed tools
            list(argv), capture_output=True, text=True, timeout=timeout, check=False, cwd=cwd
        )
    except subprocess.TimeoutExpired:
        return Outcome(124, "", f"{argv[0]} timed out")
    return Outcome(done.returncode, done.stdout, done.stderr)


def _row(found: re.Match[str]) -> dict[str, Any]:
    return {
        "short": found["short"],
        "build": found["build"],
        "state": found["state"],
        "expired": found["expired"] == "True",
        "in_group": found["group"] == "in-group",
        "id": found["id"],
    }


def parse_status(text: str) -> list[dict[str, Any]]:
    """The rows `testflight status` prints."""
    return [_row(found) for line in text.splitlines() if (found := ROW.match(line.strip()))]


def next_build(rows: list[dict[str, Any]]) -> str:
    """The build number above every build App Store Connect holds (build numbers are monotonic per app)."""
    return str(max((int(row["build"]) for row in rows), default=0) + 1)


def signing_xcconfig(options: dict[str, Any], marketing: str, build: str, revision: str) -> str:
    """Manual App Store signing as in the tag's export options: one profile per bundle identifier."""
    lines = [
        "CODE_SIGN_STYLE = Manual",
        f"DEVELOPMENT_TEAM = {options['teamID']}",
        "CODE_SIGN_IDENTITY = Apple Distribution",
    ]
    for bundle, profile in sorted(options["provisioningProfiles"].items()):
        lines.append(f"HZ_PROFILE_{re.sub(r'[^A-Za-z0-9]', '_', str(bundle))} = {profile}")
    lines += [
        "PROVISIONING_PROFILE_SPECIFIER = $(HZ_PROFILE_$(PRODUCT_BUNDLE_IDENTIFIER:c99extidentifier))",
        f"MARKETING_VERSION = {marketing}",
        f"CURRENT_PROJECT_VERSION = {build}",
        f"HEINZEL_SOURCE_REVISION = {revision}",
    ]
    return "\n".join(lines) + "\n"


@dataclass
class Step:
    """One run of the step with its tools."""

    version: str
    revision: str
    checkout: Path
    work: Path
    run: Callable[..., Outcome] = run_command
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    result: Result = field(init=False)

    def __post_init__(self) -> None:
        """Start an empty result."""
        self.result = Result(self.version)

    def call(self, argv: Sequence[str], timeout: float, what: str) -> str:
        """Run a command that has to succeed.

        Raises:
            IosError: It failed.
        """
        done = self.run(list(argv), timeout, self.checkout)
        if done.rc:
            msg = f"{what} exited {done.rc}: {(done.err or done.out).strip()[-300:]}"
            raise GroupRefusedError(msg) if what == "testflight assign" and group_refusal(done.err) else IosError(msg)
        return done.out

    def testflight(self, *args: str, timeout: float = 180) -> str:
        """The tag's App Store Connect tool."""
        argv = ["uv", "run", "--quiet", "--script", str(self.checkout / TESTFLIGHT), *args]
        return self.call(argv, timeout, f"testflight {args[0]}")

    def facts(self) -> tuple[str, dict[str, Any]]:
        """The tag's marketing version and export options.

        Raises:
            IosError: They do not match the release.
        """
        project = tomllib.loads((self.checkout / "pyproject.toml").read_text(encoding="utf-8"))
        marketing = str(project.get("project", {}).get("version") or "")
        if marketing != self.version:
            msg = f"pyproject.toml says version {marketing or '?'}, not {self.version}"
            raise IosError(msg)
        options = plistlib.loads((self.checkout / EXPORT_OPTIONS).read_bytes())
        if not options.get("teamID") or not isinstance(options.get("provisioningProfiles"), dict):
            msg = f"{EXPORT_OPTIONS} names no team or provisioning profiles"
            raise IosError(msg)
        return marketing, options

    def choose(self, rows: list[dict[str, Any]]) -> str | None:
        """The live build of this version to confirm, or None to upload a new one.

        Raises:
            IosError: The builds are ambiguous, all failed, or one has no version yet.
        """
        mine = [row for row in rows if row["short"] == self.version and not row["expired"]]
        live = [row for row in mine if row["state"] not in BAD]
        if len(live) > 1:
            msg = f"App Store Connect holds {len(live)} live builds of {self.version}: a person decides"
            raise IosError(msg)
        if live:
            self.result.steps.append(f"confirming build {live[0]['build']}, already in App Store Connect")
            return str(live[0]["build"])
        if mine:
            msg = f"every build of {self.version} failed processing: a person decides"
            raise IosError(msg)
        if any(row["short"] in {"None", ""} and not row["expired"] for row in rows):
            msg = "App Store Connect has a build without a version yet; rerun when it has one"
            raise IosError(msg)
        return None

    def upload(self, marketing: str, options: dict[str, Any], build: str) -> None:
        """Archive, verify and upload one build.

        Raises:
            IosError: A step failed or the archive is not this version.
        """
        archive = self.work / f"Heinzel-{marketing}-{build}.xcarchive"
        config = self.work / "signing.xcconfig"
        config.write_text(signing_xcconfig(options, marketing, build, self.revision), encoding="utf-8")
        self.call(
            [
                "xcodebuild", "archive", "-project", str(self.checkout / PROJECT), "-scheme", "Heinzel",
                "-configuration", "Release", "-destination", "generic/platform=iOS", "-archivePath", str(archive),
                "-derivedDataPath", str(self.work / "derived"), "-xcconfig", str(config), "-quiet",
            ],
            3600,
            "xcodebuild archive",
        )  # fmt: skip
        info = plistlib.loads((archive / "Products/Applications/Heinzel.app/Info.plist").read_bytes())
        if info.get("CFBundleShortVersionString") != marketing or str(info.get("CFBundleVersion")) != build:
            msg = "the archive is not this version and build"
            raise IosError(msg)
        self.call(
            [
                "python3",
                str(self.checkout / VERIFIER),
                "archive",
                str(archive),
                "--build",
                build,
                "--revision",
                self.revision,
            ],
            300,
            "widget_configuration.py archive",
        )
        plist = self.work / "ExportOptions-upload.plist"
        plist.write_bytes(plistlib.dumps(dict(options, manageAppVersionAndBuildNumber=False)))
        self.testflight(
            "upload", str(archive), "--plist", str(plist), "--export-path", str(self.work / "export"), timeout=1800
        )
        self.result.uploaded = True
        self.result.steps.append(f"uploaded {marketing} ({build}) of {self.revision[:12]}")

    def row(self, build: str) -> dict[str, Any] | None:
        """This build's row, once App Store Connect lists it.

        Raises:
            IosError: The build number names another version or is ambiguous.
        """
        rows = [row for row in parse_status(self.testflight("status", build)) if row["build"] == build]
        if len(rows) > 1 or (rows and rows[0]["short"] not in {self.version, "None"}):
            msg = f"build {build} names another or an ambiguous version"
            raise IosError(msg)
        return rows[0] if rows and rows[0]["short"] == self.version else None

    def beta(self, build: str) -> str:
        """The internal beta state.

        Raises:
            IosError: A state that never becomes installable.
        """
        found = re.search(r"internalBuildState=(\S+)", self.testflight("beta", build))
        state = found[1] if found else "?"
        if state in BETA_BAD:
            msg = f"build {build} beta state is {state}"
            raise IosError(msg)
        return state

    def confirm(self, build: str, wait_seconds: float) -> None:
        """Wait until testers can install the build, assigning it to the group once if needed.

        Raises:
            IosError: Processing failed, or the build is not ready by the deadline.
        """
        r = self.result
        deadline = self.clock() + wait_seconds
        assign_after: float | None = None
        assigned = False
        refused: GroupRefusedError | None = None
        while True:
            row = self.row(build)
            r.state = row["state"] if row else "NOT-LISTED"
            r.in_group = bool(row and row["in_group"])
            if row and (row["state"] in BAD or row["expired"]):
                msg = f"App Store Connect processing of build {build} ended {row['state']}"
                raise IosError(msg)
            if row and row["state"] == DONE:
                if r.in_group:
                    r.beta = self.beta(build)
                    if r.beta == BETA_OK:
                        return
                elif not assigned:
                    assign_after = self.clock() + GROUP_GRACE_SECONDS if assign_after is None else assign_after
                    if self.clock() >= assign_after:
                        assigned = True
                        refused = self.assign(build)
                        if refused is None:
                            continue
            remaining = deadline - self.clock()
            if remaining <= 0:
                raise self.late(build, wait_seconds, refused)
            self.sleep(min(POLL_SECONDS, remaining))

    def assign(self, build: str) -> GroupRefusedError | None:
        """Add the build to the internal group; the race's refusal is returned, App Store Connect is read again."""
        try:
            self.testflight("assign", build)
        except GroupRefusedError as error:
            return error  # automatic distribution is adding it right now
        self.result.steps.append(f"assigned build {build} to the internal group")
        return None

    def late(self, build: str, wait_seconds: float, refused: GroupRefusedError | None) -> IosError:
        """The failure at the deadline, naming the refusal when the build never appeared in the group after it."""
        r = self.result
        if refused is not None and not r.in_group:
            return IosError(f"{refused}; build {build} did not appear in the internal group before the deadline")
        where = f"{r.state}{', in the internal group' if r.in_group else ''}, beta {r.beta or '?'}"
        return IosError(f"build {build} is {where} after {int(wait_seconds // 60)} min; rerun the job to resume")

    def publish(self, notes: Path, wait_seconds: float) -> Result:
        """The whole step.

        Raises:
            IosError: Any step failed.
        """
        if not VERSION.fullmatch(self.version) or not SHA.fullmatch(self.revision):
            msg = "expected X.Y.Z and the tag's full commit"
            raise IosError(msg)
        marketing, options = self.facts()
        self.work.mkdir(parents=True, exist_ok=True)
        rows = parse_status(self.testflight("status"))
        build = self.choose(rows)
        if build is None:
            build = next_build(rows)
            self.upload(marketing, options, build)
        self.result.build = build
        self.confirm(build, wait_seconds)
        text = notes.read_text(encoding="utf-8").strip()
        what = self.work / "what-to-test.txt"
        what.write_text(f"Heinzel {self.version}\n\n{text}\n", encoding="utf-8")
        self.testflight("notes", build, str(what))
        self.result.steps.append(f"What to Test set from the v{self.version} release notes")
        return self.result


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--notes", type=Path, required=True)
    parser.add_argument("--wait", type=float, default=1800)
    args = parser.parse_args(argv)
    step = Step(args.version, args.revision, args.checkout.resolve(), args.work.resolve())
    try:
        result = step.publish(args.notes, args.wait)
    except (IosError, OSError, ValueError, KeyError, tomllib.TOMLDecodeError) as exc:
        print("\n".join(step.result.steps), file=sys.stderr)
        print(f"error: TestFlight v{args.version}: {exc}", file=sys.stderr)
        return 1
    line = f"TestFlight v{result.version} build {result.build}: {result.state}, in the internal group, {result.beta}"
    print("\n".join([*result.steps, line]))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
