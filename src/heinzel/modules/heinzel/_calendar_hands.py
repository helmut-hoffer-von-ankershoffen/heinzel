"""What hz does in its person's calendar for a Heinzel: put, change, cancel, and take that back (ADR 0248).

hz finds the entry itself, by the words its person used, and tells the Heinzel no other title: so "move the dentist"
brings nobody else's words into the turn. Each thing that was done is kept with how the entry stood before and after.
Undo works from that, and never over a change somebody made since.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.org._agenda",
    "heinzel.modules.org._models",
]

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, cast
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, ConfigDict, Field, ValidationError

from heinzel import Calendar, Event, EventChange, EventDraft, HeinzelError, NotSupportedError, Window
from heinzel.modules.org._agenda import CALENDAR, Bindings, local_now
from heinzel.modules.org._models import OrgSettings
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import CalendarSource
    from heinzel.kernel import CalendarSources
    from heinzel.modules.org._agenda import CalendarWeekEvent, Chosen

LOOKS_AHEAD: Final = 92
"""Days from today in which hz looks for an entry its person names without a day."""
GONE: Final = "The entry is not in the calendar any more"
SINCE: Final = "The entry was changed since, so nothing was done. Change it in the calendar itself"
THEIRS: Final = (
    "Nothing was done: this entry belongs to somebody else, who alone can move or cancel it. Your person can answer "
    "the invitation on its page in the calendar."
)
ELSEWHERE: Final = (
    "Nothing was done: this entry is in another of your person's calendars, and hz changes only the main one. They "
    "change it in the calendar itself."
)
NOTES_HIDDEN: Final = (
    "Nothing was done: hz can't see all of this entry's notes, for it is private or they are long, and it does not "
    "write over what it can't see. A file can still be linked in them; new notes are written in the calendar itself."
)
_LINE_TOO_LONG: Final = (
    "Nothing was done: the title or the place, the old one or the new one, has 300 characters or more, and Undo could "
    "not bring it back whole. Take a shorter one, or change it in the calendar itself."
)
_OLD_NOTES: Final = (
    "Nothing was done: this calendar's connector is too old to change notes without losing some of them. Update it, "
    "or change them in the calendar itself"
)
_LONGEST_LINE: Final = 300
"""The longest title or place hz puts in; a connector may cut a place there, too."""
_ALL_NOTES: Final = 1990
"""Notes this long may be cut: a connector gives at most 2000 characters, without a break at their end."""
_TOLD: Final = "Its guests were told that it is off: they may get a new invitation, or you tell them."
_NEW_ONE: Final = (
    "Undo puts in a new entry with the same title, time and place, for this calendar's connector can't bring the old "
    "one back."
)
_NO_UNDO: Final = (
    "Undo can't bring it back: this calendar's connector can't, and a new entry would lack what hz does not see of "
    "this one. You find it in the calendar's own trash."
)
_IN_THE_TRASH: Final = (
    "Nothing was done: this calendar's connector can't bring a cancelled entry back, and a new one would lack what hz "
    "does not see of the old one, such as the look of its notes or that it is private. It lies in the calendar's own "
    "trash for some time: bring it back there"
)
_REPEATS: Final = re.compile(
    r"FREQ=(?:DAILY|WEEKLY|MONTHLY|YEARLY)(?:;(?:INTERVAL=\d{1,3}|COUNT=\d{1,3}|UNTIL=\d{8}(?:T\d{6}Z)?|BYDAY=[-+0-9A-Z,]+"
    r"|BYMONTHDAY=[-0-9,]+|BYMONTH=[0-9,]+|WKST=[A-Z]{2}))*"
)
_WORD: Final = re.compile(r"[^\W_]+")

Did = Literal["put", "change", "cancel"]
ComesBack = Literal["itself", "copy", "never"]
"""What Undo makes of a cancelled entry: it comes back itself, as a new one that lacks nothing, or not at all."""


class Kept(BaseModel):
    """How an entry stands: all of it that hz can change, and so all it needs to put it back."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(description="Its title.")
    start: AwareDatetime = Field(description="When it starts.")
    end: AwareDatetime = Field(description="When it ends.")
    all_day: bool = Field(default=False, description="Whether it lasts whole days.")
    location: str = Field(default="", description="Where it is.")
    description: str = Field(default="", description="Its notes.")
    guests: tuple[str, ...] = Field(default=(), description="The mail addresses of all who are in it.")
    timezone: str | None = Field(default=None, description="Its own time zone; none if unknown.")
    series: str | None = Field(default=None, description="The series it belongs to; none for a single entry.")

    def same(self, other: "Kept") -> bool:
        """Whether nobody changed it between the two."""
        return self.model_dump(exclude={"timezone", "series"}) == other.model_dump(exclude={"timezone", "series"})


