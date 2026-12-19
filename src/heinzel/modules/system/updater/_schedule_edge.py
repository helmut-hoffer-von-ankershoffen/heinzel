"""hz itself on the edge channel: which release automatic updates take, which they hold, and why (ADR 0114 step 8).

Edge follows the newest published release, a release candidate or stable (`ReleaseSource.edge_release`). Automatic
updates install it only when it is newer than the running hz, old enough (`auto_update_min_age_hours`, 0 allowed),
accepted (its acceptance marker says so, for exactly the wheel's digest GitHub names), the hz installed last is no
longer being tried out (`SOAK`), and its wheel is the one first seen for that version: a wheel replaced under the same
tag holds that version for good. Anything unknown holds it; `hz system update` installs it by hand without asking.

Residual: whoever can write the releases can replace a wheel and its marker together before any Mac saw either; only
verifying the wheel's attestation closes that, on stable too.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from packaging.version import InvalidVersion, Version

from heinzel.kernel import EdgeRelease, ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import step as log_step
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import ACCEPTANCE_EVENT, TIMEOUT, Plan, found
from heinzel.modules.system.updater._schedule_plan import done as _done

SOAK = timedelta(minutes=60)
"""How long an hz that automatic updates installed on edge is tried out before the next one installs."""
_SHA256_LENGTH = 64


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
    """On edge: the sha256 of the announced release's wheel, as GitHub names it."""
    reason: str | None = None
    """On edge: why `held` waits, in plain words."""
    seen: tuple[str, str] | None = None
    """On edge: edge's newest release and the digest its wheel had when this installation first saw it."""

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

    def retry_new_edge(self, plan: Plan, now: datetime) -> None:
        """A fresh, accepted Edge wheel gets its own attempt. Never shorten a postponement or retry a refusal."""
        if plan.retry_at is None or plan.postponements or plan.refused or plan.blocked or plan.applying:
            return
        if self.seen is None or self.core is None or self.digest is None:
            return
        # Older state files only knew the last seen version and any still-pending core.
        target = plan.failed_target or plan.core or plan.edge_seen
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
        self.retry_new_edge(plan, now)
        found(plan, self.core, plugins, now)
        if plan.core == self.core:
            plan.commit, plan.digest = self.commit, self.digest
        plan.core_held, plan.core_held_reason = self.held, self.reason
        if self.seen is not None:  # `edge_core` keeps the first digest of the same release
            plan.edge_seen, plan.edge_seen_digest = self.seen


def done(plan: Plan, message: str, version: str, now: datetime) -> None:
    """Forget what an update that worked brought (`done`), keeping a soak still running and edge's first digest.

    hz from edge's wheel then soaks for `SOAK` (ADR 0114); a plugin-only restart during it never ends it.
    """
    soaks = plan.core == version and plan.digest is not None
    kept = plan.soak_until if plan.soak_until is not None and plan.soak_until > now else None
    seen = (plan.edge_seen, plan.edge_seen_digest)
    _done(plan, message)
    plan.soak_until = now + SOAK if soaks else kept
    plan.edge_seen, plan.edge_seen_digest = seen


def _what(version: str) -> str:
    return "Release candidate" if Version(version).is_prerelease else "Release"


def _at(moment: datetime) -> str:
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def edge_core(  # noqa: PLR0913 - each fact the decision rests on, by keyword
    release: EdgeRelease,
    *,
    running: str,
    hours: int,
    now: datetime,
    soak_until: datetime | None,
    seen: tuple[str | None, str | None],
    accepted: Callable[[str], str | None],
) -> CoreCheck:
    """Whether edge's `release` installs itself now; otherwise the release held, with why.

    `seen` is the release and digest this installation first saw as edge's newest: the same release with another
    digest never installs by itself. `accepted` answers the wheel digest the release's acceptance marker accepted
    (None: not accepted), asked only once the release is old enough; whatever it raises is a failed look.
    """
    version = release.version
    first = seen[1] if seen[0] == version and seen[1] is not None else release.sha256
    if Version(version) <= Version(running) or Version(version).is_devrelease:
        return CoreCheck(seen=(version, first))
    why = (
        _replaced(release, first)
        or _too_soon(release, running, hours, now, soak_until)
        or _untrusted(release, accepted)
    )
    if why is not None:
        return CoreCheck(held=version, reason=f"{_what(version)} {version} waits: {why}", seen=(version, first))
    return CoreCheck(core=version, digest=release.sha256, seen=(version, first))


def _replaced(release: EdgeRelease, first: str) -> str | None:
    """Why `release` never installs by itself: its wheel changed after this installation first saw it."""
    if release.sha256 == first:
        return None
    return "its wheel was replaced after it was published, so it never installs by itself; a newer one will."


def _too_soon(release: EdgeRelease, running: str, hours: int, now: datetime, soak_until: datetime | None) -> str | None:
    """Why `release` waits for time to pass: the running hz is still tried out, or the release is too new."""
    if soak_until is not None and now < soak_until:
        return f"this Mac is still trying out hz {running}, until {_at(soak_until)}."
    if hours <= 0:
        return None
    if release.published_at is None:
        return "GitHub doesn't say when it was published, so its age is unknown."
    due = release.published_at + timedelta(hours=hours)
    return f"it is under {hours} hours old; it installs itself from {_at(due)}." if now < due else None


def _untrusted(release: EdgeRelease, accepted: Callable[[str], str | None]) -> str | None:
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


def check_edge_core(  # noqa: PLR0913, PLR0917 - the kernel, the plan and the facts of this look
    kernel: UpdateKernel, settings: Settings, now: datetime, running: str, plan: Plan, events: logging.Logger
) -> CoreCheck:
    """Edge's newest release, a release candidate or stable, once it may install itself; else the one held, and why.

    Whatever the release source raises (no published release, no wheel with a digest, offline, an unreadable
    acceptance marker) fails the look: nothing new is announced.
    """
    source = kernel.resolve(ReleaseSource)
    release = source.edge_release(TIMEOUT)
    ReleaseCache(kernel.settings.cache_dir).remember(release.version, now)

    def accepted(version: str) -> str | None:
        with log_step(events, ACCEPTANCE_EVENT, operation="auto_update", step="acceptance", version=version) as s:
            if (wheel := source.accepted_wheel(version, TIMEOUT)) is not None:
                return wheel
            s.skip("not accepted")
            return None

    return edge_core(
        release,
        running=running,
        hours=settings.auto_update_min_age_hours,
        now=now,
        soak_until=plan.soak_until,
        seen=(plan.edge_seen, plan.edge_seen_digest),
        accepted=accepted,
    )
