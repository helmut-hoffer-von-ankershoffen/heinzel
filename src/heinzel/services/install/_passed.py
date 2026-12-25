"""What a channel offers: the newest release that passed its tests, and what was left out for it (ADR 0209).

One function, `newest_passed`, for the plan and its token, the update, `hz system channel` and the release cache, so
none of them names a version another one refuses. A release's tests have three answers:

- passed: its acceptance marker says so, for exactly the wheel the release publishes. GitHub's Latest needs none: a
  release becomes Latest only after its tests. A final one that isn't Latest is asked like any other.
- failed: the marker says so, or names another wheel; so does no marker long after publication: nobody could test it.
- still being tested: no marker yet, and the release is younger than `TESTING`.

No answer about a marker is none of these: then nothing is offered. Stable offers Latest and nothing else; `beside`
only names the newer final ones it leaves out. Automatic updates keep their own path
(`updater._schedule_early`), which holds a release for the same marker and says why in its own words.

Nothing here moves an installation: whoever asks compares with the version it has, and never goes back.
"""

import contextlib
import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from packaging.version import InvalidVersion, Version

from heinzel.services.install._channels import NothingOfferedError, channel_release, label, shown_version

TESTING = timedelta(minutes=45)
"""How long a published release without a marker counts as being tested; the tests take up to half an hour."""
MOST_ASKED = 8
"""Markers asked at most for one answer; after so many releases in a row that did not pass, only Stable counts."""

type Why = Literal["failed", "testing", "untested", "unknown"]
"""Why a release is left out; `unknown`: it has no marker and nobody says when it was published."""

_LEFT_OUT: dict[Why, str] = {
    "failed": "{} did not pass its tests, so it is left out.",
    "testing": "{} is still being tested, it can come in about half an hour.",
    "untested": "Nobody could test {}, so it is left out.",
    "unknown": "{} has no test result yet, so it is left out.",
}
_DOUBT: dict[Why, str] = {
    "failed": "{} did not pass its tests.",
    "testing": "{} is still being tested.",
    "untested": "Nobody could test {}.",
    "unknown": "{} has no test result yet.",
}
_INSTALLED: dict[Why, str] = {
    "failed": "hz {}, which you have, did not pass its tests; the next one that passes replaces it.",
    "testing": "hz {}, which you have, is still being tested.",
    "untested": "Nobody could test hz {}, which you have; the next one that passes replaces it.",
    "unknown": "hz {}, which you have, has no test result yet.",
}


class Release(Protocol):
    """What is read of a `WheelRelease`."""

    @property
    def version(self) -> str: ...
    @property
    def wheel(self) -> str: ...
    @property
    def sha256(self) -> str: ...
    @property
    def published_at(self) -> datetime | None: ...


@dataclass(frozen=True, slots=True)
class Candidate:
    """A published release before its tests are asked for."""

    release: Release
    passed: bool = False
    """Whether it needs no marker: it is GitHub's Latest, or the signed channel file names it."""
    since: datetime | None = None
    """When it was published, else when its wheel reached the package index; None when neither is known."""


@dataclass(frozen=True, slots=True)
class Marker:
    """What a release's acceptance marker says."""

    accepted: bool
    sha256: str = ""
    """The digest of the wheel that was tested; empty when the marker names none."""


class _Candidate(Protocol):
    """What is read of a `Candidate`."""

    @property
    def release(self) -> Release: ...
    @property
    def passed(self) -> bool: ...
    @property
    def since(self) -> datetime | None: ...


class _Marker(Protocol):
    """What is read of a `Marker`."""

    @property
    def accepted(self) -> bool: ...
    @property
    def sha256(self) -> str: ...


class Source(Protocol):
    """What `newest_passed` asks a release source; `heinzel.ports.ReleaseSource` is one."""

    def published(self, channel: str, timeout: float) -> Iterator[_Candidate]:
        """What is published for `channel`, newest first, whatever its tests said."""
        ...

    def marker(self, version: str, timeout: float) -> _Marker | None:
        """Release `version`'s acceptance marker; None while it has none."""
        ...


class _Walked(Protocol):
    def beta_release(self, timeout: float) -> Release: ...
    def dev_release(self, timeout: float) -> Release: ...
    def older_release(self, channel: str, below: str, until: datetime, timeout: float) -> Release | None: ...


class NoVerdictError(ValueError):
    """Whether a release passed its tests could not be asked, so nothing newer is offered."""

    def __init__(self, version: str) -> None:
        """Name `version` in a sentence a person can read, without its full stop."""
        super().__init__(f"hz couldn't ask whether {shown_version(version)} passed its tests")


@dataclass(frozen=True, slots=True)
class LeftOut:
    """A release that is not offered, and why."""

    version: str
    why: Why

    @property
    def line(self) -> str:
        """That it is left out, in one sentence."""
        return _LEFT_OUT[self.why].format(shown_version(self.version))

    @property
    def doubt(self) -> str:
        """What its tests said, for someone who asks for exactly this version."""
        return _DOUBT[self.why].format(shown_version(self.version))


