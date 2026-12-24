"""What `GET /api/org/meetings` answers: the meeting cards of every surface, decided once on the server.

The agenda, the week and the meeting countdown say what is running, what comes next and what may be done about it.
This module turns them into at most two cards, `first` (NOW, ENDED or NEXT) and `then` (THEN), with the guests grouped
by answer, so the menu bar window, the app's calendar sidebar, the footer and Today draw one thing and no client
decides "late" or "back to back" on its own. Texts ("12 min left") are made by the client from these fields.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Literal

from pydantic import AwareDatetime, Field

from heinzel import Event, Invitee
from heinzel.kernel import clean_text
from heinzel.modules.org._agenda import LOOKAHEAD_DAYS, Agenda, CalendarWeek
from heinzel.modules.org._attention_week import WeekLine
from heinzel.modules.org._invitation_service import OpenInvitation
from heinzel.services.core._attention import Changed, Object, Saved, Unread
from heinzel.services.core._attention_choices import Act, Choice, permitted
from heinzel.services.core._attention_next import After, Price
from heinzel.services.core._attention_overlap import Chain, LongRun, Overlap
from heinzel.services.core._meeting_events import COUNTED_KINDS, is_meeting, titled
from heinzel.services.core._meeting_names import end_key, start_key
from heinzel.services.core._meeting_place import meeting_place, near_places
from heinzel.spec._model import BaseModel

LATE_WINDOW = timedelta(minutes=15)
"""A meeting that started less than this long ago, with its join still offered, is one the person is late for."""
ENDED_WINDOW = timedelta(minutes=10)
"""How long after its end a meeting shows as ENDED, while the countdown still offers to extend or end it."""
BACK_TO_BACK = timedelta(seconds=60)
"""A meeting starting this soon after another ends, or sooner, follows it directly."""
WINDOW_ONLY = frozenset({"mute", "skip"})
"""The countdown's switches: the line above the cards and the countdown window have them, a card does not."""
RUNNING_ONLY = frozenset({"extend", "ended", "focus", "stay"})
"""What concerns the running meeting; everything else of the row is about the next one."""
_ORDER = {"ended": 1, "stay": 2, "extend": 3}
STILL_ON = frozenset({"rejoin", "join_still"})
"""Joining the other meeting that is still on when the running one ends: offered on the running one's card."""
_ANSWERS = ("accepted", "tentative", "pending", "declined")
_YOU = "You"

Kind = Literal["now", "next", "ended", "then", "asked"]
Relation = Literal["back_to_back", "overlap"]


class GuestGroups(BaseModel):
    """The guests of an event by their answer, as display names; the owner is first in their group, as `You`."""

    accepted: list[str] = Field(default_factory=list[str], description="Who said yes.")
    tentative: list[str] = Field(default_factory=list[str], description="Who said maybe.")
    pending: list[str] = Field(default_factory=list[str], description="Who has not answered.")
    declined: list[str] = Field(
        default_factory=list[str], description="Who said no; the windows show the count, the names are a tooltip."
    )
    unknown: list[str] = Field(
        default_factory=list[str], description="Everyone, filled instead of the four when no guest has an answer."
    )
    you: int | None = Field(
        default=None,
        description="Where the owner is in their group: 0, as they come first there (named `You`); none when the "
        "owner is not among the guests.",
    )


class MeetingCard(BaseModel):
    """One card: a meeting, how it stands now and what may be done about it."""

    kind: Kind = Field(
        description="`now` while it runs, `ended` just after, `next` before it, `then` for the second, "
        "`asked` for one you have not answered or said maybe to."
    )
    event: Event = Field(description="The meeting, as the calendar connector gave it.")
    where: str | None = Field(
        default=None,
        description="Where it is as one short line, as the countdown shows it; the event's `location` is the full "
        "text. None when the calendar names no place.",
    )
    late: bool = Field(default=False, description="`now` only: it started under 15 minutes ago and join is offered.")
    relation: Relation | None = Field(
        default=None,
        description="`then` only: `back_to_back` when it starts within a minute of the first card's end, `overlap` "
        "when it starts before that.",
    )
    guests: GuestGroups = Field(description="Its guests by answer.")
    can: list[Act] = Field(
        default_factory=list[Act],
        description="The countdown's acts for this meeting now. Empty when the countdown is off.",
    )
    choices: list[Choice] = Field(
        default_factory=list[Choice],
        description="The countdown's row for this meeting, in order, as the countdown window draws it: about the "
        "running meeting on its card, about the next one on that one's. Empty when the countdown is off.",
    )


@dataclass(frozen=True)
class Now:
    """The moment, in the person's zone, and their own address."""

    at: datetime
    me: str | None = None


