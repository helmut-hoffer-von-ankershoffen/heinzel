"""A plan whose times a clock wrote that was ahead: they count as never (`remembered`, ADR 0116)."""

from datetime import datetime, timedelta

from heinzel.modules.system.updater._schedule_plan import (
    COUNTDOWN,
    POSTPONE,
    REST,
    RETRY_AFTER_FAILURE,
    Plan,
)
from heinzel.modules.system.updater._schedule_slow import CALM_WITHIN, SLOW_REST
from heinzel.services.core._remembered import remembered

LONGEST = {
    "updated_at": timedelta(),
    "failed_at": timedelta(),
    "retry_at": SLOW_REST,
    "handover_retry_until": RETRY_AFTER_FAILURE,
    "calm_from": REST,
    "calm_by": SLOW_REST + CALM_WITHIN,
    "apply_at": COUNTDOWN,
}
"""How far ahead of now each time of a plan can lie at most; `window_at` moves with each Postpone as well."""


def times_ahead(plan: Plan, now: datetime) -> list[str]:
    """The times in `plan` that only a clock that was ahead can have written."""
    longest = LONGEST | {"window_at": SLOW_REST + (plan.postponements + 1) * POSTPONE}
    return [name for name, wait in longest.items() if remembered(getattr(plan, name), now, wait) != getattr(plan, name)]


def forget_times_ahead(plan: Plan, now: datetime) -> None:
    """Count those as never: nothing waits for them, and news that is pending may install as soon as it may anyway."""
    for name in times_ahead(plan, now):
        setattr(plan, name, now if name == "window_at" else None)
