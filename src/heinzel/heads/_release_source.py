"""The release source rule for a release built from a release branch (ADR 0114).

A Core release is either a commit on `main` or one stamp commit on `release/vVERSION` whose single parent is on
`main`. The stamp changes only the release files, and only their version values plus one new changelog section, so
its code is exactly the reviewed parent's. This module judges the stamp from GitHub's commit record; the caller proves
that the parent is on `main` and that the tag points at the stamp.
"""

import re
from typing import Any, cast

from heinzel import HeinzelError

RELEASE_SCOPE = frozenset(
    {
        "CHANGELOG.md",
        "agent-skills/.claude-plugin/plugin.json",
        "copier.yml",
        "pyproject.toml",
        "scripts/acceptance/run_acceptance.py",
        "uv.lock",
    }
)
"""The files a release stamp may change: the same set as `RELEASE_SCOPE` in `scripts/release_chain.py`."""
CHANGELOG = "CHANGELOG.md"
ACCEPTANCE = "scripts/acceptance/run_acceptance.py"
PROJECT_VERSION = re.compile(r'-version = "([^"]+)"')
VERSION_TOKEN = re.compile(r"(?<![0-9.])[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+)?(?![0-9]|\.[0-9])")
SHA = re.compile(r"[0-9a-f]{40}")
REFUSED = "The desktop release is not a release-branch stamp of a commit on main."


class ReleaseSourceError(HeinzelError):
    """The commit is not an admissible release-branch stamp."""

    def __init__(self, detail: str) -> None:
        """Name the broken part of the rule after the common refusal."""
        super().__init__(f"{REFUSED} {detail}")


def sole_parent(commit: dict[str, Any]) -> str:
    """The one parent of a release stamp, from GitHub's `commits/SHA` record.

    Raises:
        ReleaseSourceError: The commit has no parent, several, or no exact one.
    """
    parents: object = commit.get("parents")
    only = (
        cast("list[object]", parents)[0]
        if isinstance(parents, list) and len(cast("list[object]", parents)) == 1
        else None
    )
    if not isinstance(only, dict):
        msg = "It must have exactly one parent."
        raise ReleaseSourceError(msg)
    parent = cast("dict[str, object]", only).get("sha")
    if not isinstance(parent, str) or not SHA.fullmatch(parent):
        msg = "Its parent is not an exact commit."
        raise ReleaseSourceError(msg)
    return parent


def check_stamp(commit: dict[str, Any], version: str) -> str:
    """Return the stamp's parent after checking that the stamp only sets `version`.

    `commit` is GitHub's `commits/SHA` record of the stamp: its files are the diff from its one parent. The sum of the
    files' changes must equal the commit's total, so a file list that GitHub cut short is refused.

    Raises:
        ReleaseSourceError: The stamp has another shape, touches another file or changes anything but versions.
    """
    parent = sole_parent(commit)
    changes = _changes(commit)
    names = [name for name, _, _ in changes]
    if len(set(names)) != len(names) or "pyproject.toml" not in names:
        msg = "It must change pyproject.toml, each file once."
        raise ReleaseSourceError(msg)
    for name, status, patch in changes:
        if name not in RELEASE_SCOPE or status != "modified":
            msg = f"It changes {name}, which is not a release file."
            raise ReleaseSourceError(msg)
        if not patch:
            msg = f"The change of {name} cannot be read."
            raise ReleaseSourceError(msg)
    project = next(patch for name, _, patch in changes if name == "pyproject.toml")
    before = [match.group(1) for line in project.splitlines() if (match := PROJECT_VERSION.fullmatch(line))]
    if len(before) != 1 or not VERSION_TOKEN.fullmatch(before[0]):
        msg = "It must change the project version in pyproject.toml."
        raise ReleaseSourceError(msg)
    for name, _, patch in changes:
        _check_patch(name, patch, before[0], version)
    return parent


def _changes(commit: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Each changed file's name, status and patch (empty when GitHub left it out), once the list is complete.

    Raises:
        ReleaseSourceError: The file list or a file's record is malformed, or GitHub cut the list short.
    """
    files: object = commit.get("files")
    stats: object = commit.get("stats")
    if not isinstance(files, list) or not isinstance(stats, dict):
        msg = "Its change cannot be read in full."
        raise ReleaseSourceError(msg)
    changes: list[tuple[str, str, str]] = []
    counted = 0
    for item in cast("list[object]", files):
        entry = cast("dict[str, object]", item) if isinstance(item, dict) else {}
        name, status, patch, count = (entry.get(key) for key in ("filename", "status", "patch", "changes"))
        if not isinstance(name, str) or not isinstance(status, str) or type(count) is not int:
            msg = "Its change cannot be read in full."
            raise ReleaseSourceError(msg)
        counted += count
        changes.append((name, status, patch if isinstance(patch, str) else ""))
    if counted != cast("dict[str, object]", stats).get("total"):
        msg = "Its change cannot be read in full."
        raise ReleaseSourceError(msg)
    return changes


def _check_patch(name: str, patch: str, before: str, version: str) -> None:
    removed: list[str] = []
    added: list[str] = []
    for line in [*patch.splitlines(), " "]:
        if line.startswith("-"):
            if added:
                _check_block(name, removed, added, (before, version))
                removed, added = [], []
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
        elif not line.startswith("\\"):
            _check_block(name, removed, added, (before, version))
            removed, added = [], []


def _check_block(name: str, removed: list[str], added: list[str], versions: tuple[str, str]) -> None:
    if name == CHANGELOG:
        if removed:
            msg = "It removes changelog lines."
            raise ReleaseSourceError(msg)
        return
    if len(added) < len(removed):
        msg = f"It removes lines from {name}."
        raise ReleaseSourceError(msg)
    for old, new in zip(removed, added, strict=False):
        if not _sets_version(old, new, versions):
            msg = f"It changes more than the version in {name}."
            raise ReleaseSourceError(msg)
    row = re.compile(rf'    "{re.escape(versions[1])}": \((?:"[a-z_-]+", )*"[a-z_-]+"\),')
    for new in added[len(removed) :]:
        if name != ACCEPTANCE or not row.fullmatch(new):
            msg = f"It adds a line to {name} that is not the new version's acceptance row."
            raise ReleaseSourceError(msg)


def _sets_version(old: str, new: str, versions: tuple[str, str]) -> bool:
    """`new` is `old` with the previous version replaced by the release version, and nothing else changed."""
    if VERSION_TOKEN.split(old) != VERSION_TOKEN.split(new):
        return False
    pairs = list(zip(VERSION_TOKEN.findall(old), VERSION_TOKEN.findall(new), strict=True))
    changed = [pair for pair in pairs if pair[0] != pair[1]]
    return bool(changed) and all(pair == versions for pair in changed)
