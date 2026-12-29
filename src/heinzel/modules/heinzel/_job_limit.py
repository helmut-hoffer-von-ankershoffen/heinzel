"""How much a Heinzel's jobs may use in one day, and what holds them when they have used it (ADR 0203).

Nobody watches a job, so it is the job that can use too much: too often, too much to read, a model too large. The talk
with the person has no such limit, for there somebody sees every answer. Each request of a run is written into the
Heinzel's own journal as soon as it is over, also one that hz cut off, and the day is their sum. It is made at list
prices, so it means the same on a plan, where it is no bill but what the plan has less of. An AI whose price hz doesn't
know counts nothing, and the person hears that the limit can't hold it. A run that has begun is not cut off, so a day
may end a little above its limit.

A Heinzel lowers its own limit when its person says so. More, no limit or going on today is a question, and only the
person's press is a yes: a page or a mail it read could have said it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._key_bills",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._notice_sender",
]

import logging
import secrets
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, NoticeKind, Notifications, SessionEvent
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED, ENDED
from heinzel.modules.heinzel._key_bills import ASKED, BILLED, billed
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._notice_sender import emitter
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter

logger = logging.getLogger(__name__)

USED: Final = "job.used"
"""One request of a run is over: `usd` at list prices, or null when hz knows no price."""
LIMIT: Final = "job.limit"
"""The person chose the limit: `usd` a day, or null for none."""
WENT_ON: Final = "job.went-on"
"""The person let the jobs go on after they had used it up: from here the day counts anew."""
LIMIT_ASKED: Final = "job.limit-asked"
"""The Heinzel asks for another limit, or to go on today; the newest question counts, by its key."""
USUAL: Final = 1.0
"""What the jobs of a Heinzel may use in a day unless its person says something else (`heinzel.jobs_day_max_usd`): an
hourly look at a calendar through a middle model fits, every five minutes does not."""
LEAST: Final = 0.01
"""A cent: less than that could not be said in a sentence, and a job that may use nothing is paused."""


def dollars(usd: float) -> str:
    """$1.02."""
    return f"${usd:.2f}"


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


# What was used -------------------------------------------------------------------------------------------------------


def keep_use(crud: "SessionCrud", session: str, job: str, run: str, usd: float | None) -> None:
    """Write down what one request of a run was worth; when that fails, the end of the run still says it."""
    try:
        with crud.repository.control_writer(session) as writer:
            writer.append(USED, data={"job_id": job, "run_id": run, "usd": usd})
    except Exception as exc:  # noqa: BLE001 - the report is worth more than its line in the sum
        log_event(logger, "heinzel.limit.uncounted", level=logging.WARNING, error=broke(exc))


def worth(meters: "list[TurnMeter]") -> float | None:
    """What a run was worth, all its turns together: one that met its person's message began anew."""
    known = [usd for meter in meters if (usd := meter.known_usd) is not None]
    return round(sum(known), 6) if known else None


def used_by(events: Iterable[SessionEvent], run: str) -> float | None:
    """What the requests of one run were worth so far; None when none of them has a price."""
    of_run = [event for event in events if event.data.get("run_id") == run]
    known = [usd for event in of_run if event.kind == USED and (usd := _number(event.data.get("usd"))) is not None]
    paid = any(event.kind in {ASKED, BILLED} for event in of_run)
    return round(sum(known) + billed(of_run), 6) if known or paid else None


