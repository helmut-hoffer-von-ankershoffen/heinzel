"""The core wheel digest a verified standard-app profile names: the installed one, or the published one of a release.

Read-only, and only for the proof that lets a tool's startup record be recorded again (ADR 0108). The published
profile comes from the same immutable release the standard installer reads, over HTTPS, with every redirect held to
GitHub's release-asset hosts.
"""

import configparser
import dataclasses
import hashlib
import io
import json
import os
import re
import stat
import time
import zipfile
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from email.message import Message
from pathlib import Path
from typing import IO, cast, override
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import InvalidWheelFilename, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from heinzel.services.install._receipt_pins import RELEASE_WHEEL_PREFIX
from heinzel.services.install._startup_adoption import CORE, AdoptionDeferredError, CoreRelease, record_rows
from heinzel.spec._errors import HeinzelError

ROOT = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
ASSET_HOSTS = frozenset({"release-assets.githubusercontent.com", "objects.githubusercontent.com"})
MAX_PROFILE = 1024 * 1024
FORMAT = 2
MAX_WHEEL = 128 * 1024 * 1024
MAX_RECORD = 8 * 1024 * 1024
SOCKET_TIMEOUT = 15.0
DEADLINE = 120.0
"""Seconds for the profile and the wheel together; read before the continuity writer lock is taken, while the update's
or the doctor's maintenance locks are held, for at most this long."""
CHUNK = 64 * 1024
HASH = re.compile(r"sha256=[A-Za-z0-9_-]{43}")
SCRIPT_SECTIONS = ("console_scripts", "gui_scripts")
NOT_FOUND = 404
_HEX = frozenset("0123456789abcdef")
_DIGEST_LENGTH = 64


def _asset(url: str) -> bool:
    parsed = urlsplit(url)
    return (
        parsed.scheme == "https"
        and parsed.netloc in ASSET_HOSTS
        and parsed.path.startswith("/github-production-release-asset/")
        and not parsed.fragment
    )


class _Redirects(HTTPRedirectHandler):
    """Follow a release download only to GitHub's asset hosts, and carry no header along."""

    @override
    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: Message, newurl: str
    ) -> Request | None:
        del fp, code, msg, headers
        if not _asset(newurl):
            return None  # urllib then raises the redirect as an HTTPError: the profile is not read
        return Request(newurl, method=req.get_method())  # noqa: S310 - HTTPS asset host checked above


def profile_artifacts(data: bytes) -> dict[str, tuple[str, str]]:
    """Version and wheel sha256 by distribution of a current-format profile with exactly its declared core; else {}."""
    try:
        profile: object = json.loads(data)
    except ValueError:
        profile = None
    fields = cast("dict[str, object]", profile) if isinstance(profile, dict) else {}
    rows = fields.get("artifacts")
    if fields.get("format") != FORMAT or not isinstance(rows, list):
        return {}
    found: dict[str, tuple[str, str]] = {}
    for row in cast("list[object]", rows):
        item = cast("dict[str, object]", row) if isinstance(row, dict) else {}
        name, version, digest = item.get("name"), item.get("version"), item.get("sha256")
        if (
            not isinstance(name, str)
            or not isinstance(version, str)
            or not isinstance(digest, str)
            or len(digest) != _DIGEST_LENGTH
            or not set(digest) <= _HEX
            or name in found
        ):
            return {}
        found[name] = (version, digest)
    if CORE not in found or found[CORE][0] != fields.get("core_version"):
        return {}
    return found


