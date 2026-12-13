"""Parsing and projecting uv tool receipts: the core and plugin pins and the constraint policy (ADR 0006).

Pure functions over receipt bytes and tables; the `Installation` that reads and writes the receipt keeps the
authority. Classes keep `heinzel.kernel.install._installation` as their `__module__`, and a process of an earlier
release keeps its classes there after a wheel swap.
"""

import json
import re
import tomllib
from collections.abc import Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

import tomlkit
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import (
    InvalidSdistFilename,
    InvalidWheelFilename,
    canonicalize_name,
    parse_sdist_filename,
    parse_wheel_filename,
)
from packaging.version import InvalidVersion, Version

from heinzel.services.install._receipt_policy import ToolConstraintPolicy, published
from heinzel.services.install._receipt_policy import validate_receipt_policy as _validate_receipt_policy
from heinzel.spec._errors import HeinzelError

CORE_DISTRIBUTION = "heinzel"


def core_requirement(source: str) -> str:  # noqa: C901 - validate several source forms before invoking uv
    """Bind a selected source to the Heinzel distribution before asking uv to resolve it.

    Raises:
        HeinzelError: If a requirement or identifiable artifact names another distribution.
    """
    message = "The selected source must install the heinzel distribution."
    try:
        requirement = Requirement(source)
    except InvalidRequirement:
        parts = urlsplit(source)
        if parts.scheme in {"https", "http", "file", "git+https", "git+ssh", "git+file"}:
            url = source
        else:
            try:
                path = Path(source).expanduser().resolve(strict=True)
                url = path.as_uri()
            except (OSError, ValueError) as exc:
                raise HeinzelError(message) from exc
        try:
            requirement = Requirement(f"{CORE_DISTRIBUTION} @ {url}")
        except InvalidRequirement as exc:
            raise HeinzelError(message) from exc
    if canonicalize_name(requirement.name) != CORE_DISTRIBUTION or requirement.marker:
        raise HeinzelError(message)
    if requirement.url:
        filename = Path(urlsplit(requirement.url).path).name
        name: str
        try:
            if filename.endswith(".whl"):
                name, _, _, _ = parse_wheel_filename(filename)
            elif filename.endswith((".tar.gz", ".zip")):
                name, _ = parse_sdist_filename(filename)
            else:
                name = CORE_DISTRIBUTION
        except (InvalidWheelFilename, InvalidSdistFilename) as exc:
            raise HeinzelError(message) from exc
        if canonicalize_name(name) != CORE_DISTRIBUTION:
            raise HeinzelError(message)
    return str(requirement)


def requirement_from_receipt(entry: dict[str, Any]) -> str:
    """Turn a requirement from a uv tool receipt back into a PEP 508 string uv accepts on the command line."""
    name = str(entry["name"])
    if extras := entry.get("extras"):
        name = f"{name}[{','.join(extras)}]"
    if "git" in entry:
        parts = urlsplit(str(entry["git"]))
        query = parse_qs(parts.query)
        ref = next((query[key][0] for key in ("rev", "tag", "branch") if key in query), None)
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        fragment = f"#subdirectory={query['subdirectory'][0]}" if "subdirectory" in query else ""
        return f"{name} @ git+{url}{'@' + ref if ref else ''}{fragment}"
    for key in ("directory", "editable", "path"):
        if key in entry:
            return f"{name} @ {Path(entry[key]).resolve().as_uri()}"
    if "url" in entry:
        return f"{name} @ {entry['url']}"
    return f"{name}{entry.get('specifier', '')}"


