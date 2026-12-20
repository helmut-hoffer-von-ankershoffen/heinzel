# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Cut one release candidate on its own release branch (ADR 0114): the steps of `candidate.yml`.

A candidate `vX.Y.ZrcN` is one stamp commit `S` on `release/vX.Y.ZrcN` whose only parent `B` is the newest merged
`main` commit with a tested tree; the annotated tag `vX.Y.ZrcN` names `S`. `main` is never frozen and never gets a
commit from a cut, so cuts can follow each other while `main` keeps merging. Finals are not cut here: they keep the
release pull request path.

  plan --head SHA [--contains SHA] [--wait SECONDS]   the base (scripts/release_base.py) and the next RC by the tags
  stamp --version V --section FILE --base SHA         write the release files of `V` into this checkout at `B`
  verify --tag TAG --base SHA                         the checked-out stamp passes Publish's release source check
  ready --tag TAG --channels VALUE                    may this cut push? the owner settings, read back

`stamp` writes each release file with the release source rule's own `stamp` (`src/heinzel/heads/_release_source.py`),
so the cut cannot write a byte the installed clients, Publish and PyPI would refuse; `verify` then runs Publish's
check (`scripts/pypi_release.py`) on the commit and the local tag. `ready` is the switch: the cut pushes only when
the repository variable RELEASE_CHANNELS names `edge`, the `release/*` and `v*` rulesets are active, the signing
environment admits tag `v*`, and this checkout's signing policy admits the candidate's tag ref. Anything it cannot
read keeps the cut a dry run. Signing, notarization, PyPI and TestFlight are not here: they run on the pushed tag.

Exit 0 done, 1 refused, 70 tool error, 75 wait (EX_TEMPFAIL, as `sm`).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
RULE = ROOT / "src/heinzel/heads/_release_source.py"
RC = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)rc([1-9][0-9]*)")
FINAL = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")
STAMPED = (
    "pyproject.toml",
    "uv.lock",
    "agent-skills/.claude-plugin/plugin.json",
    "scripts/acceptance/run_acceptance.py",
)
"""The release files a candidate stamps besides the changelog; `copier.yml` keeps the last final (release.sh)."""
CHANGELOG = "CHANGELOG.md"
CHANNEL = "edge"
SIGNING_ENVIRONMENT = "macos-developer-id"
RULESETS = {
    "refs/heads/release/*": frozenset({"creation", "update", "deletion", "non_fast_forward"}),
    "refs/tags/v*": frozenset({"creation", "update", "deletion"}),
}
"""The rules the reviewed settings B1-B4 put on each pattern (research: release-branch settings, section 2)."""
WAIT, TOOL_ERROR = 75, 70
GIT = shutil.which("git") or "git"
POLL = 60


class CutError(ValueError):
    """The cut must not go on: the reason is in the message."""


def script(name: str) -> ModuleType:
    """A reviewed sibling of this checkout, loaded by path once (`scripts/NAME.py`, or the release source rule).

    Raises:
        CutError: It cannot be loaded.
    """
    key = f"_release_cut_{name}"
    if key not in sys.modules:
        path = RULE if name == "release_source" else ROOT / "scripts" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(key, path)
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"{path.name} cannot be loaded"
            raise CutError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def git(root: Path, *args: str) -> str:
    """One git command in `root`, its output stripped.

    Raises:
        CutError: Git failed.
    """
    try:
        done = subprocess.run(  # noqa: S603 - the installed git, no shell; every argument is built here
            [GIT, *args], cwd=root, capture_output=True, text=True, check=True, timeout=60
        )
    except subprocess.CalledProcessError as exc:
        msg = f"git {args[0]} failed: {exc.stderr.strip()}"
        raise CutError(msg) from exc
    return done.stdout.strip()


# ------------------------------------------------------------------------------------------------ the version
def order(tag: str) -> tuple[int, int, int, int, int]:
    """PEP 440 order of a release tag, as `scripts/release_version.py`: vX.Y.ZrcN < vX.Y.Z < vX.Y.(Z+1)rc1."""
    key: tuple[int, int, int, int, int] = script("release_version").order_key(tag.removeprefix("v"))
    return key


