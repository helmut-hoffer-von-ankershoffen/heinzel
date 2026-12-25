"""Service of the system module."""

__lazy_modules__ = [
    "heinzel.modules.system",
    "heinzel.modules.system._listed_releases",
    "heinzel.modules.system._models",
    "heinzel.modules.system._pypi",
    "heinzel.modules.system._release_pages",
]

import contextlib
import hashlib
import heapq
import importlib.metadata
import json
import logging
import platform
import re
import sys
import urllib.error
import urllib.parse
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import date, datetime
from email.parser import HeaderParser
from functools import cache, partial
from pathlib import Path
from typing import Any, Literal, cast, override
from urllib.parse import urlsplit

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, SecretStr

from heinzel import InfoLet, Kernel, __version__
from heinzel.kernel import Installation, ReleaseCache, ReleaseFacts, WheelRelease
from heinzel.kernel._desktop_app import desktop_app_here
from heinzel.kernel._install_source import installed_from, source_record
from heinzel.kernel._logging import log_event
from heinzel.modules.system import _channel_file, _channel_list, _github, _release_index, _tagged_notes
from heinzel.modules.system._listed_releases import (
    DEFAULT_REPOSITORY,
    RELEASE_WHEELS,
    candidates,
    clean,
    moment_of,
    offered_release,
    published_version,
    settled,
    version_of,
)
from heinzel.modules.system._models import (
    InstalledPlugin,
    ModuleInfo,
    ReleaseCheck,
    ReleaseNotes,
    ReleaseTime,
    SystemInfo,
)
from heinzel.modules.system._pypi import PYPI, fetch
from heinzel.modules.system._release_pages import ReleasePages
from heinzel.modules.system._signed_source import SignedSource
from heinzel.services.install._channels import (
    CANDIDATE_CHANNELS,
    NothingOfferedError,
    label,
)
from heinzel.services.install._passed import MOST_ASKED, Candidate, Marker, newest_passed

RELEASE_TIMEOUT = 5
"""Seconds to wait for the package source, when someone asked, before giving up with a warning."""
_SEGMENT = re.compile(r"[A-Za-z0-9_.-]+")
PAGE_SIZE = 16
"""Releases asked for per page by `hz system changelog --newer`; a power of two (`ReleasePages.read`)."""
MAX_PAGES = 8
"""Pages asked for at most: the newest `PAGE_SIZE * MAX_PAGES` releases, in a bounded number of requests."""
NEWEST = 32
"""Releases the channels choose among when only GitHub's REST API answers, in one request; a power of two."""
MAX_NOTES = 20_000
"""Characters of one release's notes kept at most; longer notes end with a pointer to the release page."""
_TAG = re.compile(r"[A-Za-z0-9._+-]+")


def repository_of(requirement: str | None) -> str:
    """`owner/name` of the GitHub repository Heinzelmännchen was installed from; the default one otherwise."""
    if requirement is None or "git+" not in requirement:
        return DEFAULT_REPOSITORY
    parts = urlsplit(requirement.split("git+", 1)[1].strip())
    path = parts.path.split("@", 1)[0].strip("/").removesuffix(".git").split("/")
    if parts.hostname != "github.com" or len(path) != 2:  # noqa: PLR2004 - owner and name
        return DEFAULT_REPOSITORY
    if not all(_SEGMENT.fullmatch(segment) and segment not in {".", ".."} for segment in path):
        return DEFAULT_REPOSITORY
    return "/".join(path)


def _github_link(url: object) -> str | None:
    """`url` if it links to github.com; anything else in an answer stays out of the terminal."""
    return url if isinstance(url, str) and url.startswith("https://github.com/") else None


MAX_POINTER = 4096
ACCEPTANCE_ASSET = "acceptance.json"
"""The release asset the release train uploads once acceptance has judged the published release."""
_SHA256 = re.compile(r"[0-9a-f]{64}")


