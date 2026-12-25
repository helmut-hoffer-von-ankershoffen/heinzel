"""Stable stays calm: automatic updates restart hz at most every 12 hours, hz and plugins together (ADR 0137).

Each automatic update restarts hz. A plugin that releases eight times a day would do that eight times, and so would hz
itself: its five releases of 13 December restarted Stable five times. So on Stable what is new waits until `REST` has
passed since the last automatic update. What installs then is what is newest and old enough at that moment, so nothing
is lost by waiting.

A new hz goes as soon as the pause is over, and takes the plugins along. Plugins without one wait for the best moment
after it, for at most `PATIENCE`: together with an hz release that is about to be old enough, or when nobody has used hz
for a while.

A meeting countdown that is on screen, or about to be, holds an update off on every channel. The calendar is read for it
only once nothing else does.

None of this holds an update of what was withdrawn, hz or a plugin, Beta and Dev, or a person who clicks Update.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_slow",
]

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from pydantic import JsonValue

from heinzel.kernel import PluginNews, Settings
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._schedule_early import CoreCheck
from heinzel.modules.system.updater._schedule_plan import MEETING, REST, Activity, Plan, check_answer
from heinzel.modules.system.updater._schedule_slow import calmer_moment
from heinzel.services.core._remembered import remembered
from heinzel.services.install._channels import shown_version

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""

PATIENCE = timedelta(hours=12)
"""How much longer plugins without a new hz wait, at most, for a good moment."""
AWAY = timedelta(minutes=15)
"""Nobody has asked hz to do anything for this long: nobody is there."""
BY_HAND = "To update now, use Update in the footer."


@dataclass(frozen=True, slots=True)
class Hold:
    """Why plugin updates wait now, for the log and for people, and when that ends at the latest."""

    waits_for: str
    line: str
    until: datetime


def _at(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M %Z}"  # the time on this machine's own clock


def settle_calm(plan: Plan, now: datetime, *, stable: bool, withdrawn: bool, core_due: datetime | None) -> None:
    """After a check: from when what is pending in `plan` may install, if it has to wait at all.

    `core_due` is when an hz release that is still too new will be old enough. The start stays while something waits,
    also when newer releases replace it, so quick releases never move it.
    """
    if not stable or withdrawn or not plan.pending:
        plan.calm_from = plan.calm_core = None
        return
    start = remembered(plan.calm_from, now, REST) or now
    if (updated := remembered(plan.updated_at, now)) is not None:
        start = max(start, updated + REST)
    plan.calm_from, plan.calm_core = start, core_due


def calm_hold(plan: Plan, now: datetime, used_at: datetime | None) -> Hold | None:
    """Why what is pending in `plan` waits at `now`; None when it may install. `used_at`: when hz was last used."""
    start, used_at = remembered(plan.calm_from, now, REST), remembered(used_at, now)
    if start is None or not plan.pending or plan.blocked is not None:
        return None
    if now < start:
        what = f"hz {shown_version(plan.core)} installs" if plan.core else "Plugin updates install"
        if plan.core and plan.plugins:
            what = f"hz {shown_version(plan.core)} and plugin updates install"
        line = f"{what} from {_at(start)}: on Stable automatic updates restart hz at most every 12 hours. {BY_HAND}"
        return Hold("the pause between restarts", line, start)
    return None if plan.core is not None else _better_moment(plan, now, start + PATIENCE, used_at)


def _better_moment(plan: Plan, now: datetime, latest: datetime, used_at: datetime | None) -> Hold | None:
    """Why plugins without a new hz wait a little longer, until `latest` at most."""
    if now >= latest:
        return None
    if plan.calm_core is not None and now < plan.calm_core <= latest:
        until = plan.calm_core
        line = (
            f"Plugin updates install from {_at(until)}, with the next hz release, so that one restart is enough. "
            f"{BY_HAND}"
        )
        return Hold("the next hz release", line, until)
    if used_at is not None and now - used_at < AWAY:
        line = (
            "Plugin updates install once nobody has used hz for 15 minutes, because hz restarts for them, at the "
            f"latest at {_at(latest)}. {BY_HAND}"
        )
        return Hold("a moment when nobody uses hz", line, latest)
    return None


class ScheduleCalm:
    """The calm side of the schedule; what it needs of the rest is declared here."""

    _activity: Activity
    _next_check: datetime
    _clock: Callable[[], datetime]
    _waited: list[str]
    plan: Plan

    if TYPE_CHECKING:

        def _in_a_meeting(self) -> bool: ...

    _seen_requests: int = 0
    _used_at: datetime | None = None
    """When someone last asked hz to do something, as far as this process saw."""

    @staticmethod
    def _settle_calm(plan: Plan, now: datetime, settings: Settings, news: PluginNews | None, core: CoreCheck) -> None:
        """After a check: from when what it found may install; without `news` the plugins could not be asked."""
        withdrawn = core.withdrawn or (news is not None and bool(news.withdrawn))
        stable = settings.update_channel == "stable"
        settle_calm(plan, now, stable=stable, withdrawn=withdrawn, core_due=core.due)

    def _holding(self, waiting: list[str], now: datetime) -> list[str]:
        """All that holds the countdown off now, `waiting` first, by name; in the log once per change."""
        holds = [*waiting, *calmer_moment(self.plan, now), *self._calm_waits(now)]
        if not holds and self.plan.opens(now) and self._in_a_meeting():
            holds = [MEETING]
        if holds != self._waited:
            self._waited = holds
            log_event(log, "update.auto.waiting", waits_for=", ".join(holds) or "nothing")
        return holds

    def _check_answer(self, reason: str | None, *, waiting: bool) -> dict[str, JsonValue]:
        """What `Schedule.check_schedule` answers, with why updates wait."""
        calm = self._calm_lines(self.plan, self._clock())
        return check_answer(self.plan, reason, calm, waiting=waiting, at=self._next_check)

    def _calm(self, now: datetime) -> Hold | None:
        """Why updates wait now for a calm moment."""
        if (count := self._activity.count) != self._seen_requests or self._activity.busy:
            self._seen_requests, self._used_at = count, now
        return calm_hold(self.plan, now, self._used_at)

    def _calm_waits(self, now: datetime) -> list[str]:
        """The same by name, as `waiting_for` names what holds the countdown off."""
        hold = self._calm(now)
        return [] if hold is None else [hold.waits_for]

    def _calm_lines(self, plan: Plan, now: datetime) -> list[str]:
        """The same for people, unless a failed attempt waits longer and says so itself."""
        hold = None if plan.retry_at is not None and now < plan.retry_at else calm_hold(plan, now, self._used_at)
        return [] if hold is None else [hold.line]

    def _opens_at(self, plan: Plan, now: datetime) -> datetime | None:
        """The earliest time the pending news may install, for the windows."""
        hold = calm_hold(plan, now, None)  # nobody knows when a person stops using hz: then it is "soon"
        return plan.window_at if hold is None or plan.window_at is None else max(plan.window_at, hold.until)

    def _look_when_it_opens(self, now: datetime) -> None:
        """Check again just when the wait ends, so that the newest releases of that moment install."""
        hold = calm_hold(self.plan, now, None)
        if hold is not None:
            self._next_check = min(self._next_check, hold.until)