def constraints_from_receipt(data: dict[str, Any]) -> list[str]:
    tool = _validate_receipt_policy(data)
    entries = tool.get("constraints", [])
    if not isinstance(entries, list):
        msg = "The receipt constraints are malformed."
        raise TypeError(msg)
    result: list[str] = []
    for entry in cast("list[object]", entries):
        if isinstance(entry, str):
            text = entry
        elif isinstance(entry, dict):
            entry = cast("dict[str, Any]", entry)
            allowed = {"name", "extras", "specifier", "git", "url", "directory", "path", "marker"}
            if set(entry) - allowed or "name" not in entry:
                msg = "The receipt constraint has unsupported fields."
                raise ValueError(msg)
            sources = [key for key in ("specifier", "git", "url", "directory", "path") if key in entry]
            if (
                "git" in entry
                or len(sources) > 1
                or any(
                    key in entry and (not isinstance(entry[key], str) or not Path(entry[key]).is_absolute())
                    for key in ("directory", "path")
                )
            ):
                msg = "The receipt constraint has an ambiguous source."
                raise ValueError(msg)
            text = requirement_from_receipt(entry)
            if entry.get("marker"):
                text += f"; {entry['marker']}"
        else:
            msg = "The receipt constraint is malformed."
            raise TypeError(msg)
        result.append(str(Requirement(text)))
    return result


CONSTRAINT_ERROR = "The uv receipt constraints changed unexpectedly; inspect the installation manually."


def constraint_policy(data: dict[str, Any]) -> ToolConstraintPolicy:
    constraints_from_receipt(data)
    tool = data["tool"]
    return ToolConstraintPolicy(
        present="constraints" in tool,
        entries=tuple(
            json.dumps(entry, sort_keys=True, separators=(",", ":")) for entry in tool.get("constraints", [])
        ),
    )


def released_view(data: dict[str, Any], left: Mapping[str, object]) -> dict[str, Any]:
    """The receipt without what an abandoned change or a stopped standard install added.

    `constraints` and `options`: what a change recorded adding. Only exact matches go: a constraint entry recorded
    before uv ran, and resolver options equal to the recorded ones. `overrides`: hz's artifact folder; the receipt's
    overrides go only if every one is a wheel the standard installer published there (`_published_wheel`).
    """
    tool = data.get("tool")
    if not left or not isinstance(tool, dict):
        return data
    table = dict(cast("dict[str, Any]", tool))
    entries, recorded = table.get("constraints"), left.get("constraints")
    if isinstance(entries, list) and isinstance(recorded, list):
        table["constraints"] = [
            entry
            for entry in cast("list[object]", entries)
            if json.dumps(entry, sort_keys=True, separators=(",", ":")) not in cast("list[object]", recorded)
        ]
    if left.get("options") and table.get("options") == left.get("options"):
        del table["options"]
    overrides, folder = table.get("overrides"), left.get("overrides")
    if (
        isinstance(overrides, list)
        and isinstance(folder, str)
        and all(_published_wheel(entry, Path(folder)) for entry in cast("list[object]", overrides))
    ):
        del table["overrides"]
    return data | {"tool": table}


def _published_wheel(entry: object, folder: Path) -> bool:
    """Whether a receipt override is exactly `name` and `folder/<sha256>/<that distribution's wheel>`."""
    if not isinstance(entry, dict):
        return False
    values = cast("dict[str, object]", entry)
    name, text = values.get("name"), values.get("path")
    if set(values) != {"name", "path"} or not isinstance(name, str) or not isinstance(text, str):
        return False
    path = Path(text)
    if not path.is_absolute() or ".." in path.parts or not re.fullmatch(r"[a-f0-9]{64}", path.parent.name):
        return False
    try:
        distribution = parse_wheel_filename(path.name)[0]
    except (InvalidWheelFilename, InvalidVersion):
        return False
    return distribution == canonicalize_name(name) and path.parent.parent.resolve() == folder.resolve()


def transient_entry(added: str) -> str:
    """The receipt entry one exact-version or hash-bound local wheel guard becomes.

    Raises:
        HeinzelError: If `added` is not a supported exact-version or hash-bound local wheel requirement.
    """
    requirement = Requirement(added)
    if requirement.url is not None:
        return transient_wheel_entry(requirement)
    specifiers = list(requirement.specifier)
    if requirement.marker or requirement.extras or len(specifiers) != 1:
        msg = f"{CONSTRAINT_ERROR} (unsupported temporary version guard)"
        raise HeinzelError(msg)
    specifier = specifiers[0]
    if specifier.operator != "==" or "*" in specifier.version:
        msg = f"{CONSTRAINT_ERROR} (unsupported temporary version guard)"
        raise HeinzelError(msg)
    Version(specifier.version)
    entry = {"name": canonicalize_name(requirement.name, validate=True), "specifier": str(specifier)}
    return json.dumps(entry, sort_keys=True, separators=(",", ":"))