def local_profile(path: Path) -> dict[str, tuple[str, str]]:
    """The installed standard app's profile (`standard-app.json`), when it is a private-enough file of this user."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return {}
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
            or info.st_size > MAX_PROFILE
        ):
            return {}
        return profile_artifacts(os.read(fd, MAX_PROFILE))
    except OSError:
        return {}
    finally:
        os.close(fd)


def _core_wheel(data: bytes, version: str) -> tuple[str, str] | None:
    """Digest and download URL of the core wheel a published profile of exactly `version` names; else None.

    The wheel must be that release's own asset, under its canonical name: the profile cannot point elsewhere.
    """
    core = profile_artifacts(data).get(CORE)
    if core is None or core[0] != version:
        return None
    filename = f"{CORE}-{version}-py3-none-any.whl"
    url = f"{ROOT}/app-v{version}/{filename}"
    rows = cast("list[dict[str, object]]", cast("dict[str, object]", json.loads(data))["artifacts"])
    named = [row for row in rows if row.get("name") == CORE]
    if len(named) != 1 or named[0].get("filename") != filename or named[0].get("url") != url:
        return None
    return core[1], url


def _fetch(url: str, limit: int, deadline: float) -> bytes | None:
    """The body of one release download, read before `deadline` (monotonic); None when there is none to trust.

    Raises:
        AdoptionDeferredError: If the server can't be asked now, or does not answer in time.
    """
    away = "the release server could not be reached, or did not answer in time"
    data = bytearray()
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AdoptionDeferredError(away)
        request = Request(url)  # noqa: S310 - an HTTPS constant of this module
        with build_opener(_Redirects()).open(request, timeout=min(SOCKET_TIMEOUT, remaining)) as response:
            final = cast("str", response.url)
            if final != url and not _asset(final):
                return None
            while chunk := cast("bytes", response.read(CHUNK)):
                data.extend(chunk)
                if len(data) > limit:
                    return None
                if time.monotonic() > deadline:
                    raise AdoptionDeferredError(away)
    except HTTPError as error:
        error.close()
        if error.code == NOT_FOUND:
            return None
        msg = f"the release server answered {error.code}"
        raise AdoptionDeferredError(msg) from None
    except OSError as error:
        raise AdoptionDeferredError(away) from error
    return bytes(data)


def published_core(version: str, seconds: float = DEADLINE) -> tuple[str, bytes] | None:
    """Digest and bytes of the core wheel the standard app release of exactly `version` publishes; None if none.

    The bytes hash to the digest the profile names. Both downloads together end within `seconds`.

    Raises:
        AdoptionDeferredError: If the release server can't be asked now, or does not answer in time.
    """
    try:
        parsed = Version(version)
    except InvalidVersion:
        return None
    if str(parsed) != version or parsed.is_prerelease or parsed.is_devrelease or parsed.local:
        return None
    deadline = time.monotonic() + seconds
    profile = _fetch(f"{ROOT}/app-v{version}/standard.json", MAX_PROFILE, deadline)
    named = None if profile is None else _core_wheel(profile, version)
    if named is None:
        return None
    digest, url = named
    wheel = _fetch(url, MAX_WHEEL, deadline)
    if wheel is None or hashlib.sha256(wheel).hexdigest() != digest:
        return None
    return digest, wheel


def local_wheel(artifacts: Path, digest: str, version: str) -> bytes | None:
    """The verified standard-app wheel of the core, `<digest>/<wheel>` beneath `artifacts`, if its bytes hash so."""
    path = artifacts / digest / f"{CORE}-{version}-py3-none-any.whl"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > MAX_WHEEL:
            return None
        with os.fdopen(os.dup(fd), "rb") as stream:
            data = stream.read(MAX_WHEEL + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data if hashlib.sha256(data).hexdigest() == digest else None


class _EntryPoints(configparser.ConfigParser):
    """An `entry_points.txt`, with the names as they are written: a script name keeps its case."""

    @override
    def optionxform(self, optionstr: str) -> str:
        return optionstr


def core_release(wheel: bytes, version: str, digest: str, origin: str) -> CoreRelease | None:
    """What the core wheel `wheel` (whose sha256 is `digest`) installs: its `RECORD` rows and its scripts.

    None for bytes that are no such wheel: no archive, no `RECORD` of that version, a file listed without a sha256.
    """
    if hashlib.sha256(wheel).hexdigest() != digest:
        return None
    folder = f"{CORE}-{version}.dist-info"
    try:
        with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
            sizes = {item.filename: item.file_size for item in archive.infolist()}
            if sizes.get(f"{folder}/RECORD", MAX_RECORD + 1) > MAX_RECORD:
                return None
            record = archive.read(f"{folder}/RECORD")
            points = b""
            if 0 < sizes.get(f"{folder}/entry_points.txt", 0) <= MAX_RECORD:
                points = archive.read(f"{folder}/entry_points.txt")
        rows: dict[str, tuple[str, int]] = {}
        for path, listed, size in record_rows(record, folder):
            if path == f"{folder}/RECORD" and not listed:
                continue
            if path in rows or not HASH.fullmatch(listed) or not size.isdecimal() or ".." in path.split("/"):
                return None
            rows[path] = (listed, int(size))
        parser = _EntryPoints(interpolation=None, delimiters=("=",))
        parser.read_string(points.decode("utf-8"))
        targets = {
            name: parser[section][name]
            for section in SCRIPT_SECTIONS
            if parser.has_section(section)
            for name in parser[section]
        }
        scripts = set(targets)
    except (zipfile.BadZipFile, KeyError, ValueError, configparser.Error, HeinzelError, RecursionError):
        return None
    if not rows:
        return None
    return CoreRelease(version, digest, rows, frozenset(scripts), origin, targets=targets)


_RELEASE_WHEEL: ContextVar[CoreRelease | None] = ContextVar("release_wheel", default=None)


def release_wheel_url(version: str) -> str:
    """The release's own wheel of hz `version` on GitHub: where the edge channel installs it from (ADR 0114)."""
    return f"{RELEASE_WHEEL_PREFIX}{version}/{CORE}-{version}-py3-none-any.whl"


