"""Answers to invitations given here: one at a time, and only until the calendar speaks for itself.

The calendar is the truth, and only a fresh read of the meeting's own calendar, begun after the click, speaks for it:
what a failing calendar held before is shown and never evidence. A click that makes hz announce (Accept, Maybe, and
Join or On my way with the invitation accepted) holds until such a read says something else, however long that takes.
A Decline makes hz quiet: it holds the same way while its calendar fails, but a doubt ends it, that is a calendar that
still says after `BRIDGE` what it said before, or a meeting that has moved. When in doubt, announce.
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_clock",
]

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from heinzel import Event
from heinzel.modules.org._attention_clock import set_right
from heinzel.modules.org._attention_store import Store
from heinzel.services.core._attention import MOVED_FAR, UNKNOWN, CalendarEvents, Given, anchor_of
from heinzel.services.core._remembered import remembered

BRIDGE = timedelta(minutes=2)
"""How long a Decline given here holds against a calendar that still says what it said before."""
CLAIM = timedelta(minutes=3)
"""An answer not settled after this long (the process ended) no longer holds back another."""
FORGOTTEN = timedelta(days=400)
"""An answer to a meeting that never came into view is dropped after this long."""
Answer = Literal["accepted", "tentative", "declined"]


class CalendarAnswered(BaseModel):
    """The answer an invitation has now."""

    event: str = Field(description="The invitation's id.")
    response: Literal["accepted", "tentative", "declined"] = Field(description="Your answer.")
    written: bool = Field(description="Whether the calendar was written; false when it had this answer already.")
    moved: "MovedTo | None" = Field(
        default=None, description="Its times now, when they are not the ones you saw: nothing was answered."
    )
    checked: bool = Field(
        default=True, description="Whether its time was read again before the answer; false when it couldn't be."
    )


class MovedTo(BaseModel):
    """When an invitation is now."""

    start: int = Field(description="Its start, in epoch seconds.")
    end: int = Field(description="Its end, in epoch seconds.")


type Said = tuple[str | None, int]
"""What a fresh read says the answer to a meeting is (`UNKNOWN` when none does), and the meeting's start."""


def says(found: CalendarEvents | None, event_id: str) -> Said:
    """What the read just made says of the meeting `event_id`; `found` is None when it failed."""
    event = next((event for event in found.events if event.id == event_id), None) if found else None
    if found is None or event is None:
        return UNKNOWN, 0
    return UNKNOWN if event_id in found.kept else event.response, int(event.start.timestamp())


def claim(store: Store, meeting: str, answer: Answer, said: Said, now: datetime) -> Literal["go", "same", "busy"]:
    """Take the right to answer `meeting` (its `anchor_of`), of which the calendar just said `said`.

    `same`, and nothing is written, only when a fresh read says that answer already and no other one was given since:
    the same answer twice is harmless, a missing one is not. `busy` while another one is on its way.
    """
    held = store.answers.get(meeting)
    if held is not None and held.sending and _age(held, now) < CLAIM:
        return "busy"
    counts = None if held is None else held.counts
    if said[0] == answer and (counts is None or counts.answer == answer):
        return "same"
    at = now.timestamp()
    store.answers[meeting] = Given(answer=answer, was=said[0], at=at, sending=True, before=counts, start=said[1])
    return "go"


def settle(store: Store, meeting: str, *, done: bool, now: datetime) -> None:
    """What became of the claimed answer: it counts from now on, or the one before it does and another may go out."""
    held = store.answers.get(meeting)
    if held is None:
        return
    if done:
        store.answers[meeting] = held.model_copy(update={"sending": False, "at": now.timestamp(), "before": None})
    else:
        _put(store, meeting, held.before)


def believe(store: Store, found: CalendarEvents, now: datetime) -> None:
    """Let the calendar speak: drop each answer that a fresh read of its meeting confirms or contradicts."""
    set_right(store, now)
    for meeting, held in list(store.answers.items()):
        if held.sending and _age(held, now) >= CLAIM:
            _put(store, meeting, held.before)
        elif not held.sending and _age(held, now) >= FORGOTTEN:
            _put(store, meeting, None)
    if found.at is None or found.provider is None:
        return
    events = {anchor_of(event, found.provider): event for event in found.events if event.id not in found.kept}
    read = found.at.timestamp()
    for meeting, held in list(store.answers.items()):
        event = events.get(meeting)
        if event is not None and not held.sending and read > held.at:
            _put(store, meeting, _still(held, event, read))
    for name, record in store.records.items():
        done, about = record.state.done, record.state.to or ""
        event = events.get(about)
        if done is None or done.kind != "declined" or about in store.answers or read <= done.at or event is None:
            continue
        if event.response != "declined":  # accepted again since, here or in the calendar: it is announced again
            state = record.state.model_copy(update={"done": None, "rev": record.state.rev + 1})
            store.records[name] = record.model_copy(update={"state": state})


def _still(held: Given, event: Event, read: float) -> Given | None:
    """The answer as it holds after a fresh read of its meeting; None once the calendar counts instead."""
    if event.response == held.answer:
        return None
    if held.answer == "declined":
        moved = held.start and abs(int(event.start.timestamp()) - held.start) > MOVED_FAR.total_seconds()
        if moved or read - held.at >= BRIDGE.total_seconds():
            return None
    if held.was == UNKNOWN and event.response == "pending":
        return held.model_copy(update={"was": "pending"})  # an answer on its way; any other word is a later answer
    return held if event.response == held.was else None


def _put(store: Store, meeting: str, held: Given | None) -> None:
    if held is None:
        store.answers.pop(meeting, None)
    else:
        store.answers[meeting] = held


def _age(held: Given, now: datetime) -> timedelta:
    """How long ago it was given; one from a clock that was ahead holds nothing back."""
    at = remembered(held.at, now.timestamp())
    return FORGOTTEN if at is None else timedelta(seconds=now.timestamp() - at)
