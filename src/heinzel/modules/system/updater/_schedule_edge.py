"""hz itself on the edge channel: which release automatic updates take, which they hold, and why (ADR 0114 step 8).

Edge follows the newest published release, a release candidate or stable (`ReleaseSource.edge_release`). Automatic
updates install it only when it is newer than the running hz, old enough (`auto_update_min_age_hours`, 0 allowed),
accepted (its acceptance marker says so), the hz installed last is no longer being tried out (`SOAK`), and its wheel's
digest is the one GitHub names. Anything unknown holds it; `hz system update` installs it by hand without asking.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from packaging.version import Version

from heinzel.kernel import EdgeRelease, ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import step as log_step
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import ACCEPTANCE_EVENT, TIMEOUT, Plan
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

    def record(self, plan: Plan) -> None:
        """Keep what this look found in `plan` after `found`: the commit or digest of the same news, the held one."""
        if plan.core == self.core:
            plan.commit, plan.digest = self.commit, self.digest
        plan.core_held, plan.core_held_reason = self.held, self.reason


def done(plan: Plan, message: str, version: str, now: datetime) -> None:
    """Forget what an update that worked brought (`done`); hz from edge's wheel then soaks for `SOAK` (ADR 0114)."""
    soaks = plan.core == version and plan.digest is not None
    _done(plan, message)
    if soaks:
        plan.soak_until = now + SOAK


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
    announced: tuple[str | None, str | None],
    accepted: Callable[[str], bool],
) -> CoreCheck:
    """Whether edge's `release` installs itself now; otherwise the release held, with why.

    `announced` is the release and digest the plan announced before: the same release with another digest is never
    installed. `accepted` asks the release's acceptance marker, only once the release is old enough; whatever it
    raises is a failed look, never an install.
    """
    version = release.version
    if Version(version) <= Version(running) or Version(version).is_devrelease:
        return CoreCheck()
    why = _too_soon(release, running, hours, now, soak_until) or _untrusted(release, announced, accepted)
    if why is not None:
        return CoreCheck(held=version, reason=f"{_what(version)} {version} waits: {why}")
    return CoreCheck(core=version, digest=release.sha256)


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


def _untrusted(
    release: EdgeRelease, announced: tuple[str | None, str | None], accepted: Callable[[str], bool]
) -> str | None:
    """Why `release` is not trusted to install itself: not accepted, no checkable digest, or another digest."""
    if not accepted(release.version):
        return "it has not passed its acceptance tests yet."
    digest = release.sha256
    if len(digest) != _SHA256_LENGTH or any(c not in "0123456789abcdef" for c in digest):
        return "its wheel has no digest that can be checked."
    if announced[0] == release.version and announced[1] is not None and announced[1] != digest:
        return "its wheel changed since it was found, so it is not installed."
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

    def accepted(version: str) -> bool:
        with log_step(events, ACCEPTANCE_EVENT, operation="auto_update", step="acceptance", version=version) as s:
            if source.accepted(version, TIMEOUT):
                return True
            s.skip("not accepted")
            return False

    return edge_core(
        release,
        running=running,
        hours=settings.auto_update_min_age_hours,
        now=now,
        soak_until=plan.soak_until,
        announced=(plan.core, plan.digest),
        accepted=accepted,
    )