class Done(BaseModel):
    """One thing hz did in the calendar."""

    did: Did = Field(description="What was done.")
    event: str = Field(description="The entry, in the calendar's own notation.")
    before: Kept | None = Field(default=None, description="How it stood before; none for a new entry.")
    after: Kept | None = Field(default=None, description="How it stands since; none for a cancelled one.")
    whole_series: bool = Field(default=False, description="Whether it was done to the whole series.")
    told: int = Field(default=0, description="How many guests got a mail.")
    wrote: str | None = Field(default=None, description="What hz wrote at the end of the notes; none if nothing.")
    instead: str = Field(default="", description="What stood there before; all of the notes when hz replaced them.")
    comes_back: ComesBack = Field(default="itself", description="Of a cancelled entry: what Undo makes of it.")

    @property
    def undo(self) -> str:
        """What Undo does to others or can't do, said before it is pressed; empty when there is nothing to say."""
        if self.did == "cancel":
            return undo_of_cancel(self.comes_back, self.told)
        return "Undo sends its guests a mail, too." if self.told else ""


class Entry(BaseModel):
    """What is to stand in the calendar; checked before anybody is asked for a yes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: Annotated[str, Field(min_length=1, max_length=_LONGEST_LINE, description="Its title.")]
    start: Annotated[AwareDatetime, Field(description="When it starts.")]
    end: Annotated[AwareDatetime, Field(description="When it ends.")]
    all_day: Annotated[bool, Field(description="Whether it lasts whole days.")] = False
    place: Annotated[str, Field(max_length=_LONGEST_LINE, description="Where it is.")] = ""
    notes: Annotated[str, Field(max_length=4000, description="Its notes.")] = ""
    guests: Annotated[tuple[str, ...], Field(max_length=50, description="Who gets an invitation by mail.")] = ()
    repeat: Annotated[str, Field(description="The rule of a series; empty for a single entry.")] = ""


def kept(event: Event) -> Kept:
    """`event` as hz keeps it; the person themselves is no guest."""
    return Kept(
        title=event.title,
        start=event.start,
        end=event.end,
        all_day=event.all_day,
        location=event.location or "",
        description=event.description or "",
        guests=tuple(sorted(each.email for each in event.attendees if each.email)),
        timezone=event.timezone,
        series=event.series,
    )


def notes_hidden(event: Event) -> bool:
    """Whether its notes may hold more than hz can see."""
    return event.private or "description" in event.withheld or len(event.description or "") >= _ALL_NOTES


def undo_of_cancel(comes_back: ComesBack, told: int) -> str:
    """What Undo of a cancelled entry can do, for the card before the press; empty when it simply comes back."""
    first = {"itself": "Undo brings the entry back." if told else "", "copy": _NEW_ONE, "never": _NO_UNDO}[comes_back]
    return " ".join(filter(None, [first, _TOLD if told else ""]))


def refuse_long_lines(stands: "Kept", title: str | None, place: str | None) -> None:
    """Refuse to replace a title or a place that hz may see cut, or by one it may see cut on Undo.

    Raises:
        HeinzelError: If the old one or the new one is that long; what is None stays.
    """
    for old, new in ((stands.title, title), (stands.location, place)):
        if new is not None and max(len(old), len(new)) >= _LONGEST_LINE:
            raise HeinzelError(_LINE_TOO_LONG)


def _more_than_seen(event: Event) -> bool:
    """Whether a new entry could lack something of this one.

    Any notes count: hz gets their words without their look, and can't tell whether they had one. A title or a place
    as long as an entry may have counts, too: a connector may have cut it there.
    """
    if max(len(event.title), len(event.location or "")) >= _LONGEST_LINE:
        return True
    held = event.description or event.conference_url or event.rooms or event.free or event.kind != "default"
    return bool(held) or notes_hidden(event)


def guests_of(event: Event) -> int:
    """How many others are in it: one who answers is the person themselves."""
    return max(0, len(event.attendees) - (event.response is not None))


# Times --------------------------------------------------------------------------------------------------------------


def moment(said: str, zone: Any, *, last: bool = False) -> tuple[datetime, bool]:  # noqa: ANN401 - any tzinfo
    """What `2027-01-05T10:00` or `2027-01-05` means in `zone`, and whether it is a whole day.

    `last`: a day is the last one, so that it ends at the midnight after it.

    Raises:
        HeinzelError: If it is no time, or one the clocks skip.
    """
    said = said.strip()
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", said):
            day = date.fromisoformat(said) + timedelta(days=last)
            return datetime.combine(day, time(), tzinfo=zone), True
        found = datetime.fromisoformat(said)
    except ValueError:
        msg = f"Nothing was done: “{said[:40]}” is no time. Write 2027-01-05T10:00, or 2027-01-05 for a whole day."
        raise HeinzelError(msg) from None
    if found.tzinfo is not None:
        return found.astimezone(zone), False
    found = found.replace(tzinfo=zone)
    if found.astimezone(UTC).astimezone(zone).replace(tzinfo=None) != found.replace(tzinfo=None):
        msg = f"Nothing was done: there is no {found:%H:%M} on {found:%Y-%m-%d}, for summer time begins. Take another."
        raise HeinzelError(msg)
    return found, False


def span(start: str, end: str, zone: Any) -> tuple[datetime, datetime, bool]:  # noqa: ANN401 - any tzinfo
    """The start and the end of an entry; without an end it lasts an hour, or that one day.

    Raises:
        HeinzelError: If one is a day and the other a time, or it ends before it starts.
    """
    first, whole = moment(start, zone)
    if not end.strip():
        last = moment(start, zone, last=True)[0] if whole else (first.astimezone(UTC) + timedelta(hours=1))
        return first, last.astimezone(zone), whole
    last, whole_end = moment(end, zone, last=True)
    if whole != whole_end:
        msg = "Nothing was done: write both `start` and `end` with a time, or both as days."
        raise HeinzelError(msg)
    if last <= first:
        msg = "Nothing was done: it would end before it starts."
        raise HeinzelError(msg)
    return first, last, whole


def when_said(start: datetime, end: datetime, *, all_day: bool) -> str:
    """The time as hz says it, `Tue 5 January, 10:00 to 12:00`; its words can be put into another language."""
    begins = f"{start:%a} {start.day} {start:%B}"
    if all_day:
        last = end - timedelta(days=1)
        return begins if last.date() <= start.date() else f"{begins} to {last:%a} {last.day} {last:%B}"
    if end.date() == start.date():
        return f"{begins}, {start:%H:%M} to {end:%H:%M}"
    return f"{begins}, {start:%H:%M} to {end:%a} {end.day} {end:%B}, {end:%H:%M}"


def rule(said: str) -> str:
    """The rule of a series as the calendar takes it.

    Raises:
        HeinzelError: If it is none.
    """
    plain = said.strip().upper().removeprefix("RRULE:")
    if plain and not _REPEATS.fullmatch(plain):
        msg = "Nothing was done: `repeat` is a rule such as FREQ=WEEKLY;COUNT=6 or FREQ=MONTHLY;UNTIL=20271231."
        raise HeinzelError(msg)
    return plain


_EVERY: Final = {"DAILY": "day", "WEEKLY": "week", "MONTHLY": "month", "YEARLY": "year"}


def repeats_said(said: str) -> str:
    """How often an entry with this `rule` comes, `every 2 weeks, 6 times`; empty when hz has no plain words for it."""
    parts = dict(each.split("=", 1) for each in said.split(";") if "=" in each)
    if not parts or not parts.keys() <= {"FREQ", "INTERVAL", "COUNT", "UNTIL"}:
        return ""
    often, one = int(parts.get("INTERVAL", "1")), _EVERY[parts["FREQ"]]
    words = f"every {one}" if often == 1 else f"every {often} {one}s"
    if "COUNT" in parts:
        words += f", {parts['COUNT']} times"
    if "UNTIL" in parts:
        try:
            until = date.fromisoformat(parts["UNTIL"][:8])
        except ValueError:
            return ""  # no such day: the calendar refuses it
        words += f", until {until.day} {until:%B %Y}"
    return words


# The calendar -------------------------------------------------------------------------------------------------------


def flat(text: str) -> str:
    """A text without case and accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def words_in(text: str) -> set[str]:
    """The words of a text, without case and accents."""
    return set(_WORD.findall(flat(text)))


