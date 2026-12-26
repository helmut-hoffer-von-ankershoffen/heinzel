"""hz itself on Dev and Beta: which release automatic updates take or hold, and why (ADR 0114).

Dev follows the newest published release, a build, a candidate or stable, and Beta the newest accepted candidate or
stable (`services.install._channels`). Below, an early channel means either.
Automatic updates install it at the first check after it is published (18 Dec: no wait on either) when it is newer than
the running hz, accepted (its acceptance marker says so, for exactly the wheel's digest GitHub names), and its wheel is
the one first seen for that version: a wheel replaced under the same tag holds that version for good. Only a minimum age
set by hand (`auto_update_min_age_hours` in a settings file or variable; there its default is 0) makes it wait; nothing
soaks after an install. Anything unknown holds it. By hand hz offers only what passed its tests too, and says what it
left out (`services.install._passed`, ADR 0209); this path keeps its own reasons. While the newest one waits, the newest
older one that may install now goes first, so quick releases never keep hz where it is.

Residual: whoever can write the releases can replace a wheel and its marker together before any Mac saw either; only
verifying the wheel's attestation closes that, on stable too.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._schedule_policy"]

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Protocol

from packaging.version import InvalidVersion, Version

from heinzel import HeinzelError
from heinzel.kernel import PluginRelease, ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import log_event
from heinzel.kernel._logging import step as log_step
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import ACCEPTANCE_EVENT, TIMEOUT, Plan, found, success_message
from heinzel.modules.system.updater._schedule_plan import done as _done
from heinzel.modules.system.updater._schedule_policy import CORE_FALLBACKS
from heinzel.services.core._error_kind import broke
from heinzel.services.install._channels import CANDIDATE_CHANNELS, channel_release, shown_version
from heinzel.services.install._passed import newest_passed

_SHA256_LENGTH = 64
HINTS_EVERY = timedelta(minutes=5)
"""How often a look that announces nothing asks which release the hints may name: Dev looks every minute."""


class _Release(Protocol):
    """What is read of a `WheelRelease`.

    An earlier hz loads this file once its files were replaced, beside its own kernel, which has no such name.
    """

    @property
    def version(self) -> str: ...
    @property
    def sha256(self) -> str: ...
    @property
    def published_at(self) -> datetime | None: ...


@dataclass(frozen=True)
class CoreCheck:
    """What one look found for hz itself: the release to announce, and the one held back with why."""

    core: str | None = None
    """The newer hz release to announce; None when nothing is announced."""
    commit: str | None = None
    """For a stable installation from a release tag: the commit its tag names now."""
    held: str | None = None
    """A newer release held back."""
    digest: str | None = None
    """On Dev and Beta: the sha256 of the announced release's wheel, as GitHub names it."""
    reason: str | None = None
    """Why `held` waits, in plain words."""
    due: datetime | None = None
    """On stable: when the first release that is still too new will be old enough."""
    withdrawn: bool = False
    """On stable: whether the running hz is no longer published, so what replaces it doesn't wait for a calm moment."""
    seen: tuple[str, str] | None = None
    """On Dev and Beta: the channel's newest release and the digest its wheel had when first seen here."""

    @classmethod
    def of(cls, plan: Plan) -> "CoreCheck":
        """What the plan's last look found, kept while hz can't be asked now."""
        return cls(plan.core, plan.commit, plan.core_held, plan.digest, plan.core_held_reason)

    @property
    def skip_line(self) -> str | None:
        """The log line for the release held back; None when none is."""
        if self.held is None:
            return None
        return self.reason or f"automatic update holds hz {self.held} back: its release is not accepted yet"

    def retry_new_release(self, plan: Plan, now: datetime) -> None:
        """A fresh, accepted release wheel gets its own attempt. Never shorten a postponement or retry a refusal."""
        if plan.retry_at is None or plan.postponements or plan.refused or plan.blocked or plan.applying:
            return
        if self.seen is None or self.core is None or self.digest is None:
            return
        # Older state files only knew the last seen version and any still-pending core.
        target = plan.failed_target or plan.core or plan.seen_version
        if target is None or plan.failed_on is None:
            return
        try:
            if Version(self.core) <= max(Version(target), Version(plan.failed_on)):
                return
        except InvalidVersion:
            return
        plan.clear_retry()
        plan.window_at = now

    def record(self, plan: Plan, plugins: dict[str, str], now: datetime) -> None:
        """Record eligible news with its retry window, commit or digest, and any held release."""
        self.retry_new_release(plan, now)
        found(plan, self.core, plugins, now)
        if plan.core == self.core:
            plan.commit, plan.digest = self.commit, self.digest
        plan.core_held, plan.core_held_reason = self.held, self.reason
        if self.seen is not None:  # `early_core` keeps the first digest of the same release
            plan.seen_version, plan.seen_digest = self.seen


