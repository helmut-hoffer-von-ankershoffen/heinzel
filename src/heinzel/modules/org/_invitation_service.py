"""Invitations beside the countdown: read ahead, what waits, what pops up, and the answer to one (ADR 0190).

The calendar is read nine days ahead in the background, every two minutes at most, and only while a screen asks; the
countdown never waits for it. What is remembered of an invitation is a digest, its times and whether it was shown, in
the countdown's store. An answer goes the way every answer goes (`_attention_service.answer_invitation`).
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._attention_consent",
    "heinzel.modules.org._attention_service",
    "heinzel.modules.org._extend_settings",
    "heinzel.modules.org._models",
    "heinzel.modules.org._outside_errors",
    "heinzel.modules.org._read_age",
    "heinzel.modules.org._selection",
]

import contextlib
import contextvars
import threading
from collections.abc import Callable, Hashable
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Literal

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import Calendar, Event, HeinzelError, Kernel, NotSupportedError
from heinzel.kernel import CapabilityView
from heinzel.modules.org._agenda import CALENDAR, local_now
from heinzel.modules.org._attention_consent import MOVED, UNREAD, unanswerable
from heinzel.modules.org._attention_service import AHEAD as NEAR
from heinzel.modules.org._attention_service import answer_invitation, clock, countdown_enabled
from heinzel.modules.org._attention_store import Store, forget, opened
from heinzel.modules.org._calendar_answered import CalendarAnswered, MovedTo
from heinzel.modules.org._extend_settings import meeting_settings
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org._outside_errors import UnsureError
from heinzel.modules.org._read_age import FRESH as ANSWERABLE
from heinzel.modules.org._selection import CalendarChoice
from heinzel.services.core._attention import AttentionAnswer, CalendarEvents, Unread, anchor_of
from heinzel.services.core._invitations import FAR, Card, Invitation, card, key, listed, remember
from heinzel.spec._model import BaseModel

AHEAD = FAR + timedelta(days=2)
"""How far ahead invitations are read: what may pop up, and the day after for the morning's review."""
FRESH = timedelta(minutes=2)
"""How old a read may be before the next one starts."""
GOOD_FOR = timedelta(minutes=30)
"""A read older than this shows nothing: the calendar may say something else by now."""

CONFIRM = "Confirm first that you decline."
GONE = "That invitation is gone. Nothing was answered."

type Response = Literal["accepted", "tentative", "declined"]
ANSWERS: dict[str, Response] = {
    "accept": "accepted",
    "tentative": "tentative",
    "decline": "declined",
}


class OpenInvitation(Invitation):
    """An invitation in the web app's list, with what its answer needs."""

    event: str = Field(description="The event's id, to answer it.")
    url: str | None = Field(default=None, description="Where it opens in the calendar, the whole series too.")


class _Request(BaseModel):
    """One click on the card: an answer to one invitation, or later for all it shows."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    rev: int = Field(ge=0)
    act: Literal["accept", "tentative", "decline", "later"]
    confirmed: Literal[True] | None = None
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    """The times the person saw: an invitation that moved since is not answered."""


class InvitationReads:
    """The last read nine days ahead, per process, replaced in the background."""

    def __init__(self) -> None:
        """Start empty."""
        self._lock = threading.Lock()
        self._key: Hashable = None
        self._found: CalendarEvents | None = None
        self._asked: datetime | None = None
        self.thread: threading.Thread | None = None
        """The read running now or last; tests join it."""

    def events(self, name: Hashable, read: Callable[[], CalendarEvents], now: datetime) -> CalendarEvents | None:
        """The kept read for `name`, or None; starts the next one when it is due."""
        with self._lock:
            if self._key != name:
                self._key, self._found, self._asked = name, None, None
            idle = self.thread is None or not self.thread.is_alive()
            if idle and (self._asked is None or now - self._asked >= FRESH):
                self._asked = now
                context = contextvars.copy_context()
                self.thread = threading.Thread(
                    target=context.run, args=(self._read, name, read), name="hz-invitations", daemon=True
                )
                self.thread.start()
            found = self._found
        return None if found is None or found.at is None or now - found.at > GOOD_FOR else found

    def _read(self, name: Hashable, read: Callable[[], CalendarEvents]) -> None:
        with contextlib.suppress(Exception):  # the kept read stays; the next one tries again
            found = read()
            with self._lock:
                if self._key == name:
                    self._found = found


@dataclass(frozen=True)
class Around:
    """What the planner needs beside the invitations."""

    now: datetime
    """In the person's own zone."""
    hours: tuple[int, int] | None = None
    counting: bool = False
    """Whether a countdown or a question of it is shown: it always wins."""


