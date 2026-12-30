"""Prove an installed uv tool from its own metadata, so its startup record may be recorded again (ADR 0108).

A tool that differs from its continuity record blocks every automatic update. This proof decides, without starting
anything installed, whether the tool is one a uv install of known sources leaves: the receipt carries the resolver
policy hz writes, the core's `RECORD` lists exactly the files of its release wheel (whose sha256 a verified profile
names), every distribution's files hash to what its `RECORD` lists, every file under the tool is listed by exactly
one `RECORD`, every source is an index, a recorded git commit or a verified app wheel, and the receipt's requirements
account for everything installed. All of it holds, or nothing is recorded: the caller keeps the old record and a
person repairs it.

The core is so held to the bytes of a trusted wheel. For every other distribution it is no publisher attestation: a
`RECORD` vouches for the bytes beside it, not for who made them. It keeps crashes and installs by hand from being
adopted, not an actor with this user's files (who can write the record itself).
"""

import csv
import fcntl
import hashlib
import json
import os
import re
import stat
from base64 import urlsafe_b64encode
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from email.parser import HeaderParser
from pathlib import Path, PurePosixPath
from typing import NoReturn, cast
from urllib.parse import unquote, urlsplit

from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from heinzel.services.install._bytecode import is_bytecode
from heinzel.services.install._installation_continuity import (
    DIRECTORY,
    FLAGS,
    Observation,
    content_fingerprint,
    fingerprint,
    identity,
    regular,
    tool_python,
)
from heinzel.services.install._installed_metadata import archive_hash_matches, git_source_matches, startup_locations
from heinzel.services.install._receipt_pins import requirement_from_receipt
from heinzel.services.install._receipt_policy import validate_receipt_policy
from heinzel.spec._errors import HeinzelError

CORE = "heinzel"
_MAX_METADATA_BYTES = 8 * 1024 * 1024
"""One `RECORD`, `METADATA` or `direct_url.json`; the files they list count against the continuity limits."""
_MAX_RECORD_FIELD = 128 * 1024
"""The original CSV field limit in characters, even when rule files raise the shared parser limit."""
_SCAFFOLD = frozenset(
    {
        ".gitignore",
        "CACHEDIR.TAG",
        "bin/activate",
        "bin/activate.bat",
        "bin/activate.csh",
        "bin/activate.fish",
        "bin/activate.nu",
        "bin/activate.ps1",
        "bin/activate.xsh",
        "bin/activate_this.py",
        "bin/deactivate.bat",
        "bin/pydoc.bat",
    }
)
"""What `uv venv` writes beside the packages, by exact path: no `RECORD` lists them and hz never runs them."""
_CONFIG = "pyvenv.cfg"
_RECEIPT = "uv-receipt.toml"
_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?")
_HASH = re.compile(r"sha256=[A-Za-z0-9_-]{43}")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_COMMIT = re.compile(r"[a-f0-9]{40}")


class AdoptionRefusedError(HeinzelError):
    """The tool is definitely not proven: the old record stays, and this exact state is not looked at again."""


class AdoptionDeferredError(HeinzelError):
    """Nothing was learned about this state (a writer holds the tool, a gate, a change, no release server)."""


@dataclass(frozen=True, slots=True)
class CoreRelease:
    """The wheel of one core release, read from bytes whose sha256 a verified profile names."""

    version: str
    wheel_sha256: str
    rows: Mapping[str, tuple[str, int]]
    """Every file the wheel's own `RECORD` lists, by its path beside the packages: its sha256 and size."""
    scripts: frozenset[str]
    """The entry points an installer writes a script for in `bin`."""
    origin: str
    """Where the wheel's bytes came from: `app-artifacts` or `release`."""
    url: str | None = None
    """The release's own wheel URL when the bytes were read from it with the digest GitHub names (Dev and Beta,
    ADR 0114): the receipt and the core's source record may name it. None for a wheel a verified profile names."""
    targets: Mapping[str, str] = field(default_factory=lambda: cast("dict[str, str]", {}))
    """Each script's entry point as the wheel's `entry_points.txt` writes it: `module:function`."""
    data: bytes = field(default=b"", repr=False, compare=False)
    """The wheel itself when it was just read from its release, so hz can keep it (`_own_wheel`)."""


