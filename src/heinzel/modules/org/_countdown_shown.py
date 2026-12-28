"""What the calendar reminders leave to the meeting countdown: all while an app shows it, and what was answered there.

The countdown is on for everybody, but only the Mac, iPhone and iPad apps draw it. Somebody with only a browser, or on
Linux, still needs the notice five minutes before. So an app that reads the countdown leaves a mark here, and the
reminders are silent only while that mark is fresh.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.org._attention_choosing",
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._attention_store",
    "heinzel.modules.org._reminder_service",
]

import contextlib
import os
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from heinzel import CurrentUser, Event, HeinzelError, Kernel
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.modules.org._agenda import Agenda
from heinzel.modules.org._attention_choosing import day_of
from heinzel.modules.org._attention_service import countdown_enabled
from heinzel.modules.org._attention_store import opened
from heinzel.modules.org._reminder_service import Profile
from heinzel.services.core._attention import CalendarEvents, State, counted, end_key, going, same_next
from heinzel.services.core._durable_state import StateUnreadableError, load, refused_once
from heinzel.services.core._meeting_events import is_meeting, title_of, titled
from heinzel.services.core._meeting_words import PRIVATE_TITLE
from heinzel.spec._model import BaseModel

SHOWN_FOR = 150.0
"""Seconds after its last read for which an app is taken to show the countdown. It asks once a minute, every 15 seconds
while one is on screen, and one answer may get lost. Then a notice still comes two and a half minutes before."""
AGAIN = 45.0
"""Seconds for which a mark is not written again."""


class _Mark(BaseModel):
    """When an app last read the countdown, on the clock that stands still while the computer sleeps.

    So a Mac that wakes shortly before a meeting gives its app the time to ask again, and does not alarm twice.
    """

    at: float


def _path() -> Path:
    return Path(Profile.selected().environment["HZ_STATE_DIR"]) / "calendar-reminders" / "countdown-read.json"


def _age() -> float | None:
    """Seconds since the last read by an app; None before the first one and after a restart of the computer."""
    path = _path()
    try:
        mark = load(path, "The countdown's last reader", _Mark.model_validate_json, lambda: None)
    except StateUnreadableError as refused:
        refused_once(refused, path)
        return None
    age = -1.0 if mark is None else SYSTEM_CLOCK.monotonic() - mark.at
    return age if age >= 0 else None


def _write(mark: _Mark) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    partial = path.with_name(f".{path.stem}.{secrets.token_hex(6)}")
    with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(mark.model_dump_json())
    partial.replace(path)


def note_reader(kernel: Kernel) -> None:
    """Remember that an app reads the countdown now; hz's own look at it, before a restart, is none."""
    try:
        caller = kernel.resolve(CurrentUser).context().authentication
    except HeinzelError:  # nobody asked from outside
        return
    if caller != "web-device" or ((age := _age()) is not None and age < AGAIN):
        return
    with contextlib.suppress(OSError):  # not kept, a notice comes too: one too many, never none
        _write(_Mark(at=SYSTEM_CLOCK.monotonic()))


def countdown_shown() -> bool:
    """Whether the countdown is on and an app reads it, so that no calendar notice is needed beside it."""
    return countdown_enabled() and (age := _age()) is not None and age <= SHOWN_FOR


def to_remind(agenda: Agenda) -> Agenda:
    """`agenda` as the reminders go by it: without what the person already answered on a meeting card.

    On my way, Join, Hide and a decline are said once and hold for the notices too. Of several meetings at once the
    chosen one counts, and all are named while none is chosen; their notice is one, whichever is chosen after it. A
    notice of the chosen one alone says nothing of the others: one that counts again is still said.
    """
    around = agenda.around
    if agenda.problem is not None or around is None or not countdown_enabled():
        return agenda
    try:
        with opened(agenda.now, keep=False) as store:
            events = CalendarEvents(provider=around.provider, events=list(around.everything), complete=around.complete)
            day = day_of(events, store)
    except HeinzelError:  # a reminder too many, never one too few
        return agenda
    mine = [event for event in going(day) if is_meeting(event)]
    ahead = sorted((e for e in mine if titled(e) and e.start > agenda.now), key=lambda e: (e.start, e.id))
    at_once = [event for event in ahead if event.start == ahead[0].start]
    asked = next((e for e in mine if agenda.asked is not None and e.id == agenda.asked.id and not titled(e)), None)
    current = agenda.current
    if current is not None and _left(current, day.states, around.provider):
        current = None
    provider, going_to = around.provider, {event.id for event in mine}
    settled = frozenset(
        e.id
        for e in around.events
        if e.id not in going_to or _heard(e, day.states, provider) or _left(e, day.states, provider)
    )
    known = {event.id for event in counted(day)}
    together = _first_of_each_start(e for e in day.events if e.id in known and titled(e))
    reminded = agenda.model_copy(
        update={
            "current": current,
            "asked": None if _heard(asked, day.states, provider) else asked,
            "next": None if not at_once or _heard(at_once[0], day.states, provider) else _together(at_once),
        }
    )
    several = frozenset(event.id for event in at_once) if len(at_once) > 1 else frozenset[str]()
    return reminded.beside(replace(around, settled=settled, together=together, several=several))


def _first_of_each_start(accepted: Iterable[Event]) -> dict[str, str]:
    """For each meeting the first one that starts with it, by id; also one set aside, so a choice changes nothing."""
    first: dict[datetime, str] = {}
    found = sorted(accepted, key=lambda event: event.id)
    return {event.id: first.setdefault(event.start.astimezone(UTC), event.id) for event in found}


def _answered(state: State) -> bool:
    """Whether the person joined, declined, ended or hid it; that hz marks a card as missed is no answer."""
    return state.skip or (state.done is not None and state.done.kind != "missed")


def _heard(event: Event | None, states: Sequence[State], provider: str) -> bool:
    """Whether the person set out for `event`, joined it or hid its countdown."""
    return event is not None and any(
        same_next(event, state, provider) and (state.mode == "going" or _answered(state)) for state in states
    )


def _left(event: Event, states: Sequence[State], provider: str) -> bool:
    """Whether the person said that the running `event` is over for them, or hid its countdown."""
    key = end_key(event, provider)
    return any(state.id == key and (state.mode is not None or _answered(state)) for state in states)


def _together(at_once: list[Event]) -> Event:
    """The first of the next meetings; with the names of those that start with it."""
    first = at_once[0]
    names = [PRIVATE_TITLE if event.private else title_of(event) for event in at_once]
    if len(names) == 1:
        return first
    title = f"{', '.join(names[:-1])} and {names[-1]}"
    return first.model_copy(update={"title": title, "private": False})
