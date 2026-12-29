"""The latest release of Heinzelmännchen as last seen, cached so that no command waits for the network (ADR 0031).

Whoever asks the package source (`hz system release`, the CLI's hourly background check, later a daemon job)
remembers the answer here; heads read it to tell people that a newer release exists. The kernel knows neither the
package source, which a module provides as a `ReleaseSource`, nor how heads present it.
"""

import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from heinzel.services.install._channels import CANDIDATE_CHANNELS, takes
from heinzel.services.install._passed import Candidate, Marker, newest_passed, walked

CACHE_FILENAME = "release.json"
_PUBLISHED_MODULE = "heinzel.kernel.install._release"


@dataclass(frozen=True)
class WheelRelease:
    """A release as Dev and Beta install it (ADR 0114): its own wheel, bound by its digest."""

    __module__ = _PUBLISHED_MODULE

    version: str
    wheel: str
    sha256: str
    published_at: datetime | None = None
    """When GitHub published the release; None when it can't tell: too new for automatic updates that wait any hours."""


@dataclass(frozen=True)
class ReleaseFacts:
    """What automatic updates check about a release before installing it (ADR 0116)."""

    __module__ = _PUBLISHED_MODULE

    version: str
    published_at: datetime | None
    """When it was published; None when the source can't tell, which counts as too new."""
    commit: str | None = None
    """The commit its tag names, recorded when it is announced and checked once it is installed."""
    prerelease: bool = False


@dataclass(frozen=True)
class PluginRelease:
    """A newer stable, unyanked release of a plugin, with when it was uploaded (ADR 0116)."""

    __module__ = _PUBLISHED_MODULE

    version: str
    uploaded_at: datetime | None
    """When its last file was uploaded; None when the index can't tell, which counts as too new."""
    commit: str | None = None
    """For a plugin pinned to a GitHub commit: the commit its release tag named when it was asked (ADR 0137)."""
    attested_until: datetime | None = None
    """For a first-party index release that installs at once (Dev): the upload time of the last file the check
    verified against its GitHub Release. The install resolves nothing uploaded later, so a file added to the version
    after the check is never installed. The name is historical: no build attestation is asked since 18 Dec."""


@dataclass(frozen=True)
class PluginNews:
    """What automatic updates may announce for plugins at one check (ADR 0116, ADR 0137)."""

    __module__ = _PUBLISHED_MODULE

    releases: dict[str, PluginRelease]
    """Each plugin that may move, mapped to its release; a plugin's dependencies among them come before it."""
    held: list[str] = field(default_factory=list[str])
    """One plain line per plugin release held back: still too new for the age gate, or another plugin can't move."""
    followed: list[str] = field(default_factory=list[str])
    """Plugins pinned to a GitHub commit whose repository tags their releases: no longer updated by hand."""
    withdrawn: list[str] = field(default_factory=list[str])
    """Plugins in `releases` whose installed version is no longer published: yanked, or its release is gone."""
    bare: list[str] = field(default_factory=list[str])
    """Plugins pinned to a full commit whose repository was read and tags no release of them."""
    unread: dict[str, str] = field(default_factory=dict[str, str])
    """Plugins pinned to a commit whose repository this check could not read, each with why."""


