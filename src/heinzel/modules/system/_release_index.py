"""hz's own releases as sources without a per-address request limit know them: PyPI and github.com (ADR 0031, 0114).

The anonymous GitHub REST API allows 60 requests an hour per address, shared by every Mac behind one router, every
`hz system update --preview` and every agent. Once it is used up, an updater that asks it learns of no new release
until the hour resets. So the newest release is asked here first:

1. PyPI's JSON API (`/pypi/heinzel/json`): every version, its wheel's sha256 and upload time, and whether it is yanked.
   A release candidate's wheel is uploaded before its GitHub release is public, and a withdrawn release is yanked.
   The answer is kept on disk with its ETag, so asking again when nothing changed costs one `304 Not Modified`.
2. github.com's release download URL of that wheel (a HEAD, not followed): a public release redirects to GitHub's
   storage, a draft or a deleted one answers 404. Only a public release counts, as the REST API's list said.
3. The REST API, once per version, confirms what PyPI can't say: that a final version is not held for acceptance
   (flagged pre-release, ADR 0114), and the moment GitHub published it, which Dev's age gate
   (`auto_update_min_age_hours`) measures from. Both never change, so a confirmed release is kept on disk. While the
   limit is used up, a final version is confirmed only by being Latest (github.com's redirect, never a pre-release);
   any other final version is never chosen. An unknown moment counts as too new, which holds an automatic update and
   never a `hz system update`.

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
import urllib.parse
import urllib.request
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from packaging.version import InvalidVersion, Version

from heinzel import __version__
from heinzel.modules.system import _github
from heinzel.modules.system._pypi import MAX_BYTES, PYPI

if TYPE_CHECKING:
    from heinzel.kernel import WheelRelease

PROJECT = "heinzel"
PROJECT_URL = f"{PYPI}/pypi/{PROJECT}/json"
CACHE_FOLDER = "release-index"
"""Folder in the cache directory for PyPI's last answer and the publication moments learned."""
MAX_CANDIDATES = 5
"""Versions asked on github.com at most, newest first, before the index gives up and the REST API is asked."""
_SHA256 = re.compile(r"[0-9a-f]{64}")

type Fields = dict[str, object]
"""A JSON object as PyPI and GitHub answer it."""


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
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - a constant https URL
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - a constant https URL
            body: bytes = response.read(MAX_BYTES + 1)
            return response.status, response.headers.get("ETag"), body
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == http.HTTPStatus.NOT_MODIFIED:
            return exc.code, etag, b""
        raise
    except http.client.HTTPException as exc:  # a truncated answer: as unreachable as a refused connection
        raise OSError(exc) from exc


def _write(path: Path, data: Fields) -> None:
    """Replace `path` at once; an unwritable cache only costs the next request."""
    partial = path.with_name(f".{path.name}.{os.getpid()}")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(json.dumps(data), encoding="utf-8")
        partial.replace(path)


def _read(path: Path) -> Fields:
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # missing or corrupt: a cache can always be lost
        return {}
    return cast("Fields", data) if isinstance(data, dict) else {}


def project(timeout: float, cache_dir: Path | None, *, refresh: bool = False) -> Fields:
    """PyPI's JSON document of hz, asked with the ETag of the copy on disk; the copy when PyPI says it is unchanged.

    Raises:
        OSError: If PyPI can't be reached or answers with an error.
        ValueError: If the answer is too large or not JSON.
        TypeError: If the answer is no JSON object.
    """
    path = None if cache_dir is None else cache_dir / CACHE_FOLDER / "pypi-heinzel.json"
    kept = {} if path is None or refresh else _read(path)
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
    return cast("Fields", document)


def _listed(document: Fields, version: str) -> bool:
    """An absent version means something only when the index actually supplied its list.

    Raises:
        ValueError: If the document has no usable release index.
    """
    listed = document.get("releases")
    if isinstance(listed, dict):
        return version in listed
    msg = "PyPI returned no usable list of releases"
    raise ValueError(msg)


def _moment(stamp: object) -> datetime | None:
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None


def releases(document: Fields) -> list[IndexRelease]:
    """Each version in PyPI's document with an unyanked wheel and its digest, newest first; `.dev` ones never count."""
    found: list[IndexRelease] = []
    listed = document.get("releases")
    for text, files in cast("Fields", listed).items() if isinstance(listed, dict) else ():
        try:
            version = Version(text)
        except InvalidVersion:
            continue
        if not (version.is_devrelease or version.local) and (release := _wheel_of(version, files)) is not None:
            found.append(release)
    return sorted(found, key=lambda release: release.version, reverse=True)