def invited(
    kernel: Kernel, view: CapabilityView, read: Callable[[], CalendarEvents], *, counting: bool = False
) -> tuple[CalendarEvents | None, Around]:
    """The last read of `read` and what decides what shows; nothing is read or kept while they are switched off."""
    settings = kernel.resolve(OrgSettings)
    around = Around(local_now(settings.timezone), settings.working_hours, counting)
    adapter = view.serves(CALENDAR)[0]
    if adapter is None or not countdown_enabled() or meeting_settings()[0].invitations == "off":
        forget(week=False)
        return None, around
    name = (adapter, tuple(kernel.resolve(CalendarChoice).excluded(adapter)))
    return kernel.resolve(InvitationReads).events(name, read, around.now), around


def _known(found: CalendarEvents, store: Store, around: Around) -> list[Event]:
    """The events in the person's zone, with the answers given here that the calendar may not say yet."""
    provider, zone = found.provider or "", around.now.tzinfo
    events: list[Event] = []
    for event in found.events:
        sent = store.answers.get(anchor_of(event, provider))
        held = None if sent is None else sent.counts
        changes = {"start": event.start.astimezone(zone), "end": event.end.astimezone(zone)}
        events.append(event.model_copy(update=changes if held is None else {**changes, "response": held.answer}))
    return events


def _plan(found: CalendarEvents, store: Store, around: Around) -> tuple[Card | None, list[Event]]:
    """Remember what this read shows, and what pops up now."""
    provider, events = found.provider or "", _known(found, store, around)
    store.invitations = remember(store.invitations, events, around.now, provider)
    shown = card(
        store.invitations,
        events,
        around.now,
        provider=provider,
        hours=around.hours,
        morning_done=store.reviewed == around.now.date().isoformat(),
        counting=around.counting,
    )
    return shown, events


def pops_up(found: CalendarEvents | None, around: Around) -> Card | None:
    """The card to show now, if any."""
    if found is None or found.provider is None:
        return None
    with opened(clock()) as store:
        return _plan(found, store, around)[0]


def waiting(found: CalendarEvents | None, around: Around) -> list[OpenInvitation]:
    """Every invitation without an answer, for the calendar's own list; nothing is remembered of looking at it."""
    if found is None or found.provider is None:
        return []
    provider = found.provider
    with opened(clock(), keep=False) as store:
        events = _known(found, store, around)
        known = remember(store.invitations, events, around.now, provider)
    named = {key(event, provider): event for event in events}
    items = listed(known, events, around.now, provider, around.hours)
    return [OpenInvitation(**item.model_dump(), event=named[item.id].id, url=named[item.id].url) for item in items]


def answer(
    found: CalendarEvents | None,
    body: str,
    around: Around,
    source: Callable[[], CalendarEvents],
    respond: Callable[[str, Response], str | None],
) -> AttentionAnswer | None:
    """Answer the invitation `body` names, or put the card away; None when it is about something else.

    Declining needs `confirmed`: the person saw that the organiser gets it.

    Raises:
        HeinzelError: If the stored state can't be read or written.
    """
    try:
        request = _Request.model_validate_json(body)
    except ValidationError:
        return None
    return None if found is None or found.provider is None else _answer(found, request, around, source, respond)


def _answer(
    found: CalendarEvents,
    request: _Request,
    around: Around,
    source: Callable[[], CalendarEvents],
    respond: Callable[[str, Response], str | None],
) -> AttentionAnswer | None:
    provider = found.provider or ""
    if request.act == "later":
        return _later(found, request.id, around)
    with opened(clock()) as store:
        shown, events = _plan(found, store, around)
        known = request.id in (store.invitations or {})
    event = next((event for event in events if key(event, provider) == request.id), None)
    if event is None and not known:
        return None
    read = _again(found, source, None if event is None else event.id, around.now)
    if event is None and read is not None:  # not in the read before, and there again
        event = next((one for one in read.events if key(one, provider) == request.id), None)
    if read is None or event is None or not _holds(read, event.id):
        gone = read is not None and read.unread is None
        return _not_answered(shown, GONE if gone else UNREAD)
    response = ANSWERS[request.act]
    seen = None if request.start is None or request.end is None else (request.start, request.end)
    why = unanswerable(read, event.id, response, seen)
    if request.act == "decline" and request.confirmed is not True:
        why = CONFIRM
    if why is not None:
        return _not_answered(shown, why)
    try:
        answer_invitation(lambda: read, provider, event.id, response, lambda: respond(event.id, response), seen)
    except HeinzelError as exc:
        refused = _not_answered(shown, str(exc))
        return refused.model_copy(update={"body": {**refused.body, "unsure": isinstance(exc, UnsureError)}})
    with opened(clock()) as store:
        shown = _plan(found, store, around)[0]
    return AttentionAnswer(status=HTTPStatus.OK, body={**_body(shown), "answered": True})


def _not_answered(shown: Card | None, why: str) -> AttentionAnswer:
    """Nothing went to the calendar: `why` in words, and the card as it is, to try again where that can help."""
    status = {MOVED: HTTPStatus.CONFLICT, GONE: HTTPStatus.NOT_FOUND, CONFIRM: HTTPStatus.BAD_REQUEST}.get(
        why, HTTPStatus.BAD_GATEWAY
    )
    return AttentionAnswer(status=status, body={**_body(shown), "error": why})