class CountdownRef(BaseModel):
    """The meeting countdown's object a web action names (`attention-web-act`): its id, revision and switches."""

    id: str = Field(description="The countdown object's id.")
    rev: int = Field(description="Its revision; an action names the one it saw.")
    muted: bool = Field(description="Whether sounds are off for it.")
    skip: bool = Field(description="Whether it shows no window and makes no sound.")
    going: bool = Field(default=False, description="Whether you are on your way: nothing presses any more.")
    pause: bool = Field(default=False, description="Whether you take a short break until `go_at`.")
    go_at: int | None = Field(default=None, description="When to set out for the next meeting, in epoch seconds.")
    after: After | None = Field(default=None, description="What follows the running meeting.")
    prices: list[Price] = Field(default_factory=list[Price], description="What each stay-longer costs.")
    extended: int = Field(default=0, description="How often the running meeting was made longer already.")
    then: Chain | None = Field(default=None, description="What follows the next meeting without a break.")
    followed: str | None = Field(
        default=None, description="What a stay-longer without a preview tells others and moves, for a minute."
    )
    runs_until: int | None = Field(
        default=None, description="The running meeting's own end, while the next one starts before it."
    )


class MeetingCards(BaseModel):
    """The cards of every surface, and what they need to say so in words."""

    v: Literal[1] = Field(default=1, description="The body's version.")
    now: AwareDatetime = Field(description="When it was read.")
    timezone: str | None = Field(default=None, description="Your IANA time zone when known.")
    first: MeetingCard | None = Field(description="NOW, ENDED or NEXT; none when nothing is running or coming.")
    then: MeetingCard | None = Field(description="THEN: the meeting after the first, until the end of tomorrow.")
    asked: MeetingCard | None = Field(
        default=None,
        description="A meeting you have not answered or said maybe to, before the next settled one: named as such, "
        "never as the next one.",
    )
    unanswered: int = Field(default=0, description="How many invitations until the end of tomorrow are unanswered.")
    answerable: bool = Field(default=False, description="Whether an invitation can be answered from here.")
    web_label: str | None = Field(
        default=None, description="The calendar's name for `Open in ...`, e.g. Google Calendar."
    )
    web_today: str | None = Field(default=None, description="The https address of today in the calendar's web app.")
    countdown_target: int | None = Field(
        default=None, description="The epoch second the countdown counts to, while one runs."
    )
    countdown: CountdownRef | None = Field(
        default=None, description="The countdown object to act on; none when the countdown is off or finished."
    )
    saved: Saved | None = Field(default=None, description="That a meeting was ended early; for half a minute.")
    problem: str | None = Field(default=None, description="Why there are no cards: no calendar, or it can't be read.")
    fix: str | None = Field(default=None, description="The command that connects a calendar, when none is.")
    overlap: Overlap | None = Field(
        default=None, description="Accepted meetings that overlap: which one do you go to, asked or answered."
    )
    long_run: LongRun | None = Field(
        default=None, description="Before the day's first meeting: two hours or more of meetings without a break."
    )
    notice: Changed | None = Field(default=None, description="That a meeting moved or was cancelled, for a minute.")
    invitations: list[OpenInvitation] = Field(
        default_factory=list[OpenInvitation], description="The invitations of the next days you have not answered."
    )
    week: WeekLine | None = Field(
        default=None, description="How this week's meetings ended, once there is something to say; for you alone."
    )
    unread: Unread | None = Field(
        default=None, description="Since when a calendar can't be read, so that no empty screen looks like a free day."
    )


def _name(guest: Invitee) -> str:
    return " ".join(clean_text(guest.name or guest.email or "").split())


def _key(guest: Invitee) -> str:
    return (guest.email or "").casefold() or _name(guest).casefold()


def _is_owner(event: Event, guest: Invitee, owner_email: str | None) -> bool:
    email = (guest.email or "").casefold()
    if not email:
        return False
    known: set[str] = {owner_email.casefold()} if owner_email else set()
    if event.organized_by_user and event.organizer is not None and event.organizer.email:
        known.add(event.organizer.email.casefold())
    return email in known


def guest_groups(event: Event, owner_email: str | None) -> GuestGroups:
    """The guests of `event` by answer; the owner first in their group as `You`; one entry per address.

    A guest without an answer in an event where nobody has one is `unknown`, and everyone is listed there. The owner's
    own answer is `event.response` when the attendee entry carries none.
    """
    seen: dict[str, Invitee] = {}
    for guest in event.attendees:
        key = _key(guest)
        if not key:
            continue
        held = seen.get(key)
        if held is None or (held.response is None and guest.response is not None):
            seen[key] = guest
    guests = list(seen.values())
    known = any(g.response is not None for g in guests)
    groups: dict[str, list[str]] = {name: [] for name in (*_ANSWERS, "unknown")}
    you = False
    for guest in guests:
        owner = _is_owner(event, guest, owner_email)
        answer = guest.response or (event.response if owner else None)
        group = (answer if answer in _ANSWERS else "pending") if known else "unknown"
        name = _YOU if owner else _name(guest)
        if not name:
            continue
        if owner:
            groups[group].insert(0, name)
            you = True
        else:
            groups[group].append(name)
    return GuestGroups(**groups, you=0 if you else None)