def bound_release_wheel(requirement: str) -> tuple[str, str, str] | None:
    """Version, URL and digest when `requirement` is a release's own core wheel bound by `#sha256=`; else None."""
    try:
        parsed = Requirement(requirement)
    except InvalidRequirement:
        return None
    base, _, fragment = (parsed.url or "").partition("#")
    try:
        name, version, _, _ = parse_wheel_filename(base.rsplit("/", 1)[-1])
    except InvalidWheelFilename:
        return None
    digest = fragment.removeprefix("sha256=")
    if (
        parsed.name != CORE
        or parsed.extras
        or parsed.specifier
        or parsed.marker is not None
        or name != CORE
        or base != release_wheel_url(str(version))
        or not fragment.startswith("sha256=")
        or len(digest) != _DIGEST_LENGTH
        or not set(digest) <= _HEX
    ):
        return None
    return str(version), base, digest


def release_wheel(version: str, digest: str, seconds: float = DEADLINE) -> CoreRelease:
    """The release's own wheel of hz `version`, read from GitHub and held to `digest`, which GitHub names for it.

    uv does not check the `#sha256=` digest of a wheel URL, nor record it (`direct_url.json` then names the URL
    alone): hz reads the bytes itself, before anything is installed, and proves the installed core against them.

    Raises:
        AdoptionDeferredError: If the release server can't be asked now, or does not answer in time.
        HeinzelError: If there is no such wheel, or its bytes are not the ones `digest` names.
    """
    url = release_wheel_url(version)
    wheel = _fetch(url, MAX_WHEEL, time.monotonic() + seconds)
    if wheel is None:
        msg = f"The release wheel of hz {version} could not be read from {url}; nothing was installed."
        raise HeinzelError(msg)
    if hashlib.sha256(wheel).hexdigest() != digest:
        msg = f"The release wheel of hz {version} is not the file its digest names; nothing was installed."
        raise HeinzelError(msg)
    release = core_release(wheel, version, digest, "release")
    if release is None:
        msg = f"The release wheel of hz {version} is no wheel hz can check; nothing was installed."
        raise HeinzelError(msg)
    return dataclasses.replace(release, url=url, data=wheel)


@contextmanager
def trusting(release: CoreRelease | None) -> Generator[None]:
    """Inside, a metadata check of a requirement bound to `release` proves the installed core against its bytes.

    Yields:
        Nothing; the checks happen inside.
    """
    token = _RELEASE_WHEEL.set(release)
    try:
        yield
    finally:
        _RELEASE_WHEEL.reset(token)


@contextmanager
def bound_release(requirement: str, read: Callable[[str, str], CoreRelease | None]) -> Generator[None]:
    """Read and check the release wheel `requirement` binds by digest (`read`), then trust it inside (ADR 0114).

    uv neither checks nor records the `#sha256=` of a wheel URL, so the bytes are read before anything changes, and
    every metadata check inside proves the installed core against them. Any other requirement reads nothing.

    Yields:
        Nothing; the install happens inside.

    Raises:
        HeinzelError: If the wheel can't be read, or is not the file its digest names; nothing was installed.
    """
    bound = bound_release_wheel(requirement)
    with trusting(None if bound is None else read(bound[0], bound[2])):
        yield


def trusted_release() -> CoreRelease | None:
    """The release wheel `trusting` holds now; None outside it."""
    return _RELEASE_WHEEL.get()