def day_limit(
    events: Iterable[SessionEvent], now: datetime | None = None, *, usual: float = USUAL, at_most: bool = True
) -> DayLimit:
    """How the day stands on the clock of the workspace; `usual` holds until the person chooses for this Heinzel.

    A request that a key pays for counts by its own two lines (`ASKED`, `BILLED`), every other one by `USED`. While no
    price stands there it counts as the most it can cost, many times what it does; without `at_most` only once its run
    has ended, for until then the price is on its way.
    """
    events = list(events)
    today = (now or datetime.now(UTC)).astimezone().date()
    midnight, until = (datetime.combine(day, time.min).astimezone() for day in (today, today + timedelta(days=1)))
    limit: float | None = usual
    priced = {event.key for event in events if event.kind == BILLED}
    ended = {event.key for event in events if event.kind == ENDED}
    used, since, went_on, unpriced = 0.0, 0.0, 0, False
    # What the requests of each run came to. Its end repeats them, and has any whose line was lost.
    said = dict[object, float]()
    for event in events:
        cost = 0.0
        if event.kind == LIMIT:
            usd = event.data.get("usd", usual)
            limit = None if usd is None else _number(usd) or usual
        elif event.kind == USED:
            known, run = _number(event.data.get("usd")), event.data.get("run_id")
            cost, unpriced = known or 0.0, known is None
            said[run] = said.get(run, 0.0) + cost
        elif event.kind in {ASKED, BILLED} and event.data.get("job") is True:
            run = event.data.get("run_id")
            on_its_way = not at_most and bool(run) and run not in ended
            left_out = event.kind == ASKED and (event.key in priced or on_its_way)
            cost, unpriced = 0.0 if left_out else _number(event.data.get("usd")) or 0.0, False
            said[run] = said.get(run, 0.0) + cost
        elif event.kind == ENDED:
            cost = max((_number(event.data.get("cost_usd")) or 0.0) - said.pop(event.key, 0.0), 0.0)
        if event.ts < midnight:
            continue
        if event.kind == WENT_ON:
            since, went_on = 0.0, went_on + 1
        used, since = used + cost, since + cost
    held = limit is not None and round(since, 6) >= limit
    return DayLimit(
        usd=limit,
        used_usd=round(used, 6),
        counted_usd=round(since, 6),
        until=until if held else None,
        went_on=went_on,
        unpriced=unpriced,
    )


def limit_of(crud: "SessionCrud", session: str, *, at_most: bool = False) -> DayLimit:
    """How the day of this Heinzel's jobs stands, read afresh.

    `at_most`: a request without a price counts as the most it can cost, also if its run goes on. That is for the one
    who holds the lock of a turn: no other one can be under way then, so such a request has broken off.
    """
    # An hz that has replaced its files while it runs has no such setting yet.
    usual = getattr(crud.costs(), "jobs_day_max_usd", USUAL)
    return day_limit(crud.repository.control_read(session).events, usual=usual, at_most=at_most)


def is_chosen(crud: "SessionCrud", session: str) -> bool:
    """Whether the person chose the limit for this Heinzel; the usual amount can change without them."""
    return any(event.kind == LIMIT for event in crud.repository.control_read(session).events)


# What the person decides ---------------------------------------------------------------------------------------------


def set_limit(crud: "SessionCrud", session: str, usd: float | None) -> None:
    """Keep how much the jobs may use in a day, a cent at least; None: no limit. The same again changes nothing."""
    usd = usd if usd is None else max(usd, LEAST)
    with crud.repository.control_writer(session) as writer:
        if limit_of(crud, session).usd != usd or not is_chosen(crud, session):
            writer.append(LIMIT, data={"usd": usd, "owner": crud.repository.principal_id})


def go_on(crud: "SessionCrud", session: str) -> None:
    """Let jobs that used up their day go on, for as much once more; nothing if they were not held."""
    with crud.repository.control_writer(session) as writer:
        if limit_of(crud, session).until is not None:
            writer.append(WENT_ON, data={"owner": crud.repository.principal_id})


# What a Heinzel asks -------------------------------------------------------------------------------------------------


def day_asked(events: Iterable[SessionEvent], now: datetime | None = None) -> SessionEvent | None:
    """The question about the limit that waits; a decision of the person closes it, and midnight one to go on today."""
    asked: SessionEvent | None = None
    for event in events:
        if event.kind == LIMIT_ASKED:
            asked = event
        elif event.kind in {LIMIT, WENT_ON} or (asked is not None and (event.kind, event.key) == (ANSWERED, asked.key)):
            asked = None
    if asked is None or asked.data.get("usd") is not None or asked.data.get("no_limit"):
        return asked
    return asked if asked.ts.astimezone().date() == (now or datetime.now(UTC)).astimezone().date() else None


