"""The release source rule for a release built from a release branch (ADR 0114).

A Core release is either a commit on `main` or one stamp commit on `release/vVERSION` whose single parent is on
`main`. The stamp changes only the release files: their version values, the new version's acceptance row and one new
changelog section, so its code is exactly the reviewed parent's. This module judges the stamp by content, not by
diff text: it reads both versions of every changed file and requires the new bytes to equal exactly what the release
stamp produces from the parent's bytes. The caller proves that the parent is on `main` and that the tag points at the
stamp.
"""

import base64
import hashlib
import re
import unicodedata
from collections.abc import Callable
from typing import Any, cast

Read = Callable[[str], dict[str, Any]]
"""Read one GitHub API resource of the Core repository (relative to `repos/OWNER/REPO/`) as a JSON object."""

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
PROJECT = "pyproject.toml"
PROJECT_VERSION = re.compile(r'^name = "heinzel"\nversion = "([^"\n]*)"$', re.MULTILINE)
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:rc[0-9]+|\.dev[0-9]+)?")
SHA = re.compile(r"[0-9a-f]{40}")
CHANGELOG_URL = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v"
BIDI = frozenset(map(chr, (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))))
REFUSED = "The release is not a release-branch stamp of a commit on main."

VERSION_KEYS: dict[str, tuple[str, ...]] = {
    PROJECT: ('\nname = "heinzel"\nversion = "{}"\n', '\ncurrent_version = "{}"\n'),
    "uv.lock": ('\nname = "heinzel"\nversion = "{}"\n',),
    "agent-skills/.claude-plugin/plugin.json": ('\n  "version": "{}",\n',),
    "copier.yml": ('\n  default: "{}" # bumped by the release process\n',),
}
"""Each release file's version keys, exactly as `bump-my-version` rewrites them; the first key must be present."""


class ReleaseSourceError(ValueError):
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


def check_stamp(commit: dict[str, Any], version: str, read: Read) -> str:
    """Return the stamp's parent after checking that the stamp only sets `version`.

    `commit` is GitHub's `commits/SHA` record of the stamp: its files are the changes from its one parent. The sum of
    the files' changes must equal the commit's total, so a file list that GitHub cut short is refused. Each changed
    file is then read twice through `read` (at the parent, and as the stamp's blob) and the stamp's bytes must equal
    `stamp(...)` of the parent's bytes.

    Raises:
        ReleaseSourceError: The stamp has another shape, touches another file or changes anything but versions.
    """
    parent = sole_parent(commit)
    changes = _changes(commit)
    check_scope([(name, status == "modified") for name, status, _ in changes], version)
    check_files({name: (_parent_bytes(read, name, parent), _blob(read, blob)) for name, _, blob in changes}, version)
    return parent


def check_scope(changes: list[tuple[str, bool]], version: str) -> None:
    """Check that a stamp for `version` modifies only release files, each once, pyproject.toml among them.

    Each change is a file name and whether the file was modified in place (not added, deleted, renamed or re-moded).

    Raises:
        ReleaseSourceError: The version is not exact, or a change is outside the release scope.
    """
    if not VERSION.fullmatch(version):
        msg = "The release version is not an exact version."
        raise ReleaseSourceError(msg)
    names = [name for name, _ in changes]
    if len(set(names)) != len(names) or PROJECT not in names:
        msg = "It must change pyproject.toml, each file once."
        raise ReleaseSourceError(msg)
    for name, modified in changes:
        if name not in RELEASE_SCOPE or not modified:
            msg = f"It changes {name}, which is not a release file."
            raise ReleaseSourceError(msg)


def check_files(contents: dict[str, tuple[bytes, bytes]], version: str) -> None:
    """Check that each changed release file's new bytes are exactly the stamp of its parent bytes for `version`.

    `contents` maps every changed file (already checked by `check_scope`) to its bytes at the parent and at the stamp.

    Raises:
        ReleaseSourceError: A file changes anything but what the release stamp writes.
    """
    check_scope([(name, True) for name in contents], version)
    before = project_version(contents[PROJECT][0])
    for name, (old, new) in contents.items():
        if new != stamp(name, old, before, version, new):
            msg = f"It changes more than the version in {name}."
            raise ReleaseSourceError(msg)


def check_release_ref(branch: dict[str, Any], tag: str, commit: str) -> None:
    """Check that the release ref matches the tag: branch `release/TAG`, under exactly that name, is at the stamp.

    `branch` is GitHub's `branches/release/TAG` record (an empty one when there is no such branch).

    Raises:
        ReleaseSourceError: There is no such branch, or it is another branch or at another commit.
    """
    head: object = branch.get("commit")
    if (
        not tag.startswith("v")
        or not VERSION.fullmatch(tag[1:])
        or branch.get("name") != f"release/{tag}"
        or not isinstance(head, dict)
        or cast("dict[str, object]", head).get("sha") != commit
    ):
        msg = f"Its branch release/{tag} does not point at the tagged commit."
        raise ReleaseSourceError(msg)


def project_version(pyproject: bytes) -> str:
    """The project version in a `pyproject.toml`.

    Raises:
        ReleaseSourceError: It has no single exact project version.
    """
    found = PROJECT_VERSION.findall(_text(PROJECT, pyproject))
    if len(found) != 1 or not VERSION.fullmatch(found[0]):
        msg = "It must change the project version in pyproject.toml."
        raise ReleaseSourceError(msg)
    return cast("str", found[0])