def _plain(events: Iterable[Event]) -> list[Event]:
    """Meetings that count, by the countdown's rule (`is_meeting`)."""
    return [e for e in events if is_meeting(e)]


def _pool(agenda: Agenda, week: CalendarWeek | None) -> list[Event]:
    found: dict[tuple[str, datetime], Event] = {}
    each = [*(week.events if week is not None else ()), *(e for e in (agenda.current, agenda.next) if e is not None)]
    for event in _plain(Event.model_validate(e.model_dump(exclude={"calendar_id", "where"})) for e in each):
        found.setdefault((event.id, event.start.astimezone(UTC)), event)
    return sorted(found.values(), key=lambda e: (e.start.astimezone(UTC), e.id))


def _offer(item: Object | None, event: Event, provider: str) -> list[Choice]:
    """The part of the countdown's row that is about `event`; empty when its object is about other meetings.

    Only the names tell: another meeting may have the same title and time, and an act on it would go to the wrong one.
    """
    if item is None or item.done is not None:
        return []
    # An object that counts to a meeting's end is named after it, whatever stands behind its title.
    if item.current is not None and item.id == end_key(event, provider):
        # Stay longer and Meeting ended stand on the running meeting's own card, both in sight.
        mine = [choice for choice in item.choices if choice.act in RUNNING_ONLY or choice.word in STILL_ON]
        # Ending is the easiest click, staying longer the last.
        mine.sort(key=lambda choice: _ORDER.get(choice.act, 0))
        return [choice.model_copy(update={"more": False}) for choice in mine]
    if item.next is None or item.next.id != start_key(event, provider):
        return []
    row = item.choices if item.either is None else item.either  # two start then: each has its own acts beside this
    return [choice for choice in row if choice.act not in RUNNING_ONLY | WINDOW_ONLY]


def _acts(row: list[Choice]) -> list[Act]:
    return [act for act in permitted(row) if act not in WINDOW_ONLY]


def _card(kind: Kind, event: Event, owner_email: str | None, item: Object | None, provider: str) -> MeetingCard:
    row = _offer(item, event, provider)
    return MeetingCard(kind=kind, event=event, guests=guest_groups(event, owner_email), can=_acts(row), choices=row)


def _is_late(event: Event, now: datetime, item: Object | None, row: list[Choice]) -> bool:
    """Late: it began under 15 minutes ago, Join is still offered and you are not on your way or unsure of it."""
    if item is None or item.mode != "free" or item.level != "full":
        return False
    elapsed = now.astimezone(UTC) - event.start.astimezone(UTC)
    return timedelta() <= elapsed < LATE_WINDOW and any(choice.act == "join" and choice.enabled for choice in row)


def _ended(pool: list[Event], now: datetime, item: Object | None, provider: str) -> Event | None:
    """The latest meeting that ended under ten minutes ago, while the countdown offers to extend or end it."""
    instant = now.astimezone(UTC)
    gone = [e for e in pool if instant - ENDED_WINDOW < e.end.astimezone(UTC) <= instant]
    if not gone or item is None or item.done is not None:
        return None
    last = max(gone, key=lambda e: (e.end.astimezone(UTC), e.start.astimezone(UTC), e.id))
    found = _counted(last, gone, item, provider) or last
    return found if any(choice.act in RUNNING_ONLY for choice in _offer(item, found, provider)) else None


def _then(pool: list[Event], first: Event, now: datetime, cutoff: datetime) -> Event | None:
    after = max(now.astimezone(UTC), first.start.astimezone(UTC))
    later = [e for e in pool if titled(e) and after < e.start.astimezone(UTC) < cutoff and not _same(e, first)]
    return min(later, key=lambda e: (e.start.astimezone(UTC), e.id), default=None)


def _counted(shown: Event | None, pool: list[Event], item: Object | None, provider: str) -> Event | None:
    """Of the meetings at the time of `shown`, the one the countdown counts: only that one has acts."""
    if shown is None or item is None:
        return shown
    names = {item.id, "" if item.next is None else item.next.id}
    for event in pool:
        runs = event.end == shown.end and end_key(event, provider) in names
        if titled(event) and event.start == shown.start and (runs or start_key(event, provider) in names):
            return event
    return shown


def _same(one: Event, other: Event) -> bool:
    return one.id == other.id and one.start == other.start


