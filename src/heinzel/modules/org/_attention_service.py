"""The meeting countdown's state and actions around the pure planner; behind the feature `attention_countdown`.

State is kept per countdown object in the reminder profile's store, beside the calendar reminders' lock. An act
that would tell someone (`late`, `tell`, `decline`, a stay-longer) only keeps a draft and answers it; the person's
signed `approve` of that draft at the same revision is what sends it (`_attention_drafts`). Accept and Maybe answer the
invitation at once: the click is the confirmation (ADR 0059). Such an act is offered only while the write it needs is
served. On my way tells nobody and ends the countdown everywhere.

The reminders task also calls `push_due`, so an iPhone whose app did not schedule a countdown's steps still gets them
as pushes (ADR 0176).
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._attention_choosing",
    "heinzel.modules.org._attention_consent",
    "heinzel.modules.org._attention_done",
    "heinzel.modules.org._attention_effects",
    "heinzel.modules.org._attention_notice",
    "heinzel.modules.org._attention_old",
    "heinzel.modules.org._attention_week",
    "heinzel.modules.org._extend_settings",
    "heinzel.modules.org._outside_errors",
]

import contextlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, model_validator

from heinzel import Calendar, Config, Event, HeinzelError, Notifications, Settings, Window
from heinzel.kernel import KERNEL_SECTION, CapabilityView, feature_enabled
from heinzel.modules.org._agenda import CALENDAR, Chosen, effective_selection
from heinzel.modules.org._attention_answers import Answer, believe, claim, says, settle
from heinzel.modules.org._attention_choosing import (
    back_to,
    day_of,
    go_to,
    go_to_if_asked,
    inherited,
    late_by,
    named,
    on_its_own,
    said_which,
    settled,
)
from heinzel.modules.org._attention_consent import (
    OUTCOME,
    approvable,
    as_shown,
    asked_again,
    at_once,
    drafted,
    left_by,
    no_calendar,
    unanswerable,
)
from heinzel.modules.org._attention_done import history, within_moments
from heinzel.modules.org._attention_drafts import (
    Draft,
    Writes,
    able,
    addressed,
    answering,
    needs_draft,
)
from heinzel.modules.org._attention_effects import acted, approved
from heinzel.modules.org._attention_notice import naming, notice_of
from heinzel.modules.org._attention_old import asked_about, dated, from_old, plain, served
from heinzel.modules.org._attention_store import Record, Store, opened
from heinzel.modules.org._attention_week import acted as week_acted
from heinzel.modules.org._attention_week import note
from heinzel.modules.org._extend_followup import Extension, Way
from heinzel.modules.org._extend_preview import Longer, longer_by
from heinzel.modules.org._extend_settings import meeting_settings
from heinzel.modules.org._outside_errors import NOT_KEPT, Outcome, Service, UnsureError, tried
from heinzel.modules.org._steady import LastGood, read_steady
from heinzel.services.core._attention import (
    AttentionAnswer,
    AttentionRead,
    CalendarEvents,
    Object,
    Speaker,
    State,
    anchor,
    anchor_name,
    anchor_of,
    asked,
    beside,
    coming,
    counted,
    ending,
    going,
    plan_day,
    resolved,
    row_for,
    running,
    start_key,
    towards,
    upcoming,
    way_of,
)
from heinzel.services.core._attention_alerts import alerts
from heinzel.services.core._attention_choices import Act, permitted
from heinzel.services.core._attention_overlap import long_run

FEATURE = "attention_countdown"
AROUND = timedelta(hours=1)
"""How far back the calendar is read, and how far ahead a coming meeting is named beside the menu bar icon."""
AHEAD = timedelta(days=2)
"""How far ahead it is read at most: what follows a meeting names the rest of today and tomorrow's first."""
TOUCH = timedelta(hours=1)
SAID = timedelta(minutes=1)
"""How long what went to others without a preview is said."""
PUSH_POLL = timedelta(seconds=30)
PUSH_LATE = timedelta(minutes=1)
"""A step this long past is not pushed any more: its line would be wrong."""