class ReleaseSource:
    """Where the latest release of Heinzelmännchen comes from; the system module provides a subclass (ADR 0031).

    A base class rather than a protocol, so that the kernel can inject it by type like any other service.
    """

    __module__ = _PUBLISHED_MODULE

    def dev_release(self, timeout: float) -> WheelRelease:
        """The newest Dev release; asked only after someone chose Dev.

        Raises:
            NotImplementedError: Always; subclasses ask their package source.
        """
        raise NotImplementedError

    def beta_release(self, timeout: float) -> WheelRelease:
        """The newest release on Beta: an accepted candidate, or Stable; asked only after someone chose Beta.

        Raises:
            NotImplementedError: Always; subclasses ask their package source.
        """
        raise NotImplementedError

    def older_release(self, channel: str, below: str, until: datetime, timeout: float) -> WheelRelease | None:
        """The newest release on Beta or Dev below version `below` that was published by `until`; None without one.

        Asked when the newest one has to wait, so that releases in quick succession never keep hz where it is.
        """
        del channel, below, until, timeout
        return None

    def published(self, channel: str, timeout: float) -> Iterator[Candidate]:
        """What is published for Beta or Dev, newest first, whatever its tests said; `newest_passed` chooses (ADR 0209).

        This base class goes down from the newest release with `older_release`.
        """
        return walked(self, channel, timeout)

    def named(self, version: str, timeout: float) -> Candidate:
        """Release `version`, asked for by its number and whatever its tests said (`hz system update VERSION`).

        May raise anything when there is no such published release, or when it can't tell.
        """
        release = self.release_wheel(version, timeout)
        return Candidate(release, since=release.published_at)

    def release_wheel(self, version: str, timeout: float) -> WheelRelease:
        """Release `version` as Dev and Beta install it: its wheel bound by its digest, asked again now.

        Automatic updates there ask this before they install the release they announced, so a wheel whose digest
        changed, or a release withdrawn since, is never installed.

        Raises:
            NotImplementedError: Always; subclasses ask their package source and raise anything when it can't tell.
        """
        raise NotImplementedError

    def latest_version(self, timeout: float) -> str:
        """The version of the latest release, waiting at most `timeout` seconds per network operation.

        Raises:
            NotImplementedError: Always; subclasses ask their package source and raise anything when it can't tell,
                which `ReleaseCache.refresh` records as a failure.
        """
        raise NotImplementedError

    def release_facts(self, version: str, timeout: float) -> ReleaseFacts:
        """When release `version` was published and which commit its tag names, for automatic updates.

        Raises:
            NotImplementedError: Always; subclasses ask their package source and raise anything when it can't tell.
        """
        raise NotImplementedError

    def requires_python(self, version: str, timeout: float) -> str | None:
        """The `Requires-Python` of release `version`, so an update can move onto a newer interpreter it needs.

        None when the source can't tell; the update then stays on the interpreter the tool runs on.
        """
        del version, timeout
        return None

    def accepted(self, version: str, timeout: float) -> bool:
        """Whether release `version` passed its acceptance run, which automatic updates require (ADR 0116).

        The release train publishes the verdict with the release once acceptance has judged the published wheel; a
        release without one, or with one that says not accepted, is held. This base class can't tell, so none is.
        On Stable `hz system update` never asks: what is Stable passed. On Beta and Dev it asks `marker` (ADR 0209).
        """
        del version, timeout
        return False

    def accepted_wheel(self, version: str, timeout: float) -> str | None:
        """The sha256 of the wheel release `version`'s acceptance marker accepted; None when it is not accepted.

        Dev and Beta install a release by themselves only when this equals the digest of the wheel they install
        (ADR 0114). This base class can't tell, so none is accepted.
        """
        del version, timeout
        return None

    def marker(self, version: str, timeout: float) -> Marker | None:
        """What release `version`'s acceptance marker says, a refusal included; None while it has none (ADR 0209).

        May raise anything when it can't be asked. This base class knows an acceptance, never a refusal.
        """
        wheel = self.accepted_wheel(version, timeout)
        return None if wheel is None else Marker(accepted=True, sha256=wheel)

    def named_plugins(self, timeout: float) -> dict[str, tuple[str, str]]:
        """The newest version and wheel digest of plugins the release side vouches for; empty when it says nothing."""
        del timeout
        return {}

    def signed_app(self, version: str, flavor: str, timeout: float) -> tuple[str, str, int] | None:
        """The name, sha256 and size of a release's Mac app the release side vouches for; None when it says nothing."""
        del version, flavor, timeout
        return None

    def stable_version(self, timeout: float) -> str:
        """The version `hz system update` takes on Stable, whatever channel is followed (ADR 0209).

        GitHub's Latest, where the source knows it: a final release is published before its tests ran and becomes
        Latest once it passed. This base class doesn't, so its highest version counts. May raise anything when the
        source can't tell; then nothing is updated.
        """
        return self.highest_version(timeout, prereleases=False)

    def highest_version(self, timeout: float, *, prereleases: bool = False) -> str:
        """The highest version among the published releases in SemVer order, whatever its tests said.

        Drafts never count; pre-releases only with `prereleases`. Waits at most `timeout` seconds per network
        operation.

        Raises:
            NotImplementedError: Always; subclasses ask their package source and raise anything when it can't tell.
        """
        raise NotImplementedError