@dataclass(frozen=True, slots=True)
class StartupTrust:
    """What hz already trusts, against which a tool is proven; all of it is read before the lock is taken."""

    core: CoreRelease | None
    """The trusted wheel of the installed core's release; None when no verified profile names that version."""
    artifacts: Path | None = None
    """The folder of verified standard-app wheels, `<digest>/<wheel>` beneath it."""
    profile: Mapping[str, tuple[str, str]] = field(default_factory=dict[str, tuple[str, str]])
    """Version and wheel sha256 of each distribution of the installed standard app's verified profile."""
    history: Mapping[str, str] = field(default_factory=dict[str, str])
    """The requirement the plugin history records for each distribution added and not removed."""


@dataclass(frozen=True, slots=True)
class _Distribution:
    name: str
    version: str
    folder: str
    requires: tuple[Requirement, ...]
    direct: dict[str, object] | None


class _Bytes:
    """Collects what `regular` reads, so a metadata file counts against the same budget as every other file."""

    def __init__(self) -> None:
        self.data = bytearray()

    def update(self, data: bytes, /) -> None:
        self.data.extend(data)


class _Content:
    """The sha256 of what `regular` reads, without the size it passes first: the digest a `RECORD` lists."""

    def __init__(self) -> None:
        self.digest = hashlib.sha256()
        self.size_seen = False

    def update(self, data: bytes, /) -> None:
        if self.size_seen:
            self.digest.update(data)
        self.size_seen = True


def _refuse(reason: str, cause: BaseException | None = None) -> NoReturn:
    raise AdoptionRefusedError(reason) from cause


def _defer(reason: str, cause: BaseException | None = None) -> NoReturn:
    raise AdoptionDeferredError(reason) from cause


def _small(path: Path, budget: list[int]) -> bytes | None:
    """A bounded regular file, read without following a link; None when it is missing.

    Raises:
        AdoptionRefusedError: If it is too large to be metadata.
        HeinzelError: If it is no regular file.
        OSError: If it can't be read.
    """
    try:
        fd = os.open(path, FLAGS)
    except FileNotFoundError:
        return None
    try:
        if os.fstat(fd).st_size > _MAX_METADATA_BYTES:
            _refuse(f"{path.name} of {path.parent.name} is too large to inspect")
        collected = _Bytes()
        regular(fd, collected, budget)
        return bytes(collected.data[8:])  # `regular` hashes the size first, as eight bytes
    finally:
        os.close(fd)


def _distribution(folder: Path, budget: list[int]) -> _Distribution:
    raw = _small(folder / "METADATA", budget)
    if raw is None:
        _refuse(f"{folder.name} has no METADATA")
    headers = HeaderParser().parsestr(raw.decode("utf-8"))
    name, version = headers.get("Name"), headers.get("Version")
    if not name or not version:
        _refuse(f"{folder.name} names no distribution or version")
    try:
        Version(version)
        requires = tuple(Requirement(item) for item in headers.get_all("Requires-Dist") or [])
    except (InvalidVersion, InvalidRequirement) as exc:
        _refuse(f"{folder.name} has metadata hz can't read", exc)
    direct_raw = _small(folder / "direct_url.json", budget)
    try:
        direct: object = None if direct_raw is None else json.loads(direct_raw)
    except RecursionError as exc:
        _refuse(f"{folder.name} has a source record hz can't read", exc)
    if direct is not None and not isinstance(direct, dict):
        _refuse(f"{folder.name} has a source record hz can't read")
    return _Distribution(
        str(canonicalize_name(name)), version, folder.name, requires, cast("dict[str, object] | None", direct)
    )