def next_version(tags: Iterable[str], current: str) -> str:
    """The next candidate: N+1 of the highest RC above the newest final, else rc1 of the next patch.

    `current` is the version in the base's `pyproject.toml`; the candidate must be above it. Tags that are no exact
    release tag are ignored.

    Raises:
        CutError: The base already carries this version or a newer one.
    """
    names = [tag for tag in tags if RC.fullmatch(tag) or FINAL.fullmatch(tag)]
    finals = [tuple(map(int, FINAL.fullmatch(tag).groups())) for tag in names if FINAL.fullmatch(tag)]  # type: ignore[union-attr]
    latest = max(finals, default=(0, 0, 0))
    above = [tag for tag in names if RC.fullmatch(tag) and order(tag)[:3] > latest]
    if above:
        newest = RC.fullmatch(max(above, key=order))
        assert newest is not None  # noqa: S101 - `above` holds RC tags only
        version = f"{newest[1]}.{newest[2]}.{newest[3]}rc{int(newest[4]) + 1}"
    else:
        version = f"{latest[0]}.{latest[1]}.{latest[2] + 1}rc1"
    if order(f"v{version}") <= order(f"v{current}"):
        msg = f"the base is already at {current}; the tags give {version}, which is not above it"
        raise CutError(msg)
    return version