def stamp(name: str, parent: bytes, before: str, version: str, stamped: bytes) -> bytes:
    """The bytes the release stamp makes of release file `name` when it moves `before` to `version`.

    Only the changelog takes text from `stamped`: the one new section, which must be the new version's and plain text.

    Raises:
        ReleaseSourceError: The parent has not the shape the stamp expects, or the changelog section is not admissible.
    """
    text = _text(name, parent)
    if name == CHANGELOG:
        return _stamp_changelog(text, _text(name, stamped), version).encode()
    if name == ACCEPTANCE:
        return _stamp_acceptance(text, version).encode()
    keys = VERSION_KEYS.get(name)
    if keys is None:
        msg = f"It changes {name}, which is not a release file."
        raise ReleaseSourceError(msg)
    if before == version:
        msg = "It does not set a new version."
        raise ReleaseSourceError(msg)
    for index, key in enumerate(keys):
        count = text.count(key.format(before))
        if count > 1 or (count == 0 and index == 0):
            msg = f"The version of {name} is not where the release sets it."
            raise ReleaseSourceError(msg)
        text = text.replace(key.format(before), key.format(version))
    return text.encode()


def _stamp_acceptance(text: str, version: str) -> str:
    start = text.find("\nFOREGROUND_UI = {\n")
    end = text.find("\n}\n", start)
    if start < 0 or end < 0 or text.count("\nFOREGROUND_UI = {\n") != 1 or f'\n    "{version}": ' in text:
        msg = "The acceptance table is not where the release extends it."
        raise ReleaseSourceError(msg)
    return f'{text[: end + 1]}    "{version}": ("ui", "serve"),\n{text[end + 1 :]}'


def _stamp_changelog(text: str, stamped: str, version: str) -> str:
    first = text.find("\n## [")
    at = len(text) if first < 0 else first + 1
    section = stamped[at : at + len(stamped) - len(text)]
    heading = f"## [{version}]({CHANGELOG_URL}{version}) - "
    if (
        len(stamped) <= len(text)
        or not section.startswith(heading)
        or not section.endswith("\n")
        or "\n## " in section
        or "\n# " in section
        or any(_is_control(char) for char in section)
    ):
        msg = "It adds a changelog section that is not the new version's plain text."
        raise ReleaseSourceError(msg)
    return text[:at] + section + text[at:]


def _is_control(char: str) -> bool:
    """A character that can hide or end a line, or reorder text: refused anywhere in stamped text."""
    if char in "\n\t":
        return False
    return unicodedata.category(char) in {"Cc", "Cs", "Zl", "Zp"} or char in BIDI


def _text(name: str, content: bytes) -> str:
    try:
        return content.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        msg = f"{name} is not UTF-8 text."
        raise ReleaseSourceError(msg) from None


def _changes(commit: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Each changed file's name, status and new blob SHA, once the list is complete.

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
        name, status, blob, count = (entry.get(key) for key in ("filename", "status", "sha", "changes"))
        if not isinstance(name, str) or not isinstance(status, str) or type(count) is not int:
            msg = "Its change cannot be read in full."
            raise ReleaseSourceError(msg)
        if not isinstance(blob, str) or not SHA.fullmatch(blob):
            msg = f"The change of {name} cannot be read."
            raise ReleaseSourceError(msg)
        counted += count
        changes.append((name, status, blob))
    if counted != cast("dict[str, object]", stats).get("total"):
        msg = "Its change cannot be read in full."
        raise ReleaseSourceError(msg)
    return changes


def _parent_bytes(read: Read, name: str, parent: str) -> bytes:
    """The bytes of release file `name` at commit `parent`, checked against its git blob SHA.

    Raises:
        ReleaseSourceError: GitHub's record is not this file, or its content is not its blob.
    """
    record = read(f"contents/{name}?ref={parent}")
    blob = record.get("sha")
    if (
        record.get("type") != "file"
        or record.get("path") != name
        or not isinstance(blob, str)
        or not SHA.fullmatch(blob)
    ):
        msg = f"The parent's {name} cannot be read."
        raise ReleaseSourceError(msg)
    if record.get("encoding") == "base64":
        return _checked(name, record.get("content"), blob)
    return _blob(read, blob, name)


def _blob(read: Read, blob: str, name: str = "a release file") -> bytes:
    """The bytes of git blob `blob`, checked against its SHA.

    Raises:
        ReleaseSourceError: The blob cannot be read or is not the one asked for.
    """
    record = read(f"git/blobs/{blob}")
    if record.get("sha") != blob or record.get("encoding") != "base64":
        msg = f"The content of {name} cannot be read."
        raise ReleaseSourceError(msg)
    return _checked(name, record.get("content"), blob)


def _checked(name: str, encoded: object, blob: str) -> bytes:
    """Decode GitHub's base64 content and prove it is the blob `blob` (git's SHA-1 of the bytes).

    Raises:
        ReleaseSourceError: The content is not base64 or not the blob.
    """
    content = None
    if isinstance(encoded, str):
        try:
            content = base64.b64decode("".join(encoded.split("\n")), validate=True)
        except ValueError:
            content = None
    if content is None:
        msg = f"The content of {name} cannot be read."
        raise ReleaseSourceError(msg)
    if hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest() != blob:
        msg = f"The content of {name} does not match its commit."
        raise ReleaseSourceError(msg)
    return content