class GitHubReleases(SignedSource):
    """The releases of the GitHub repository Heinzelmännchen was installed from: its `ReleaseSource` (ADR 0031).

    The release check (`latest`) never sends a token: unauthenticated GETs with only the `heinzel/<version>`
    User-Agent. `newer_than`, asked for by someone, sends their GitHub token if given one, to api.github.com only.

    For the official repository the channels' newest release comes first from sources without a per-address request
    limit (`_release_index`: PyPI, then github.com's download URL), and the anonymous REST API, 60 requests an hour per
    address, only after them.
    """

    def __init__(
        self, repository: str, channel: str = "stable", cache_dir: Path | None = None, *, signed: bool = True
    ) -> None:
        """Ask the releases of `repository` (`owner/name`); on Beta and Dev the check asks for theirs instead.

        `cache_dir` keeps PyPI's last answer with its ETag and the publication moments learned; None keeps nothing.
        Without `signed` the channel file is not asked: only to prove a version that is installed already.
        """
        self.repository = repository
        self.channel = channel
        self.cache_dir = cache_dir
        self._signed = _channel_file.ChannelFile(repository, cache_dir, None if signed else {})
        self._listing = _channel_list.ChannelList(repository, cache_dir)
        self._index = _release_index.Lookup(repository, RELEASE_WHEELS, cache_dir)

    @property
    def latest_url(self) -> str:
        """Where the latest release is asked for."""
        return f"{_github.GITHUB_API}/repos/{self.repository}/releases/latest"

    def latest(self, timeout: float) -> tuple[str, str | None]:
        """The version of the latest release and its page on github.com; on Beta and Dev the newest that passed.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If the answer is no release (`InvalidVersion` is one), or a marker could not be asked.
            KeyError: If the answer lacks a field.
            TypeError: If the answer is no JSON object.
        """
        if self.channel in CANDIDATE_CHANNELS:  # their newest build or candidate, or Stable once it is newer
            return newest_passed(self, self.channel, timeout).release.version, None
        return self._signed.stable(timeout, partial(self._latest_listed, timeout))

    def _latest_listed(self, timeout: float) -> tuple[str, str | None]:
        try:  # first from github.com's redirect, which costs none of the anonymous REST API's hourly quota
            url = _github.latest_release_url(self.repository, timeout)
            return str(_stable(url.rsplit("/", 1)[1], prerelease=False)), _github_link(url)
        except (OSError, ValueError):
            pass  # whatever is wrong there, the REST API answers or says why not
        answer = _github.get_json(self.latest_url, None, timeout)
        version = _stable(answer["tag_name"], prerelease=_release_index.flagged(answer))
        return str(version), _github_link(answer["html_url"])

    @override
    def latest_version(self, timeout: float) -> str:
        """The version of the latest release, for the release cache."""
        return self.latest(timeout)[0]

    @override
    def release_facts(self, version: str, timeout: float) -> ReleaseFacts:
        """When release `version` was published and the commit its tag names: three unauthenticated GETs at most.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If an answer is too large or not JSON.
            KeyError: If an answer lacks a field.
            TypeError: If an answer is no JSON object.
        """
        base = f"{_github.GITHUB_API}/repos/{self.repository}"
        tag = f"v{version}"
        release = _github.get_json(f"{base}/releases/tags/{tag}", None, timeout)
        published = release.get("published_at")
        ref = _github.get_json(f"{base}/git/ref/tags/{tag}", None, timeout)["object"]
        if ref["type"] == "tag":  # an annotated tag: the commit is behind the tag object
            ref = _github.get_json(f"{base}/git/tags/{ref['sha']}", None, timeout)["object"]
        return ReleaseFacts(
            version=version,
            published_at=datetime.fromisoformat(published) if isinstance(published, str) else None,
            commit=str(ref["sha"]) if ref.get("type") == "commit" else None,
            prerelease=_release_index.flagged(release) or release.get("draft") is not False,
        )

    @override
    def requires_python(self, version: str, timeout: float) -> str | None:
        """The `Requires-Python` PyPI publishes for release `version` (the same wheel the tag builds); one GET.

        Raises:
            OSError: If PyPI can't be reached or answers with an error.
            ValueError: If the answer is too large or not JSON.
        """
        data: object = fetch(f"{PYPI}/pypi/heinzel/{urllib.parse.quote(version)}/json", timeout)
        info = cast("dict[str, object]", data).get("info") if isinstance(data, dict) else None
        value = cast("dict[str, object]", info).get("requires_python") if isinstance(info, dict) else None
        return value if isinstance(value, str) and value.strip() else None

    @override
    def accepted(self, version: str, timeout: float) -> bool:
        """Whether release `version` carries an acceptance marker that says accepted: one asset GET, no API quota.

        A release without the marker (404) is not accepted yet. The marker must name this project and version.

        Raises:
            HTTPError: If GitHub answers with any error but not found (an `OSError`).
            OSError: If GitHub can't be reached.
            ValueError: If the marker is too large or not JSON.
        """
        found = self.marker(version, timeout)
        return found is not None and found.accepted

    @override
    def accepted_wheel(self, version: str, timeout: float) -> str | None:
        """The sha256 of the wheel release `version`'s acceptance marker says was accepted; None if not accepted.

        Dev installs only those bytes (ADR 0114): the marker the release chain writes (schema 1) binds the verdict to
        the wheel's digest. An accepted marker without a valid one answers "", which matches no wheel.

        Raises:
            HTTPError: If GitHub answers with any error but not found (an `OSError`).
            OSError: If GitHub can't be reached.
            ValueError: If the marker is too large or not JSON.
        """
        found = self.marker(version, timeout)
        return None if found is None or not found.accepted else found.sha256

    @override
    def marker(self, version: str, timeout: float) -> Marker | None:
        """What release `version`'s acceptance marker says; None while the release has none.

        One that doesn't clearly accept this project and version is a refusal.

        Raises:
            HTTPError: If GitHub answers with any error but not found (an `OSError`).
            OSError: If GitHub can't be reached.
            ValueError: If the marker is too large or not JSON.
        """
        fields = self._marker(version, timeout)
        if fields is None:
            return None
        accepted = (
            fields.get("project") == "heinzel" and fields.get("version") == version and fields.get("accepted") is True
        )
        wheel = fields.get("wheel_sha256")
        bound = fields.get("schema") == 1 and isinstance(wheel, str) and _SHA256.fullmatch(wheel) is not None
        return Marker(accepted=accepted, sha256=cast("str", wheel) if bound else "")

    def _marker(self, version: str, timeout: float) -> dict[str, object] | None:
        """The fields of release `version`'s acceptance marker; None while the release has none.

        Raises:
            HTTPError: If GitHub answers with any error but not found (an `OSError`).
            ValueError: If the marker is too large or not JSON.
        """
        url = f"https://github.com/{self.repository}/releases/download/v{version}/{ACCEPTANCE_ASSET}"
        try:
            body = _github.read_asset(url, timeout)
        except urllib.error.HTTPError as exc:
            exc.close()  # an HTTPError holds the open response
            if exc.code == 404:  # noqa: PLR2004 - not found: no verdict published yet
                return None
            raise
        if len(body) > MAX_POINTER:
            msg = "the acceptance marker is too large"
            raise ValueError(msg)
        marker: object = json.loads(body)
        return cast("dict[str, object]", marker) if isinstance(marker, dict) else {}

    @override
    def highest_version(self, timeout: float, *, prereleases: bool = False) -> str:
        """The highest version among the newest releases, down to the newest Stable, in SemVer order and not by date.

        GitHub's latest release is the one published last, so a fix for an older line published after a newer release
        would be "latest"; `hz system update` must never move back to it. Without PyPI one unauthenticated GET, and more
        only when an answer is too large or a page holds nothing but builds. Asked anew each time, for a person.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If the answer is too large or not JSON, or names no published release.
            TypeError: If the answer is no list.
        """
        if self._indexed():
            with contextlib.suppress(OSError, ValueError, TypeError):  # the REST API answers or says why not
                return str(self._index.newest(timeout, prereleases=prereleases)[0].version)
        answer = self._listing.read(NEWEST, timeout, asked_now=True)
        versions = [
            version for item in answer if (version := published_version(item, prereleases=prereleases)) is not None
        ]
        if not versions:
            msg = f"{self.repository} has no published release"
            raise ValueError(msg)
        return str(max(versions))

    @override
    def dev_release(self, timeout: float) -> WheelRelease:
        """Dev's release: the highest published one, a build, a candidate or Stable (ADR 0114).

        Once this hz knows a key, only the signed channel file and Stable count (`_channel_file`). Until then, PyPI
        lists the `rcN` candidates and Stable, and only GitHub's list, asked at most every `_channel_list.KEPT`, names
        builds and candidates with a plain number. Dev never falls behind Stable: a stable release is newer than its
        own candidates, and the next candidates are newer than it.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            TypeError: If the answer is no list.
            ValueError: If the answer is too large or not JSON, or the highest release has no wheel with a digest.
        """
        if named := self._named("dev", timeout):
            return named
        indexed = self._newest_indexed(timeout, prereleases=True)
        if indexed is None:
            return self._listed("dev", timeout)  # kept as well: Dev asks every minute, PyPI may be away for hours
        with contextlib.suppress(OSError, ValueError, TypeError):  # PyPI answered; the list is asked again later
            return max(indexed, self._listed("dev", timeout), key=lambda release: Version(release.version))
        return indexed

    @override
    def beta_release(self, timeout: float) -> WheelRelease:
        """Beta's release: the highest accepted candidate with a plain number, or Stable once that is newer.

        Raises:
            OSError: If GitHub can't be reached or answers with an error: Stable's release is never passed off as
                Beta's newest.
            TypeError: If the answer is no list.
            NothingOfferedError: If neither is known.
            ValueError: If the highest release has no wheel with a digest.
        """
        if (named := self._named("beta", timeout)) is not None:
            return named
        indexed = self._newest_indexed(timeout, prereleases=False)
        try:
            listed = self._listed("beta", timeout)
        except NothingOfferedError:
            if indexed is None:
                raise
            return indexed
        return listed if indexed is None else max(indexed, listed, key=lambda release: Version(release.version))

    def _newest_indexed(self, timeout: float, *, prereleases: bool) -> WheelRelease | None:
        """The newest release PyPI and github.com confirm; None when they can't, so GitHub's list has to."""
        if self._indexed():
            with contextlib.suppress(OSError, ValueError, TypeError):
                return self._index.bound(*self._index.newest(timeout, prereleases=prereleases))
        return None

    @override
    def published(self, channel: str, timeout: float) -> Iterator[Candidate]:
        """What `dev_release` and `beta_release` choose among, newest first and whatever its tests said (ADR 0209).

        From the signed channel file it is the one release that names, which passed. Else PyPI and GitHub's kept list
        together, each asked only as far as the caller goes: while one is away the other answers, but on Beta never
        PyPI alone, which would pass Stable's release off as Beta's newest.

        Yields:
            Each release once.

        Raises:
            OSError: If neither can be asked.
            TypeError: If GitHub's answer is no list.
            ValueError: If GitHub's answer is too large or not JSON.
            NothingOfferedError: If both answered and none is for this channel.
        """
        if (named := self._named(channel, timeout)) is not None:
            yield Candidate(named, passed=True)
            return
        listed, problem = list[Candidate](), None
        try:
            listed = candidates(self._listing.read(NEWEST, timeout), channel)
        except (OSError, ValueError, TypeError) as exc:
            if channel != "dev":
                raise
            problem = exc
        known = [c for c in listed[:MOST_ASKED] if version_of(c).is_prerelease]
        # Learned here, their moments cost no request of their own below.
        self._index.moments.learn(self.repository, {c.release.version: c.since for c in known if c.since is not None})
        both = heapq.merge(self._on_index(channel, timeout, problem), listed, key=version_of, reverse=True)
        last: Version | None = None
        latest = cache(partial(self._index.latest, timeout))
        for candidate in both:
            if (version := version_of(candidate)) != last:
                last = version
                yield settled(candidate, latest)
        if last is None:
            raise problem or NothingOfferedError(f"no published release to follow on {label(channel)}")

    def _on_index(self, channel: str, timeout: float, problem: Exception | None) -> Iterator[Candidate]:
        """PyPI's part of `published`; where PyPI or github.com can't be asked it ends, or raises the list's `problem`.

        Yields:
            Each release that github.com shows, newest first.
        """
        if not self._indexed():
            return
        try:
            for release, moment in self._index.walk(timeout, prereleases=channel == "dev", most=MOST_ASKED):
                since = moment or release.uploaded_at
                yield Candidate(self._index.bound(release, moment), not release.version.is_prerelease, since)
        except (OSError, ValueError, TypeError) as exc:
            if problem is not None:  # nobody knows what else there is
                raise problem from exc

    @override
    def named(self, version: str, timeout: float) -> Candidate:
        """Release `version` with its wheel, whatever its tests said; with the signed channel file only what it names.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. a release that is gone.
            TypeError: If the answer is no JSON object.
            ValueError: If there is no such published release with a wheel and a digest.
        """
        if self._signed.read(timeout) is not None:
            return Candidate(self.release_wheel(version, timeout), passed=True)
        if self._indexed():
            with contextlib.suppress(_release_index.IndexUnavailableError, _release_index.NotListedError):
                release, moment = self._index.wheel(version, timeout)
                since = moment or release.uploaded_at
                found = Candidate(self._index.bound(release, moment), not release.version.is_prerelease, since)
                return settled(found, partial(self._index.latest, timeout))
        listed = candidates([self._tagged(version, timeout)], "dev")
        if not listed or version_of(listed[0]) != Version(version) or not listed[0].release.sha256:
            msg = f"GitHub shows no published release {version} with a wheel"
            raise ValueError(msg)
        return settled(listed[0], partial(self._index.latest, timeout))

    @override
    def _listed(
        self, channel: str, timeout: float, keep: Callable[[object], bool] = lambda _item: True
    ) -> WheelRelease:
        """The newest release of `channel` in GitHub's list that `keep` keeps; its publication moment is kept."""
        answer = [item for item in self._listing.read(NEWEST, timeout) if keep(item)]
        release = offered_release(answer, channel, lambda version: self.accepted_wheel(version, timeout))
        if release.published_at is not None:
            self._index.moments.remember(self.repository, release.version, release.published_at)
        return release

    @override
    def release_wheel(self, version: str, timeout: float) -> WheelRelease:
        """Release `version` with its wheel and that wheel's digest, checked as `dev_release` checks them.

        One unauthenticated GET of the release by its tag. A draft (withdrawn) release isn't found, so it raises.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. a release that is gone.
            TypeError: If the answer is no JSON object.
            ValueError: If the answer is too large or not JSON, names another or no published release, or has no
                wheel of the official repository with a digest.
        """
        signed = self._signed.read(timeout)
        if signed is not None and (named := signed.wheel(version, partial(self.accepted_wheel, timeout=timeout))):
            return named
        if signed is not None:  # a final version the file doesn't name is Stable, and only PyPI and Latest say so
            return self._index.bound(*self._index.wheel(version, timeout))
        if self._indexed():
            try:
                return self._index.bound(*self._index.wheel(version, timeout))
            except (_release_index.IndexUnavailableError, _release_index.NotListedError):
                pass  # the REST API answers or says why not
        answer = self._tagged(version, timeout)
        release = offered_release([answer], "dev", lambda asked: self.accepted_wheel(asked, timeout))
        if Version(release.version) != Version(version):
            msg = f"GitHub answered release {release.version} when asked for {version}"
            raise ValueError(msg)
        return release

    def _tagged(self, version: str, timeout: float) -> object:
        """GitHub's answer about the release of `version`, by its tag.

        Raises:
            TypeError: If the answer is no JSON object.
        """
        tag = urllib.parse.quote(f"v{version}", safe="")
        url = f"{_github.GITHUB_API}/repos/{self.repository}/releases/tags/{tag}"
        answer: object = _github.get_json(url, None, timeout)
        if not isinstance(answer, dict):
            msg = "the answer is no release"
            raise TypeError(msg)
        return cast("object", answer)

    def _indexed(self) -> bool:
        """Whether PyPI's `heinzel` is this repository's: only the official repository publishes there."""
        return self.repository == DEFAULT_REPOSITORY

    def newer_than(self, version: str, timeout: float, token: SecretStr | None = None) -> list[ReleaseNotes]:
        """The notes of the releases newer than `version` that this channel offers, newest first, cleaned and cut.

        The official repository's come from the release tags (`_tagged_notes`), where no request is counted; else from
        the REST API, `MAX_PAGES` pages at most and final releases only, where `token` raises the limit.

        Raises:
            OSError: If GitHub can't be reached or answers with an error, e.g. when rate-limited.
            ValueError: If an answer is too large or not JSON.
            TypeError: If an answer is no list.
        """
        installed, found = Version(version), dict[Version, ReleaseNotes]()
        if self._indexed() and (listed := _tagged_notes.newer(self, installed, timeout, _shaped)) is not None:
            return listed
        pages = ReleasePages(self.repository, timeout, token)
        for page in range(1, MAX_PAGES + 1):
            items = pages.read(page, PAGE_SIZE)
            reached = False
            for notes in filter(None, (_release_notes(item, self.repository) for item in items)):
                if Version(notes.version) > installed:
                    found.setdefault(Version(notes.version), notes)
                else:
                    reached = True
            if reached or len(items) < PAGE_SIZE:
                break
        return [found[key] for key in sorted(found, reverse=True)]