def countdown_enabled() -> bool:
    """Whether the person's own files switch the countdown on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, FEATURE)


USUAL = (1, 2, 5, 10)
"""The minutes of being late; to a meeting set aside also what is left after the chosen one."""
MINUTES: dict[str, tuple[int, ...]] = {"extend": (1, 2, 5, 10, 15), "late": (), "travel": ()}
"""The minutes each act takes; 1 and 2 more minutes are for apps from before the price of an extension."""
Source = Callable[[], CalendarEvents]
Via = Literal["device", "web"]
"""Who asked for an action: a paired device with its signature, or a signed-in web session (ADR 0181)."""
Deliver = Callable[[Draft], bool]
"""Carry out an approved draft; True only when the adapter confirmed it. Raises `HeinzelError` when it refused."""
Extended = Callable[[Extension], None]
"""Told once the person extended a running meeting, after the answer is settled; must return at once (ADR 0185)."""


def clock() -> datetime:
    """The wall clock; tests replace it."""
    return datetime.now(UTC)


def read_events(  # noqa: PLR0913, PLR0917 - what is read, from where, and how far
    calendar: Calendar,
    view: CapabilityView,
    choice: Chosen | None = None,
    home: str | None = None,
    last: LastGood | None = None,
    ahead: timedelta = AHEAD,
) -> CalendarEvents:
    """Read the connected calendar around `now`; a calendar that fails this once keeps its last good events.

    Raises:
        HeinzelError: If the connected calendar can't be read: never a free calendar.
    """
    adapter, problem = view.serves(CALENDAR)
    if adapter is None or problem is not None:
        if last is not None:
            last.forget()
        return CalendarEvents()
    try:
        now = clock()
        window = Window(since=now - AROUND, until=now + ahead)
        selection = effective_selection(adapter, None, choice)
        read = read_steady(calendar, window, adapter, selection, last, now)
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - a broken adapter is a refusal, never a free calendar
        msg = f"Reading your {adapter} calendar failed: {type(exc).__name__}"
        raise HeinzelError(msg) from None
    if read.warnings and read.none_read and not read.complete and not read.events and read.chosen:
        raise HeinzelError(read.warnings[0])  # one that could be read and holds nothing counts: a meeting is cancelled
    return read.found(provider=adapter, home=home, at=now, until=window.until)


class _Request(BaseModel):
    """One signed action, exactly as the clients send it."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    rev: int = Field(ge=0)
    act: Act | Literal["approve"]
    on: bool | None = None
    minutes: int | None = Field(default=None, ge=1, le=600)
    draft: str | None = Field(default=None, pattern=r"^d-[0-9a-f]{12}$")
    accept: Literal[True] | None = None
    """Join or go and accept the invitation too, as the choice said."""
    other: Literal[True] | None = None
    """Join the other meeting at the same time, the object's `also`."""
    about: int | None = Field(default=None, ge=0)
    """With choose: the start the person was asked about (`overlap.start`), so that no other one is set aside."""
    until: int | None = Field(default=None, ge=0)
    key: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}(:[0-9a-f]{8})*$", max_length=1024)
    """With extend: what its price announced (`prices`), so that nothing else is done without a preview."""

    @model_validator(mode="after")
    def _fields_fit_the_act(self) -> Self:
        if (self.on is not None) != (self.act in {"mute", "skip"}):
            msg = "`on` belongs to mute and skip"
            raise ValueError(msg)
        if (self.minutes is not None) != (self.act in MINUTES):
            msg = "`minutes` belongs to extend, late and travel"
            raise ValueError(msg)
        if self.minutes is not None and self.act == "extend" and self.minutes not in MINUTES[self.act]:
            msg = f"`minutes` of {self.act} is one of {', '.join(map(str, MINUTES[self.act]))}"
            raise ValueError(msg)
        if self.about is not None and self.act != "choose":
            msg = "`about` belongs to choose"
            raise ValueError(msg)
        if (self.until is None) != (self.key is None) or (self.key is not None and self.act != "extend"):
            msg = "`until` and `key` go together and belong to extend"
            raise ValueError(msg)
        if (self.draft is not None) != (self.act == "approve"):
            msg = "`draft` belongs to approve"
            raise ValueError(msg)
        if (self.accept and self.act not in {"join", "onmyway"}) or (self.other and self.act != "join"):
            msg = "`accept` belongs to join and onmyway, `other` to join"
            raise ValueError(msg)
        return self