def transient_wheel_entry(requirement: Requirement) -> str:
    """Match uv's local wheel constraint entry; metadata verification separately checks the selected hash.

    uv 0.13.7 retains the path in its receipt and drops the hash fragment. Only a hash-bound local wheel is accepted.

    Raises:
        HeinzelError: If this is not one exact hash-bound local wheel source.
    """
    source = urlsplit(requirement.url or "")
    if (
        requirement.marker
        or requirement.extras
        or source.scheme != "file"
        or source.netloc
        or source.query
        or not source.path.startswith("/")
        or not re.fullmatch(r"sha256=[a-f0-9]{64}", source.fragment)
    ):
        msg = f"{CONSTRAINT_ERROR} (unsupported temporary wheel guard)"
        raise HeinzelError(msg)
    name, _, _, _ = parse_wheel_filename(unquote(source.path.rsplit("/", 1)[-1]))
    if name != canonicalize_name(requirement.name):
        msg = f"{CONSTRAINT_ERROR} (unsupported temporary wheel guard)"
        raise HeinzelError(msg)
    entry = {"name": name, "path": unquote(source.path)}
    return json.dumps(entry, sort_keys=True, separators=(",", ":"))


def without_added_options(raw: bytes, options: Mapping[str, object]) -> bytes:
    """The receipt without the `[tool.options]` a mutation added: they must be exactly `options`, nothing more.

    The receipt policy allows no options of its own (`_validate_receipt_policy`), so the table goes as a whole.

    Raises:
        HeinzelError: If the options differ from `options` in any way.
    """
    try:
        data = tomllib.loads(raw.decode("utf-8"))
        if data["tool"].get("options") != dict(options):
            msg = f"{CONSTRAINT_ERROR} (temporary resolver options mismatch)"
            raise HeinzelError(msg)
        document = tomlkit.parse(raw.decode("utf-8"))
        del cast("Any", document)["tool"]["options"]
        del data["tool"]["options"]
        # uv separates the table with a blank line; without it the receipt ends as uv writes one with no options.
        replacement = (tomlkit.dumps(document).rstrip("\n") + "\n").encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            msg = f"{CONSTRAINT_ERROR} (resolver option removal serialization mismatch)"
            raise HeinzelError(msg)
    except (KeyError, TypeError, ValueError, UnicodeError) as exc:
        msg = f"{CONSTRAINT_ERROR} (invalid receipt during resolver option removal)"
        raise HeinzelError(msg) from exc
    else:
        return replacement


def constraint_mismatch(original: ToolConstraintPolicy, actual: ToolConstraintPolicy, expected: tuple[str, ...]) -> str:
    """Describe a refused comparison without exposing requirement names, sources or credentials."""
    if not actual.present:
        return "post-mutation constraints missing"
    count = len(original.entries) + len(expected)
    if len(actual.entries) != count:
        return f"constraint count: expected {count}, observed {len(actual.entries)}"
    if actual.entries[: len(original.entries)] != original.entries:
        return "captured constraint entries changed or reordered"
    return "temporary constraint entries changed or reordered"