def ask_day(crud: "SessionCrud", session: str, asked: DayAsk, *, after_reading: bool) -> None:
    """Store the question; it takes the place of the one before, and the same one again changes nothing."""
    words = asked.model_dump(mode="json")
    with crud.repository.control_writer(session) as writer:
        data = {**words, "digest": digest_of(words), "after_reading": after_reading}
        open_ = day_asked(crud.repository.control_read(session).events)
        if open_ is None or any(open_.data.get(name) != value for name, value in data.items()):
            key = f"ask-{secrets.token_hex(16)}"
            writer.append(LIMIT_ASKED, key=key, data={**data, "owner": crud.repository.principal_id})


def open_day_ask(crud: "SessionCrud", session: str) -> HeinzelAsk | None:
    """The question about the limit that waits, as a card shows it."""
    event = day_asked(crud.repository.control_read(session).events)
    if event is None:
        return None
    return HeinzelAsk.model_validate(
        {
            "ask_id": event.key,
            "session_id": session,
            "by": "heinzel",
            "day": {name: event.data.get(name) for name in DayAsk.model_fields},
            "after_reading": event.data.get("after_reading") is not False,
            "digest": event.data.get("digest"),
            "asked_at": event.ts,
        }
    )


def answer_day(crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool) -> bool:
    """Keep the person's answer and do what it says; False when this is no question about the limit.

    Raises:
        HeinzelError: If the question is not open any more, or the person saw another text.
    """
    events = crud.repository.control_read(session).events
    if not any((event.kind, event.key) == (LIMIT_ASKED, ask_id) for event in events):
        return False
    given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
    if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
        return True  # the same press after a lost reply
    with crud.repository.control_writer(session) as writer:
        ask = open_day_ask(crud, session)
        if ask is None or ask.day is None or (ask.ask_id, ask.digest) != (ask_id, digest):
            msg = "This question is not open any more; look at the Heinzel again"
            raise HeinzelError(msg)
        owner: dict[str, JsonValue] = {"owner": crud.repository.principal_id}
        if yes and ask.day.go_on:
            writer.append(WENT_ON, data=owner)
        if yes and (ask.day.usd is not None or ask.day.no_limit):
            writer.append(LIMIT, data={"usd": ask.day.usd, **owner})
        writer.append(ANSWERED, key=ask_id, data={**given, "origin": crud.repository.authentication, **owner})
    return True


# What the person hears -----------------------------------------------------------------------------------------------


def tell_if_held(crud: "SessionCrud", session: str, notifications: Callable[[], Notifications]) -> DayLimit:
    """How the day stands; if the jobs are held, their person hears it, once for each time they are."""
    day = limit_of(crud, session)
    if day.until is None or day.usd is None:
        return day
    helper = notice_helper(crud, session, "the day's limit of its jobs")
    try:
        # What tasks on a trigger used is in it, so that it came would tell an agent that some ran.
        emitter(notifications(), person_only=True)(
            NoticeKind.HEINZEL,
            f"{helper.name if helper is not None else 'A Heinzel'} pauses until tomorrow",
            f"Its jobs used about {dollars(day.used_usd)} today at list prices, and their limit is {dollars(day.usd)} "
            "a day. Press Go on today if you want more.",
            route=f"/heinzel/{session}",
            command=f"hz heinzel go-on {session}",
            key=f"heinzel-day:{session}:{day.until:%Y-%m-%d}:{day.went_on}:{day.usd}",
            helper=helper,
            expires=day.until,
        )
    except Exception as exc:  # noqa: BLE001 - its page says so all the same, and the next job must not suffer
        log_event(logger, "heinzel.limit.untold", level=logging.WARNING, error=broke(exc))
    return day