def _wheel_of(version: Version, files: object) -> IndexRelease | None:
    """`version` with its wheel among PyPI's `files` when that wheel is unyanked and has a digest; None otherwise."""
    wheel = f"{PROJECT}-{version}-py3-none-any.whl"
    for item in cast("list[object]", files) if isinstance(files, list) else []:
        fields = cast("Fields", item) if isinstance(item, dict) else {}
        if fields.get("filename") != wheel:
            continue
        digests = fields.get("digests")
        digest = cast("Fields", digests).get("sha256") if isinstance(digests, dict) else None
        if fields.get("yanked") is not False or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            return None
        return IndexRelease(version, digest, _moment(fields.get("upload_time_iso_8601")))
    return None


def flagged(release: Fields) -> bool:
    """Whether GitHub flags the release as a pre-release: held for acceptance, or a candidate.

    Only its clear "no" makes a release Stable; an answer without the flag says nothing.
    """
    return release.get("prerelease") is not False


def is_public(release: Fields) -> bool:
    """Whether GitHub's answer clearly shows a published release that is Stable: no draft, no pre-release."""
    return release.get("draft") is False and not flagged(release)


def wheel_digest(release: Fields, version: Version) -> str | None:
    """The sha256 GitHub computed for a REST API release's wheel asset; None if it names none."""
    assets = release.get("assets")
    for asset in cast("list[object]", assets) if isinstance(assets, list) else []:
        fields = cast("Fields", asset) if isinstance(asset, dict) else {}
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
        self.learn(repository, {version: moment})

    def learn(self, repository: str, found: Mapping[str, datetime]) -> None:
        """Keep when each of these versions of `repository` was published; what is known already costs no write."""
        stamps = {self._key(repository, version): at.astimezone(UTC).isoformat() for version, at in found.items()}
        self._memory.update(stamps)
        if self._path is not None and not stamps.items() <= (data := _read(self._path)).items():
            _write(self._path, {**data, **stamps})

    @staticmethod
    def _key(repository: str, version: str) -> str:
        return f"{hashlib.sha256(repository.encode()).hexdigest()[:16]}:{version}"


class IndexUnavailableError(OSError):
    """PyPI could not be asked or gave no usable answer: the REST API is asked instead."""


class NotListedError(ValueError):
    """PyPI never had this version: a build or a candidate that is only on GitHub, which is asked instead."""