class PluginReleases:
    """Newer releases of installed plugins; the system module provides a subclass (ADR 0116).

    A base class rather than a protocol, so that the kernel can inject it by type like `ReleaseSource`.
    """

    __module__ = _PUBLISHED_MODULE

    def newer(self, timeout: float) -> dict[str, str]:
        """Each installed plugin with a newer stable release, by distribution name, mapped to that version.

        Plugins whose source can't say (a git branch, a local folder) are left out. Waits at most `timeout` seconds
        per network operation and may raise anything when the source can't be asked.
        """
        del timeout
        return {}

    def release(self, name: str, version: str, timeout: float) -> PluginRelease | None:
        """Release `version` of distribution `name` on the package index with its last upload time (hz's own too).

        None when the index has no such unyanked release, which counts as too new; this base class never has one.
        """
        del name, version, timeout
        return None

    def releases(self, name: str, timeout: float) -> list[PluginRelease]:
        """Every stable, unyanked release of distribution `name` on the package index with its last upload time.

        Automatic updates read hz's own to fall back to an older release once the newest is too new; this base class
        knows none.
        """
        del name, timeout
        return []

    def newer_releases(self, timeout: float) -> dict[str, PluginRelease]:
        """Like `newer`, with when each release was uploaded; this base class can't tell, so none counts as old."""
        return {name: PluginRelease(version, None) for name, version in self.newer(timeout).items()}

    def announceable(self, timeout: float, old_enough: Callable[[PluginRelease], bool]) -> PluginNews:
        """The newer releases that are `old_enough`; this base class knows nothing of what plugins need of others.

        When `old_enough` also has `waiting(name, release)` (automatic updates' age gate), each release still too new
        gets its held line, naming when it is accepted.
        """
        found = self.newer_releases(timeout)
        too_new: Callable[[str, PluginRelease], str | None] | None = getattr(old_enough, "waiting", None)
        held = [] if too_new is None else [line for n, r in found.items() if (line := too_new(n, r)) is not None]
        return PluginNews({name: r for name, r in found.items() if old_enough(r)}, held)

    def tag_commit(self, name: str, version: str, timeout: float) -> str | None:
        """The commit the release tag of `version` of plugin `name` names now; None when there is no such tag."""
        del name, version, timeout
        return None

    def released_until(self, name: str, version: str, timeout: float) -> datetime | None:
        """When a first-party PyPI release's last file was uploaded, while they are its GitHub Release's; else None.

        This base knows no Release, so it answers None: an at-once plugin then waits.
        """
        del name, version, timeout
        return None


def _asked(channel: str) -> str:
    """Whose newest release the hints of someone on `channel` name: its own on Beta and Dev, else Stable's."""
    return channel if channel in CANDIDATE_CHANNELS else "stable"


