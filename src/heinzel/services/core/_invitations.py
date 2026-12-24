"""New, changed and cancelled invitations: what waits, what is shown now and what the day looks like then (ADR 0190).

Pure planning, like the countdown's: no provider access, storage or clock reads. An invitation is known by its
occurrence, not by its time, so one that moves is changed and never new. What is found on the first read ever is known
without a word; a calendar that could not be read cancels nothing.
"""

import hashlib
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import ConfigDict, Field

from heinzel.services.core._meeting_events import is_meeting, meetings, titled
from heinzel.services.core._meeting_place import meeting_place
from heinzel.spec._calendar import Event
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

FAR = timedelta(days=7)
"""An invitation further ahead never shows by itself: it is in the list, and in the morning card on its day before."""
SOON = timedelta(minutes=30)
"""One that starts this soon comes first, as soon as you are free."""
FREE_FOR = timedelta(minutes=5)
"""You are free when no meeting of yours runs and none starts this soon."""
BREAK = timedelta(minutes=5)
"""Less than this between two meetings is no break."""
SEVERAL = 2
"""More than this many waiting become one card."""
LISTED = 50
TITLE_LIMIT = 120

Kind = Literal["new", "changed", "cancelled"]
Standing = Literal["waiting", "folded", "done"]
Shows = Literal["one", "several", "morning"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class Known(_Record):
    """What is remembered of one invitation between two reads."""

    start: int
    end: int
    answer: str | None = None
    kind: Kind = "new"
    standing: Standing = "waiting"
    was: int | None = Field(default=None, description="Its start before it moved.")
    since: int = Field(description="When it was first seen like this, in epoch seconds.")


class DayLine(_Record):
    """One fact about your day at that time; the client words it."""

    kind: Literal["free", "overlaps", "focus", "away", "right_after", "right_before", "outside_hours"] = Field(
        description="Free, overlapping a meeting of yours, in your focus time or time off, without a break after or "
        "before a meeting, or outside your hours."
    )
    title: str | None = Field(default=None, description="The meeting it touches; null when that one is private.")
    start: int | None = Field(default=None, description="That meeting's start, in epoch seconds.")
    end: int | None = Field(default=None, description="That meeting's end, in epoch seconds.")


class Invitation(_Record):
    """One invitation as every client draws it."""

    id: str = Field(description="A digest naming this occurrence, never the provider's event id.")
    kind: Kind = Field(description="New, changed (it moved after you accepted), or cancelled.")
    title: str | None = Field(description="Its title; null for a private one.")
    start: int = Field(description="When it starts, in epoch seconds.")
    end: int = Field(description="When it ends, in epoch seconds.")
    was: int | None = Field(default=None, description="When it started before it moved.")
    who: str | None = Field(default=None, description="Who asks, by display name; never an address.")
    where: str | None = Field(default=None, description="Where it is as one short line.")
    repeats: bool = Field(default=False, description="Whether it is one date of a series; an answer is for this date.")
    day: DayLine = Field(description="What your day looks like then.")


class Card(_Record):
    """What pops up now: small, still and silent."""

    id: str = Field(description="A digest of what it shows; the same card keeps its id.")
    shows: Shows = Field(description="One invitation, several at once, or the morning's review.")
    invitations: list[Invitation] = Field(description="What it goes through, in order; overlapping ones first.")
    overlaps: int = Field(description="How many of them overlap a meeting of yours.")


def key(event: Event, provider: str) -> str:
    """The name of one occurrence that a new time does not change."""
    occurrence = "" if event.original_start is None else event.original_start.astimezone(UTC).isoformat()
    # A date of a series is known by the series and its first time; without that time only by its own id.
    identity = f"{provider}\0{(event.ical_uid if occurrence else None) or event.id}\0{occurrence}"
    return hashlib.sha256(identity.encode()).hexdigest()[:16]


def _epoch(moment: datetime) -> int:
    return int(moment.timestamp())


def _cancelled(event: Event) -> bool:
    return event.status.casefold() in {"cancelled", "canceled"}


def asks(event: Event) -> bool:
    """Whether `event` is an invitation someone else waits for your answer to."""
    return event.response == "pending" and not event.organized_by_user and is_meeting(event)


def remember(known: dict[str, Known] | None, events: Iterable[Event], now: datetime, provider: str) -> dict[str, Known]:
    """What is known after this read; `known` is None before the first one ever, which makes nothing new.

    An invitation that is not among `events` stays as it was until it is over: a calendar may have been unreadable.
    """
    instant = _epoch(now)
    after = {name: held for name, held in (known or {}).items() if held.end > instant}
    for event in events:
        if _epoch(event.end) <= instant:
            continue
        name, held = key(event, provider), after.get(key(event, provider))
        start, end = _epoch(event.start), _epoch(event.end)
        if _cancelled(event):
            if held is not None and held.answer == "accepted" and held.kind != "cancelled":
                after[name] = held.model_copy(update={"kind": "cancelled", "standing": "waiting", "since": instant})
            elif held is not None and held.kind != "cancelled":
                del after[name]
            continue
        if event.response is None or event.organized_by_user or not (is_meeting(event) or event.response == "declined"):
            continue
        fresh = Known(start=start, end=end, answer=event.response, since=instant)
        if held is None:
            standing: Standing = "done" if not asks(event) else "folded" if known is None else "waiting"
            after[name] = fresh.model_copy(update={"standing": standing})
        elif not asks(event):
            after[name] = fresh.model_copy(update={"standing": "done", "since": held.since})
        elif held.start != start or held.answer in {"accepted", "tentative", "declined"}:
            # It moved, or it asks again: said once more, with the time you had agreed to.
            agreed = held.answer == "accepted" and held.start != start
            was = held.start if agreed else held.was
            after[name] = fresh.model_copy(update={"kind": "changed" if was is not None else "new", "was": was})
        else:
            after[name] = held.model_copy(update={"end": end})
    return after


def day_line(event: Event, events: list[Event], hours: tuple[int, int] | None = None) -> DayLine:
    """What your day looks like at `event`, the first that holds of these.

    An overlap with a meeting, your time off or focus time, a missing break, your hours, else free.
    """
    mine = [other for other in meetings(events) if titled(other) and other.id != event.id]
    for other in mine:
        if other.start < event.end and event.start < other.end:
            return _touching("overlaps", other)
    blocks = [other for other in events if _away(other) and other.start < event.end and event.start < other.end]
    if blocks:
        block = min(blocks, key=lambda other: (other.kind != "out_of_office", other.start))
        return _touching("away" if block.kind == "out_of_office" else "focus", block)
    for other in mine:
        if timedelta(0) <= event.start - other.end < BREAK:
            return _touching("right_after", other)
        if timedelta(0) <= other.start - event.end < BREAK:
            return _touching("right_before", other)
    if hours is not None and not _within(event.start, event.end, hours):
        return DayLine(kind="outside_hours")
    return DayLine(kind="free")


def _touching(kind: Literal["overlaps", "focus", "away", "right_after", "right_before"], other: Event) -> DayLine:
    return DayLine(kind=kind, title=_title(other), start=_epoch(other.start), end=_epoch(other.end))


def _within(start: datetime, end: datetime, hours: tuple[int, int]) -> bool:
    """Whether a span lies in the working hours of a working day, in the zone its start carries."""
    first, last = hours
    opens = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=first)
    closes = start.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=last)
    return start.weekday() < 5 and opens <= start and end <= closes  # noqa: PLR2004 - Saturday


