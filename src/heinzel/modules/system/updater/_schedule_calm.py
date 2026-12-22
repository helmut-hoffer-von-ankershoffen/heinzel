"""Stable stays calm: updates of plugins alone restart hz at most every 12 hours, at a good moment (ADR 0137).

Each automatic update restarts hz. A plugin that releases eight times a day would do that eight times, a day late. So on
Stable plugins that come without a new hz wait until `REST` has passed since the last automatic update. Then the best
moment is taken, for at most `PATIENCE`: together with an hz release that is about to be old enough, or when nobody has
used hz for a while. What installs is what is newest and old enough at that moment, so nothing is lost by waiting.

None of this holds an update of hz itself, which takes the plugins along, a plugin whose installed version was
withdrawn, Beta and Dev, or a person who clicks Update.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_slow",
]

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pydantic import JsonValue

from heinzel.kernel import PluginNews, Settings
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._schedule_plan import Activity, Plan, check_answer
from heinzel.modules.system.updater._schedule_slow import calmer_moment

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""

REST = timedelta(hours=12)
"""At least this long passes between an automatic update and the next one that brings plugins alone."""
PATIENCE = timedelta(hours=12)
"""How much longer they wait, at most, for a good moment."""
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
    return f"{moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def settle_calm(plan: Plan, now: datetime, *, stable: bool, withdrawn: bool, core_due: datetime | None) -> None:
    """After a check: from when the plugins in `plan` may install, if they have to wait for a calm moment at all.

    `core_due` is when an hz release that is still too new will be old enough. The start stays while the plugins wait,
    also when newer releases replace them, so quick releases never move it. It is kept beside a new hz as well, which
    goes at once (`calm_hold`): should that be withdrawn or installed by hand, the plugins still wait.
    """
    if not stable or withdrawn or not plan.plugins:
        plan.calm_from = plan.calm_core = None
        return
    start = plan.calm_from or now
    if plan.updated_at is not None:  # a time in the future is a clock that was wrong
        start = max(start, min(plan.updated_at, now) + REST)
    plan.calm_from, plan.calm_core = start, core_due


def calm_hold(plan: Plan, now: datetime, used_at: datetime | None) -> Hold | None:
    """Why the plugins in `plan` wait at `now`; None when they may install. `used_at`: when hz was last used."""
    start = plan.calm_from
    if start is None or plan.core is not None or not plan.plugins or plan.blocked is not None:
        return None
    latest = start + PATIENCE
    if now < start:
        return Hold(
            "the pause between restarts",
            f"Plugin updates install from {_at(start)}: on Stable they restart hz at most every 12 hours. {BY_HAND}",
            start,
        )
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

    _seen_requests: int = 0
    _used_at: datetime | None = None
    """When someone last asked hz to do something, as far as this process saw."""

    @staticmethod
    def _settle_calm(
        plan: Plan, now: datetime, settings: Settings, news: PluginNews, core_due: datetime | None
    ) -> None:
        """After a check that asked about the plugins: from when they may install."""
        stable = settings.update_channel == "stable"
        settle_calm(plan, now, stable=stable, withdrawn=bool(news.withdrawn), core_due=core_due)

    def _holding(self, waiting: list[str], now: datetime) -> list[str]:
        """All that holds the countdown off now, `waiting` first, by name; in the log once per change."""
        holds = [*waiting, *calmer_moment(self.plan, now), *self._calm_waits(now)]
        if holds != self._waited:
            self._waited = holds
            log_event(log, "update.auto.waiting", waits_for=", ".join(holds) or "nothing")
        return holds

    def _check_answer(self, reason: str | None, *, waiting: bool) -> dict[str, JsonValue]:
        """What `Schedule.check_schedule` answers, with why plugin updates wait."""
        calm = self._calm_lines(self.plan, self._clock())
        return check_answer(self.plan, reason, calm, waiting=waiting, at=self._next_check)

    def _calm(self, now: datetime) -> Hold | None:
        """Why plugin updates wait now for a calm moment."""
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