@dataclass(frozen=True, slots=True)
class Choice:
    """The release a channel offers, and the newer ones left out for it, newest first."""

    release: Release
    left_out: tuple[LeftOut, ...] = ()
    passed: bool = True
    """False when its tests could not be asked and need not be, because it is no newer than the installed version."""

    def said(self, current: str) -> str | None:
        """What someone with hz `current` should know: the newest one left out, and whether theirs did not pass.

        Nothing about releases older than theirs, for hz never goes back.
        """
        newer = next((item.line for item in self.left_out if _newer(item.version, current)), None)
        theirs = next(
            (_INSTALLED[item.why].format(shown_version(current)) for item in self.left_out if item.version == current),
            None,
        )
        return "\n".join(line for line in (newer, theirs) if line is not None) or None


@dataclass(frozen=True, slots=True)
class Named:
    """A published release that a person on Dev asked for by its number (`hz system update VERSION`)."""

    release: Release
    doubt: str | None = None
    """Why hz does not offer it by itself, in one sentence; None when it passed its tests."""


def verdict(candidate: _Candidate, marker: _Marker | None, now: datetime | None = None) -> LeftOut | None:
    """Why `candidate` is not offered, by what its `marker` says at `now`; None when it passed its tests."""
    version, digest = candidate.release.version, candidate.release.sha256
    if candidate.passed:
        return None
    if marker is not None:
        return None if marker.accepted and digest and marker.sha256 == digest else LeftOut(version, "failed")
    if candidate.since is None:
        return LeftOut(version, "unknown")
    age = (now or datetime.now(UTC)) - candidate.since
    return LeftOut(version, "testing" if age < TESTING else "untested")


def newest_passed(
    source: Source, channel: str, timeout: float, *, current: str | None = None, now: datetime | None = None
) -> Choice:
    """The newest release on `channel` (Beta or Dev) that passed its tests, with what was left out and why.

    With `current`, the installed version, no answer is needed about that one or an older one: neither would be
    installed, so it is answered as it is.

    Raises:
        NoVerdictError: If a newer release's marker could not be asked: nothing is offered then, not even an older one.
        NothingOfferedError: If nothing published passed.
    """
    left: list[LeftOut] = []
    for candidate in source.published(channel, timeout):
        version = candidate.release.version
        if candidate.passed:
            return Choice(candidate.release, tuple(left))
        if len(left) >= MOST_ASKED:
            continue
        try:
            marker = source.marker(version, timeout)
        except (OSError, ValueError, TypeError) as exc:
            if current is not None and not _newer(version, current):
                return Choice(candidate.release, tuple(left), passed=False)
            raise NoVerdictError(version) from exc
        if (out := verdict(candidate, marker, now)) is None:
            return Choice(candidate.release, tuple(left))
        left.append(out)
    first = f"{left[0].doubt.removesuffix('.')}; " if left else ""
    msg = f"{first}nothing on {label(channel)} passed its tests"
    raise NothingOfferedError(msg)


def beside(source: Source, latest: Release, timeout: float, now: datetime | None = None) -> Choice:
    """Stable's release, GitHub's `latest`, with the newer final ones whose tests still run or failed, and why.

    Those are asked for only to be named: Stable offers `latest` whatever comes out. So one that can't be asked is not
    named, nor is one that passed, which becomes Latest in a moment.
    """
    left: list[LeftOut] = []
    with contextlib.suppress(OSError, ValueError, TypeError):
        for candidate in itertools.islice(source.published("stable", timeout), MOST_ASKED):
            version = candidate.release.version
            if candidate.passed or not _newer(version, latest.version):
                break
            if Version(version).is_prerelease:
                continue
            if (out := verdict(candidate, source.marker(version, timeout), now)) is not None:
                left.append(out)
    return Choice(latest, tuple(left))


def walked(source: _Walked, channel: str, timeout: float) -> Iterator[Candidate]:
    """What is published, for a source that only answers the newest release and the one below another.

    Yields:
        Each release, newest first, `MOST_ASKED` at most.
    """
    release: Release | None = channel_release(source, channel, timeout)
    for _ in itertools.repeat(None, MOST_ASKED):
        if release is None:
            return
        yield Candidate(release, since=release.published_at)
        release = source.older_release(channel, release.version, datetime.now(UTC), timeout)


def _newer(version: str, current: str) -> bool:
    """Whether `version` is newer than the installed `current`; a local build without a version counts as older."""
    try:
        installed = Version(current)
    except InvalidVersion:
        return True
    return Version(version) > installed


__all__ = [
    "MOST_ASKED",
    "TESTING",
    "Candidate",
    "Choice",
    "LeftOut",
    "Marker",
    "Named",
    "NoVerdictError",
    "beside",
    "newest_passed",
    "verdict",
    "walked",
]