def _title(event: Event) -> str | None:
    return None if event.private else (" ".join(clean_text(event.title).split())[:TITLE_LIMIT] or "(no title)")


def _who(event: Event) -> str | None:
    name = " ".join(clean_text((event.organizer.name if event.organizer else None) or "").split())[:TITLE_LIMIT]
    return name if name and "@" not in name else None


def invitation(event: Event, held: Known, events: list[Event], hours: tuple[int, int] | None, name: str) -> Invitation:
    """`event` as the clients draw it."""
    return Invitation(
        id=name,
        kind=held.kind,
        title=_title(event),
        start=_epoch(event.start),
        end=_epoch(event.end),
        was=held.was,
        who=_who(event),
        where=None if event.private else meeting_place(event),
        repeats=event.original_start is not None,
        day=DayLine(kind="free") if held.kind == "cancelled" else day_line(event, events, hours),
    )


def listed(
    known: dict[str, Known], events: list[Event], now: datetime, provider: str, hours: tuple[int, int] | None = None
) -> list[Invitation]:
    """Every invitation without an answer, by start, so nothing is lost; a series shows its next date."""
    found: list[Invitation] = []
    series: set[str] = set()
    for event in sorted(events, key=lambda event: (event.start, event.id)):
        name = key(event, provider)
        if not asks(event) or event.end <= now or name not in known:
            continue
        if event.original_start is not None and event.ical_uid:
            if event.ical_uid in series:
                continue
            series.add(event.ical_uid)
        found.append(invitation(event, known[name], events, hours, name))
    return found[:LISTED]