def _offered(plans: Longer, item: Object, event: Event | None, now: datetime) -> Object:
    """The object with the row that can be carried out: no act that needs a write that isn't served."""
    if item.done is not None:
        return item
    held = next((state for state in plans.day.states if state.id == item.id), State(id=item.id))
    plain = plans.plain(now)
    way = way_of(item, announced=held.announced)
    can = able(item, event, plans.writes, now, follow=plans.tells(now) and not plain)
    if plans.writes.notify:
        can = can.model_copy(update={"ask": False})  # one message per person: the switch's own goes out instead
    fresh = now.timestamp() - held.followed < SAID.total_seconds()
    followed = plans.says(item.target, now, held.way) if fresh and held.followed else None
    row = row_for(item.mode, event, way, can)
    either = None
    if item.either is not None:
        either = row_for(item.mode, event, way.model_copy(update={"either": True}), can)
    changes = {"choices": row, "can": permitted(row), "either": either, "followed": followed}
    item = item.model_copy(update=changes)
    return item if needs_draft("extend", item) else item.model_copy(update={"prices": plans.priced(event, now)})


def _seen(item: Object) -> str:
    """What makes a new revision, which an open preview does not survive; how many take part is no change."""
    shown = {"mode", "next_start", "current", "next", "quiet", "answer", "also", "either"}
    return item.model_dump_json(include=shown, exclude={"next": {"people"}})


def serve_read(
    source: Source, writes: Writes | None = None, speaker: Speaker | None = None, *, keep: bool = True
) -> AttentionRead:
    """The countdown now; none while the feature is off or no calendar is connected.

    With `keep` False nothing is remembered of it: for events that were read a while ago (the meeting cards).

    Raises:
        HeinzelError: If the connected calendar or the stored state can't be read.
    """
    if not countdown_enabled():
        return AttentionRead()
    now = clock()
    found = source()
    with opened(now, keep=keep) as store:
        item = _current(found, store, now, writes or Writes(), speaker)[0]
        notice = notice_of(found, store, now)
        overlap = asked_about(found, store, now, writes or Writes())
        if keep:
            note(found, store, now, wanted=meeting_settings()[0].week_line)
        day = day_of(found, store)
        item = None if item is None else served(found, store, item, now)
    if found.provider is None:
        return AttentionRead(object=item)
    mine = going(day)
    near = [event for event in mine if event.start < now + AROUND]
    return AttentionRead(
        object=item,
        unread=found.unread,
        overlap=overlap,
        long_run=long_run(counted(day), now, found.home),
        running=dated(found, running(mine, now, found.home)),
        coming=dated(found, coming(near, now, found.home, found.provider or "")),
        asked=dated(found, asked(near, now, found.home)),
        notice=notice,
    )


def push_due(
    source: Source, notifications: Notifications, writes: Writes | None = None, speaker: Speaker | None = None
) -> timedelta:
    """Push the countdown's step that is due now to the iPhones; how long until this should be asked again.

    Reads the calendar only while a push could go out. Never early: a phone that scheduled the step itself must have
    done so before the push arrives.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read.
    """
    if not countdown_enabled() or not notifications.countdown_push_ready():
        return PUSH_POLL
    item = serve_read(source, writes, speaker).object
    if item is None:
        return PUSH_POLL
    old = from_old(item)
    now = clock().timestamp()
    wait = PUSH_POLL
    for alert in alerts(plain(item)):
        ahead = alert.due - now
        if ahead > 0:
            wait = min(wait, timedelta(seconds=ahead))
        elif -ahead < PUSH_LATE.total_seconds():
            notifications.push_countdown(alert.model_copy(update={"body": f"{alert.body}{old}"}))
    return wait