@dataclass(frozen=True, slots=True)
class ReleaseCache:
    """The latest release last seen, in the cache directory (setting `cache_dir`); losing it only loses the hint."""

    __module__ = _PUBLISHED_MODULE

    cache_dir: Path

    @property
    def path(self) -> Path:
        """The cache file."""
        return self.cache_dir / CACHE_FILENAME

    @property
    def latest(self) -> str | None:
        """Version of the latest release last seen; None if nothing valid is cached."""
        latest = self._read().get("latest")
        if not isinstance(latest, str):
            return None
        try:
            return str(Version(latest))
        except InvalidVersion:
            return None

    @property
    def channel(self) -> str:
        """The channel `latest` was asked for."""
        channel = self._read().get("channel")
        return channel if isinstance(channel, str) else "stable"

    @property
    def checked_at(self) -> datetime | None:
        """When the package source was last asked; None if unknown."""
        checked_at = self._read().get("checked_at")
        try:
            return datetime.fromisoformat(checked_at) if isinstance(checked_at, str) else None
        except ValueError:
            return None

    @property
    def error(self) -> str | None:
        """Why the package source couldn't be asked last time; None if it answered or was never asked."""
        error = self._read().get("error")
        return error if isinstance(error, str) else None

    @property
    def ok_at(self) -> datetime | None:
        """When the package source last answered; None if it never did (or only an older cache file exists)."""
        data = self._read()
        value = data.get("ok_at") or (data.get("checked_at") if "error" not in data else None)
        try:
            return datetime.fromisoformat(value) if isinstance(value, str) else None
        except ValueError:
            return None

    def is_fresh(self, max_age: timedelta, now: datetime | None = None, channel: str | None = None) -> bool:
        """Whether the package source was asked, successfully or not, less than `max_age` ago, and for `channel`.

        After a change of the channel the old one's answer is not fresh, so the hints soon name what the new one has.
        A time in the future (the clock went back) is not fresh, so a wrong clock can't stop the checks for good.
        """
        if channel is not None and self._read().get("asked", "stable") != _asked(channel):
            return False
        checked_at, now = self.checked_at, now or datetime.now(UTC)
        return checked_at is not None and now - max_age < checked_at <= now

    def newer_than(self, current: str, channel: str = "stable") -> str | None:
        """The latest release last seen if it is newer than `current`, else None.

        Only what `channel` takes is news: right after someone goes back to Stable, the cache can still hold a build
        or a candidate (ADR 0114). A candidate's number looks final, so it counts as flagged unless Stable named it.
        One that an earlier hz kept without asking for its tests is no news either: `passed` is missing (ADR 0209).
        """
        latest = self.latest
        try:
            flagged = self.channel != "stable"
            if latest is None or not takes(channel, Version(latest), flagged=flagged):
                return None
            if self._read().get("passed") is not True and (flagged or Version(latest).is_prerelease):
                return None
            return latest if Version(latest) > Version(current) else None
        except InvalidVersion:
            return None

    def remember(self, latest: str, checked_at: datetime | None = None, channel: str = "stable") -> None:
        """Cache the latest release on `channel`, on Beta and Dev the newest that passed its tests (`newest_passed`).

        An unwritable cache directory only costs the hint.
        """
        stamp = (checked_at or datetime.now(UTC)).isoformat()
        named = {} if channel == "stable" else {"channel": channel, "asked": _asked(channel)}
        self._write({"latest": latest, "checked_at": stamp, "ok_at": stamp, "passed": True, **named})

    def stamp(self, error: str | None = None, checked_at: datetime | None = None, channel: str = "stable") -> None:
        """Record that the package source was asked, keeping the latest release last seen.

        Stamped before asking, so that an attempt that is cut short still counts; and after a failure, with its
        `error`, so that an offline machine waits for the next check instead of asking on every command. `channel` is
        the one asked for, which the release kept may not be of.
        """
        data: dict[str, Any] = {
            "checked_at": (checked_at or datetime.now(UTC)).isoformat(),
            "asked": _asked(channel),
        }
        if (latest := self.latest) is not None:
            data["latest"] = latest
            kept = self._read()
            data.update({name: kept[name] for name in ("channel", "passed") if kept.get(name) is not None})
        if error is not None:
            data["error"] = error
        if (ok_at := self.ok_at) is not None:
            data["ok_at"] = ok_at.isoformat()  # a failed or cut-short attempt keeps the last answer's time
        self._write(data)

    def refresh(self, source: ReleaseSource, timeout: float) -> None:
        """Ask `source` for the latest release, on Beta and Dev the newest that passed, and remember it; never raises.

        A failure is stamped. Runs on a background thread in the CLI, where an exception would only print a traceback
        over the output.
        """
        channel = str(getattr(source, "channel", "stable"))
        try:
            if channel in CANDIDATE_CHANNELS:
                latest = newest_passed(source, channel, timeout).release.version
            else:
                latest = str(Version(source.latest_version(timeout)))
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a failed check only costs the hint
            self.stamp(error=f"{type(exc).__name__}: {exc}", channel=channel)
            return
        self.remember(latest, channel=channel)

    def _write(self, data: dict[str, Any]) -> None:
        """Replace the cache file at once, so that a process ending mid-write never leaves half a file."""
        partial = self.path.with_name(f".{CACHE_FILENAME}.{os.getpid()}")
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(data), encoding="utf-8")
            partial.replace(self.path)
        except OSError:
            return

    def _read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # missing or corrupt: a cache can always be lost
            return {}
        return data if isinstance(data, dict) else {}  # pyright: ignore[reportUnknownVariableType] - free-form JSON