def _holds(read: CalendarEvents, event_id: str | None) -> bool:
    return any(event.id == event_id for event in read.events)


@dataclass(frozen=True)
class Reads:
    """The reads an answer beside the cards may need: around now, the invitations' days, and one event by its id."""

    near: Callable[[], CalendarEvents]
    ahead: Callable[[], CalendarEvents]
    one: Callable[[str], Event | None]


def one_event(calendar: Calendar, event_id: str) -> Event | None:
    """One event as `calendar` has it now; None when nothing of it is left.

    Raises:
        NotSupportedError: If its connector reads no event by its id.
        HeinzelError: If the read fails.
    """
    read: Callable[[str], Event | None] | None = getattr(calendar, "event", None)
    if not callable(read):
        raise NotSupportedError(CALENDAR.capability, "event")
    try:
        return read(event_id)
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken adapter is a refusal, and its words are its own
        msg = f"Reading that event failed: {type(exc).__name__}"
        raise HeinzelError(msg) from None


def _one(reads: Reads, provider: str, event_id: str) -> CalendarEvents:
    """That one event as a read; of a connector that reads none by its id, the invitations' days as before.

    Raises:
        HeinzelError: If the calendar can't be read, or nothing of the event is left.
    """
    try:
        event = reads.one(event_id)
    except NotSupportedError:
        return reads.ahead()
    if event is None or event.status == "cancelled":
        raise HeinzelError(GONE)
    return CalendarEvents(provider=provider, events=[event], at=clock(), complete=False)


def _fresh(found: CalendarEvents, event_id: str) -> Event | None:
    """The event as a read of now has it, not as an old one had."""
    return next((event for event in found.events if event.id == event_id and event_id not in found.old), None)


def answer_one(  # noqa: PLR0913, PLR0917 - which one, the answer and how it was seen
    reads: Reads,
    provider: str,
    event_id: str,
    response: Response,
    respond: Callable[[], str | None],
    seen: tuple[int, int] | None,
) -> CalendarAnswered:
    """Answer one invitation, read again first; `seen` are its times on the screen, None where it has none to compare.

    One that isn't in the countdown's read is asked for by itself: it is further ahead, or it moved there since it was
    shown. One that moved is not answered: its times now come back, to be shown first.

    Raises:
        HeinzelError: If it is gone, a Decline can't be checked, another answer is on its way, or the calendar refused.
    """
    far = seen is not None and seen[0] > (clock() + NEAR).timestamp()
    found: CalendarEvents | None = None
    try:
        found = None if far else reads.near()
        if far or (seen is not None and found is not None and _fresh(found, event_id) is None):
            found = _one(reads, provider, event_id)
    except HeinzelError as exc:  # an unreadable calendar can still take an Accept or a Maybe (ADR 0181)
        if str(exc) == GONE:
            raise

    def again() -> CalendarEvents:
        if found is None:
            raise HeinzelError(UNREAD)
        return found

    event = None if found is None else _fresh(found, event_id)
    if event is not None and seen is not None and not event.all_day:
        now = (int(event.start.timestamp()), int(event.end.timestamp()))
        if now != seen:
            return CalendarAnswered(
                event=event_id, response=response, written=False, moved=MovedTo(start=now[0], end=now[1])
            )
    written = answer_invitation(again, provider, event_id, response, respond, seen)
    return CalendarAnswered(event=event_id, response=response, written=written, checked=event is not None)


def _again(
    found: CalendarEvents, source: Callable[[], CalendarEvents], event_id: str | None, now: datetime
) -> CalendarEvents | None:
    """The calendar read again for the click; while it can't be, the last read counts for two minutes, else nothing."""
    try:
        read = source()
    except HeinzelError:
        read = None
    if read is not None and read.provider is not None and (read.unread is None or _holds(read, event_id)):
        return read
    if found.at is None or now - found.at > ANSWERABLE:
        return read
    ids = frozenset(event.id for event in found.events)
    return found.model_copy(update={"kept": ids, "unread": Unread(since=int(found.at.timestamp()))})


def _later(found: CalendarEvents, name: str, around: Around) -> AttentionAnswer | None:
    """Put away what the card `name` shows, or the one invitation `name`; it stays in the list."""
    with opened(clock(), act=True) as store:
        shown = _plan(found, store, around)[0]
        known = dict(store.invitations or {})
        whole = shown is not None and shown.id == name
        named = [item.id for item in shown.invitations] if whole and shown is not None else [name]
        if not all(one in known for one in named):
            return None
        for one in named:
            if known[one].standing == "waiting":
                known[one] = known[one].model_copy(update={"standing": "folded"})
        store.invitations = known
        if whole and shown is not None and shown.shows == "morning":
            store.reviewed = around.now.date().isoformat()
        after = _plan(found, store, around)[0]
    return AttentionAnswer(status=HTTPStatus.OK, body=_body(after))


def _body(shown: Card | None) -> dict[str, JsonValue]:
    return {"v": 1, "invitation": None if shown is None else shown.model_dump(mode="json")}