def serve_act(  # noqa: PLR0913, PLR0917 - the request's parts, who speaks and who asked
    source: Source,
    body: str,
    writes: Writes | None = None,
    deliver: Deliver | None = None,
    speaker: Speaker | None = None,
    via: Via = "device",
    extended: Extended | None = None,
) -> AttentionAnswer:
    """Apply one action to the object it names, at the revision it saw; tell someone only on an approved draft.

    `via` says who asked and is kept in the history line of an object the action finished: a paired device's signed
    request, or a signed-in web session (ADR 0181). Everything else behaves the same either way. `extended` hears of
    each running meeting the action lengthened, directly or by an approved stay-longer draft, outside the store's lock.

    Raises:
        HeinzelError: If the calendar or the stored state can't be read or written.
    """
    if not countdown_enabled():
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    try:
        request = _Request.model_validate_json(body)
    except ValidationError:
        return AttentionAnswer(status=HTTPStatus.BAD_REQUEST, body={"error": "The action is malformed"})
    try:
        found = source()
    except HeinzelError:
        if request.act != "approve":
            raise
        return no_calendar()
    if request.act == "approve" and found.provider is None:
        return no_calendar()
    made: list[Extension] = []
    with opened(clock(), act=True) as store:
        if request.act == "travel":
            return _travel(found, store, request, writes or Writes(), speaker)
        decided = _decide(found, store, request, writes or Writes(), speaker, via, made)
    if isinstance(decided, AttentionAnswer):
        answer = decided
    else:
        item, taken = decided
        answer = _carry(found, item, taken, deliver, writes, speaker, via, made)
    for extension in made:
        _announce(extended, extension)
    return answer


def _answer_of(request: _Request, taken: Draft | None) -> Answer | None:
    """The answer to the invitation this request gives, if any: a click on one, or an approved decline."""
    if taken is not None:
        return "declined" if taken.effect == "decline" else None
    if request.act == "tentative":
        return "tentative"
    return "accepted" if request.act == "accept" or request.accept else None


def _raise(store: Store, name: str) -> None:
    """Every other device holds an old revision from here on."""
    record = store.records[name]
    state = record.state.model_copy(update={"rev": record.state.rev + 1})
    store.records[name] = record.model_copy(update={"state": state})


def answer_invitation(  # noqa: PLR0913, PLR0917 - which one, the answer and how it was seen
    source: Source,
    provider: str,
    event_id: str,
    response: Answer,
    respond: Callable[[], str | None],
    seen: tuple[int, int] | None = None,
) -> bool:
    """Answer an invitation beside the countdown (a card, an event's details); whether the calendar was written.

    Once the calendar took the answer nothing after it can fail: the organiser has it. The same answer again writes
    nothing, and while another one is on its way a second is refused. `seen` are its start and end as the person saw
    them, in epoch seconds: one that moved since is not answered.

    Raises:
        HeinzelError: If another answer is on its way, it moved, a Decline can't be checked against the calendar, or the
            calendar refused or didn't confirm this one.
    """
    meeting, now = anchor_name(event_id, provider), clock()
    found: CalendarEvents | None = None
    with contextlib.suppress(HeinzelError):  # an unreadable calendar can still take an answer
        found = source()
    if (why := unanswerable(found, event_id, response, seen)) is not None:
        raise HeinzelError(why)
    with opened(now, act=True) as store:
        if found is not None:
            believe(store, found, now)
        held = claim(store, meeting, response, says(found, event_id), now)
    if held == "busy":
        msg = "Another answer to this invitation is on its way. Look again in a moment."
        raise HeinzelError(msg)
    if held == "same":
        return False
    outcome = tried("your calendar", lambda: respond() == response)
    with contextlib.suppress(HeinzelError), opened(clock()) as store:
        settle(store, meeting, done=bool(outcome.done), now=clock())
        if outcome.done:
            _undecline(store, meeting, response)
    if not outcome.done:
        raise (HeinzelError if outcome.done is False else UnsureError)(outcome.said)
    return True


