"""The core wheel digest a verified standard-app profile names: the installed one, or the published one of a release.

Read-only, and only for the proof that lets a tool's startup record be recorded again (ADR 0108). The published
profile comes from the same immutable release the standard installer reads, over HTTPS, with every redirect held to
GitHub's release-asset hosts.
"""

import json
import os
import stat
from email.message import Message
from pathlib import Path
from typing import IO, cast, override
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from packaging.version import InvalidVersion, Version

from heinzel.services.install._startup_adoption import CORE, AdoptionDeferredError

ROOT = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
ASSET_HOSTS = frozenset({"release-assets.githubusercontent.com", "objects.githubusercontent.com"})
MAX_PROFILE = 1024 * 1024
FORMAT = 2
TIMEOUT = 30.0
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


def published_core_digest(version: str, timeout: float = TIMEOUT) -> str | None:
    """The sha256 of the core wheel the standard app release of exactly `version` names; None when there is none.

    Raises:
        AdoptionDeferredError: If the release server can't be asked now.
    """
    try:
        parsed = Version(version)
    except InvalidVersion:
        return None
    if str(parsed) != version or parsed.is_prerelease or parsed.is_devrelease or parsed.local:
        return None
    url = f"{ROOT}/app-v{version}/standard.json"
    try:
        with build_opener(_Redirects()).open(Request(url), timeout=timeout) as response:  # noqa: S310 - HTTPS constant
            final = cast("str", response.url)
            if final != url and not _asset(final):
                return None
            data = cast("bytes", response.read(MAX_PROFILE + 1))
    except HTTPError as error:
        error.close()
        if error.code == NOT_FOUND:
            return None
        msg = f"the release server answered {error.code} for the profile of heinzel {version}"
        raise AdoptionDeferredError(msg) from None
    except OSError as error:
        msg = f"the release server could not be reached for the profile of heinzel {version}"
        raise AdoptionDeferredError(msg) from error
    if len(data) > MAX_PROFILE:
        return None
    artifacts = profile_artifacts(data)
    core = artifacts.get(CORE)
    return core[1] if core is not None and core[0] == version else None