class Lookup:
    """hz's newest release of `repository` from PyPI and github.com, confirmed the way the REST API's list decides.

    A final version GitHub could still hold for acceptance (flagged pre-release, ADR 0114) is never chosen unless that
    flag is known to be clear: it is Latest (github.com's own redirect), or the REST API said so. While the API's limit
    is used up, such a version is passed over, as the REST API's list would pass over a held one; with none left the
    lookup fails and the caller asks the REST API, which says that its limit is used up.
    """

    def __init__(self, repository: str, wheels: str, cache_dir: Path | None) -> None:
        """Ask about `repository`, whose wheels are at `wheels` + `<version>/<file>`; keep answers in `cache_dir`."""
        self.repository, self.wheels, self.cache_dir = repository, wheels, cache_dir
        self.moments = PublishedMoments(cache_dir)

    def wheel_url(self, version: Version) -> str:
        """Where GitHub serves the wheel of `version`."""
        return f"{self.wheels}{version}/{PROJECT}-{version}-py3-none-any.whl"

    def bound(self, release: IndexRelease, published_at: datetime | None) -> "WheelRelease":
        """`release` as Dev and Beta install it: GitHub's wheel URL, bound by PyPI's digest of the same bytes."""
        from heinzel.kernel import WheelRelease  # noqa: PLC0415 - an earlier hz loads this file beside its own kernel

        return WheelRelease(str(release.version), self.wheel_url(release.version), release.sha256, published_at)

    def newest(self, timeout: float, *, prereleases: bool) -> tuple[IndexRelease, datetime | None]:
        """The highest public, published version on PyPI (with `prereleases`, candidates too) and when it was published.

        Raises:
            OSError: If PyPI or github.com can't be reached.
            ValueError: If none of the newest `MAX_CANDIDATES` versions is confirmed, or PyPI's answer is unusable.
            TypeError: If PyPI's answer is no JSON object.
        """
        found = [r for r in releases(project(timeout, self.cache_dir)) if prereleases or not r.version.is_prerelease]
        if (newest := next(self._confirmed(found[:MAX_CANDIDATES], timeout), None)) is not None:
            return newest
        msg = "no release on PyPI is confirmed as a published GitHub release while GitHub's request limit is used up"
        raise ValueError(msg)

    def walk(self, timeout: float, *, prereleases: bool, most: int) -> Iterator[tuple[IndexRelease, datetime | None]]:
        """The releases `newest` chooses among, highest first; each is asked on github.com once the caller gets there.

        With `prereleases` at most `most` candidates, and in any case `MAX_CANDIDATES` final versions.

        Raises:
            OSError: If PyPI or github.com can't be reached.
            ValueError: If PyPI's answer is unusable.
            TypeError: If PyPI's answer is no JSON object.
        """
        known = releases(project(timeout, self.cache_dir))
        early = [r for r in known if r.version.is_prerelease][:most] if prereleases else []
        final = [r for r in known if not r.version.is_prerelease][:MAX_CANDIDATES]
        found = sorted([*early, *final], key=lambda release: release.version, reverse=True)
        return self._confirmed(found, timeout)

    def _confirmed(self, found: list[IndexRelease], timeout: float) -> Iterator[tuple[IndexRelease, datetime | None]]:
        """Each of `found` that is public and confirmed, with when it was published.

        Yields:
            The release and its moment, in the order of `found`.
        """
        latest: list[Version | None] = []
        for release in found:
            if not public(self.wheel_url(release.version), timeout):
                continue  # a draft or a withdrawn release not yet yanked
            try:
                confirmed, moment = self.confirm(release, timeout)
            except ValueError:
                continue  # a draft, held or differing release, as the REST API says
            if not confirmed and not release.version.is_prerelease:
                if not latest:
                    latest.append(self.latest(timeout))
                confirmed = latest[0] == release.version  # Latest is never a pre-release
            if confirmed or release.version.is_prerelease:
                yield release, moment

    def wheel(self, version: str, timeout: float) -> tuple[IndexRelease, datetime | None]:
        """Release `version` from PyPI, public on GitHub now, confirmed as `newest` confirms it.

        Raises:
            IndexUnavailableError: If PyPI can't be asked.
            NotListedError: If PyPI never had it and it is no release candidate, which always is there.
            OSError: If github.com can't be reached.
            ValueError: If PyPI has no unyanked wheel of it (withdrawn), GitHub doesn't show it, or it is a final
                version whose pre-release flag can't be read.
        """
        try:
            document = project(timeout, self.cache_dir)
        except (OSError, ValueError, TypeError) as exc:
            raise IndexUnavailableError(exc) from exc
        wanted = Version(version)
        if not _listed(document, version):
            if wanted.pre is None:
                msg = f"release {version} is not on PyPI"
                raise NotListedError(msg)
            # A newly published candidate may be missing even after a 304. Ask once without the cached ETag.
            msg = f"PyPI does not list {version} yet. A new release can take a few minutes to appear. Try again."
            try:
                document = project(timeout, self.cache_dir, refresh=True)
            except (OSError, ValueError, TypeError) as exc:
                raise ValueError(msg) from exc
            if not _listed(document, version):
                raise ValueError(msg)
        match = next((r for r in releases(document) if r.version == wanted), None)
        if match is None or not public(self.wheel_url(wanted), timeout):
            msg = f"release {version} is not published: withdrawn, or not public on GitHub"
            raise ValueError(msg)
        moment = self.moments.known(self.repository, version)
        confirmed = moment is not None or wanted.is_prerelease or self.latest(timeout) == wanted
        if not confirmed and not self.confirm(match, timeout)[0]:  # a final version: held unless confirmed
            msg = f"release {version} can't be confirmed as published while GitHub's request limit is used up"
            raise ValueError(msg)
        return match, moment

    def confirm(self, release: IndexRelease, timeout: float) -> tuple[bool, datetime | None]:
        """Whether the REST API confirmed `release` as published (now or before, kept on disk), and when it was.

        `(False, None)` when the API can't be asked (its limit is used up, GitHub unreachable).

        Raises:
            ValueError: If the REST API says it is a draft, held for acceptance, another release, or its wheel differs.
        """
        version = str(release.version)
        if (known := self.moments.known(self.repository, version)) is not None:
            return True, known  # only a confirmed release's moment is ever kept
        tag = urllib.parse.quote(f"v{version}", safe="")
        try:
            answer: object = _github.get_json(
                f"{_github.GITHUB_API}/repos/{self.repository}/releases/tags/{tag}", None, timeout
            )
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == http.HTTPStatus.NOT_FOUND:
                msg = f"GitHub shows no published release {version}"
                raise ValueError(msg) from None
            return False, None
        except (OSError, ValueError):
            return False, None
        fields = cast("Fields", answer) if isinstance(answer, dict) else {}
        try:
            named = Version(str(fields.get("tag_name", "")).removeprefix("v"))
        except InvalidVersion:
            named = None
        held = flagged(fields) and not release.version.is_prerelease
        if fields.get("draft") is not False or held or named != release.version:
            msg = f"GitHub shows no published release {version}"
            raise ValueError(msg)
        if (digest := wheel_digest(fields, release.version)) is not None and digest != release.sha256:
            msg = f"GitHub's wheel of {version} differs from PyPI's"
            raise ValueError(msg)
        moment = _moment(fields.get("published_at"))
        if moment is not None:
            self.moments.remember(self.repository, version, moment)
        return True, moment

    def latest(self, timeout: float) -> Version | None:
        """The version github.com's Latest redirect names, which is never a pre-release; None if it can't tell."""
        try:
            return Version(_github.latest_release_url(self.repository, timeout).rsplit("/", 1)[1].removeprefix("v"))
        except (OSError, ValueError):  # InvalidVersion is a ValueError
            return None