def _relation(first: Event, second: Event) -> Relation | None:
    gap = second.start.astimezone(UTC) - first.end.astimezone(UTC)
    if gap < timedelta():
        return "overlap"
    return "back_to_back" if gap < BACK_TO_BACK else None


def _going(
    pool: list[Event], shown: tuple[Event | None, Event | None], aside: frozenset[str], now: datetime
) -> tuple[list[Event], Event | None, Event | None]:
    """The meetings, the running and the coming one without those set aside for another one."""
    left = [event for event in pool if event.id not in aside]
    mine = [event for event in left if titled(event) and event.end > now]
    current, coming = shown
    if current is not None and current.id in aside:
        current = max((e for e in mine if e.start <= now), key=lambda e: (e.start, e.id), default=None)
    if coming is not None and coming.id in aside:
        coming = min((e for e in mine if e.start > now), key=lambda e: (e.start, e.id), default=None)
    return left, current, coming


def read_meetings(  # noqa: PLR0913 - the reads, the person and what they set aside
    agenda: Agenda,
    week: CalendarWeek | None,
    attention: Object | None,
    now: datetime,
    owner_email: str | None = None,
    *,
    aside: frozenset[str] = frozenset(),
    known: Sequence[Event] = (),
) -> MeetingCards:
    """The two cards of `now`: what runs (or just ended, or comes next) and what follows.

    `attention` is the meeting countdown's object, or None while that feature is off or shows nothing: then no card is
    late and none offers an action. The rules, in order: a running meeting is NOW (late when it began under 15
    minutes ago and join is still offered); else a meeting that ended under 10 minutes ago and may still be extended or
    ended is ENDED; else the next one is NEXT. THEN is the meeting after it before the end of tomorrow, marked
    `back_to_back` or `overlap` against the first card's end. A meeting whose id is in `aside`, because the person goes
    to another one at that time, is none of them. `known` are the countdown's own events, which hold what a calendar
    that can't be read now said last: the week does not, so a meeting that just ended is looked for there too.
    """
    empty = MeetingCards(
        now=now,
        timezone=agenda.timezone,
        first=None,
        then=None,
        unanswered=agenda.unanswered,
        answerable=agenda.writable is True,
        web_label=agenda.web_label,
        web_today=agenda.web_today,
        countdown_target=None if attention is None or attention.done is not None else attention.target,
        countdown=None
        if attention is None or attention.done is not None
        else CountdownRef(
            id=attention.id,
            rev=attention.rev,
            muted=attention.muted,
            skip=attention.skip,
            going=attention.mode == "going",
            pause=attention.pause,
            go_at=attention.go_at,
            after=attention.after,
            prices=attention.prices,
            extended=attention.extended,
            then=attention.then,
            runs_until=attention.runs_until,
            followed=attention.followed,
        ),
        saved=None if attention is None else attention.saved,
        problem=agenda.problem,
        fix=agenda.fix if agenda.problem is not None else None,
    )
    if agenda.problem is not None:
        return empty
    pool, provider = _pool(agenda, week), agenda.calendar or ""
    cutoff = datetime.combine(now.date() + timedelta(days=LOOKAHEAD_DAYS), time(), tzinfo=now.tzinfo).astimezone(UTC)
    first: MeetingCard | None
    current, coming = (e if e is not None and e.kind in COUNTED_KINDS else None for e in (agenda.current, agenda.next))
    pool, current, coming = _going(pool, (current, coming), aside, now)
    current, coming = (_counted(event, pool, attention, provider) for event in (current, coming))
    lately = [*pool, *(e for e in _plain(known) if e.id not in aside and not any(_same(e, other) for other in pool))]
    if current is not None:
        card = _card("now", current, owner_email, attention, provider)
        first = card.model_copy(update={"late": _is_late(current, now, attention, card.choices)})
    elif (gone := _ended(lately, now, attention, provider)) is not None:
        first = _card("ended", gone, owner_email, attention, provider)
    elif coming is not None:
        first = _card("next", coming, owner_email, attention, provider)
    else:
        first = None
    asked = None if agenda.asked is None else _card("asked", agenda.asked, owner_email, attention, provider)
    then: MeetingCard | None = None
    if (
        first is not None
        and (follow := _counted(_then(pool, first.event, now, cutoff), pool, attention, provider)) is not None
    ):
        then = _card("then", follow, owner_email, attention, provider).model_copy(
            update={"relation": _relation(first.event, follow)}
        )
    events: list[Event] = list(week.events) if week is not None else []

    def placed(card: MeetingCard | None) -> MeetingCard | None:
        if card is None or not card.event.location:
            return card
        near = near_places(events, card.event.start, agenda.timezone)
        return card.model_copy(update={"where": meeting_place(card.event, near)})

    return empty.model_copy(update={"first": placed(first), "then": placed(then), "asked": placed(asked)})