def _undecline(store: Store, meeting: str, response: Answer) -> None:
    """The object of a meeting declined here counts again once it is accepted; every device reads it anew."""
    for name, record in list(store.records.items()):
        if record.state.to != meeting:
            continue
        done = record.state.done
        again = response != "declined" and done is not None and done.kind == "declined"
        state = record.state.model_copy(update={"rev": record.state.rev + 1, "done": None if again else done})
        store.records[name] = record.model_copy(update={"state": state, "draft": None})


_OUTCOME: dict[Answer, str] = {"accepted": "answered", "tentative": "answered", "declined": "declined"}


def _announce(extended: Extended | None, extension: Extension) -> None:
    """Tell `extended` of one extension; whatever it does, the answer stands."""
    if extended is None:
        return
    with contextlib.suppress(Exception):  # what follows an extend never fails it; the follow-up logs its own outcome
        extended(extension)


def _decide(  # noqa: PLR0913, PLR0917 - the request's parts and who speaks
    found: CalendarEvents,
    store: Store,
    request: _Request,
    writes: Writes,
    speaker: Speaker | None,
    via: Via = "device",
    made: list[Extension] | None = None,
) -> AttentionAnswer | tuple[Object, Draft]:
    """Answer `request` under the store's lock, or take out the approved draft it names to be carried out."""
    now = clock()
    item, event = _current(found, store, now, writes, speaker)
    if said_which(day_of(found, store), store, item, request, now):
        return AttentionAnswer(status=HTTPStatus.OK, body=_body(found, store, now, writes, speaker))
    about = (item, event)
    if item is None or item.id != request.id:
        first = (item, event)
        item, event = _one_of(found, store, request, now, writes, speaker)
        about = (item, event) if item is not None else first  # it moved: a new object, a new preview
        if item is not None and request.act == "join":  # the choice made it the one counted down to: go on with that
            request = request.model_copy(update={"id": item.id, "rev": item.rev})
    if about[0] is not None and (request.act == "approve" or request.key is not None):
        check = asked_again if request.act == "approve" else at_once
        plans = longer_by(found, store, about[0], writes, left_by(store, request.draft))
        again = check(found, store, about[0], about[1], request, now, plans)
        if again is not None:
            return again
    if item is None:
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    if request.act == "late" and request.minutes not in {*USUAL, late_by(day_of(found, store), now, request.id)}:
        return AttentionAnswer(status=HTTPStatus.BAD_REQUEST, body={"error": "The action is malformed"})
    return _on(found, store, (item, event), request, now, writes, speaker, via, made)


def _approved(store: Store, item: Object, event: Event | None, plans: Longer, now: datetime) -> Draft | None:
    """The draft kept for `item`, ready to go out; None when it would do something else than the person was shown."""
    kept = store.records[item.id].draft
    return None if kept is None or not as_shown(kept, item, event, now, plans) else addressed(kept, event)


def _follow_plain(store: Store, plans: Longer, request: _Request, now: datetime, made: list[Extension] | None) -> None:
    """What a stay-longer just made does for others without a preview, if it is the plain case; the display says so."""
    record = store.records[plans.item.id]
    until = record.state.target or 0
    extension = plans.until(until, now) if request.act == "extend" and plans.plain(now) else None
    if extension is None or made is None or not plans.says(until, now):
        return
    state = record.state.model_copy(update={"followed": int(now.timestamp()), "way": None})
    store.records[plans.item.id] = record.model_copy(update={"state": state})
    made.append(extension)


def went(item: str, way: Way) -> None:
    """Which way the message of a stay-longer on `item` went, for its display."""
    with contextlib.suppress(HeinzelError), opened(clock()) as store:
        record = store.records.get(item)
        if record is not None:
            state = record.state.model_copy(update={"way": way})
            store.records[item] = record.model_copy(update={"state": state})