def named_by(wanted: str, title: str) -> bool:
    """Whether somebody who says `wanted` may mean an entry called `title`: each word begins one of its words."""
    has = words_in(title)
    return bool(sought := words_in(wanted)) and all(any(word.startswith(each) for word in has) for each in sought)


@dataclass(slots=True)
class CalendarDesk:
    """One person's calendar, with what hz knows of them."""

    calendar: Calendar
    bindings: Bindings
    settings: OrgSettings
    choice: "Chosen"
    clock: Callable[[], datetime] | None = None

    def now(self) -> datetime:
        """Now, in the person's time zone."""
        return self.clock() if self.clock is not None else local_now(self.settings.timezone)

    def zone(self, name: str = "") -> Any:  # noqa: ANN401 - any tzinfo
        """The zone `name`, or the person's own.

        Raises:
            HeinzelError: If there is no such zone.
        """
        if not name.strip():
            return self.now().tzinfo
        try:
            return ZoneInfo(name.strip())
        except (OSError, ValueError):
            msg = f"Nothing was done: there is no time zone “{name[:40]}”. Write one such as Asia/Tokyo."
            raise HeinzelError(msg) from None

    # Looking --------------------------------------------------------------------------------------------------------

    def _read(self, window: Window) -> "tuple[list[CalendarWeekEvent], list[CalendarSource] | None, list[str]]":
        adapter, problem = self.bindings.serves(CALENDAR)
        if adapter is None or problem is not None:
            msg = f"Nothing was done: no calendar is connected. {self.bindings.fix(CALENDAR.capability)}"
            raise HeinzelError(msg)
        # An hz in the middle of its update lacks them.
        from heinzel.modules.org._agenda import effective_selection, week_sources  # noqa: PLC0415

        return week_sources(self.calendar, window, adapter, effective_selection(adapter, None, self.choice))

    def named(self, which: str, day: str = "") -> Event:
        """The one entry its person means by `which`, on `day` if they named one; of a series the next one.

        Raises:
            HeinzelError: If none fits or several do, or it is in another calendar than the main one. It names their
                times and no title.
        """
        now = self.now()
        since = datetime.combine(now.date(), time(), tzinfo=now.tzinfo)
        until = since + timedelta(days=LOOKS_AHEAD)
        if day.strip():
            since = moment(day.strip()[:10], now.tzinfo)[0]
            until = since + timedelta(days=1)
        events, sources, warnings = self._read(Window(since=since, until=until))
        fits = [each for each in events if named_by(which, each.title) and (day.strip() or each.end > now)]
        exact = [each for each in fits if words_in(each.title) == words_in(which)]
        fits = exact or fits
        missing = f" {len(warnings)} of the calendars could not be read." if warnings else ""
        where = f"on {since:%Y-%m-%d}" if day.strip() else f"in the next {LOOKS_AHEAD} days"
        if not fits:
            msg = f"Nothing was done: no entry with these words is in the calendar {where}.{missing}"
            raise HeinzelError(msg)
        if len({each.series or each.id for each in fits}) > 1:
            times = "; ".join(when_said(each.start, each.end, all_day=each.all_day) for each in fits[:6])
            msg = (
                f"Nothing was done: {len(fits)} entries fit these words: {times}. Ask your person which one they mean, "
                "or call this again with its `day`."
            )
            raise HeinzelError(msg)
        found = min(fits, key=lambda each: each.start)
        # A write goes to the main calendar, which does not know the ids of the others.
        main = {each.id for each in sources or () if each.primary}
        if main and found.calendar_id not in main:
            raise HeinzelError(ELSEWHERE)
        return found

    def beside(self, start: datetime, end: datetime, but: str = "") -> tuple[int, bool]:
        """How many other entries take time then, and whether every calendar could be read."""
        from heinzel.modules.org._free_time import takes_time  # noqa: PLC0415 - an hz in its update may lack its parts

        try:
            events, sources, warnings = self._read(Window(since=start, until=end))
        except HeinzelError:
            return 0, False
        there = [each for each in events if takes_time(each) and each.start < end and each.end > start]
        return len([each for each in there if each.id != but]), sources is not None and not warnings

    def standing(self, event: str) -> Event:
        """The entry as it is now.

        Raises:
            HeinzelError: If it is gone, or the calendar can't say.
        """
        try:
            found = cast("CalendarSources", self.calendar).event(event)
        except NotSupportedError:
            msg = "This calendar can't show one entry, so hz can't tell whether it was changed since"
            raise HeinzelError(msg) from None
        if found is None or found.status == "cancelled":
            raise HeinzelError(GONE)
        return found

    def comes_back(self, event: Event, *, series: bool = False) -> ComesBack:
        """What Undo could make of `event` once it is cancelled, by what the calendar's connector can do."""
        lacks = getattr(self.bindings, "lacks", None)  # an hz in the middle of its update can't say
        if lacks is not None and not lacks(CALENDAR.capability, "restore_event"):
            return "itself"
        return "never" if series or _more_than_seen(event) else "copy"

    # Doing ---------------------------------------------------------------------------------------------------------

    def put(self, entry: Entry) -> Done:
        """Put `entry` into the calendar; its guests get an invitation.

        Raises:
            HeinzelError: If the calendar refuses it.
        """
        # A card keeps a time with its offset alone, and a series needs the zone by its name to outlive summer time.
        home = self.zone()
        draft = _made(
            EventDraft,
            title=entry.title,
            start=entry.start.astimezone(home),
            end=entry.end.astimezone(home),
            all_day=entry.all_day,
            attendees=list(entry.guests),
            location=entry.place or None,
            description=entry.notes or None,
            notify=bool(entry.guests),
        )
        more: dict[str, Any] = {"repeat": rule(entry.repeat)} if entry.repeat else {}
        made = self.calendar.create_event(draft, **more)
        return Done(did="put", event=made.id, after=kept(made), whole_series=bool(more), told=len(entry.guests))

    def change(  # noqa: PLR0913 - what of it is new
        self,
        event: str,
        seen: Kept,
        *,
        title: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        all_day: bool | None = None,
        place: str | None = None,
        notes: str | None = None,
        ending: str | None = None,
        guests: Iterable[str] | None = None,
        series: bool = False,
    ) -> Done:
        """Change an entry that stands as `seen`; what is None stays.

        `notes` are all of the new notes; with `ending`, only what stands instead of these words at their end.

        Raises:
            HeinzelError: If it is somebody else's, was changed since `seen`, or the calendar refuses.
            NotSupportedError: If the calendar's connector can't do that, such as change a whole series.
        """
        now = self._mine(event, seen)
        refuse_long_lines(kept(now), title, place)
        if notes is not None and ending is None:
            if notes_hidden(now):
                raise HeinzelError(NOTES_HIDDEN)
            ending = now.description or ""
        change = _made(
            EventChange,
            title=title,
            start=start,
            end=end,
            location=place,
            description=notes,
            attendees=list(guests) if guests is not None else None,
            notify=bool(told := max(guests_of(now), len(list(guests or ())))),
        )
        more: dict[str, Any] = {"series": True} if series else {}
        if all_day is not None and all_day != now.all_day:
            more["all_day"] = all_day
        if notes is not None:
            more["notes_end"] = ending  # what hz can't see of the notes stays
        try:
            after = self.calendar.update_event(event, change, **more)
        except NotSupportedError as exc:
            if "notes_end" not in str(exc):
                raise
            raise HeinzelError(_OLD_NOTES) from None
        return Done(
            did="change",
            event=after.id,
            before=self._of_the_series(now, start, kept(after)) if series else kept(now),
            after=kept(after),
            whole_series=series,
            told=told,
            wrote=change.description,
            instead=ending or "",
        )

    def _of_the_series(self, day: Event, start: datetime | None, after: Kept) -> Kept:
        """How the series stood on the day `after` is about.

        The day that was named may have been moved by itself, so its own time says nothing of the others: a series
        moved by as much as lies between `start` and the time at which it had put that day.
        """
        home, was = self.zone(), kept(day)

        def clock(moment: datetime) -> datetime:
            return moment.replace(tzinfo=None) if day.all_day else moment.astimezone(home).replace(tzinfo=None)

        by = clock(start) - clock(day.original_start or day.start) if start is not None else timedelta()
        begins = clock(after.start) - by
        zone = after.start.tzinfo if day.all_day else home
        ends = begins + (clock(day.end) - clock(day.start)) if start is not None else clock(after.end)
        return was.model_copy(update={"start": begins.replace(tzinfo=zone), "end": ends.replace(tzinfo=zone)})

    def cancel(self, event: str, seen: Kept, *, series: bool = False) -> Done:
        """Cancel an entry that stands as `seen`; its guests are told.

        Raises:
            HeinzelError: As `change`.
        """
        now = self._mine(event, seen)
        told, back = guests_of(now), self.comes_back(now, series=series)
        more: dict[str, Any] = {"series": True} if series else {}
        gone = self.calendar.cancel_event(event, bool(told), **more)
        return Done(did="cancel", event=gone.id, before=kept(now), whole_series=series, told=told, comes_back=back)

    def _mine(self, event: str, seen: Kept) -> Event:
        now = self.standing(event)
        if not now.organized_by_user:
            raise HeinzelError(THEIRS)
        if not kept(now).same(seen):
            raise HeinzelError(SINCE)
        return now

    # Taking back ---------------------------------------------------------------------------------------------------

    def undo(self, done: Done) -> None:
        """Take one thing back.

        Raises:
            HeinzelError: If somebody changed the entry since, or the calendar refuses.
        """
        before, after = done.before, done.after
        if done.did == "cancel" and before is not None:
            self._bring_back(done.event, before, copy=done.comes_back == "copy")
        elif after is not None and before is None:
            self.cancel(done.event, after, series=done.whole_series)
        elif after is not None and before is not None:
            new: dict[str, Any] = {
                "title": before.title if before.title != after.title else None,
                "place": before.location if before.location != after.location else None,
                "notes": done.instead if done.wrote is not None else None,
                "ending": done.wrote,
                "guests": before.guests if before.guests != after.guests else None,
            }
            if (before.start, before.end, before.all_day) != (after.start, after.end, after.all_day):
                new |= {"start": before.start, "end": before.end, "all_day": before.all_day}
            self.change(done.event, after, series=done.whole_series, **new)

    def _bring_back(self, event: str, before: Kept, *, copy: bool) -> None:
        """The cancelled entry itself where the calendar can, else a new one if that lacks nothing.

        Raises:
            HeinzelError: If the calendar can't bring it back and a new one would be poorer.
        """
        try:
            self.calendar.restore_event(event)
        except (NotSupportedError, AttributeError):
            if not copy:
                raise HeinzelError(_IN_THE_TRASH) from None
            entry = Entry(
                title=before.title,
                start=before.start,
                end=before.end,
                all_day=before.all_day,
                place=before.location,
                guests=before.guests,
            )
            self.put(entry)