def card(  # noqa: PLR0913 - what is known, the day, and whether something else is shown
    known: dict[str, Known],
    events: list[Event],
    now: datetime,
    *,
    provider: str,
    hours: tuple[int, int] | None = None,
    morning_done: bool = True,
    counting: bool = False,
) -> Card | None:
    """What pops up at an aware instant in your own time zone, or None.

    Nothing while a countdown is shown (`counting`), while a meeting, focus time or time off runs, just before a
    meeting, and outside your working hours. Otherwise the morning's review once a working day (`morning_done` says it
    was shown), one card for more than `SEVERAL` at once, else the one that waits longest; what starts within `SOON`
    comes first in each.
    """
    if counting or not _free(events, now) or (hours is not None and not _within(now, now, hours)):
        return None
    everything = listed(known, events, now, provider, hours)
    waiting = [item for item in everything if known[item.id].standing == "waiting"]
    waiting += _gone(known, events, now, provider)
    near = [item for item in waiting if item.start <= _epoch(now + FAR)]
    soon = _epoch(now + SOON)
    if not morning_done:
        until = _epoch((now + timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0))
        review = [item for item in everything if item.start < until]
        if review:
            return _made("morning", review, soon)
    if len(near) > SEVERAL:
        return _made("several", near, soon)
    if not near:
        return None
    first = min(near, key=lambda item: (*_urgency(item, soon), known[item.id].since, item.start, item.id))
    return _made("one", [first], soon)


def _urgency(item: Invitation, soon: int) -> tuple[bool, int]:
    """What starts soon before everything else, the earliest first."""
    urgent = item.kind != "cancelled" and item.start <= soon
    return not urgent, item.start if urgent else 0


def _gone(known: dict[str, Known], events: list[Event], now: datetime, provider: str) -> list[Invitation]:
    """The meetings you had accepted that were cancelled and not said yet."""
    return [
        invitation(event, held, events, None, name)
        for event in events
        if _cancelled(event) and event.start > now
        for name in (key(event, provider),)
        if (held := known.get(name)) is not None and held.kind == "cancelled" and held.standing == "waiting"
    ]


def _free(events: list[Event], now: datetime) -> bool:
    """Whether nothing of yours runs: no meeting (or one about to start), no focus time and no time off."""
    if any(event.start - FREE_FOR <= now < event.end for event in meetings(events) if titled(event)):
        return False
    return not any(event.start <= now < event.end for event in events if _away(event))


def _away(event: Event) -> bool:
    """Your own focus time or time off, all day too; not a colleague's in a shared calendar."""
    foreign = event.response is None and not event.organized_by_user and event.organizer is not None
    quiet = event.kind in {"focus_time", "out_of_office"} and not foreign
    return quiet and not _cancelled(event) and event.response != "declined"


def _made(shows: Shows, found: list[Invitation], soon: int) -> Card:
    ordered = sorted(found, key=lambda item: (*_urgency(item, soon), item.day.kind != "overlaps", item.start, item.id))
    names = hashlib.sha256("\0".join([shows, *sorted(f"{i.id}{i.start}{i.kind}" for i in found)]).encode())
    return Card(
        id=names.hexdigest()[:16],
        shows=shows,
        invitations=ordered,
        overlaps=sum(item.day.kind == "overlaps" for item in ordered),
    )