def record_rows(raw: bytes, owner: str) -> list[tuple[str, str, str]]:
    """The rows of a `RECORD`: path, hash and size, as written.

    Raises:
        AdoptionRefusedError: If a line is no such row.
    """
    try:
        rows = [tuple(row) for row in csv.reader(raw.decode("utf-8").splitlines())]
    except csv.Error as exc:
        _refuse(f"the RECORD of {owner} has a line hz can't read", exc)
    if any(
        len(row) != 3  # noqa: PLR2004
        or any(len(field) > _MAX_RECORD_FIELD for field in row)
        or not row[0]
        or PurePosixPath(row[0]).is_absolute()
        for row in rows
    ):
        _refuse(f"the RECORD of {owner} has a line hz can't read")
    return cast("list[tuple[str, str, str]]", rows)


def _listed(
    site: Path, prefix: Path, folder: str, budget: list[int], listed: dict[str, tuple[str, int] | None]
) -> dict[str, tuple[str, int] | None]:
    """Add what one distribution's `RECORD` lists, and return it: each path beneath the tool, its sha256 and size.

    Only the `RECORD` itself and what lies in a `__pycache__` may be listed without a hash; a path listed twice is
    refused.

    Raises:
        AdoptionRefusedError: If the `RECORD` is missing, malformed, or lists a path twice or outside the tool.
    """
    raw = _small(site / folder / "RECORD", budget)
    if raw is None:
        _refuse(f"{folder} has no RECORD")
    own = (site / folder / "RECORD").relative_to(prefix).as_posix()
    mine: dict[str, tuple[str, int] | None] = {}
    for path, digest, size in record_rows(raw, folder):
        target = Path(os.path.normpath(site / path))
        if not target.is_relative_to(prefix) or target == prefix:
            _refuse(f"the RECORD of {folder} lists a file outside the tool")
        key = target.relative_to(prefix).as_posix()
        if key in listed:
            _refuse(f"{key} is listed by more than one RECORD")
        if not digest:
            if key != own and not _compiled(key):
                _refuse(f"the RECORD of {folder} lists {key} without a hash")
            listed[key] = mine[key] = None
        elif not _HASH.fullmatch(digest) or not size.isdecimal():
            _refuse(f"the RECORD of {folder} lists {key} without a sha256 and size")
        else:
            listed[key] = mine[key] = (digest, int(size))
    return mine


def _compiled(key: str) -> bool:
    """Whether `key` is compiled code Python writes by itself, which no proof reads (ADR 0108)."""
    folder, _, name = key.rpartition("/")
    return is_bytecode(folder, name)


class _Walk(Observation):
    """The continuity walk, with every file compared with what its `RECORD` lists instead of fingerprinted."""

    def __init__(self, prefix: Path, listed: Mapping[str, tuple[str, int] | None], budget: list[int]) -> None:
        super().__init__(prefix)
        self.listed, self.budget = listed, budget
        self.seen: set[str] = set()

    def entry(self, directory: int, name: str, path: str, info: os.stat_result) -> None:
        if stat.S_ISREG(info.st_mode):
            self.file(directory, name, Path(path), info)
        elif stat.S_ISLNK(info.st_mode) and not self.allowed_link(directory, name, Path(path)):
            _refuse(f"{path} is a link no package lists")
        else:
            super().entry(directory, name, path, info)

    @staticmethod
    def allowed_link(directory: int, name: str, path: Path) -> bool:
        """The interpreter links in `bin`, and the `lib64` alias of `lib` a Linux environment has."""
        if path.parent == Path("bin") and _PYTHON.fullmatch(name):
            return True
        return path == Path("lib64") and os.readlink(name, dir_fd=directory) == "lib"

    def file(self, directory: int, name: str, path: Path, info: os.stat_result) -> None:
        key = path.as_posix()
        if key in _SCAFFOLD or key in {_RECEIPT, _CONFIG}:
            return
        if key not in self.listed:
            _refuse(f"{key} is a file no package lists")
        expected = self.listed[key]
        fd = os.open(name, FLAGS, dir_fd=directory)
        try:
            if identity(info) != identity(os.fstat(fd)):
                _refuse(f"{key} changed while it was checked")
            content = _Content()
            regular(fd, content, self.budget)
        finally:
            os.close(fd)
        found = "sha256=" + urlsafe_b64encode(content.digest.digest()).rstrip(b"=").decode("ascii")
        if expected is not None and expected != (found, info.st_size):
            _refuse(f"{key} differs from what its package lists")
        self.seen.add(key)