def _on(  # noqa: PLR0913, PLR0917 - the request's parts and who speaks
    found: CalendarEvents,
    store: Store,
    about: tuple[Object, Event | None],
    request: _Request,
    now: datetime,
    writes: Writes,
    speaker: Speaker | None,
    via: Via,
    made: list[Extension] | None,
) -> AttentionAnswer | tuple[Object, Draft]:
    """Carry out `request` on the object it names, or refuse it; what an answer tells goes out after this."""
    item, event = about
    plans = longer_by(found, store, item, writes, left_by(store, request.draft))
    taken = _approved(store, item, event, plans, now) if request.act == "approve" else None
    answer = _answer_of(request, taken)
    allowed = _allowed(item, event, request, taken)
    held = "go"
    if allowed and answer is not None and event is not None:
        held = claim(store, anchor_of(event, found.provider or ""), answer, says(found, event.id), now)
    if not allowed or held == "busy":
        body = AttentionRead(object=served(found, store, item, now)).model_dump(mode="json")
        return AttentionAnswer(status=HTTPStatus.CONFLICT, body=body)
    if answer is not None:
        _raise(store, item.id)
    if taken is not None:
        # Out of the store before it is carried out: a retry or another device can't send it twice.
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": None})
    elif needs_draft(request.act, item) and (
        (draft := drafted(request.act, request.minutes, item, event, now, plans)) is not None
    ):
        store.records[item.id] = store.records[item.id].model_copy(update={"draft": draft})
        body = AttentionRead(object=served(found, store, item, now)).model_dump(mode="json")
        return AttentionAnswer(status=HTTPStatus.OK, body={**body, "draft": draft.shown()})
    elif request.act not in {"accept", "tentative"}:
        # Joining or going stands, whatever the calendar says to an answer that goes with it.
        _apply(found, store, item, event, request, now, via)
        _follow_plain(store, plans, request, now, made)
    if held == "go" and taken is not None:
        return item, taken
    if held == "go" and answer is not None and event is not None:
        return item, answering("tentative" if answer == "tentative" else "accept", item, event)
    said: dict[str, JsonValue] = {} if answer is None else {_OUTCOME[answer]: True}
    return AttentionAnswer(status=HTTPStatus.OK, body={**_body(found, store, now, writes, speaker), **said})


def _one_of(  # noqa: PLR0913, PLR0917 - the request's parts and who speaks
    found: CalendarEvents, store: Store, request: _Request, now: datetime, writes: Writes, speaker: Speaker | None
) -> tuple[Object | None, Event | None]:
    """One of several meetings at once that is not counted down to: it can be joined, declined or told how late."""
    day = day_of(found, store)
    event = named(day, request.id)
    if event is None or request.act not in {"join", "decline", "late", "approve"}:
        return None, None
    if request.act == "join":
        go_to(day, store, event)
        item, following = _current(found, store, now, writes, speaker)
        return (item, following) if following is not None and following.id == event.id else (None, None)
    item = on_its_own(day, store, event, now, speaker)
    return _offered(longer_by(found, store, item, writes), item, event, now), event


def _allowed(item: Object, event: Event | None, request: _Request, taken: Draft | None) -> bool:
    """Whether hz offered this at the revision the request saw."""
    if item.rev != request.rev:
        return False
    if request.act == "approve":
        # Who may be told can change without a new revision: the draft's act must still be offered, and still tell.
        current = taken is not None and taken.id == request.draft and taken.rev == item.rev
        return current and taken is not None and approvable(taken.act, item)
    if request.act not in item.can or (request.other is True and item.also is None):
        return False
    # A drafting or answering act without its meeting is never offered; it can't fall through to a silent change.
    concerns = (
        (needs_draft(request.act, item) and request.act != "extend")
        or request.act in {"accept", "tentative"}
        or request.accept is True
    )
    if concerns and event is None:
        return False
    return request.accept is not True or any(c.act == request.act and c.accept for c in item.choices)


