"""hz's own releases as sources without a per-address request limit know them: PyPI and github.com (ADR 0031, 0114).

The anonymous GitHub REST API allows 60 requests an hour per address, shared by every Mac behind one router, every
`hz system update --preview` and every agent. Once it is used up, an updater that asks it learns of no new release
until the hour resets. So the newest release is asked here first:

1. PyPI's JSON API (`/pypi/heinzel/json`): every version, its wheel's sha256 and upload time, and whether it is yanked.
   A release candidate's wheel is uploaded before its GitHub release is public, and a withdrawn release is yanked.
   The answer is kept on disk with its ETag, so asking again when nothing changed costs one `304 Not Modified`.
2. github.com's release download URL of that wheel (a HEAD, not followed): a public release redirects to GitHub's
   storage, a draft or a deleted one answers 404. Only a public release counts, as the REST API's list said.
3. When the REST API answers, it still names the moment GitHub published a release, which the edge channel's age gate
   (`auto_update_min_age_hours`) measures from. That moment never changes, so it is asked once per version and kept on
   disk; while the limit is used up an unknown moment counts as too new, which holds an automatic update and never a
   `hz system update`.

Nothing here reads or sends a token or any other credential: only a `heinzel/<version>` User-Agent.
"""

__lazy_modules__ = ["heinzel.modules.system"]

import contextlib
import hashlib
import http.client
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from packaging.version import InvalidVersion, Version

from heinzel import __version__
from heinzel.modules.system import _github
from heinzel.modules.system._pypi import MAX_BYTES, PYPI

PROJECT = "heinzel"
PROJECT_URL = f"{PYPI}/pypi/{PROJECT}/json"
CACHE_FOLDER = "release-index"
"""Folder in the cache directory for PyPI's last answer and the publication moments learned."""
MAX_CANDIDATES = 5
"""Versions asked on github.com at most, newest first, before the index gives up and the REST API is asked."""
_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class IndexRelease:
    """One version of hz on PyPI with its unyanked wheel: what the channels choose among."""

    version: Version
    sha256: str
    """The wheel's sha256, the same bytes as the GitHub release asset (ADR 0114: one build, one digest)."""
    uploaded_at: datetime | None


def _get(url: str, etag: str | None, timeout: float) -> tuple[int, str | None, bytes]:
    """GET `url` with `If-None-Match: etag`: status, ETag and at most `MAX_BYTES` + 1 of the body; the seam tests fake.

    Raises:
        HTTPError: If the answer is an error other than `304 Not Modified`.
        OSError: If the server can't be reached.
    """
    headers = {"User-Agent": f"heinzel/{__version__}", "Accept": "application/json"}
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - https, a constant
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https, a constant
            body: bytes = response.read(MAX_BYTES + 1)
            return response.status, response.headers.get("ETag"), body
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == http.HTTPStatus.NOT_MODIFIED:
            return exc.code, etag, b""
        raise
    except http.client.HTTPException as exc:  # a truncated answer: as unreachable as a refused connection
        raise OSError(exc) from exc


def _write(path: Path, data: dict[str, object]) -> None:
    """Replace `path` at once; an unwritable cache only costs the next request."""
    partial = path.with_name(f".{path.name}.{os.getpid()}")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(json.dumps(data), encoding="utf-8")
        partial.replace(path)


def _read(path: Path) -> dict[str, object]:
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or corrupt: a cache can always be lost
        return {}
    return cast("dict[str, object]", data) if isinstance(data, dict) else {}


def project(timeout: float, cache_dir: Path | None) -> dict[str, object]:
    """PyPI's JSON document of hz, asked with the ETag of the copy on disk; the copy when PyPI says it is unchanged.

    Raises:
        OSError: If PyPI can't be reached or answers with an error.
        ValueError: If the answer is too large or not JSON.
        TypeError: If the answer is no JSON object.
    """
    path = None if cache_dir is None else cache_dir / CACHE_FOLDER / "pypi-heinzel.json"
    kept = {} if path is None else _read(path)
    etag, body = kept.get("etag"), kept.get("body")
    known = isinstance(etag, str) and isinstance(body, str)
    status, new_etag, answer = _get(PROJECT_URL, cast("str", etag) if known else None, timeout)
    if status == http.HTTPStatus.NOT_MODIFIED:
        if not known:
            msg = "PyPI answered 304 to a request without an ETag"
            raise ValueError(msg)
        answer = cast("str", body).encode()
    elif len(answer) > MAX_BYTES:
        msg = f"PyPI's answer is larger than {MAX_BYTES} bytes"
        raise ValueError(msg)
    document: object = json.loads(answer)
    if not isinstance(document, dict):
        msg = "PyPI's answer is no JSON object"
        raise TypeError(msg)
    if path is not None and status != http.HTTPStatus.NOT_MODIFIED and new_etag:
        _write(path, {"etag": new_etag, "body": answer.decode()})
    return cast("dict[str, object]", document)