def _stable(tag: object, *, prerelease: bool) -> Version:
    """The final version a stable installation may take from a Latest answer.

    Belt and braces: Latest is never a pre-release, but if GitHub ever names one (a release candidate marked Latest
    by mistake, a build's tag), stable refuses it by its tag, and by GitHub's own flag when the answer has one.

    Raises:
        ValueError: The tag is no version (`InvalidVersion`), or a pre-release, dev, or flagged pre-release one.
    """
    version = Version(str(tag).removeprefix("v"))
    if prerelease or version.is_prerelease or version.is_devrelease:
        msg = f"the latest release {version} is a pre-release; the stable channel takes final releases only"
        raise ValueError(msg)
    return version


def _release_page(url: object, repository: str) -> str | None:
    """`url` if it is a release page of `repository` on github.com, character by character; None otherwise."""
    prefix = f"https://github.com/{repository}/releases/tag/"
    if not isinstance(url, str) or not url.isascii():
        return None
    if url.lower().startswith(prefix.lower()) and _TAG.fullmatch(url[len(prefix) :]):
        return url
    return None


def _shaped(notes: str, url: str | None) -> str:
    """`notes` cleaned and, past `MAX_NOTES` characters, cut: a code block left open closed, a pointer to all of it."""
    if len(notes := clean(notes).strip()) <= MAX_NOTES:
        return notes
    cut = notes[:MAX_NOTES].rstrip()
    if cut.count("```") % 2:
        cut += "\n```"
    return f"{cut}\n\n... (cut short; read all of it on {url or 'the release page'})"