def _require_environment(prefix: Path, budget: list[int]) -> None:
    """The environment must not read packages of the interpreter it was made from.

    Raises:
        AdoptionRefusedError: If `pyvenv.cfg` is missing or opens the system site packages.
    """
    raw = _small(prefix / _CONFIG, budget)
    settings: dict[str, str] = {}
    for line in (raw or b"").decode("utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator:
            settings[key.strip().lower()] = value.strip().lower()
    if settings.get("include-system-site-packages") != "false":
        _refuse(f"{_CONFIG} does not keep the interpreter's own packages out")


def _artifact_digest(distribution: _Distribution, artifacts: Path | None) -> str | None:
    """The digest of the verified app wheel a distribution says it was installed from; None for any other source."""
    direct = distribution.direct or {}
    url = direct.get("url")
    if artifacts is None or set(direct) != {"url", "archive_info"} or not isinstance(url, str):
        return None
    source = urlsplit(url)
    if source.scheme != "file" or source.netloc or source.query:
        return None
    wheel = Path(unquote(source.path))
    digest = wheel.parent.name
    try:
        name, version, _, _ = parse_wheel_filename(wheel.name)
        physical = artifacts.resolve(strict=True)
    except (InvalidWheelFilename, InvalidVersion, OSError):
        return None
    if (
        wheel.parent.parent != physical
        or not _DIGEST.fullmatch(digest)
        or name != distribution.name
        or version != Version(distribution.version)
        or not archive_hash_matches(digest, source.fragment, direct)
    ):
        return None
    return digest


def _recorded_commit(requirement: str | None, distribution: _Distribution) -> bool:
    """Whether a recorded requirement names this distribution's git source at exactly its full commit, over HTTPS."""
    direct = distribution.direct or {}
    vcs = direct.get("vcs_info")
    commit = cast("dict[str, object]", vcs).get("commit_id") if isinstance(vcs, dict) else None
    if requirement is None or not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        return False
    try:
        recorded = Requirement(requirement)
    except InvalidRequirement:
        return False
    url = recorded.url or ""
    if canonicalize_name(recorded.name) != distribution.name or not url.startswith("git+https://"):
        return False
    revision = urlsplit(url.removeprefix("git+")).path.rpartition("@")[2]
    return revision == commit and git_source_matches(url, direct)


def _source(distribution: _Distribution, requirement: Requirement | None, trust: StartupTrust) -> str:
    """Which recorded source vouches for one distribution other than the core.

    Raises:
        AdoptionRefusedError: If none does: an editable or path install, a local mirror, an unrecorded commit.
    """
    name, direct = distribution.name, distribution.direct
    recorded = None if requirement is None else str(requirement)
    if direct is None:
        if requirement is not None and requirement.url is not None:
            _refuse(f"{name} is installed from the index, but the receipt names another source")
        return "index"
    if "dir_info" in direct:
        _refuse(f"{name} is an editable or folder install")
    if "vcs_info" in direct:
        if set(direct) - {"url", "vcs_info", "subdirectory"} or not (
            _recorded_commit(recorded, distribution) or _recorded_commit(trust.history.get(name), distribution)
        ):
            _refuse(f"{name} is installed from a git source neither the receipt nor the plugin history records")
        return "git"
    digest = _artifact_digest(distribution, trust.artifacts)
    if digest is None or trust.profile.get(name) != (distribution.version, digest):
        _refuse(f"{name} is installed from a file no verified profile names")
    if requirement is not None and requirement.url is not None:
        _refuse(f"{name} is installed from an app wheel, but the receipt names another source")
    return "app-wheel"


def _core(distribution: _Distribution, trust: StartupTrust) -> CoreRelease:
    """The trusted release wheel of the installed core.

    Raises:
        AdoptionRefusedError: If no verified profile names this version, or it was installed from something else.
    """
    release = trust.core
    if release is None or release.version != distribution.version or not _DIGEST.fullmatch(release.wheel_sha256):
        _refuse(f"heinzel {distribution.version} is no release whose wheel a verified profile names")
    direct = distribution.direct
    if (
        direct is not None
        and not release_source(direct, release)
        and _artifact_digest(distribution, trust.artifacts) != release.wheel_sha256
    ):
        _refuse(f"heinzel {distribution.version} is not installed from its release wheel")
    return release


def release_source(direct: Mapping[str, object], release: CoreRelease) -> bool:
    """Whether a source record names the release's own wheel URL, with no digest or exactly the release's one.

    uv records a wheel installed from a URL without the `#sha256=` fragment it was given and with an empty
    `archive_info`, and does not check that digest either. So the record proves only where the bytes came from; the
    caller proves the bytes themselves against the release wheel (`prove_release_wheel`, the walk of `prove`).
    """
    url, archive = direct.get("url"), direct.get("archive_info")
    if release.url is None or set(direct) != {"url", "archive_info"} or not isinstance(url, str):
        return False
    if not isinstance(archive, dict):
        return False
    source = urlsplit(url)
    if url.split("#", 1)[0] != release.url or source.query:
        return False
    archive = cast("dict[str, object]", archive)
    if not source.fragment and not ({"hash", "hashes"} & set(archive)):
        return True
    return archive_hash_matches(release.wheel_sha256, source.fragment, dict(direct))


_INSTALLER_FILES = frozenset({"RECORD", "INSTALLER", "REQUESTED", "direct_url.json", "uv_cache.json"})
"""What an installer writes into a distribution's metadata folder beside the wheel's own files."""


def _require_release_bytes(
    release: CoreRelease, installed: Mapping[str, tuple[str, int] | None], site: Path, prefix: Path, folder: str
) -> None:
    """The installed core's `RECORD` must list exactly the release wheel's files, with the wheel's hashes and sizes.

    The walk then holds every installed file to that `RECORD`, so the installed core is the wheel's bytes. Beside
    them only what an installer writes itself may be listed: its notes in the metadata folder, and one script in
    `bin` per entry point of the wheel.

    Raises:
        AdoptionRefusedError: If a file of the wheel is missing or differs, or the core lists a file of its own.
    """
    base = site.relative_to(prefix)
    wheel = {(base / path).as_posix(): row for path, row in release.rows.items()}
    for key, row in wheel.items():
        if installed.get(key) != row:
            _refuse(f"{key} is not the file the release wheel of heinzel {release.version} has")
    own = {(base / folder / name).as_posix() for name in _INSTALLER_FILES}
    own |= {f"bin/{name}" for name in release.scripts}
    for name in sorted(release.scripts):
        if f"bin/{name}" in installed:
            _require_script_form(release, prefix, name)
    extra = sorted(set(installed) - set(wheel) - own)
    if extra:
        _refuse(f"{extra[0]} is listed by the installed heinzel but is not in its release wheel")


_SCRIPT_LIMIT = 16 * 1024
_ENTRY_POINT = re.compile(r"\s*([A-Za-z_][\w.]*):([A-Za-z_][\w.]*)\s*(?:\[[^\]]*\])?\s*")


def _script_text(prefix: Path, name: str) -> str:
    """The text of `bin/name` read without following a link, or a refusal when it is not a small regular file."""
    key = f"bin/{name}"
    try:
        fd = os.open(prefix / key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        _refuse(f"{key} can't be read as the script uv writes")
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > _SCRIPT_LIMIT:
            _refuse(f"{key} is not the script uv writes")
        data = os.read(fd, _SCRIPT_LIMIT + 1)
    finally:
        os.close(fd)
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        _refuse(f"{key} is not the script uv writes")


def _require_script_form(release: CoreRelease, prefix: Path, name: str) -> None:
    """`bin/name` must be exactly the script uv writes for the entry point the release wheel names, no other code.

    The shebang names the tool's own Python (a long path goes through `/bin/sh` and `exec`, as uv writes it), the
    body imports the entry point's module and exits with its function.

    Raises:
        AdoptionRefusedError: If the script differs from that form, or the wheel names no entry point for it.
    """
    key = f"bin/{name}"
    match = _ENTRY_POINT.fullmatch(release.targets.get(name, ""))
    if match is None:
        _refuse(f"{key} has no entry point in the release wheel to hold it to")
    module, function = match.groups()
    first = function.split(".", 1)[0]
    text = _script_text(prefix, name)
    homes = {str(prefix), str(prefix.resolve())}
    python = r"(?:" + "|".join(re.escape(f"{home}/bin/") for home in homes) + r")python[0-9.]*"
    head = rf"(?:#!{python}\n|#!/bin/sh\n'''exec' '{python}' \"\$0\" \"\$@\"\n' '''\n)"
    tail = (
        "# -*- coding: utf-8 -*-\nimport sys\n"
        f"from {module} import {first}\n"
        'if __name__ == "__main__":\n'
        '    if sys.argv[0].endswith("-script.pyw"):\n        sys.argv[0] = sys.argv[0][:-11]\n'
        '    elif sys.argv[0].endswith(".exe"):\n        sys.argv[0] = sys.argv[0][:-4]\n'
        f"    sys.exit({function}())\n"
    )
    if re.fullmatch(head + re.escape(tail), text) is None:
        _refuse(f"{key} is not the script uv writes for {module}:{function}")


def _reached(distributions: Mapping[str, _Distribution], roots: list[Requirement]) -> set[str]:
    """Every distribution the receipt's requirements need, through `Requires-Dist` with the extras asked for.

    Raises:
        AdoptionRefusedError: If a needed distribution is missing, or of a version its requirement excludes.
    """
    reached: dict[str, set[str]] = {}
    queue = list(roots)
    while queue:
        requirement = queue.pop()
        name = str(canonicalize_name(requirement.name))
        installed = distributions.get(name)
        if installed is None:
            _refuse(f"{name} is required but not installed")
        if not requirement.specifier.contains(installed.version, prereleases=True):
            _refuse(f"{name} {installed.version} is not the version its requirement allows")
        known = reached.setdefault(name, set())
        fresh = ({""} | set(requirement.extras)) - known
        known |= fresh
        for needed in installed.requires:
            try:
                wanted = needed.marker is None or any(needed.marker.evaluate({"extra": extra}) for extra in fresh)
            except (UndefinedComparison, UndefinedEnvironmentName) as exc:
                _refuse(f"{name} has a requirement hz can't evaluate", exc)
            if fresh and wanted:
                queue.append(needed)
    return set(reached)


def _distributions(site: Path, budget: list[int]) -> dict[str, _Distribution]:
    found: dict[str, _Distribution] = {}
    with os.scandir(site) as scan:
        folders = sorted(entry.name for entry in scan if entry.name.endswith(".dist-info"))
    for folder in folders:
        distribution = _distribution(site / folder, budget)
        if distribution.name in found:
            _refuse(f"{distribution.name} is installed more than once")
        found[distribution.name] = distribution
    return found


_ENTRY_KEYS = frozenset({"name", "extras", "specifier", "git"})
"""What a requirement in the receipt may say: an index requirement, or a git source the source rules then check. The
core may also name a URL, and `prove` holds it to its release's own wheel (Dev and Beta, ADR 0114)."""


def _requirements(receipt: Mapping[str, object]) -> list[Requirement]:
    """The receipt's requirements, when its resolver policy is the one hz writes.

    Raises:
        AdoptionRefusedError: If the receipt has resolver options (another index, a folder of wheels), overrides, or
            a requirement from a path, URL, folder or index of its own.
    """
    try:
        tool = validate_receipt_policy(dict(receipt))
        raw: object = tool["requirements"]
        items = cast("list[object]", raw) if isinstance(raw, list) else [None]
        entries = [cast("dict[str, object]", item) for item in items if isinstance(item, dict) and "name" in item]
        if len(entries) == len(items) and not any(
            set(entry) - _ENTRY_KEYS - ({"url"} if entry["name"] == CORE else set()) for entry in entries
        ):
            return [Requirement(requirement_from_receipt(entry)) for entry in entries]
    except (KeyError, TypeError, ValueError) as exc:
        _refuse(f"the receipt's resolver policy is not the one hz writes ({exc})", exc)
    _refuse("the receipt names a requirement from a path, URL, folder or index of its own")


def _walked(prefix: Path, listed: Mapping[str, tuple[str, int] | None], budget: list[int]) -> int:
    """Hold every file under the tool to what its `RECORD` lists; the number of files compared.

    Raises:
        AdoptionRefusedError: If a file is unlisted, differs or is missing.
    """
    walk = _Walk(prefix, listed, budget)
    root = os.open(prefix, DIRECTORY)
    try:
        walk.visit(root, "")
    finally:
        os.close(root)
    missing = sorted(key for key in listed if key not in walk.seen and not _compiled(key))
    if missing:
        _refuse(f"{missing[0]} is listed by its package but missing")
    return len(walk.seen)


def prove(prefix: Path, receipt: Mapping[str, object], trust: StartupTrust) -> dict[str, object]:
    """Prove the tool in `prefix` and say what was proven; nothing installed is started and nothing is written.

    Raises:
        AdoptionRefusedError: If any part of the proof does not hold.
        HeinzelError: If the tool can't be inspected safely, or changed while it was read.
        OSError: If a file can't be read.
        ValueError: If metadata or a startup path can't be read safely.
    """
    sites = list(prefix.glob("lib/python*/site-packages"))
    if len(sites) != 1:
        _refuse("the tool has no single site-packages folder")
    site, budget = sites[0], [0, 0]
    roots = _requirements(receipt)
    try:
        startup_locations(prefix)  # the `.pth` and customizer policy of every other inspection
    except (FileNotFoundError, ValueError) as exc:
        _refuse("the tool has Python startup paths (.pth or a customizer) outside the policy", exc)
    _require_environment(prefix, budget)
    python, python_digest, _ = tool_python(prefix)
    distributions = _distributions(site, budget)
    by_name = {str(canonicalize_name(item.name)): item for item in roots}
    core = distributions.get(CORE)
    if core is None or CORE not in by_name or len(by_name) != len(roots):
        _refuse("the receipt and the installed core do not name one heinzel")
    release = _core(core, trust)
    if by_name[CORE].url is not None and (release.url is None or by_name[CORE].url != release.url):
        _refuse("the receipt names a source of its own for heinzel")
    proven = [
        {
            "name": name,
            "version": found.version,
            "source": "release" if name == CORE else _source(found, by_name.get(name), trust),
        }
        for name, found in sorted(distributions.items())
    ]
    stray = sorted(set(distributions) - _reached(distributions, roots))
    if stray:
        _refuse(f"{', '.join(stray)} is installed, but nothing in the receipt requires it")
    listed: dict[str, tuple[str, int] | None] = {}
    for distribution in distributions.values():
        mine = _listed(site, prefix, distribution.folder, budget, listed)
        if distribution is core:
            _require_release_bytes(release, mine, site, prefix, distribution.folder)
    files = _walked(prefix, listed, budget)
    return {
        "core": {
            "version": core.version,
            "wheel_sha256": release.wheel_sha256,
            "wheel_from": release.origin,
            "wheel_files_compared": len(release.rows),
        },
        "distributions": proven,
        "files": files,
        "bytes": budget[1],
        "python": {"path": python, "sha256": python_digest},
    }


def prove_release_wheel(prefix: Path, release: CoreRelease) -> None:
    """Prove the installed core is the bytes of `release`: its `RECORD` lists exactly the wheel's files, each hashes so.

    The check after an install from the release's own wheel URL (Dev and Beta, ADR 0114), where neither uv's
    source record nor uv itself binds the bytes to the digest. Only the core is read; nothing is started or written.

    Raises:
        AdoptionRefusedError: If the core is missing, from another source, or any of its files differs.
        HeinzelError: If the tool can't be inspected safely.
        OSError: If a file can't be read.
    """
    sites = list(prefix.glob("lib/python*/site-packages"))
    if len(sites) != 1:
        _refuse("the tool has no single site-packages folder")
    site, budget = sites[0], [0, 0]
    core = _distributions(site, budget).get(CORE)
    if core is None or core.version != release.version:
        _refuse(f"the installed core is not heinzel {release.version}")
    _core(core, StartupTrust(core=release))
    mine = _listed(site, prefix, core.folder, budget, {})
    _require_release_bytes(release, mine, site, prefix, core.folder)
    for key, row in mine.items():
        if row is None:
            continue
        fd = os.open(prefix / key, FLAGS)
        try:
            info = os.fstat(fd)
            content = _Content()
            regular(fd, content, budget)
        finally:
            os.close(fd)
        found = "sha256=" + urlsafe_b64encode(content.digest.digest()).rstrip(b"=").decode("ascii")
        if row != (found, info.st_size):
            _refuse(f"{key} is not the file the release wheel of heinzel {release.version} has")


def proven(  # noqa: PLR0913 - the tool, its authority and receipt, the trust, the gate look, the generation
    prefix: Path,
    authority: Callable[[], object],
    receipt: Callable[[], Mapping[str, object]],
    trust: StartupTrust,
    *,
    expected: str,
    gate: Callable[[], str | None] = lambda: None,
) -> dict[str, object]:
    """`prove` under the continuity writer lock, between two reads of the tool's bytes that agree, as `expected`.

    Before and after the walk the fingerprint equals `expected` and the content fingerprint, which is always read
    from the bytes (two of three reads agreeing), is the same. `gate` names a lifecycle gate that exists; it is
    asked again after the walk, still under the lock.

    The lock is not held on return: `record(expected=...)` takes it again and refuses any other generation.

    Raises:
        AdoptionRefusedError: If the proof does not hold.
        AdoptionDeferredError: If another writer holds the tool, a gate appeared, or the tool is not, or no longer,
            the `expected` one: nothing was learned about this state.
        HeinzelError: If the tool can't be inspected safely.
        OSError: If a file can't be read.
        ValueError: If metadata can't be read safely.
    """
    directory = os.open(prefix, DIRECTORY)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            _defer("another installation change holds the tool", exc)
        if fingerprint(prefix, authority) != expected:
            _defer("the tool changed before it could be checked")
        before = content_fingerprint(prefix, authority)  # always read from the bytes, never reused
        facts = prove(prefix, receipt(), trust)
        if content_fingerprint(prefix, authority) != before or fingerprint(prefix, authority) != expected:
            _defer("the tool changed while it was checked")
        if (present := gate()) is not None:
            _defer(f"an installation change started while the tool was checked ({present})")
        return facts
    finally:
        os.close(directory)
