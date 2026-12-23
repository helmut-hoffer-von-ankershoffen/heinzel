"""After a trial start that didn't get there: when the same update is tried again (ADR 0116).

A slow start is no fault of the new hz, so it is never refused for it. It is tried again after an hour, then once the
computer is less busy, and after three slow starts in a row once a day, with a message that says so.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._trial",
]

import os
from datetime import datetime, timedelta
from typing import Any

from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater._schedule_plan import Plan, failed
from heinzel.modules.system.updater._trial import put_back_message, trial_reason

SLOW_RETRY = timedelta(hours=1)
"""The next try after the first and the second slow start."""
SLOW_REST = timedelta(hours=24)
"""The next one after the third in a row, and after each further one."""
SLOW_TRIES = 3
"""So many slow starts in a row are no accident: the message says it."""
CALM_WITHIN = timedelta(hours=12)
"""How long a try waits for a less busy computer once it is due, from the second slow start on."""


def tried_news(news: dict[str, Any], running: str, trial: object) -> tuple[str, TrialStart] | None:
    """The hz version that was tried with `news` and how it went; None without a trial."""
    return (news["core"] or running, trial) if isinstance(trial, TrialStart) else None


def record_trial(plan: Plan, tried: tuple[str, TrialStart], now: datetime) -> None:
    """Keep how the trial went for the doctor, beside the failure it caused."""
    version, trial = tried
    plan.trial = {"version": version, "at": now.isoformat(), **trial.model_dump()}


def slow_start(plan: Plan, tried: tuple[str, TrialStart], now: datetime, running: str) -> None:
    """As `failed`, for a new hz that was put back while it was still starting: it is tried again, never refused."""
    tries = plan.slow_starts + 1
    wait = SLOW_RETRY if tries < SLOW_TRIES else SLOW_REST
    if tries == 1:
        then = "It will try again in an hour."
    elif tries < SLOW_TRIES:
        then = "It will try again in an hour, or later once this computer is less busy."
    else:
        then = (
            f"The start didn't finish {tries} times in a row on this computer, so it will now try once a day. "
            "To update now, use Update in the footer."
        )
    failed(plan, f"{put_back_message(running, None, tried)} {then}", now, running, trial_reason(*tried))
    plan.slow_starts = tries
    plan.retry_at = plan.window_at = now + wait
    plan.calm_by = None if tries == 1 else plan.retry_at + CALM_WITHIN


def busy_computer() -> bool:
    """Whether more is running than the computer has processor cores; False where it doesn't say."""
    try:
        return os.getloadavg()[0] >= (os.cpu_count() or 1)
    except OSError:
        return False


def calmer_moment(plan: Plan, now: datetime) -> list[str]:
    """What holds the next try off after slow starts, by name: a busy computer, until `calm_by` at the latest."""
    if plan.calm_by is None or now >= plan.calm_by or not busy_computer():
        return []
    return ["a less busy computer"]