def _release_notes(item: object, repository: str) -> ReleaseNotes | None:
    """A published release from GitHub's answer; None for drafts, pre-releases and anything that is no release."""
    if not isinstance(item, dict):
        return None
    release = cast("dict[str, object]", item)
    if release.get("draft") or release.get("prerelease"):
        return None
    try:
        version = Version(clean(str(release.get("tag_name", ""))).removeprefix("v"))
    except InvalidVersion:
        return None
    if version.is_prerelease:
        return None
    published = release.get("published_at")
    try:
        day = date.fromisoformat(published[:10]) if isinstance(published, str) else None
    except ValueError:
        day = None
    url = _release_page(release.get("html_url"), repository)
    body = release.get("body")
    notes = _shaped(body, url) if isinstance(body, str) else ""
    return ReleaseNotes(version=str(version), date=day, published_at=moment_of(published), notes=notes, url=url)


CHANGELOG_HEADING = r"(?m)^## \[{version}\][^\n]*? - (\d{{4}}-\d\d-\d\d)(?: \d\d:\d\d UTC)?[ \t]*$"


def changelog_release_time(changelog: str, version: str) -> ReleaseTime:
    """The date recorded in the header of `version`'s changelog section."""
    match = re.search(CHANGELOG_HEADING.format(version=re.escape(version)), changelog)
    if not match:
        return ReleaseTime(version=version, published_at=None, day=None, source=None)
    return ReleaseTime(version=version, published_at=None, day=date.fromisoformat(match[1]), source="changelog")


