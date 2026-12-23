# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Decide, stamp and tidy the builds X.Y.Z.devN of the channel Dev (ADR 0114): the steps of `dev-build.yml`.

  dev_build.py plan [--now]      what to build of main's head, as JSON; without `version` nothing, and why
  dev_build.py stamp VERSION     set the core version in this build checkout only; nothing is committed
  dev_build.py tidy [--apply]    delete builds nobody needs any more; without --apply only say which

`plan` builds main's head when all of this holds: RELEASE_CHANNELS names `dev`; the head passes the base rule of a
release candidate (`scripts/release_base.py`: its tree is tested, and main is not known red); a path that ships changed
since the newest build; and that build is an hour old. `--now` (a person's dispatch) drops the hour, nothing else.

`tidy` keeps the newest KEEP builds, every build younger than KEEP_FOR and the newest accepted one, which the channel
file may name. It deletes a release and then its tag, and only when the tag has exactly the shape vX.Y.Z.devN, GitHub
flags the release as a pre-release and it is not Latest. Each is read again by its id right before it goes. No other
release and no other tag can match.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
CHANNEL = "dev"
TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.dev([1-9][0-9]*)")
APART = timedelta(hours=1)
KEEP, KEEP_FOR = 10, timedelta(days=3)
PAGE, MAX_PAGES = 100, 50
NON_SHIPPING_DIRECTORIES = ("docs", "tests", ".github", ".claude")
NON_SHIPPING_FILES = ("mkdocs.yml",)
UNREADABLE = (ValueError, RuntimeError, LookupError, TypeError, OSError, subprocess.SubprocessError)


class BuildError(RuntimeError):
    """The step stops: the reason is in the message."""


def script(name: str) -> ModuleType:
    """`scripts/NAME.py` of this checkout, loaded by path once.

    Raises:
        BuildError: It cannot be loaded.
    """
    key = f"_dev_build_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(f"{name}.py"))
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"scripts/{name}.py cannot be loaded"
            raise BuildError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def order(tag: str) -> tuple[int, ...]:
    """The order of builds, oldest version first.

    Raises:
        BuildError: The tag is no build's.
    """
    match = TAG.fullmatch(tag)
    if match is None:
        msg = f"{tag!r} is no build tag vX.Y.Z.devN"
        raise BuildError(msg)
    return tuple(int(part) for part in match.groups())


def builds(read: Callable[[str], Any]) -> list[dict[str, Any]]:
    """Every published build, newest version first.

    Raises:
        BuildError: The list of releases cannot be read to its end.
    """
    found: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        rows = read(f"releases?per_page={PAGE}&page={page}")
        if not isinstance(rows, list):
            break
        found += [row for row in rows if TAG.fullmatch(str(row.get("tag_name"))) and row.get("draft") is False]
        if len(rows) < PAGE:
            return sorted(found, key=lambda row: order(row["tag_name"]), reverse=True)
    msg = "the list of releases cannot be read to its end"
    raise BuildError(msg)


def published(release: dict[str, Any]) -> datetime:
    """When a release was published."""
    return datetime.fromisoformat(str(release["published_at"]))


# ------------------------------------------------------------------------------------------------ plan
def releasable(paths: list[str]) -> bool:
    """Whether changes reach users; a path not known to be non-shipping counts as shipping."""
    return any(not _non_shipping(path) for path in paths)


def _non_shipping(path: str) -> bool:
    parts = PurePosixPath(path).parts
    if len(parts) > 1:
        return parts[0] in NON_SHIPPING_DIRECTORIES
    return path in NON_SHIPPING_FILES or path.endswith(".md")


def git(*arguments: str) -> str:
    """One git command in this checkout, its output stripped."""
    return subprocess.run(  # noqa: S603 - fixed git commands
        ["git", *arguments],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.strip()


def tested(head: str) -> str:
    """Why main's `head` is no base for a build now, "" when it is one: the base rule of a release candidate."""
    rules = script("release_base")
    command = rules.candidate_module().command

    def read(path: str) -> Any:  # noqa: ANN401 - GitHub JSON that each reader validates
        return json.loads(command(["gh", "api", f"repos/{rules.REPOSITORY}/{path}"]))

    def download(artifact: int) -> bytes:
        return bytes(command(["gh", "api", f"repos/{rules.REPOSITORY}/actions/artifacts/{artifact}/zip"]))

    try:
        base = rules.decide(read, download, head, None)
    except (rules.Wait, rules.BaseError) as reason:
        return str(reason)
    return (
        "" if base.sha == head else f"main's head {head[:9]} is not tested yet; the newest tested one is {base.sha[:9]}"
    )


def plan(  # noqa: PLR0913 - the facts, and a person's wish
    channels: str,
    found: list[dict[str, Any]],
    now: datetime,
    *,
    at_once: bool,
    run: Callable[..., str] = git,
    why_not: Callable[[str], str] = tested,
) -> dict[str, str]:
    """What to build of main's head: `commit` and `version`, or `nothing` with the reason."""
    if CHANNEL not in re.split(r"[,\s]+", channels.strip()):
        return {"nothing": f"RELEASE_CHANNELS does not name {CHANNEL}"}
    head = run("rev-parse", "HEAD")
    if found:
        newest = found[0]
        if not at_once and (age := now - published(newest)) < APART:
            return {"nothing": f"{newest['tag_name']} is {age.total_seconds() / 60:.0f} min old; one build an hour"}
        last = run("rev-parse", f"refs/tags/{newest['tag_name']}^{{commit}}")
        if last == head or not releasable(run("diff", "--name-only", last, head).splitlines()):
            return {"nothing": f"nothing that ships changed since {newest['tag_name']}"}
    if reason := why_not(head):
        return {"nothing": reason}
    names = run("tag", "--list", "v*").splitlines()
    names += run("for-each-ref", "--format=%(refname:lstrip=3)", "refs/remotes/origin/release/").splitlines()
    version = script("release_version").next_build(names, int(run("rev-list", "--count", "HEAD")))
    if found and order(f"v{version}") <= order(found[0]["tag_name"]):
        return {"nothing": f"{version} is not above {found[0]['tag_name']}"}
    return {"commit": head, "version": version}


# ------------------------------------------------------------------------------------------------ stamp
def _replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text(encoding="utf-8")
    updated, found = re.subn(pattern, replacement, text, flags=re.MULTILINE)
    if found != 1:
        msg = f"Expected exactly one core version in {path.name}"
        raise BuildError(msg)
    path.write_text(updated, encoding="utf-8")


def stamp(version: str, root: Path = ROOT) -> None:
    """Set the core version in this build checkout only; nothing is committed."""
    order(f"v{version}")  # a build's version and nothing else
    pattern = r'^(name = "heinzel"\nversion = )"[^"]+"'
    _replace_once(root / "pyproject.toml", pattern, rf'\g<1>"{version}"')
    _replace_once(root / "uv.lock", pattern, rf'\g<1>"{version}"')


# ------------------------------------------------------------------------------------------------ tidy
def accepted(release: dict[str, Any]) -> bool:
    """Whether the build carries an acceptance; whether that one counts is the channel file's business."""
    return any(asset.get("name") == "acceptance.json" for asset in release.get("assets") or [])


def spare(found: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """The builds nobody needs any more, oldest first; `found` is newest first."""
    newest_accepted = next((row["tag_name"] for row in found if accepted(row)), None)
    return [
        row for row in reversed(found[KEEP:]) if now - published(row) >= KEEP_FOR and row["tag_name"] != newest_accepted
    ]


def delete(
    read: Callable[[str], Any], run: Callable[[list[str]], Any], repository: str, release: dict[str, Any]
) -> None:
    """Delete one build: its release, then its tag.

    Raises:
        BuildError: What GitHub shows under this id now is no build.
    """
    fresh = read(f"releases/{release['id']}") or {}
    tag = str(fresh.get("tag_name"))
    latest = (read("releases/latest") or {}).get("tag_name")
    if (
        type(release["id"]) is not int
        or fresh.get("id") != release["id"]
        or tag != release["tag_name"]
        or not TAG.fullmatch(tag)
        or fresh.get("prerelease") is not True
        or latest in {None, tag}
    ):
        msg = f"release {release['id']} is no build any more; nothing is deleted"
        raise BuildError(msg)
    for path in (f"releases/{release['id']}", f"git/refs/tags/{tag}"):
        run(["gh", "api", "--method", "DELETE", f"repos/{repository}/{path}"])


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("plan").add_argument("--now", action="store_true")
    commands.add_parser("stamp").add_argument("version")
    commands.add_parser("tidy").add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "stamp":
            stamp(args.version)
            return 0
        chain, now = script("release_chain"), datetime.now(UTC)
        found = builds(chain.get)
        if args.command == "plan":
            print(json.dumps(plan(os.environ.get("RELEASE_CHANNELS", ""), found, now, at_once=args.now)))
            return 0
        for release in spare(found, now):
            print(f"{'deleted' if args.apply else 'would delete'} {release['tag_name']} of {release['published_at']}")
            if args.apply:
                delete(chain.get, chain.run, chain.REPOSITORY, release)
    except UNREADABLE as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