def remove_transient_constraint(raw: bytes, original: ToolConstraintPolicy, added: tuple[str, ...]) -> bytes:
    """Remove exactly the last temporary constraints from a matching receipt.

    Raises:
        HeinzelError: If the policy or added constraints do not match exactly.
    """
    try:
        snapshot = cast("object", original)
        if (
            not isinstance(snapshot, ToolConstraintPolicy)
            or type(cast("object", snapshot.present)) is not bool
            or not isinstance(cast("object", snapshot.entries), tuple)
            or any(not isinstance(entry, str) for entry in cast("tuple[object, ...]", snapshot.entries))
            or (not snapshot.present and snapshot.entries)
            or not added
        ):
            msg = f"{CONSTRAINT_ERROR} (invalid captured constraint snapshot)"
            raise HeinzelError(msg)
        expected = tuple(transient_entry(item) for item in added)
        data = tomllib.loads(raw.decode("utf-8"))
        actual = constraint_policy(data)
        if not actual.present or actual.entries != (*original.entries, *expected):
            reason = constraint_mismatch(original, actual, expected)
            msg = f"{CONSTRAINT_ERROR} ({reason})"
            raise HeinzelError(msg)
        document = tomlkit.parse(raw.decode("utf-8"))
        table = cast("MutableMapping[str, Any]", document["tool"])
        for current in (table, data["tool"]):
            if original.present:
                for _ in expected:
                    current["constraints"].pop()
            else:
                del current["constraints"]
        replacement = tomlkit.dumps(document).encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            msg = f"{CONSTRAINT_ERROR} (constraint removal serialization mismatch)"
            raise HeinzelError(msg)
    except (KeyError, TypeError, ValueError, UnicodeError, InvalidRequirement, InvalidVersion) as exc:
        msg = f"{CONSTRAINT_ERROR} (invalid post-mutation receipt or guard)"
        raise HeinzelError(msg) from exc
    else:
        return replacement


RECEIPT_ERROR = "The uv receipt's requirements couldn't be put back as they were; inspect the receipt."
RETAG_ERROR = "The installed core isn't the commit the release tag named; inspect the uv receipt."


def requirements_from(raw: bytes, original: bytes, names: Sequence[str]) -> bytes:
    """The receipt `raw` with the requirement entries for `names` exactly as in `original`, nothing else changed.

    Raises:
        HeinzelError: If an entry is missing, or anything else would change.
    """
    wanted = {canonicalize_name(name) for name in names}
    try:
        data = tomllib.loads(raw.decode("utf-8"))
        previous = cast("Any", tomlkit.parse(original.decode("utf-8")))["tool"]["requirements"]
        before = {canonicalize_name(str(entry["name"])): entry for entry in previous}
        plain = {
            canonicalize_name(str(e["name"])): e
            for e in tomllib.loads(original.decode("utf-8"))["tool"]["requirements"]
        }
        document = tomlkit.parse(raw.decode("utf-8"))
        entries = cast("Any", document)["tool"]["requirements"]
        for index, entry in enumerate(list(entries)):
            name = canonicalize_name(str(entry["name"]))
            if name in wanted:
                entries[index] = before[name]
        for index, entry in enumerate(data["tool"]["requirements"]):
            name = canonicalize_name(str(entry["name"]))
            if name in wanted:
                data["tool"]["requirements"][index] = plain[name]
        replacement = tomlkit.dumps(document).encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            raise HeinzelError(RECEIPT_ERROR)
    except (KeyError, IndexError, TypeError, ValueError, UnicodeError) as exc:
        raise HeinzelError(RECEIPT_ERROR) from exc
    else:
        return replacement


def requirement_replaced(raw: bytes, entry: Mapping[str, object]) -> bytes:
    """The receipt `raw` with the one plugin requirement of `entry`'s name replaced by it, nothing else changed.

    Raises:
        HeinzelError: If there isn't exactly one such plugin requirement, or anything else would change.
    """
    try:
        wanted = canonicalize_name(str(entry["name"]))
        data = tomllib.loads(raw.decode("utf-8"))
        document = tomlkit.parse(raw.decode("utf-8"))
        entries = data["tool"]["requirements"]
        found = [i for i, item in enumerate(entries) if i and canonicalize_name(str(item["name"])) == wanted]
        if len(found) != 1:
            raise HeinzelError(RECEIPT_ERROR)
        table = tomlkit.inline_table()
        cast("Any", table).update(dict(entry))
        cast("Any", document)["tool"]["requirements"][found[0]] = table
        entries[found[0]] = dict(entry)
        replacement = tomlkit.dumps(document).encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            raise HeinzelError(RECEIPT_ERROR)
    except (KeyError, IndexError, TypeError, ValueError, UnicodeError) as exc:
        raise HeinzelError(RECEIPT_ERROR) from exc
    else:
        return replacement