def release_time(
    installation: Installation, cache_dir: Path, version: str, changelog: str, token: SecretStr | None = None
) -> ReleaseTime:
    """The cached GitHub publication time or the date recorded in the changelog."""
    repository = installed_releases(installation).repository
    identity = hashlib.sha256(repository.encode("utf-8")).hexdigest()
    cached = cache_dir / f"release-time-{identity}-{version}.json"
    try:
        moment = moment_of(json.loads(cached.read_text(encoding="utf-8")).get("published_at"))
    except (OSError, ValueError, AttributeError):
        moment = None
    if moment is None:
        try:
            answer = _github.get_json(
                f"{_github.GITHUB_API}/repos/{repository}/releases/tags/v{version}", token, RELEASE_TIMEOUT
            )
            moment = (
                moment_of(cast("dict[str, object]", answer).get("published_at")) if isinstance(answer, dict) else None
            )
        except (OSError, ValueError, TypeError):
            moment = None
        if moment is not None:
            with contextlib.suppress(OSError):
                cache_dir.mkdir(parents=True, exist_ok=True)
                cached.write_text(json.dumps({"published_at": moment.isoformat()}), encoding="utf-8")
    if moment is not None:
        return ReleaseTime(version=version, published_at=moment, day=moment.date(), source="github")
    return changelog_release_time(changelog, version)