def restarted(plan: Plan, version: str, kernel: UpdateKernel, now: datetime) -> None:
    """Finish a Core upgrade even when the previous updater could not refresh the notifier."""
    from heinzel.kernel import NotifierHeadRefresh  # noqa: PLC0415 - old kernels import this file during replacement

    if plan.core == version and kernel.provides(NotifierHeadRefresh):
        kernel.resolve(NotifierHeadRefresh).refresh(None)
    done(plan, success_message(version))
    plan.updated_at = now


def done(plan: Plan, message: str) -> None:
    """Forget what an update that worked brought (`done`), keeping the first digest of the channel's newest release.

    Nothing soaks after an install there (18 Dec): the next release installs at the next check.
    """
    seen = (plan.seen_version, plan.seen_digest)
    _done(plan, message)
    plan.seen_version, plan.seen_digest = seen


def core_min_age_hours(settings: Settings) -> int:
    """The minimum age of a new hz automatic updates wait for: on Dev and Beta 0, unless a file or variable sets one.

    Stable always waits `auto_update_min_age_hours` (default 6). Dev and Beta install a release at the first check
    after it is published (owner, 18 Dec); a value set by hand still holds it, so a person can choose a wait there too.
    """
    if settings.update_channel in CANDIDATE_CHANNELS and "auto_update_min_age_hours" not in settings.model_fields_set:
        return 0
    return settings.auto_update_min_age_hours


def _what(version: str) -> str:
    parsed = Version(version)
    return "Build" if parsed.is_devrelease else "Release candidate" if parsed.is_prerelease else "Release"


def _at(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M %Z}"  # the time on this machine's own clock


def early_core(  # noqa: PLR0913 - each fact the decision rests on, by keyword
    release: _Release,
    *,
    running: str,
    hours: int,
    now: datetime,
    seen: tuple[str | None, str | None],
    accepted: Callable[[str], str | None],
) -> CoreCheck:
    """Whether the channel's `release` installs itself now; otherwise the release held, with why.

    `seen` is the release and digest this installation first saw as the channel's newest: the same release with another
    digest never installs by itself. `accepted` answers the wheel digest the release's acceptance marker accepted
    (None: not accepted), asked only once the release is old enough; whatever it raises is a failed look.
    """
    version = release.version
    first = seen[1] if seen[0] == version and seen[1] is not None else release.sha256
    if Version(version) <= Version(running):
        return CoreCheck(seen=(version, first))
    why = _replaced(release, first) or _too_soon(release, hours, now) or _untrusted(release, accepted)
    if why is not None:
        return CoreCheck(
            held=version, reason=f"{_what(version)} {shown_version(version)} waits: {why}", seen=(version, first)
        )
    return CoreCheck(core=version, digest=release.sha256, seen=(version, first))


def _replaced(release: _Release, first: str) -> str | None:
    """Why `release` never installs by itself: its wheel changed after this installation first saw it."""
    if release.sha256 == first:
        return None
    return "its wheel was replaced after it was published, so it never installs by itself; a newer one will."


def _too_soon(release: _Release, hours: int, now: datetime) -> str | None:
    """Why `release` waits for time to pass: it is younger than a minimum age set by hand."""
    if hours <= 0:
        return None
    if release.published_at is None:
        return "GitHub doesn't say when it was published, so its age is unknown."
    due = release.published_at + timedelta(hours=hours)
    return f"it is under {hours} hours old; it installs itself from {_at(due)}." if now < due else None