UNPIN_ERROR = "This plugin does not have one supported exact index pin; no requirement was changed."


def unpinned_index_requirement(raw: bytes, distribution: str) -> tuple[str, bytes]:
    """Project one exact plugin pin removal and preserve every other receipt value.

    Raises:
        HeinzelError: If the exact pin or the unchanged resolver policy cannot be established.
    """
    try:
        text = raw.decode("utf-8")
        data = tomllib.loads(text)
        tool = _validate_receipt_policy(data)
        if any(canonicalize_name(Requirement(item).name) == distribution for item in constraints_from_receipt(data)):
            msg = "This plugin has an additional tool constraint; no requirement was changed."
            raise HeinzelError(msg)
        entries = tool["requirements"]
        matches = [i for i, entry in enumerate(entries) if canonicalize_name(entry["name"]) == distribution]
        if len(matches) != 1 or matches[0] == 0:
            raise HeinzelError(UNPIN_ERROR)
        index = matches[0]
        entry = entries[index]
        if set(entry) != {"name", "specifier"} or not isinstance(entry["specifier"], str):
            raise HeinzelError(UNPIN_ERROR)
        specifiers = list(SpecifierSet(entry["specifier"]))
        if len(specifiers) != 1 or specifiers[0].operator != "==" or "*" in specifiers[0].version:
            raise HeinzelError(UNPIN_ERROR)
        version = str(Version(specifiers[0].version))
        document = cast("Any", tomlkit.parse(text))
        del document["tool"]["requirements"][index]["specifier"]
        del entry["specifier"]
        replacement = tomlkit.dumps(document).encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            raise HeinzelError(UNPIN_ERROR)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise HeinzelError(UNPIN_ERROR) from exc
    return version, replacement


def core_by_tag(raw: bytes, commit: str, tag: str) -> bytes:
    """The receipt with its core's git `rev` moved from `commit` to `tag`, and nothing else changed.

    Raises:
        HeinzelError: If the core isn't from git at exactly `commit`.
    """
    try:
        data = tomllib.loads(raw.decode("utf-8"))
        document = tomlkit.parse(raw.decode("utf-8"))
        entries = (document["tool"]["requirements"], data["tool"]["requirements"])
        parts = urlsplit(str(entries[1][0]["git"]))
        query = parse_qs(parts.query)
        if query.get("rev") != [commit] or set(query) - {"rev", "subdirectory"}:
            raise HeinzelError(RETAG_ERROR)
        query["rev"] = [tag]
        url = urlunsplit(parts._replace(query="&".join(f"{k}={v[0]}" for k, v in sorted(query.items()))))
        for current in entries:
            current[0]["git"] = url
        replacement = tomlkit.dumps(document).encode("utf-8")
        if tomllib.loads(replacement.decode("utf-8")) != data:
            raise HeinzelError(RETAG_ERROR)
    except (KeyError, IndexError, TypeError, ValueError, UnicodeError) as exc:
        raise HeinzelError(RETAG_ERROR) from exc
    else:
        return replacement


EDGE_WHEEL_PREFIX = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/edge-v"
"""Where the earlier `.dev` edge wheels live; a pin elsewhere is someone's own choice and stays theirs."""

RELEASE_WHEEL_PREFIX = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v"
"""Where the wheel of each release lives, a release candidate's too: the edge channel installs it from there."""

type PinKind = Literal["release", "ref", "commit", "default", "local", "url", "index"]
"""What the core requirement installs from: a release tag `vX.Y.Z`, another git ref (a branch or a tag that is no
release), a commit, a git repository's default branch, a local directory or file, a URL, or a package index."""

COMMIT = re.compile(r"[0-9a-f]{7,40}")
RELEASE_PARTS = 3  # vX.Y.Z