def _made[T: (EventDraft, EventChange)](kind: type[T], **fields: Any) -> T:  # noqa: ANN401 - the fields of `kind`
    """A draft or a change, with a sentence instead of a report when it does not fit.

    Raises:
        HeinzelError: If it does not.
    """
    try:
        return kind(**fields)
    except ValidationError as exc:
        why = "; ".join(str(each["msg"]).removeprefix("Value error, ") for each in exc.errors()[:3])
        msg = f"Nothing was done: {why}"
        raise HeinzelError(msg) from None


def entry_of(  # noqa: PLR0913 - what a Heinzel says of an entry
    title: str,
    start: str,
    end: str,
    zone: Any,  # noqa: ANN401 - any tzinfo
    *,
    place: str = "",
    notes: str = "",
    guests: Iterable[str] = (),
    repeat: str = "",
) -> Entry:
    """An entry from the words of a tool call.

    Raises:
        HeinzelError: If something in it is no time, no rule or too long.
    """
    first, last, whole = span(start, end, zone)
    try:
        return Entry(
            title=title.strip(),
            start=first,
            end=last,
            all_day=whole,
            place=place.strip(),
            notes=notes.strip(),
            guests=tuple(guests),
            repeat=rule(repeat),
        )
    except ValidationError as exc:
        why = "; ".join(f"{each['loc'][0]}: {each['msg']}" for each in exc.errors()[:3])
        msg = f"Nothing was done: {why}"
        raise HeinzelError(msg) from None


__all__ = [
    "NOTES_HIDDEN",
    "CalendarDesk",
    "ComesBack",
    "Done",
    "Entry",
    "Kept",
    "entry_of",
    "flat",
    "guests_of",
    "kept",
    "moment",
    "notes_hidden",
    "refuse_long_lines",
    "repeats_said",
    "span",
    "undo_of_cancel",
    "when_said",
]
