"""What `GET /api/org/meetings` answers: the meeting cards of every surface, decided once on the server.

The agenda, the week and the meeting countdown say what is running, what comes next and what may be done about it.
This module turns them into at most two cards, `first` (NOW, ENDED or NEXT) and `then` (THEN), with the guests grouped
by answer, so the menu bar window, the app's calendar sidebar, the footer and Today draw one thing and no client
decides "late" or "back to back" on its own. Texts ("12 min left") are made by the client from these fields.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, time, timedelta
from typing import Literal, cast

from pydantic import AwareDatetime, BaseModel, Field

from heinzel import Event, Invitee
from heinzel.kernel import clean_text
from heinzel.modules.org._agenda import LOOKAHEAD_DAYS, Agenda, CalendarWeek
from heinzel.services.core._attention import Act, Object

LATE_WINDOW = timedelta(minutes=15)
"""A meeting that started less than this long ago, with its join still offered, is one the person is late for."""
ENDED_WINDOW = timedelta(minutes=10)
"""How long after its end a meeting shows as ENDED, while the countdown still offers to extend or end it."""
BACK_TO_BACK = timedelta(seconds=60)
"""A meeting starting this soon after another ends, or sooner, follows it directly."""
OFFERED: tuple[Act, ...] = ("join", "late", "decline", "extend", "ended", "gonext")
"""The countdown's actions a card passes on; `mute` and `skip` belong to the countdown window alone."""
_DECLINED = {"cancelled", "canceled"}
_ANSWERS = ("accepted", "tentative", "pending", "declined")
_YOU = "You"

Kind = Literal["now", "next", "ended", "then"]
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

    kind: Kind = Field(description="`now` while it runs, `ended` just after, `next` before it, `then` for the second.")
    event: Event = Field(description="The meeting, as the calendar connector gave it.")
    late: bool = Field(default=False, description="`now` only: it started under 15 minutes ago and join is offered.")
    relation: Relation | None = Field(
        default=None,
        description="`then` only: `back_to_back` when it starts within a minute of the first card's end, `overlap` "
        "when it starts before that.",
    )
    guests: GuestGroups = Field(description="Its guests by answer.")
    can: list[Act] = Field(
        default_factory=list[Act],
        description="What the meeting countdown offers for this meeting now: join, late, decline, extend, ended, "
        "gonext. Empty when the countdown is off.",
    )


class CountdownRef(BaseModel):
    """The meeting countdown's object a web action names (`attention-web-act`): its id, revision and switches."""

    id: str = Field(description="The countdown object's id.")
    rev: int = Field(description="Its revision; an action names the one it saw.")
    muted: bool = Field(description="Whether sounds are off for it.")
    skip: bool = Field(description="Whether it shows no window and makes no sound.")


class MeetingCards(BaseModel):
    """The cards of every surface, and what they need to say so in words."""

    v: Literal[1] = Field(default=1, description="The body's version.")
    now: AwareDatetime = Field(description="When it was read.")
    timezone: str | None = Field(default=None, description="Your IANA time zone when known.")
    first: MeetingCard | None = Field(description="NOW, ENDED or NEXT; none when nothing is running or coming.")
    then: MeetingCard | None = Field(description="THEN: the meeting after the first, until the end of tomorrow.")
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
    problem: str | None = Field(default=None, description="Why there are no cards: no calendar, or it can't be read.")
    fix: str | None = Field(default=None, description="The command that connects a calendar, when none is.")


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
    for guest in cast("list[Invitee]", event.attendees):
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


_MEETING_KINDS = frozenset({"default", "from_gmail"})
"""Only these kinds are meetings; focus time, out of office, working location, tasks and birthdays are not."""


def _plain(events: Iterable[Event]) -> list[Event]:
    """Meetings that count: not all-day, cancelled or declined, with a real span."""
    return [
        e
        for e in events
        if not e.all_day
        and e.kind in _MEETING_KINDS
        and e.status.casefold() not in _DECLINED
        and e.response != "declined"
        and e.start.astimezone(UTC) < e.end.astimezone(UTC)
    ]


def _pool(agenda: Agenda, week: CalendarWeek | None) -> list[Event]:
    found: dict[tuple[str, datetime], Event] = {}
    each = [*(week.events if week is not None else ()), *(e for e in (agenda.current, agenda.next) if e is not None)]
    for event in _plain(Event.model_validate(e.model_dump(exclude={"calendar_id"})) for e in each):
        found.setdefault((event.id, event.start.astimezone(UTC)), event)
    return sorted(found.values(), key=lambda e: (e.start.astimezone(UTC), e.id))


def _title(event: Event) -> str:
    """How the countdown names the meeting, so its object can be matched to an event."""
    return " ".join(clean_text(event.title).split())[:120] or "(no title)"