def is_release_tag(ref: str) -> bool:
    """Whether `ref` is a release tag, `v` and a SemVer version such as `v0.4.0` or `v0.5.0rc1`."""
    if not ref.startswith("v"):
        return False
    try:
        return len(Version(ref[1:]).release) == RELEASE_PARTS
    except InvalidVersion:
        return False


@published
@dataclass(frozen=True, slots=True)
class CorePin:
    """Where the core requirement in the uv tool receipt installs Heinzelmännchen from, and what it is pinned to."""

    kind: PinKind
    requirement: str
    """The requirement as uv takes it on the command line, e.g. `heinzel @ git+https://github.com/org/heinzel@v0.2.0`."""
    ref: str | None = None
    """The git ref, the path, the URL or the version specifier it is pinned to; None if it follows a default."""
    name: str = CORE_DISTRIBUTION
    """The distribution with its extras, e.g. `heinzel[web]`."""
    git: str | None = None
    """The git repository's URL without ref, query or fragment; None if it isn't installed from git."""
    subdirectory: str | None = None

    @property
    def is_edge(self) -> bool:
        """Whether this is a release's own wheel, the only pin the edge channel makes (ADR 0114).

        The edge channel installs the newest release, a release candidate or stable, from its GitHub release; the
        earlier `.dev` edge wheels count too, so an installation on one can still leave it.
        """
        ref = self.ref or ""
        return self.kind == "url" and ref.startswith((EDGE_WHEEL_PREFIX, RELEASE_WHEEL_PREFIX))

    @property
    def version(self) -> str | None:
        """The version of a release tag (`v0.2.0` is `0.2.0`); None for anything else."""
        return self.ref[1:] if self.kind == "release" and self.ref else None

    def source_at(self, ref: str) -> str:
        """The same git repository at `ref`, as `hz system update --source` takes it.

        Raises:
            HeinzelError: If Heinzelmännchen isn't installed from git.
        """
        if self.git is None:
            msg = f"{self.requirement} isn't installed from git, so it has no ref to move."
            raise HeinzelError(msg)
        fragment = f"#subdirectory={self.subdirectory}" if self.subdirectory else ""
        return f"git+{self.git}@{ref}{fragment}"

    def at(self, ref: str) -> str:
        """The same requirement at another git ref, e.g. a newer release tag.

        Raises:
            HeinzelError: If Heinzelmännchen isn't installed from git.
        """
        return f"{self.name} @ {self.source_at(ref)}"


def pin_from_receipt(entry: dict[str, Any]) -> CorePin:
    """What a requirement from a uv tool receipt installs from and is pinned to.

    uv records `git+URL@ref` as `?rev=ref` whether the ref is a branch, a tag or a commit, so a ref that looks like
    neither a release tag nor a commit is a `ref`: a branch, or a tag that is no release.
    """
    name = str(entry["name"])
    if extras := entry.get("extras"):
        name = f"{name}[{','.join(extras)}]"
    requirement = requirement_from_receipt(entry)
    if "git" in entry:
        parts = urlsplit(str(entry["git"]))
        query = parse_qs(parts.query)
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        subdirectory = query["subdirectory"][0] if "subdirectory" in query else None
        ref = next((query[key][0] for key in ("rev", "tag", "branch") if key in query), None)
        kind: PinKind
        if ref is None:
            kind = "default"
        elif "branch" not in query and is_release_tag(ref):
            kind = "release"
        elif "branch" not in query and "tag" not in query and COMMIT.fullmatch(ref):
            kind = "commit"
        else:
            kind = "ref"
        return CorePin(kind, requirement, ref, name, url, subdirectory)
    for key in ("directory", "editable", "path"):
        if key in entry:
            return CorePin("local", requirement, str(Path(entry[key]).resolve()), name)
    if "url" in entry:
        return CorePin("url", requirement, str(entry["url"]), name)
    return CorePin("index", requirement, entry.get("specifier") or None, name)


@published
@dataclass(frozen=True, slots=True)
class IndexPluginPin:
    """Exact version and installation generation observed before confirming a metadata-only unpin."""

    distribution: str
    version: str
    generation: str