def newest_base(root: Path, tags: Iterable[str]) -> str | None:
    """The base of the newest release tag: its commit when that is on `origin/main`, else the stamp's parent."""
    names = [tag for tag in tags if RC.fullmatch(tag) or FINAL.fullmatch(tag)]
    if not names:
        return None
    commit = git(root, "rev-parse", f"refs/tags/{max(names, key=order)}^{{commit}}")
    try:
        git(root, "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    except CutError:
        return git(root, "rev-parse", f"{commit}^1")
    return commit


def already_cut(root: Path, base: str, tags: Iterable[str]) -> bool:
    """Whether the newest release already holds every commit of `base`: nothing new to cut."""
    newest = newest_base(root, tags)
    if newest is None:
        return False
    try:
        git(root, "merge-base", "--is-ancestor", base, newest)
    except CutError:
        return False
    return True


# ------------------------------------------------------------------------------------------------ plan
def decide_base(
    decide: Callable[[str], Any],
    head: Callable[[], str],
    waited: float,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> Any:  # noqa: ANN401 - release_base.Commit
    """`release_base.decide` on `main`'s head, again every POLL seconds while it waits, for at most `waited` seconds."""
    rules = script("release_base")
    deadline = clock() + waited
    while True:
        try:
            return decide(head())
        except rules.Wait:
            if clock() + POLL > deadline:
                raise
            sleep(POLL)


def plan(root: Path, base: str, tags: list[str]) -> dict[str, str] | None:
    """The cut of `base`: version, tag and branch; None when the newest release already holds `base`."""
    if already_cut(root, base, tags):
        return None
    rule = script("release_source")
    current = rule.project_version(git(root, "show", f"{base}:pyproject.toml").encode())
    version = next_version(tags, current)
    return {"base": base, "current": current, "version": version, "tag": f"v{version}", "branch": f"release/v{version}"}


# ------------------------------------------------------------------------------------------------ stamp
def section(generated: str, version: str, intro: str) -> str:
    """The changelog section of `version` from git-cliff's unreleased output, with `intro` under its heading.

    Raises:
        CutError: git-cliff's output is not one section of this version, or the intro is not one plain line.
    """
    rule = script("release_source")
    text = generated.strip("\n")
    heading, _, body = text.partition("\n")
    if not heading.startswith(f"## [{version}]({rule.CHANGELOG_URL}{version}) - ") or "\n## " in body:
        msg = f"git-cliff did not write one section of {version}"
        raise CutError(msg)
    if not intro.strip() or "\n" in intro or intro.lstrip().startswith("#"):
        msg = "the introduction must be one plain line"
        raise CutError(msg)
    entries = body.strip("\n")
    return f"{heading}\n\n{intro.strip()}\n\n" + (f"{entries}\n\n" if entries else "")


def stamp(root: Path, version: str, changelog_section: str) -> list[str]:
    """Write the release files of `version` in the checkout `root` (at the base), as the release source rule stamps.

    Every new byte comes from the rule's own `stamp` of the file's bytes at the base, so the cut writes exactly what
    the installed clients, Publish and PyPI admit. Returns the files written.

    Raises:
        CutError: The checkout is not a clean base, or a file is not where the stamp expects it.
    """
    rule = script("release_source")
    if git(root, "status", "--porcelain"):
        msg = "the checkout is not clean"
        raise CutError(msg)
    before = rule.project_version((root / "pyproject.toml").read_bytes())
    written: list[str] = []
    try:
        for name in STAMPED:
            path = root / name
            path.write_bytes(rule.stamp(name, path.read_bytes(), before, version, b""))
            written.append(name)
        path = root / CHANGELOG
        old = path.read_text(encoding="utf-8")
        first = old.find("\n## [")
        at = len(old) if first < 0 else first + 1
        new = f"{old[:at]}{changelog_section}{old[at:]}".encode()
        path.write_bytes(rule.stamp(CHANGELOG, old.encode(), before, version, new))
        written.append(CHANGELOG)
    except rule.ReleaseSourceError as exc:
        raise CutError(str(exc)) from exc
    return written


def verify(root: Path, tag: str, base: str) -> str:
    """The checked-out stamp under the local tag `tag` passes Publish's release source check, on `base`.

    The caller has pointed `refs/remotes/origin/release/TAG` at the stamp, as the push will. Returns the stamp.

    Raises:
        CutError: Publish would refuse it, or its base is not `base`.
    """
    release = script("pypi_release")
    try:
        commit = str(release.verify_checkout(root, tag))
        parent = str(release.verify_source_rule(root, tag, commit))
    except release.ReleaseError as exc:
        raise CutError(str(exc)) from exc
    if parent != base:
        msg = f"the stamp's base is {parent[:9] or 'main itself'}, not {base[:9]}"
        raise CutError(msg)
    return commit


# ------------------------------------------------------------------------------------------------ ready
UNREADABLE = (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError)


def ruleset_gaps(read: Callable[[str], Any]) -> list[str]:
    """The rules of B1-B4 that no active ruleset puts on its pattern; one line when the rulesets cannot be read."""
    found: dict[str, set[str]] = {pattern: set() for pattern in RULESETS}
    try:
        for row in read("rulesets?includes_parents=false&per_page=100"):
            if row.get("enforcement") != "active":
                continue
            one = read(f"rulesets/{int(row['id'])}")
            include = set(one["conditions"]["ref_name"]["include"])
            for pattern in RULESETS.keys() & include:
                found[pattern] |= {str(rule["type"]) for rule in one.get("rules") or []}
    except UNREADABLE as exc:
        return [f"the rulesets cannot be read ({type(exc).__name__})"]
    return [
        f"no active ruleset gives {pattern} the rules {', '.join(sorted(rules - found[pattern]))}"
        for pattern, rules in RULESETS.items()
        if rules - found[pattern]
    ]


def environment_gaps(read: Callable[[str], Any]) -> list[str]:
    """B5: the signing environment admits tag `v*`; one line when it does not or cannot be read."""
    try:
        policies = read(f"environments/{SIGNING_ENVIRONMENT}/deployment-branch-policies?per_page=100")
        admitted = {(row["name"], row.get("type", "branch")) for row in policies["branch_policies"]}
    except UNREADABLE as exc:
        return [f"environment {SIGNING_ENVIRONMENT} cannot be read ({type(exc).__name__})"]
    return [] if ("v*", "tag") in admitted else [f"environment {SIGNING_ENVIRONMENT} does not admit tag v*"]


def ready(read: Callable[[str], Any], tag: str, channels: str) -> list[str]:
    """What still keeps this cut a dry run; empty when it may push. Anything unreadable counts as missing.

    The owner settings are read back, never set: the variable, the four rulesets (B1-B4), tag `v*` on the signing
    environment (B5), and this checkout's signing policy must admit the candidate's tag ref (Publish on the tag).
    """
    missing: list[str] = []
    if CHANNEL not in re.split(r"[,\s]+", channels.strip()):
        missing.append(f"repository variable RELEASE_CHANNELS does not name {CHANNEL}")
    missing += ruleset_gaps(read) + environment_gaps(read)
    if script("release_signing_policy").TAG_REF.fullmatch(f"refs/tags/{tag}") is None:
        missing.append(f"this checkout's signing policy does not sign refs/tags/{tag} in Publish")
    return missing


# ------------------------------------------------------------------------------------------------ command line
def github() -> tuple[Callable[[str], Any], Callable[[int], bytes]]:
    """The read-only GitHub readers of the release scripts (`gh api`, retried on a server error)."""
    command = script("release_base").candidate_module().command

    def read(path: str) -> Any:  # noqa: ANN401 - GitHub JSON that each reader validates
        return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

    def download(artifact: int) -> bytes:
        return bytes(command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"]))

    return read, download


def tags(root: Path) -> list[str]:
    """The release tags of this checkout (the caller fetched them from origin)."""
    return git(root, "tag", "--list", "v*").split()


def run_plan(args: argparse.Namespace) -> int:
    """`plan`: wait for a tested base, then print the cut as JSON (or that the newest release holds the base)."""
    rules = script("release_base")
    read, download = github()
    try:
        base = decide_base(
            lambda head: rules.decide(read, download, head, args.contains),
            lambda: rules.main_head(read),
            args.wait,
            clock=time.monotonic,
            sleep=time.sleep,
        )
        git(args.root, "fetch", "--quiet", "--no-tags", "origin", base.sha)
        found = plan(args.root, base.sha, tags(args.root))
    except rules.Wait as exc:
        print(f"wait: {exc}", file=sys.stderr)
        return WAIT
    except rules.BaseError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(found or {"base": base.sha, "nothing": "the newest release already holds this base"}))
    return 0


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("--contains", help="a commit the base must contain (a request may name one)")
    planning.add_argument("--wait", type=float, default=0, help="seconds to wait for a tested base")
    stamping = commands.add_parser("stamp")
    stamping.add_argument("--version", required=True)
    stamping.add_argument("--section", type=Path, required=True, help="git-cliff's unreleased section of --version")
    stamping.add_argument("--intro", required=True)
    verifying = commands.add_parser("verify")
    verifying.add_argument("--tag", required=True)
    verifying.add_argument("--base", required=True)
    readying = commands.add_parser("ready")
    readying.add_argument("--tag", required=True)
    readying.add_argument("--channels", default="")
    args = parser.parse_args(argv)
    if args.command == "plan" and not (args.contains is None or SHA.fullmatch(args.contains)):
        parser.error("--contains takes a full 40-character SHA")
    try:
        if args.command == "plan":
            return run_plan(args)
        if args.command == "stamp":
            if not RC.fullmatch(f"v{args.version}"):
                parser.error("a cut stamps a release candidate X.Y.ZrcN only; finals keep the release pull request")
            text = section(args.section.read_text(encoding="utf-8"), args.version, args.intro)
            print("\n".join(stamp(args.root, args.version, text)))
        elif args.command == "verify":
            print(verify(args.root, args.tag, args.base))
        else:
            missing = ready(github()[0], args.tag, args.channels)
            print(json.dumps({"push": not missing, "missing": missing}))
    except CutError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (*UNREADABLE, RuntimeError) as exc:
        print(f"tool error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return TOOL_ERROR
    return 0


if __name__ == "__main__":
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")
    sys.exit(main())