def _apply(  # noqa: PLR0913, PLR0917 - the request, what it concerns and who asked
    found: CalendarEvents,
    store: Store,
    item: Object,
    event: Event | None,
    request: _Request,
    now: datetime,
    via: Via,
) -> None:
    """Carry out an act that tells nobody."""
    day = day_of(found, store)
    about = beside(day, now, item.id) if request.other is True else event
    if request.act in {"join", "onmyway", "arrived"}:
        go_to_if_asked(day, store, about)
        if about is None:
            back_to(day, store, ending(day, now, item.id))
    week_acted(store, day, item.id, request.act, about, now)
    applied = acted(found, item, resolved(day, now, store.records[item.id].state), request, now)
    _change(store, item, towards(applied, about, day.provider), via)
    if request.other is True and about is not None:
        # The one joined has an object of its own once the first is gone: joined there too.
        name = start_key(about, day.provider)
        joined = towards(State(id=name, rev=1, done=applied.done), about, day.provider)
        store.records[name] = Record(state=joined, seen="", touched=now)


def _travel(
    found: CalendarEvents, store: Store, request: _Request, writes: Writes, speaker: Speaker | None
) -> AttentionAnswer:
    """Keep the way to a meeting as a device found it; nothing else changes, and nobody is asked again."""
    now = clock()
    item = _current(found, store, now, writes, speaker)[0]
    near = [event for event in found.events if event.start < now + AROUND]
    next_one = coming(near, now, found.home, found.provider or "")
    if request.id not in {item.id if item else None, next_one.id if next_one else None}:
        return AttentionAnswer(status=HTTPStatus.NOT_FOUND, body={"error": "Not found"})
    held = store.records.get(request.id) or Record(state=State(id=request.id), seen="", touched=now)
    state = held.state.model_copy(update={"travel": request.minutes})
    store.records[request.id] = held.model_copy(update={"state": state})
    return AttentionAnswer(status=HTTPStatus.OK, body=_body(found, store, now, writes, speaker))


def _carry(  # noqa: PLR0913, PLR0917 - the approved draft's parts and who speaks
    found: CalendarEvents,
    item: Object,
    draft: Draft,
    deliver: Deliver | None,
    writes: Writes | None,
    speaker: Speaker | None,
    via: Via = "device",
    made: list[Extension] | None = None,
) -> AttentionAnswer:
    """Carry out an approved draft, then record what became of it; claim it done only when the adapter said so.

    An approved stay-longer that was carried out adds the meeting it lengthened to `made`; so does one whose message
    nobody knows about, since asking again would send a second one. What may have gone out is not kept to be sent again.

    A stay-longer that mails nobody and can't be kept was not done: what it tells others follows only after that.

    Raises:
        HeinzelError: If the stored state can't be read or written, and nothing went out.
    """
    service: Service = "your mail" if draft.effect == "message" else "your calendar"
    became = Outcome(done=False, said="Not done: this machine can't carry out the draft.")
    if deliver is not None:
        became = tried(service, lambda: deliver(draft))
    done, outcome = became.done, OUTCOME[draft.effect]
    longer: list[Extension] = []

    def save() -> dict[str, JsonValue]:
        longer.clear()
        with opened(clock(), act=True) as store:
            _settled(found, store, item, draft, done, via, longer, writes or Writes())
            return _body(found, store, clock(), writes, speaker)

    try:
        body = within_moments(save)
    except HeinzelError:
        if done is False:
            raise
        # It went out, or may have: nothing after it makes that an error, or it would be sent a second time.
        longer.clear()
        body = AttentionRead().model_dump(mode="json")
        if draft.act == "extend" and not draft.mail:
            body |= {outcome: False, "error": NOT_KEPT, "unsure": False}
            return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)
    if made is not None:
        made += longer
    body[outcome] = done
    if done:
        return AttentionAnswer(status=HTTPStatus.OK, body=body)
    body |= {"error": became.said, "unsure": done is None}
    if draft.effect != "answer" and done is False:
        body["draft"] = draft.shown()
    return AttentionAnswer(status=HTTPStatus.BAD_GATEWAY, body=body)


