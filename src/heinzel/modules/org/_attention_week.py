"""How this week's meetings ended, for the person alone: one quiet line of counts (ADR 0191).

hz counts only what it saw: a meeting that ran while the countdown was read. How it ended is known only from a click
(ended, on my way, joined the next one, made longer); without one it is unknown, never "in time". Kept are digests and
times in the countdown's own store, no titles and no people, for the running week, and nothing once it is switched off.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
    "heinzel.modules.org._attention_effects",
]

from datetime import datetime, timedelta

from pydantic import Field

from heinzel import About, Event
from heinzel.modules.org._attention_choosing import day_of
from heinzel.modules.org._attention_effects import ENDING
from heinzel.modules.org._attention_store import Ran, Store
from heinzel.services.core._attention import CalendarEvents, Known, anchor_of, ending, going
from heinzel.services.core._meeting_events import has_others
from heinzel.spec._model import BaseModel

ON_TIME = 60
"""Seconds after the planned end, or the start, that still count as in time."""
SETTLES = timedelta(minutes=15)
"""How long after its planned end a meeting without a click may still get one."""
FEW = 3
"""From how many meetings on the line says something; from Friday on, one is enough."""
FRIDAY = 4


ABOUT = About(
    where="Your calendar's planned times, and what you pressed in Heinzel's meeting countdown.",
    what="Meetings with other people since Monday that ran while Heinzel was counting them down.",
    how="In time allows one extra minute, and time given back is what was left when you ended early.",
    missing="How a meeting ended when you pressed nothing; it counts as unknown.",
)
"""Where the week's counts come from, for the (i) beside them; written from `note`, `acted` and `week_line` below."""


class WeekLine(BaseModel):
    """How this week's meetings with others ended, as far as hz knows. For you alone."""

    meetings: int = Field(description="How many ran and are over.")
    in_time: int = Field(description="How many ended by their planned end.")
    unknown: int = Field(description="How many ended without a click, so nobody knows when.")
    given: int = Field(description="Minutes given back by ending early.")
    joined: int = Field(description="How many you joined through hz.")
    on_time: int = Field(description="How many of those you joined by their start.")
    about: About = Field(default=ABOUT, description="Where these counts come from, and what is missing.")


def _key(event: Event, provider: str) -> str:
    return f"{anchor_of(event, provider)}.{int(event.start.timestamp())}"


def _ran(store: Store, event: Event, provider: str) -> tuple[str, Ran]:
    name = _key(event, provider)
    planned = Ran(start=int(event.start.timestamp()), end=int(event.end.timestamp()))
    return name, store.week.get(name, planned)


def note(found: CalendarEvents, store: Store, now: datetime, *, wanted: bool) -> None:
    """Keep that the meetings running now ran, with the end they were planned with; forget all when not `wanted`."""
    if not wanted:
        store.forget_week()
        return
    day = day_of(found, store)
    for event in going(day):
        if event.start <= now < event.end and has_others(event):
            name, held = _ran(store, event, day.provider)
            store.week.setdefault(name, held)


def acted(  # noqa: PLR0913, PLR0917 - the act, and what it was about
    store: Store, day: Known, key: str, act: str, following: Event | None, now: datetime
) -> None:
    """What `act` on the countdown `key` says about the end of the running meeting and the start of `following`."""
    instant = int(now.timestamp())
    current = ending(day, now, key)
    if current is not None and has_others(current):
        name, held = _ran(store, current, day.provider)
        if act in ENDING:
            store.week[name] = held.model_copy(update={"over": instant})
        elif act == "back":
            store.week[name] = held.model_copy(update={"over": None})
        elif act == "extend":
            store.week[name] = held.model_copy(update={"over": None, "longer": True})
    if act in {"join", "arrived"} and following is not None and has_others(following):
        name, held = _ran(store, following, day.provider)
        if held.came is None:
            store.week[name] = held.model_copy(update={"came": instant})


def week_line(week: dict[str, Ran], now: datetime) -> WeekLine | None:
    """The week so far, in the zone of `now`; None while there is too little to say."""
    monday = now.date() - timedelta(days=now.weekday())
    mine = [held for held in week.values() if datetime.fromtimestamp(held.start, now.tzinfo).date() >= monday]
    over = [held for held in mine if held.over is not None or now.timestamp() >= held.end + SETTLES.total_seconds()]
    if len(over) < (1 if now.weekday() >= FRIDAY else FEW):
        return None
    joined = [held for held in mine if held.came is not None]
    return WeekLine(
        meetings=len(over),
        in_time=sum(held.over is not None and held.over <= held.end + ON_TIME for held in over),
        unknown=sum(held.over is None and not held.longer for held in over),
        given=sum(max(0, held.end - held.over) // 60 for held in over if held.over is not None),
        joined=len(joined),
        on_time=sum(held.came is not None and held.came <= held.start + ON_TIME for held in joined),
    )
