"""Answers to invitations given here: one at a time, and only a bridge until the calendar speaks for itself.

The calendar is the truth. A click here counts until a complete read made after it says the same or something else;
a read that is older, kept or incomplete changes nothing in either direction. When a complete read still says what it
said before the click for longer than `BRIDGE`, the calendar is believed: a meeting announced once too often is better
than one that is missed.
"""

from datetime import datetime, timedelta
from typing import Literal

from heinzel.modules.org._attention_store import Store
from heinzel.services.core._attention import CalendarEvents, Given, anchor_of

BRIDGE = timedelta(minutes=2)
"""How long an answer given here holds while the calendar still says what it said before."""
CLAIM = timedelta(minutes=3)
"""An answer not settled after this long (the process ended) no longer holds back another."""
Answer = Literal["accepted", "tentative", "declined"]


def claim(store: Store, meeting: str, answer: Answer, said: str | None, now: datetime) -> Literal["go", "same", "busy"]:
    """Take the right to answer `meeting` (its `anchor_of`), whose answer the calendar says is `said`.

    `same` when that answer was given already: nothing is written again. `busy` while another one is on its way.
    """
    held = store.answers.get(meeting)
    if held is not None and held.sending and _age(held, now) < CLAIM:
        return "busy"
    if (held is not None and not held.sending and held.answer == answer) or (held is None and said == answer):
        return "same"
    store.answers[meeting] = Given(answer=answer, was=said, at=now.timestamp(), sending=True)
    return "go"


def settle(store: Store, meeting: str, *, done: bool, now: datetime) -> None:
    """What became of the claimed answer: it bridges from now on, or another one may go out."""
    held = store.answers.pop(meeting, None)
    if done and held is not None:
        store.answers[meeting] = held.model_copy(update={"sending": False, "at": now.timestamp()})


def believe(store: Store, found: CalendarEvents, now: datetime) -> None:
    """Let the calendar speak: drop each answer a complete read made after it confirms, contradicts or outlives."""
    if found.at is None or not found.complete or found.provider is None:
        return
    events = {anchor_of(event, found.provider): event for event in found.events}
    read = found.at.timestamp()
    for meeting, held in list(store.answers.items()):
        event = events.get(meeting)
        if held.sending:
            if _age(held, now) >= CLAIM:
                del store.answers[meeting]
            continue
        if read <= held.at:
            continue
        if (event is not None and event.response != held.was) or read - held.at >= BRIDGE.total_seconds():
            del store.answers[meeting]
    for name, record in store.records.items():
        done, about = record.state.done, record.state.to or ""
        event = events.get(about)
        if done is None or done.kind != "declined" or about in store.answers or read <= done.at or event is None:
            continue
        if event.response != "declined":  # accepted again since, here or in the calendar: it is announced again
            state = record.state.model_copy(update={"done": None, "rev": record.state.rev + 1})
            store.records[name] = record.model_copy(update={"state": state})


def _age(held: Given, now: datetime) -> timedelta:
    return timedelta(seconds=now.timestamp() - held.at)