def _settled(  # noqa: PLR0913, PLR0917 - the draft, what it was about and what became of it
    found: CalendarEvents,
    store: Store,
    item: Object,
    draft: Draft,
    done: bool | None,
    via: Via,
    made: list[Extension] | None,
    writes: Writes,
) -> None:
    """Record what became of a draft: its answer bridges until the calendar speaks, a failed one can go out again.

    One nobody knows about (None) is gone; a stay-longer stands all the same.
    """
    now, day = clock(), day_of(found, store)
    event = next((event for event in found.events if event.id == draft.event), None)
    if done:
        settled(day, store, draft.event)
    if draft.effect != "message":
        settle(store, anchor_name(draft.event, day.provider), done=bool(done), now=now)
    record = store.records.get(item.id)
    if record is None:
        return
    if not done and (done is False or draft.act != "extend"):
        if done is False and record.draft is None and draft.effect != "answer":
            # For the revision it is shown with now, so that sending it again works.
            again = draft.model_copy(update={"rev": record.state.rev})
            store.records[item.id] = record.model_copy(update={"draft": again})
        return
    state = resolved(day_of(found, store), now, record.state)
    after = towards(approved(item, state, draft, now), event, day.provider)
    after = after if done else after.model_copy(update={"told": state.told})
    if draft.also:
        after = after.model_copy(update={"followed": int(now.timestamp()), "way": None})
    _change(store, item, after, via)
    if draft.act == "extend":
        week_acted(store, day, item.id, "extend", None, now)
    if draft.act == "extend" and made is not None and after.target is not None:
        extension = longer_by(found, store, item, writes, draft.left).until(after.target, now)
        if extension is not None:
            made.append(extension)


def _change(store: Store, item: Object, state: State, via: Via | None = None) -> None:
    """Keep `state` for `item`, raising its revision, when it differs; a finished object leaves a history line."""
    record = store.records[item.id]
    if state == record.state:
        return
    store.records[item.id] = record.model_copy(
        update={"state": state.model_copy(update={"rev": state.rev + 1}), "seen": "", "draft": None}
    )
    if state.done is not None:
        history(store.folder, item.id, state.done, via)


def _body(
    found: CalendarEvents,
    store: Store,
    now: datetime,
    writes: Writes | None,
    speaker: Speaker | None,
) -> dict[str, JsonValue]:
    current = _current(found, store, now, writes or Writes(), speaker)[0]
    shown = None if current is None else served(found, store, current, now)
    return AttentionRead(object=shown, overlap=asked_about(found, store, now, writes or Writes())).model_dump(
        mode="json"
    )


def _current(
    found: CalendarEvents,
    store: Store,
    now: datetime,
    writes: Writes,
    speaker: Speaker | None = None,
) -> tuple[Object | None, Event | None]:
    """The object to serve and the meeting after its boundary, with its record brought up to date in `records`."""
    if found.provider is None:
        return None, None
    believe(store, found, now)
    day = day_of(found, store)
    item = plan_day(day, now, speaker)
    if item is None:
        return None, None
    seen = _seen(item)
    record = store.records.get(item.id)
    if record is None:
        name, start = anchor(day, now, item.id) or ("", 0)
        store.records[item.id] = Record(state=State(id=item.id), seen=seen, touched=now, anchor=name, start=start)
        if inherited(store.records, item.id):
            return _current(found, store, now, writes, speaker)  # planned again, with what the person had set
        record = store.records[item.id]
    elif record.seen != seen:
        # An empty `seen` follows an action, which has raised `rev` itself. A draft is for one revision only: it stays,
        # so that approving it shows what it would say now (`_attention_consent`).
        rev = record.state.rev + bool(record.seen)
        state = record.state.model_copy(update={"rev": rev})
        record = record.model_copy(update={"state": state, "seen": seen, "touched": now})
    elif now - record.touched > TOUCH:
        record = record.model_copy(update={"touched": now})
    if item.done is not None and item.done.kind == "missed" and record.state.done is None:  # said once, so kept
        record = record.model_copy(update={"state": record.state.model_copy(update={"done": item.done})})
        history(store.folder, item.id, item.done)
    event = upcoming(day, now, item.id)
    store.records[item.id] = record = naming(record, event, day.provider)
    item = item.model_copy(update={"rev": record.state.rev})
    return _offered(longer_by(found, store, item, writes), item, event, now), event