def github_releases(installation: Installation, kernel: Kernel) -> GitHubReleases:
    """The releases of the repository in the uv tool receipt, or of the default repository, on the chosen channel."""
    settings = kernel.fresh_settings()  # the channel is saved without a restart
    return installed_releases(installation, settings.update_channel, settings.cache_dir)


def installed_releases(
    installation: Installation, channel: str = "stable", cache_dir: Path | None = None
) -> GitHubReleases:
    """The releases of the repository in the uv tool receipt, or of the default repository."""
    requirements = installation.requirements()
    return GitHubReleases(repository_of(requirements[0] if requirements else None), channel, cache_dir)


def _installed_on(distribution: importlib.metadata.Distribution | str) -> datetime | None:
    """The moment a distribution was installed here: the change time of its METADATA file; None if it can't be read."""
    try:
        dist = importlib.metadata.distribution(distribution) if isinstance(distribution, str) else distribution
        metadata = next((file for file in dist.files or [] if file.name == "METADATA"), None)
        if metadata is None:
            return None
        return datetime.fromtimestamp(Path(str(dist.locate_file(metadata))).stat().st_mtime).astimezone()
    except (importlib.metadata.PackageNotFoundError, OSError, ValueError):
        return None


def _source_of(distribution: importlib.metadata.Distribution | str) -> Literal["PyPI", "git", "path"]:
    """Where a distribution was installed from, per its `direct_url.json` (PEP 610); no such file means an index."""
    try:
        if isinstance(distribution, str):
            distribution = importlib.metadata.distribution(distribution)
        text = source_record(distribution) or "{}"
        parsed: object = json.loads(text)
    except (importlib.metadata.PackageNotFoundError, ValueError):
        return "PyPI"
    if not isinstance(parsed, dict):
        return "PyPI"
    direct = cast("dict[str, Any]", parsed)
    if "vcs_info" in direct:
        return "git"
    return "path" if "dir_info" in direct or str(direct.get("url", "")).startswith("file:") else "PyPI"