def _moment(stamp: object) -> datetime | None:
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


def releases(document: dict[str, object]) -> list[IndexRelease]:
    """Each version in PyPI's document with an unyanked wheel and its digest, newest first; `.dev` ones never count."""
    found: list[IndexRelease] = []
    listed = document.get("releases")
    for text, files in cast("dict[str, object]", listed).items() if isinstance(listed, dict) else ():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        if version.is_devrelease or version.local or not isinstance(files, list):
            continue
        wheel = f"{PROJECT}-{version}-py3-none-any.whl"
        for item in cast("list[object]", files):
            fields = cast("dict[str, object]", item) if isinstance(item, dict) else {}
            digests = fields.get("digests")
            digest = cast("dict[str, object]", digests).get("sha256") if isinstance(digests, dict) else None
            if fields.get("filename") != wheel or fields.get("yanked") is not False:
                continue
            if isinstance(digest, str) and _SHA256.fullmatch(digest):
                found.append(IndexRelease(version, digest, _moment(fields.get("upload_time_iso_8601"))))
            break
    return sorted(found, key=lambda release: release.version, reverse=True)


def wheel_digest(release: dict[str, object], version: Version) -> str | None:
    """The sha256 GitHub computed for a REST API release's wheel asset; None if it names none."""
    assets = release.get("assets")
    for asset in cast("list[object]", assets) if isinstance(assets, list) else []:
        fields = cast("dict[str, object]", asset) if isinstance(asset, dict) else {}
        digest = fields.get("digest")
        if fields.get("name") == f"{PROJECT}-{version}-py3-none-any.whl" and isinstance(digest, str):
            return digest.removeprefix("sha256:")
    return None


def public(url: str, timeout: float) -> bool:
    """Whether the release asset at `url` on github.com is public: it redirects to GitHub's storage. Not followed.

    A draft release, a withdrawn one or one that never existed answers 404: not public.

    Raises:
        OSError: If github.com can't be reached or answers with another error.
    """
    try:
        status, location = _github.head(url, timeout)
    except OSError as exc:
        cause = exc.args[0] if exc.args else None
        if isinstance(cause, urllib.error.HTTPError) and cause.code == http.HTTPStatus.NOT_FOUND:
            cause.close()
            return False
        raise
    return status in _github.REDIRECTS and _github.asset_host(location) and location != url


class PublishedMoments:
    """When GitHub published each release, learned from the REST API once and kept on disk: it never changes."""

    def __init__(self, cache_dir: Path | None) -> None:
        """Keep the moments in `cache_dir`; without one, only for this process."""
        self._path = None if cache_dir is None else cache_dir / CACHE_FOLDER / "published.json"
        self._memory: dict[str, str] = {}

    def known(self, repository: str, version: str) -> datetime | None:
        """The moment kept for `version` of `repository`; None if none is."""
        key = self._key(repository, version)
        kept = self._memory.get(key) or (None if self._path is None else _read(self._path).get(key))
        return _moment(kept)

    def remember(self, repository: str, version: str, moment: datetime) -> None:
        """Keep the moment `version` of `repository` was published."""
        key, stamp = self._key(repository, version), moment.astimezone(UTC).isoformat()
        self._memory[key] = stamp
        if self._path is not None:
            data = _read(self._path)
            data[key] = stamp
            _write(self._path, data)

    @staticmethod
    def _key(repository: str, version: str) -> str:
        return f"{hashlib.sha256(repository.encode()).hexdigest()[:16]}:{version}"