def _about(item: Object, event: Event, kind: Kind) -> bool:
    """Whether the countdown's object is about `event`: its running meeting, or the one it counts down to."""
    if item.mode in {"meet-none", "meet-follow"}:
        return kind in {"now", "ended"} and item.current is not None and item.current.title == _title(event)
    # Free or going: the object counts to a start; a meeting that has just begun is still that one.
    return kind in {"now", "next"} and item.next_start == int(event.start.timestamp())


def _offer(item: Object | None, event: Event, kind: Kind) -> list[Act]:
    """The countdown's actions for `event` when its object is about this meeting; empty otherwise."""
    if item is None or item.done is not None or not _about(item, event, kind):
        return []
    return [act for act in item.can if act in OFFERED]


def _card(kind: Kind, event: Event, owner_email: str | None, item: Object | None, *, late: bool = False) -> MeetingCard:
    return MeetingCard(
        kind=kind,
        event=event,
        late=late,
        guests=guest_groups(event, owner_email),
        can=_offer(item, event, kind) if kind != "then" else [],
    )


def _is_late(event: Event, now: datetime, can: list[Act]) -> bool:
    elapsed = now.astimezone(UTC) - event.start.astimezone(UTC)
    return timedelta() <= elapsed < LATE_WINDOW and "join" in can


def _ended(pool: list[Event], now: datetime, item: Object | None) -> Event | None:
    """The latest meeting that ended under ten minutes ago, while the countdown offers to extend or end it."""
    instant = now.astimezone(UTC)
    gone = [e for e in pool if instant - ENDED_WINDOW < e.end.astimezone(UTC) <= instant]
    if not gone or item is None or item.done is not None:
        return None
    found = max(gone, key=lambda e: (e.end.astimezone(UTC), e.start.astimezone(UTC), e.id))
    return found if {"extend", "ended"} & set(_offer(item, found, "ended")) else None


def _then(pool: list[Event], first: Event, now: datetime, cutoff: datetime) -> Event | None:
    after = max(now.astimezone(UTC), first.start.astimezone(UTC))
    later = [
        e for e in pool if e.start.astimezone(UTC) > after and e.start.astimezone(UTC) < cutoff and not _same(e, first)
    ]
    return min(later, key=lambda e: (e.start.astimezone(UTC), e.id), default=None)


def _same(one: Event, other: Event) -> bool:
    return one.id == other.id and one.start == other.start


def _relation(first: Event, second: Event) -> Relation | None:
    gap = second.start.astimezone(UTC) - first.end.astimezone(UTC)
    if gap < timedelta():
        return "overlap"
    return "back_to_back" if gap < BACK_TO_BACK else None


def read_meetings(
    agenda: Agenda,
    week: CalendarWeek | None,
    attention: Object | None,
    now: datetime,
    owner_email: str | None = None,
) -> MeetingCards:
    """The two cards of `now`: what runs (or just ended, or comes next) and what follows.

    `attention` is the meeting countdown's object, or None while that feature is off or shows nothing: then no card is
    late and none offers an action. The rules, in order: a running meeting is NOW (late when it began under 15
    minutes ago and join is still offered); else a meeting that ended under 10 minutes ago and may still be extended or
    ended is ENDED; else the next one is NEXT. THEN is the meeting after it before the end of tomorrow, marked
    `back_to_back` or `overlap` against the first card's end.
    """
    empty = MeetingCards(
        now=now,
        timezone=agenda.timezone,
        first=None,
        then=None,
        web_label=agenda.web_label,
        web_today=agenda.web_today,
        countdown_target=None if attention is None or attention.done is not None else attention.target,
        countdown=None
        if attention is None or attention.done is not None
        else CountdownRef(id=attention.id, rev=attention.rev, muted=attention.muted, skip=attention.skip),
        problem=agenda.problem,
        fix=agenda.fix if agenda.problem is not None else None,
    )
    if agenda.problem is not None:
        return empty
    pool = _pool(agenda, week)
    cutoff = datetime.combine(now.date() + timedelta(days=LOOKAHEAD_DAYS), time(), tzinfo=now.tzinfo).astimezone(UTC)
    first: MeetingCard | None
    current, coming = (e if e is not None and e.kind in _MEETING_KINDS else None for e in (agenda.current, agenda.next))
    if current is not None:
        card = _card("now", current, owner_email, attention)
        first = card.model_copy(update={"late": _is_late(current, now, card.can)})
    elif (gone := _ended(pool, now, attention)) is not None:
        first = _card("ended", gone, owner_email, attention)
    elif coming is not None:
        first = _card("next", coming, owner_email, attention)
    else:
        first = None
    then: MeetingCard | None = None
    if first is not None and (follow := _then(pool, first.event, now, cutoff)) is not None:
        then = _card("then", follow, owner_email, None).model_copy(update={"relation": _relation(first.event, follow)})
    return empty.model_copy(update={"first": first, "then": then})