def with_young(check: CoreCheck, young: list[PluginRelease], hours: int) -> CoreCheck:
    """On Stable: `check` with the newest release still too new held, and when it and the one before it install.

    `young` are the releases passed over for their age, newest first; one of unknown age is not named.
    """
    due = [(item.version, item.uploaded_at + timedelta(hours=hours)) for item in young if item.uploaded_at is not None]
    if not due or due[0][0] != young[0].version:
        return check
    (newest, last), (following, first) = due[0], min(due, key=lambda item: item[1])
    reason = f"{_what(newest)} {newest} waits: it is under {hours} hours old; it installs itself from {_at(last)}."
    if following != newest:
        reason += f" Before it, {following} installs itself from {_at(first)}."
    return replace(check, held=newest, reason=reason, due=first)


def _untrusted(release: _Release, accepted: Callable[[str], str | None]) -> str | None:
    """Why `release` is not trusted to install itself: not accepted, no checkable digest, or not the accepted wheel."""
    wheel = accepted(release.version)
    if wheel is None:
        return "it has not passed its acceptance tests yet."
    digest = release.sha256
    if len(digest) != _SHA256_LENGTH or any(c not in "0123456789abcdef" for c in digest):
        return "its wheel has no digest that can be checked."
    if wheel != digest:
        return "the wheel it publishes is not the one its acceptance tests passed, so it never installs by itself."
    return None


def check_early_core(  # noqa: PLR0913, PLR0917 - the kernel, the plan and the facts of this look
    kernel: UpdateKernel, settings: Settings, now: datetime, running: str, plan: Plan, events: logging.Logger
) -> CoreCheck:
    """The newest release on Beta or Dev once it may install itself; else it is held, with why.

    Then the newest older one that may install now is announced all the same: it was published at least the minimum age
    ago and is accepted. Releases in quick succession would otherwise keep hz where it is.

    Whatever the release source raises (no published release, no wheel with a digest, offline, an unreadable
    acceptance marker) fails the look: nothing new is announced.
    """
    source = kernel.resolve(ReleaseSource)
    release = channel_release(source, settings.update_channel, TIMEOUT)

    def accepted(version: str) -> str | None:
        with log_step(events, ACCEPTANCE_EVENT, operation="auto_update", step="acceptance", version=version) as s:
            if (wheel := source.accepted_wheel(version, TIMEOUT)) is not None:
                return wheel
            s.skip("not accepted")
            return None

    hours = core_min_age_hours(settings)
    seen = plan.seen_version, plan.seen_digest
    judged = partial(early_core, running=running, hours=hours, now=now, seen=seen, accepted=accepted)
    check = judged(release)
    if check.held is not None:
        channel, until = settings.update_channel, now - timedelta(hours=hours)
        check = _or_older(check, lambda v: source.older_release(channel, v, until, TIMEOUT), judged, running, events)
    _keep_for_hints(ReleaseCache(kernel.settings.cache_dir), source, settings.update_channel, now, check.core)
    return check


def _or_older(
    newest: CoreCheck,
    older_release: Callable[[str], _Release | None],
    judged: Callable[[_Release], CoreCheck],
    running: str,
    events: logging.Logger,
) -> CoreCheck:
    """While the `newest` one waits: the newest older one that may install now, else `newest` as it is."""
    try:
        below = str(newest.held)
        for _ in range(CORE_FALLBACKS):
            older = older_release(below)
            if older is None or Version(older.version) <= Version(running):
                break
            if (first := judged(older)).core is not None:
                return replace(newest, core=first.core, digest=first.digest)
            below = older.version
    except (OSError, ValueError, TypeError) as exc:  # the newest one's answer stands
        said = str(exc) if isinstance(exc, HeinzelError) else broke(exc)
        log_event(events, "update.auto.older", level=logging.DEBUG, outcome="error", error=said)
    return newest


def _keep_for_hints(cache: ReleaseCache, source: ReleaseSource, channel: str, now: datetime, core: str | None) -> None:
    """Keep the newest release that passed for the notice, Settings and Doctor, never one this look only saw.

    `core`, which this look announces, passed. Otherwise the same question as by hand is asked, every `HINTS_EVERY` at
    most; that it can't be answered never fails the look.
    """
    if core is not None:
        cache.remember(core, now, channel)
        return
    if cache.is_fresh(HINTS_EVERY, now, channel):
        return
    try:
        cache.remember(newest_passed(source, channel, TIMEOUT, now=now).release.version, now, channel)
    # Isolation boundary: whatever the release source raises only costs the hint; Doctor names it.
    except Exception as exc:  # noqa: BLE001
        cache.stamp(error=f"{type(exc).__name__}: {exc}", checked_at=now, channel=channel)