logger = logging.getLogger(__name__)


def _name(distribution: importlib.metadata.Distribution) -> str | None:
    """The name its metadata gives, without parsing the long description after the headers."""
    headers = (distribution.read_text("METADATA") or "").partition("\n\n")[0]
    return HeaderParser().parsestr(headers).get("Name") or distribution.metadata.get("Name")


def _installed_distributions() -> dict[str, importlib.metadata.Distribution]:
    """Every installed distribution by canonical name; of two with one name, the one an import would find."""
    found: dict[str, importlib.metadata.Distribution] = {}
    for distribution in importlib.metadata.distributions():
        if name := _name(distribution):
            found.setdefault(canonicalize_name(name), distribution)
    return found


class SystemService:
    """Reports on the Heinzelmännchen installation."""

    def __init__(self, kernel: Kernel) -> None:
        """Create the service; the kernel is injected."""
        self._kernel = kernel

    def modules(self, installed: dict[str, importlib.metadata.Distribution] | None = None) -> list[ModuleInfo]:
        """Every registered module with the lets it advertises; `installed` is a listing the caller already has."""
        infos: list[ModuleInfo] = []
        for record in self._kernel.modules:
            lets: dict[str, list[str]] = defaultdict(list)
            for let in record.module.lets:
                lets[type(let).__name__].append(let.name)
            source = None
            if not record.origin.builtin:
                if installed is None:  # one search for all: a lookup per module grows with modules times packages
                    installed = _installed_distributions()
                source = installed_from(installed.get(canonicalize_name(record.origin.distribution)))
            infos.append(
                ModuleInfo(
                    qualname=record.qualname,
                    summary=record.module.summary,
                    distribution=record.origin.distribution,
                    version=record.origin.version,
                    builtin=record.origin.builtin,
                    repository=record.origin.url,
                    installed_from=source,
                    lets=dict(lets),
                )
            )
        return infos

    def _plugins(self, installed: dict[str, importlib.metadata.Distribution]) -> list[InstalledPlugin]:
        """One entry per installed plugin distribution (a distribution may ship several modules), by name."""
        found: dict[str, InstalledPlugin] = {}
        for record in self._kernel.modules:
            origin = record.origin
            if not origin.builtin and origin.distribution not in found:
                here = installed.get(canonicalize_name(origin.distribution), origin.distribution)
                found[origin.distribution] = InstalledPlugin(
                    name=origin.distribution,
                    version=origin.version,
                    source=_source_of(here),
                    repository=origin.url,
                    installed_from=installed_from(here),
                    installed=_installed_on(here),
                )
        return sorted(found.values(), key=lambda plugin: plugin.name)

    def info(self) -> SystemInfo:
        """Versions, interpreter, settings, modules and the sections modules contribute."""
        # Without plugins only hz itself is looked up, by name.
        external = any(not record.origin.builtin for record in self._kernel.modules)
        installed = _installed_distributions() if external else {}
        modules = self.modules(installed)
        plugins = self._plugins(installed)
        log_event(logger, "system.info.read", outcome="ok", modules=len(modules), plugins=len(plugins))
        return SystemInfo(
            version=__version__,
            repository=next((r.origin.url for r in self._kernel.modules if r.origin.builtin), None),
            python_version=platform.python_version(),
            python_executable=sys.executable,
            platform=platform.platform(),
            installed=_installed_on(installed.get("heinzel", "heinzel")),
            installation="uv tool" if (Path(sys.prefix) / "uv-receipt.toml").is_file() else "environment",
            settings=self._kernel.settings.model_dump(mode="json"),
            modules=modules,
            plugins=plugins,
            plugin_errors=dict(self._kernel.errors),
            sections={
                record.qualname: section
                for record, let in self._kernel.lets(InfoLet)
                if (section := self._section(let)) not in ({}, [], None)  # nothing to say, no empty heading
            },
            latest_release=ReleaseCache(self._kernel.settings.cache_dir).latest,
            desktop_app=desktop_app_here(),
        )

    def release(self, requirement: str | None) -> ReleaseCheck:
        """Ask the package source for the latest release and cache it; offline or rate-limited is a warning.

        On Beta and Dev the newest that passed its tests there, else Stable's (`GitHubReleases.latest`).
        Never sends a token (ADR 0031): one unauthenticated GET with the `heinzel/<version>` User-Agent.

        Args:
            requirement: The requirement Heinzelmännchen was installed from, as in the uv tool receipt.
        """
        settings = self._kernel.settings
        channel = settings.update_channel if settings.update_channel in CANDIDATE_CHANNELS else "stable"
        releases = GitHubReleases(repository_of(requirement), channel, settings.cache_dir)
        source, cache = releases.latest_url, ReleaseCache(settings.cache_dir)
        try:
            latest, url = releases.latest(RELEASE_TIMEOUT)
        # Isolation boundary: an unreachable, rate-limited or odd package source is a warning, never a crash.
        except (OSError, ValueError, KeyError, TypeError) as exc:  # InvalidVersion is a ValueError
            # An HTTPError reads best whole (it carries the status, e.g. 403 when rate-limited); others by reason.
            reason: object = exc
            if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError):
                reason = exc.reason
            cache.stamp(error=str(reason), channel=channel)  # the hourly check waits too: asking again gains nothing
            warning = f"Could not ask {source} for the latest release ({reason})."
            return ReleaseCheck(
                current=__version__, latest=None, update_available=False, url=None, source=source, warnings=[warning]
            )
        cache.remember(latest, channel=channel)
        return ReleaseCheck(
            current=__version__,
            latest=latest,
            update_available=Version(latest) > Version(__version__),
            url=url,
            source=source,
            warnings=[],
        )

    def _section(self, let: InfoLet) -> Any:  # noqa: ANN401 - sections are free-form JSON
        try:
            section = self._kernel.call(let.provider)
        except Exception as exc:  # noqa: BLE001 - a broken module must not break `hz system info`
            return {"error": f"{type(exc).__name__}: {exc}"}
        return section.model_dump(mode="json") if isinstance(section, BaseModel) else section
