"""How much a Heinzel's jobs may use in one day, and what holds them when they have used it (ADR 0203).

Nobody watches a job, so it is the job that can use too much: too often, too much to read, a model too large. The talk
with the person has no such limit, for there somebody sees every answer. The sum is made from what the runs' own end
records say, at list prices, so it means the same on a plan, where it is no bill but what the plan has less of. An AI
that names no price counts nothing. A run that has begun is not cut off, so a day may end a little above its limit.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._notice_identity"]

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import NoticeKind, Notifications, SessionEvent
from heinzel.modules.heinzel._job_models import DayLimit
from heinzel.modules.heinzel._job_records import ENDED
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

LIMIT: Final = "job.limit"
"""The person chose the limit: `usd` a day, or null for none."""
WENT_ON: Final = "job.went-on"
"""The person let the jobs go on after they had used it up: from here the day counts anew."""
USUAL: Final = 1.0
"""What the jobs of a Heinzel may use in a day unless its person says something else: an hourly look at a calendar
through a middle model fits, every five minutes does not."""
LEAST: Final = 0.01
"""A cent: less than that could not be said in a sentence."""


def dollars(usd: float) -> str:
    """$1.02."""
    return f"${usd:.2f}"


def day_limit(events: Iterable[SessionEvent], now: datetime | None = None) -> DayLimit:
    """How the day stands on the clock of the workspace."""
    today = (now or datetime.now(UTC)).astimezone().date()
    midnight, until = (datetime.combine(day, time.min).astimezone() for day in (today, today + timedelta(days=1)))
    limit: float | None = USUAL
    used, since, went_on = 0.0, 0.0, 0
    for event in events:
        if event.kind == LIMIT:
            usd = event.data.get("usd")
            limit = float(usd) if isinstance(usd, int | float) else None
        elif event.ts < midnight:
            continue
        elif event.kind == WENT_ON:
            since, went_on = 0.0, went_on + 1
        elif event.kind == ENDED and isinstance(cost := event.data.get("cost_usd"), int | float):
            used, since = used + cost, since + cost
    held = limit is not None and since >= limit
    return DayLimit(usd=limit, used_usd=round(used, 6), until=until if held else None, went_on=went_on)


def limit_of(crud: "SessionCrud", session: str) -> DayLimit:
    """How the day of this Heinzel's jobs stands, read afresh."""
    return day_limit(crud.repository.control_read(session).events)


def set_limit(crud: "SessionCrud", session: str, usd: float | None) -> None:
    """Keep how much the jobs may use in a day, a cent at least; None: no limit. The same again changes nothing."""
    usd = usd if usd is None else max(usd, LEAST)
    with crud.repository.control_writer(session) as writer:
        if limit_of(crud, session).usd != usd:
            writer.append(LIMIT, data={"usd": usd, "owner": crud.repository.principal_id})


def go_on(crud: "SessionCrud", session: str) -> None:
    """Let jobs that used up their day go on, for as much once more; nothing if they were not held."""
    with crud.repository.control_writer(session) as writer:
        if limit_of(crud, session).until is not None:
            writer.append(WENT_ON, data={"owner": crud.repository.principal_id})


def tell_if_held(crud: "SessionCrud", session: str, notifications: Callable[[], Notifications]) -> DayLimit:
    """How the day stands; if the jobs are held, their person hears it once."""
    day = limit_of(crud, session)
    if day.until is None or day.usd is None:
        return day
    helper = notice_helper(crud, session, "the day's limit of its jobs")
    try:
        notifications().emit_once(
            NoticeKind.HEINZEL,
            f"{helper.name if helper is not None else 'A Heinzel'} pauses until tomorrow",
            f"Its jobs used about {dollars(day.used_usd)} today, and their limit is {dollars(day.usd)} a day. "
            "Press Go on today if you want more.",
            route=f"/heinzel/{session}",
            command=f"hz heinzel go-on {session}",
            key=f"heinzel-day:{session}:{day.until:%Y-%m-%d}:{day.went_on}",
            helper=helper,
            expires=day.until,
        )
    except Exception as exc:  # noqa: BLE001 - its page says so all the same, and the next job must not suffer
        log_event(logger, "heinzel.limit.untold", level=logging.WARNING, error=broke(exc))
    return day
