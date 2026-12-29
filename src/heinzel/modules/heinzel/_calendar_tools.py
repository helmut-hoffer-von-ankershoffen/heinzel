"""A Heinzel's hands in the calendar: find a free time, put, change, cancel, take back (ADR 0248).

hz decides whether something counts at once or waits on a card, never the model. At once: the person has just written
the wish here, they watch, nothing of a stranger was read in this answer, the entry is their own and nobody else is in
it. Then hz says above the answer what it did, and an Undo stands below. Everything else is a card. What nobody
watches, a run of a job, only suggests: that stands in the calendar as a dotted entry until the person takes it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_hands",
    "heinzel.modules.heinzel._calendar_operations",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._hands_words",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.org._models",
]

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, cast, override

from pydantic import AwareDatetime, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_hands import (
    NOTES_HIDDEN,
    CalendarDesk,
    Entry,
    entry_of,
    moment,
    refuse_long_lines,
    repeats_said,
    span,
    undo_of_cancel,
    when_said,
)
from heinzel.modules.heinzel._calendar_operations import Beside, Did, Named
from heinzel.modules.heinzel._hands_journal import HandsJournal, HandSuggestion
from heinzel.modules.heinzel._hands_kit import TOLD, HandsKit, HandTurn, has, log
from heinzel.modules.heinzel._hands_together import OnTheCard, has_link, link_of
from heinzel.modules.heinzel._hands_words import bare_line, beside_line, day_said, file_line, line_of, said
from heinzel.modules.heinzel._job_tools import short
from heinzel.modules.heinzel._own_deeds import DeedTools
from heinzel.modules.heinzel._said_changes import without_repeating
from heinzel.modules.heinzel._said_language import language_of, times
from heinzel.modules.heinzel._skill_tools import RunSkillTools
from heinzel.modules.heinzel._two_places import person_zone
from heinzel.modules.org._models import OrgSettings
from heinzel.services.core._logging import log_event
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from datetime import tzinfo

    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.org._free_time import FreeTimes


FREE: Final = "calendar_free"
PUT: Final = "calendar_put"
CHANGE: Final = "calendar_change"
CANCEL: Final = "calendar_cancel"
BACK: Final = "take_back"
_CHAT: Final = frozenset({FREE, PUT, CHANGE, CANCEL, BACK})
_RUN: Final = frozenset({FREE, PUT, CHANGE})
_CARD: Final = (
    "Nothing is in the calendar yet: it stands on a card right below your answer, with everything it would do, and "
    "only the button on it counts. If they asked for more, go on: it joins the same card. Then say in one short "
    "sentence that the card waits for them. Don't repeat the card."
)
_ON_CARD: Final = (
    "Nothing was done: this entry stands on the card and is not in the calendar yet. Call calendar_put again with the "
    "same title and start and with all it should have: that takes its place on the card."
)
_SUGGESTED: Final = (
    "It stands in the calendar as a dotted suggestion; your person takes it or says no there. Nothing is fixed yet."
)
_NOT_MADE: Final = (
    "Nothing was done: a suggestion can link only files that are made already, and one of these still waits on the "
    "card. Suggest it without that file, or once your person has pressed the button."
)
_NOT_READ: Final = "No calendar could be read, so nothing is known. Say so; your person sees in hz's calendar why."
_ZONE: Final = re.compile(r"^[A-Za-z0-9_+/-]{1,64}$")
_THEIR_CLOCK: Final = (
    "Your person's clock shows another time than their calendar. Each start and end here is on your person's clock: "
    "hand it on as it is. `hours` and the hours of `between` are the calendar's, {calendar}."
)
_CLOCKS: Final = re.compile(r"\d{1,2}")
_MAILS: Final = "Its guests get a mail about that, so press Undo below that answer: {what}"


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Free(_Args):
    minutes: Annotated[int, Field(ge=5, le=720)] = 60
    first_day: date
    last_day: date
    between: str | None = None
    weekends: bool = False
    away: bool = False


class _Stretch(_Args):
    start: AwareDatetime
    end: AwareDatetime
    says: str = ""


class _FreeTold(_Args):
    """What the model hears of the free times: hz's own words and numbers, nothing an entry or a connector says."""

    sure: bool
    times: list[_Stretch] = Field(default_factory=list[_Stretch])
    unless_there: list[_Stretch] = Field(default_factory=list[_Stretch])
    more: int = 0
    switched_off: int = 0
    travel_minutes: int = 0
    hours: Annotated[str, Field(pattern=r"^[0-9:-]{11}(?:, Monday to Friday)?$")]
    timezone: Annotated[str | None, Field(pattern=_ZONE)]
    clock: str = ""
    says: str = ""
    problem: str = ""


class _Put(_Args):
    title: Annotated[str, Field(min_length=1, max_length=300)]
    start: str
    end: str = ""
    place: str = ""
    notes: str = ""
    guests: list[str] = Field(default_factory=list[str])
    files: list[str] = Field(default_factory=list[str], max_length=10)
    repeat: str = ""
    timezone: str = ""
    only_suggest: bool = False
    why: str = ""


class _Which(_Args):
    entry: Annotated[str, Field(min_length=1, max_length=300)]
    day: str = ""
    whole_series: bool = False


class _Change(_Which):
    start: str = ""
    end: str = ""
    title: str | None = None
    place: str | None = None
    notes: str | None = None
    add_guests: list[str] = Field(default_factory=list[str])
    add_files: list[str] = Field(default_factory=list[str], max_length=10)
    timezone: str = ""
    only_suggest: bool = False
    why: str = ""


class _Back(_Args):
    what: Literal["last", "all"] = "last"


def _text(description: str) -> JsonValue:
    return {"type": "string", "description": description}


def _flag(description: str) -> JsonValue:
    return {"type": "boolean", "description": description}


_START: Final = "2027-01-05T10:00 in your person's own time zone, or 2027-01-05 for a whole day."
_GUESTS: Final[JsonValue] = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Mail addresses of others, only if your person wants them in it. They get a mail.",
}
_FILES: Final[JsonValue] = {
    "type": "array",
    "items": {"type": "string"},
    "description": "Names of files in their Drive to link in the notes, like one you just made. hz writes the links.",
}
_NAMES: Final[dict[str, JsonValue]] = {
    "entry": _text("Words of its title, as your person says it, like “dentist”. hz finds the entry."),
    "day": _text("Its day now, 2027-01-05, only if they named it or several entries fit."),
    "whole_series": _flag("true: every one of a series; else only the next one, or the one on `day`."),
}


def schemas(*, run: bool, files: bool = False) -> list[dict[str, JsonValue]]:
    """How the model sees the tools."""
    suggest: dict[str, JsonValue] = (
        {}
        if run
        else {"only_suggest": _flag("true if they want a proposal, not an entry: it stands there dotted, to take.")}
    )
    ends = "It is only suggested: your person takes it in the calendar." if run else "The answer tells you if it waits."
    listed = [
        short(
            FREE,
            "Find when your person is free. hz reads all their calendars and works it out, with their working hours "
            "and the way to places. Always use it before you name or choose a free time; never guess one.",
            {
                "minutes": {"type": "integer", "description": "How long it has to be; two hours is 120."},
                "first_day": _text("The first day, 2027-01-04."),
                "last_day": _text("The last day, itself included."),
                "between": _text("Only if they named hours, like evenings: 18:00-21:00. Else their working hours."),
                "weekends": _flag("true if Saturday and Sunday count too."),
                "away": _flag("true if it is somewhere they have to go to."),
            },
            ["minutes", "first_day", "last_day"],
        ),
        short(
            PUT,
            f"Put one new entry into your person's calendar. {ends}",
            {
                "title": _text("What it is, short, in their language and their words."),
                "start": _text(_START),
                "end": _text("When it ends, written the same way; of whole days the last one. Left out: one hour."),
                "place": _text("Where it is, if they said so."),
                "notes": _text("Notes, if there is something to note."),
                "guests": _GUESTS,
                **({"files": _FILES} if files else {}),
                "repeat": _text("Only for a series: FREQ=WEEKLY;COUNT=6, FREQ=WEEKLY;BYDAY=MO,TH, FREQ=YEARLY."),
                "timezone": _text("Only if the time is meant in another zone, like Asia/Tokyo."),
                **suggest,
                "why": _text("For a suggestion: why, in one short sentence."),
            },
            ["title", "start"],
        ),
        short(
            CHANGE,
            f"Move an entry that is in the calendar, or change its words. Name only what changes. {ends}",
            {
                **_NAMES,
                "start": _text(f"Its new start. {_START}"),
                "end": _text("Its new end; left out, it stays as long as it was."),
                "title": _text("A new title."),
                "place": _text("A new place."),
                "notes": _text("Its new notes, all of them."),
                **({} if run else {"add_guests": _GUESTS}),
                **({"add_files": _FILES} if files else {}),
                "timezone": _text("Only if the new time is meant in another zone, like Asia/Tokyo."),
                **suggest,
                "why": _text("For a suggestion: why, in one short sentence."),
            },
            ["entry"],
        ),
    ]
    if run:
        return listed
    return [
        *listed,
        short(CANCEL, "Take an entry out of your person's calendar.", _NAMES, ["entry"]),
        short(
            BACK,
            "Take back what you did in their calendar or their files, when they say so: the last thing, or all of it.",
            {"what": {"type": "string", "enum": ["last", "all"], "description": "all: everything you did here."}},
        ),
    ]


@dataclass
class CalendarKit(HandsKit):
    """The calendar in one turn."""

    waits = _CARD

    _free: list[tuple[datetime, datetime]] = field(default_factory=list[tuple[datetime, datetime]])
    """The times hz found free in this turn: the model may choose one of them."""
    _done: dict[str, str] = field(default_factory=dict[str, str])
    """What was done in this turn, by its arguments: a call that comes twice does nothing twice."""

    # What a tool does ----------------------------------------------------------------------------------------------

    def do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Do what one of the tools says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        key = json.dumps([name, arguments], sort_keys=True)
        if key in self._done:
            return self._again(self._done[key])
        match name:
            case "calendar_free":
                return self._find_free(_Free.model_validate(arguments))
            case "calendar_put":
                told = self._put(_Put.model_validate(arguments))
            case "calendar_change":
                told = self._change(_Change.model_validate(arguments))
            case "calendar_cancel":
                told = self._cancel(_Which.model_validate(arguments))
            case _:
                return self._back(_Back.model_validate(arguments))
        self._done[key] = told
        return told

    def _find_free(self, ask: _Free) -> str:
        """Times only: no word of an entry, no name of a calendar and no connector's reason is in the answer."""
        self._may_look()
        asked: dict[str, Any] = {
            "since": ask.first_day,
            "until": ask.last_day,
            "minutes": ask.minutes,
            "between": ask.between,
            "weekends": ask.weekends,
            "away": ask.away,
        }
        found = cast("FreeTimes", self._heard(lambda: self._read("org", "free", **asked)))
        if found.sure:
            self._free += [(each.start, each.end) for each in found.times]
        numbers = set(_FreeTold.model_fields) - {"says", "problem", "clock"}
        told = _FreeTold.model_validate(found.model_dump(include=numbers))
        self._on_their_clock(told)
        read = found.problem is None or bool(found.calendars)
        told.says, told.problem = found.says if read else "", "" if read else _NOT_READ
        return told.model_dump_json(exclude_defaults=True)

    def _on_their_clock(self, told: _FreeTold) -> None:
        """Say the free times on the clock on which a bare start is taken (`_zone`); both where the clocks differ."""
        every = [*told.times, *told.unless_there]
        # A run's bare times are the calendar's.
        others = [] if self.turn.run else [self._other_clock(each.start) for each in every]
        zone = next((each for each in others if each is not None), None)
        for each in every:
            each.says = when_said(each.start, each.end, all_day=False)
            if zone is not None:
                there, each.start, each.end = each.says, each.start.astimezone(zone), each.end.astimezone(zone)
                each.says = f"{when_said(each.start, each.end, all_day=False)} on their clock, {there} in the calendar"
        if zone is not None:
            name = getattr(zone, "key", None)
            told.clock = _THEIR_CLOCK.format(calendar=told.timezone or "its own zone")
            told.timezone = name if name and _ZONE.fullmatch(name) else None

    def _put(self, wish: _Put) -> str:
        entry = entry_of(
            wish.title,
            wish.start,
            wish.end,
            self._zone(wish.timezone, wish.start),
            place=wish.place,
            notes=self._with_links(wish.notes, wish.files),
            guests=wish.guests,
            repeat=wish.repeat,
        )
        here = {"start": entry.start.astimezone(self._home), "end": entry.end.astimezone(self._home)}
        entry = entry.model_copy(update=here)
        if self.turn.run or wish.only_suggest:
            return self._suggest(HandSuggestion(entry=entry, why=wish.why[:300]))
        arguments: dict[str, Any] = {
            "session_id": self.turn.session,
            "title": entry.title,
            "when": self._when_of(entry.start, entry.end, whole=entry.all_day, often=repeats_said(entry.repeat)),
            "expected_start": entry.start,
            "expected_end": entry.end,
            "expected_all_day": entry.all_day,
            "place": entry.place,
            "notes": entry.notes,
            "guests": list(entry.guests),
            "repeat": entry.repeat,
            "expected_request_id": self.turn.turn,
        }
        beside = self._beside(entry.start, entry.end) if not entry.all_day else ""
        words = [entry.title, entry.place, wish.notes, *wish.files]
        more = bool(wish.repeat.strip() or wish.end.strip())
        now = self._at_once(words, entry.start, whole=entry.all_day, more=more) and not has_link(entry.notes)
        if entry.guests or not now:
            return self._card("calendar-put", arguments)
        when = when_said(entry.start, entry.end, all_day=entry.all_day)
        return self._now("calendar-put", arguments, f"“{entry.title}” is in the calendar: {when}.", beside)

    def _change(self, wish: _Change) -> str:
        found = self._named(wish)
        stands, zone = found.stands, self._zone(wish.timezone, wish.start or wish.end)
        start = end = None
        whole = stands.all_day
        if wish.start or wish.end:
            first = wish.start or stands.start.astimezone(zone).strftime("%Y-%m-%d" if whole else "%Y-%m-%dT%H:%M")
            start, end, whole = span(first, wish.end, zone)
            if not wish.end:
                start, end, whole = _as_long(stands.start, stands.end, start, was=stands.all_day, whole=whole, end=end)
            start, end = start.astimezone(self._home), end.astimezone(self._home)
        if self.turn.run or wish.only_suggest:
            if start is None or end is None:
                msg = "Nothing was done: a suggestion for an entry needs its new `start`."
                raise HeinzelError(msg)
            entry = Entry(title=stands.title, start=start, end=end, all_day=whole, place=stands.location)
            return self._suggest(
                HandSuggestion(
                    entry=entry, event=found.event, seen=stands, why=wish.why[:300], guests_told=found.guests
                )
            )
        guests = sorted({*stands.guests, *wish.add_guests}) if wish.add_guests else None
        if wish.notes is not None and found.notes_hidden:
            raise HeinzelError(NOTES_HIDDEN)
        refuse_long_lines(stands, wish.title, wish.place)
        links = self._with_links(wish.notes or "", wish.add_files) if wish.add_files else None
        notes, added = (wish.notes, links) if wish.notes is None else (links or wish.notes, None)
        new = {
            "new_title": wish.title,
            "new_place": wish.place,
            "new_notes": notes,
            "add_notes": added,  # below the notes as they are: hz may not see all of them
            "guests": guests,
        }
        if start is None and all(each is None for each in new.values()):
            msg = "Nothing was done: say what is to change, such as `start`."
            raise HeinzelError(msg)
        arguments = {
            "session_id": self.turn.session,
            "entry": bare_line(stands),
            "expected_event": found.event,
            "expected_state": stands.model_dump(mode="json"),
            "new_time": self._when_of(start, end, whole=whole) if start is not None and end is not None else None,
            "expected_start": start,
            "expected_end": end,
            "expected_all_day": whole if start is not None else None,
            **new,
            "guests_told": max(found.guests, len(guests or ())),
            "whole_series": wish.whole_series and found.series,
            "expected_request_id": self.turn.turn,
        }
        beside = self._beside(start, end, found.event) if start is not None and end is not None and not whole else ""
        words = [wish.entry, wish.title or "", wish.place or "", wish.notes or "", *wish.add_files]
        # What goes away is in no sentence either: the old title, place or notes. "Is the dentist in Porto?" only asks.
        renamed = wish.title is not None and wish.title != stands.title
        replaced = wish.place is not None and bool(stands.location) and wish.place != stands.location
        gone = renamed or replaced or wish.notes is not None
        more = bool(wish.end.strip()) or gone or (wish.whole_series and found.series)
        now = self._at_once(words, start, whole=whole, day=wish.day, more=more) and not has_link(notes or added or "")
        if found.guests or guests or not now:
            return self._card("calendar-change", arguments)
        told = "The entry you named is changed."
        if start is not None and end is not None:
            told = f"The entry you named is {when_said(start, end, all_day=whole)} now."
        return self._now("calendar-change", arguments, told, beside)

    def _cancel(self, wish: _Which) -> str:
        """Take an entry out: at once only when Undo brings it back itself and the talk holds no stranger's words.

        A sentence that only asks about an entry holds its words, too, so the press says that it goes.
        """
        found = self._named(wish)
        every = wish.whole_series and found.series
        back = "never" if every and found.comes_back != "itself" else found.comes_back
        arguments = {
            "session_id": self.turn.session,
            "entry": bare_line(found.stands),
            "expected_event": found.event,
            "expected_state": found.stands.model_dump(mode="json"),
            "guests_told": found.guests,
            "whole_series": every,
            "undo": undo_of_cancel(back, found.guests),
            "expected_request_id": self.turn.turn,
        }
        waits = found.guests or back != "itself" or self._heard_strangers()
        if waits or not self._at_once([wish.entry], None, day=wish.day, more=every):
            return self._card("calendar-cancel", arguments)
        return self._now("calendar-cancel", arguments, "The entry you named is cancelled.")

    def _back(self, wish: _Back) -> str:
        if not (self.turn.message.strip() and self._watched() and self.turn.fresh()):
            msg = "Nothing was done: your person takes it back with Undo below the answer, or in the calendar."
            raise HeinzelError(msg)
        there = [each for each in HandsJournal(self.turn.crud).of(self.turn.session) if each.state == "done"]
        if not there:
            msg = "Nothing was done: there is nothing of yours to take back."
            raise HeinzelError(msg)
        done, problems = 0, list[str]()
        language = self.turn.language()
        for hand in there if wish.what == "all" else there[:1]:
            if hand.done is not None and hand.done.told:  # nobody else hears of it without a press
                problems.append(said(language, _MAILS, what=line_of(hand.done, language)))
                continue
            try:
                back = "files-take-back" if hand.file is not None else "calendar-take-back"
                self._write(back, {"session_id": self.turn.session, "hand_id": hand.hand_id})
            except HeinzelError as exc:
                problems.append(str(exc))
                continue
            done += 1
            if hand.done is not None and hand.done.did != "put":
                self.quote([each.title for each in (hand.done.before, hand.done.after) if each is not None])
            if hand.file is not None and hand.file.did != "make":
                self.quote([each.title for each in (hand.file.before, hand.file.after) if each is not None])
            line = (
                line_of(hand.done, language)
                if hand.done is not None
                else file_line(hand.file, language)
                if hand.file is not None
                else hand.line
            )
            self.lines.append(said(language, "Taken back: {what}", what=line))
        # What was taken back, and why something was not, may quote a title: the person reads it, the model counts.
        self._is_private()
        self.lines += problems
        self.quotes = self.quotes or bool(problems)
        left = f" {len(problems)} could not be taken back; hz says why above your answer." if problems else ""
        return f"Taken back: {done}.{left} {TOLD}"

    # At once, on a card or as a suggestion --------------------------------------------------------------------------

    def _at_once(
        self, words: list[str], start: datetime | None, *, whole: bool = False, day: str = "", more: bool = False
    ) -> bool:
        """Whether it counts now; once the talk holds a stranger's words, only what the person wrote themselves does.

        `day`: the day by which the entry was found. `more`: it says something hz can't find in a sentence, such as
        how often it repeats, that every one of a series is meant, when it ends, or that something of it goes away.
        """
        message = self.turn.message
        two_clocks = start is not None and not whole and self._other_clock(start)  # then a card says both times
        if two_clocks or not (message.strip() and self._watched() and self.turn.fresh()):
            return False
        if self.turn.clean:
            return True
        if not self._in_message(*words):
            return False
        if self._heard_strangers():
            return self._is_order() and self._all_said(start, whole=whole, day=day, more=more)
        if start is None or any(first <= start < last for first, last in self._free):
            return True
        named = {int(each) for each in _CLOCKS.findall(message)}
        return bool(named & ({start.day} if whole else {start.hour, start.hour % 12 or 12}))

    def _all_said(self, start: datetime | None, *, whole: bool, day: str, more: bool) -> bool:
        """Whether the person's message names the day and the hour, and nothing is left that hz can't look for in it."""
        found_by = moment(day.strip()[:10], self._home)[0] if day.strip() else None
        hour = None
        if start is not None and not whole:
            named = [int(each) for each in _CLOCKS.findall(self.turn.message)]
            hour = next((each for each in named if each in {start.hour, start.hour % 12 or 12}), None)
            if hour is None or start.minute not in {0, *named}:
                return False
        return not more and all(self._day_in_message(each, hour) for each in (found_by, start) if each is not None)

    def _day_in_message(self, day: datetime, hour: int | None = None) -> bool:
        """Whether the person named this day; `hour`: the number in their message that says the hour."""
        return day_said(self.turn.message, day.astimezone(self._home).date(), self._desk.now().date(), hour)

    def _now(self, operation: str, arguments: dict[str, Any], told: str, beside: str = "") -> str:
        """Do it. The person reads hz's line; the model hears `told`, which holds only what it sent itself."""
        did = cast("Did", self._write(operation, arguments))
        titles = [each.title for each in (did.done.before, did.done.after) if each is not None]
        self.quote(titles, str(arguments.get("title") or ""), str(arguments.get("new_title") or ""))
        HandsJournal(self.turn.crud).say(self.turn.session, did.hand_id)
        line = " ".join(filter(None, [line_of(did.done, self.turn.language()), beside]))
        self.lines.append(line)
        log_event(log, "heinzel.hands.done", did=did.done.did, outcome="ok")
        return " ".join(filter(None, [f"Done. {told}", beside, TOLD]))

    def _suggest(self, suggested: HandSuggestion) -> str:
        entry = suggested.entry
        if entry.guests or entry.repeat:
            msg = "Nothing was done: a suggestion is one entry without guests."
            raise HeinzelError(msg)
        if has_link(entry.notes):
            raise HeinzelError(_NOT_MADE)
        beside = self._beside(entry.start, entry.end, suggested.event or "") if not entry.all_day else ""
        language = self.turn.language()
        when = times(language, when_said(entry.start, entry.end, all_day=entry.all_day))
        if not entry.all_day and (theirs := self._other_clock(entry.start)) is not None:
            yours = when_said(entry.start.astimezone(theirs), entry.end.astimezone(theirs), all_day=False)
            when = said(language, "{when} ({yours} on your clock)", when=when, yours=times(language, yours))
        line = said(language, "Suggested in your calendar: “{title}”, {when}.", title=entry.title, when=when)
        HandsJournal(self.turn.crud).suggest(self.turn.session, self.turn.turn, suggested, line)
        self.lines.append(" ".join(filter(None, [line, beside])))
        if suggested.event is not None:
            self.quote([entry.title])
        return " ".join(filter(None, [_SUGGESTED, beside, "hz says so above your answer: don't say it again."]))

    # What hz looks up itself ----------------------------------------------------------------------------------------

    @cached_property
    def _home(self) -> Any:  # noqa: ANN401 - any tzinfo
        return self._desk.zone()

    @cached_property
    def _desk(self) -> CalendarDesk:
        # Only its clock and its zones are used here: reading and writing go through the operations.
        settings = self.kernel.resolve(OrgSettings)
        return CalendarDesk(cast("Any", None), cast("Any", None), settings, cast("Any", None))

    def _zone(self, name: str, said: str = "") -> Any:  # noqa: ANN401 - any tzinfo
        """The zone a time is meant in: without a `name` a clock time is on the person's clock, a day the calendar's."""
        has_a_clock = "T" in said.strip().upper() or " " in said.strip()
        theirs = person_zone() if has_a_clock and not name.strip() and not self.turn.run else None
        return theirs or self._desk.zone(name)

    def _other_clock(self, moment: datetime) -> "tzinfo | None":
        """The zone of the person's clock where it shows another time than their calendar (ADR 0251); else None."""
        theirs = person_zone()
        same = theirs is None or moment.astimezone(theirs).utcoffset() == moment.astimezone(self._home).utcoffset()
        return None if same else theirs

    def _when_of(self, start: datetime, end: datetime, *, whole: bool, often: str = "") -> str:
        theirs = self._other_clock(start) if not whole else None
        yours = f"{start.astimezone(theirs):%a %H:%M} on your clock" if theirs else ""
        more = ", ".join(filter(None, [str(start.year), getattr(self._home, "key", ""), yours, often]))
        return f"{when_said(start, end, all_day=whole)} ({more})"

    def _with_links(self, notes: str, files: list[str]) -> str:
        """The notes, and below them each file with its address: hz writes it, so none is made up or miscopied."""
        lines = [notes.strip()] if notes.strip() else []
        for each in files:
            if (made := self.turn.card.made(each)) is not None:
                lines.append(f"{made[1]}: {link_of(made[0])}")
            else:
                found = self.file_named(each)
                lines.append(f"{found.title}: {found.url}")
        return "\n".join(lines)

    def _may_look(self) -> None:
        self._may_read("calendar")
        self._is_private()  # when they are busy, for one

    def _named(self, wish: _Which) -> Named:
        if self.turn.card.puts(wish.entry):
            raise HeinzelError(_ON_CARD)
        self._may_look()
        asked = {"which": wish.entry, "day": wish.day}
        found = cast("Named", self._heard(lambda: self._read("heinzel", "calendar-named", **asked)))
        if not found.mine:
            from heinzel.modules.heinzel._calendar_hands import THEIRS  # noqa: PLC0415 - said here only

            raise HeinzelError(THEIRS)
        return found

    def _beside(self, start: datetime, end: datetime, but: str = "") -> str:
        """What else is there, for hz's line; nothing when the person has not let it read their calendar."""
        rights = self.turn.rights
        if rights is None or not rights.holds("calendar"):
            return ""
        self._is_private()
        found = cast("Beside", self._read("heinzel", "calendar-beside", start=start, end=end, but=but))
        return beside_line(self.turn.language(), found.others, sure=found.sure)


def _as_long(  # noqa: PLR0913 - how it was, and how it begins now
    old: datetime, old_end: datetime, start: datetime, *, was: bool, whole: bool, end: datetime
) -> tuple[datetime, datetime, bool]:
    """A moved entry stays as long as it was, in hours or in days."""
    if was != whole:
        return start, end, whole
    if whole:
        return start, start + (old_end - old), whole  # midnights of one zone: whole days, over summer time too
    from datetime import UTC  # noqa: PLC0415

    length = old_end.astimezone(UTC) - old.astimezone(UTC)
    return start, (start.astimezone(UTC) + length).astimezone(start.tzinfo), whole


class CalendarTools(DeedTools):
    """The tools of a chat, with the hands in the calendar."""

    @cached_property
    def _on_card(self) -> OnTheCard:
        return OnTheCard()

    def went_on_card(self) -> bool:
        """Whether the last call went on this answer's card and nothing of it is done yet; it is told once."""
        asked, self._on_card.asked = self._on_card.asked, False
        return asked

    @cached_property
    def _calendar(self) -> CalendarKit | None:
        if self._kernel is None or self._rights is None or not has(self._kernel, "calendar", "write"):
            return None
        return CalendarKit(self._kernel, self.hand_turn(self._rights))

    def hand_turn(self, rights: "TurnDataRights") -> HandTurn:
        """This turn, as the hands see it."""
        return HandTurn(
            session=self._session,
            turn=self._turn or "",
            crud=self._journal.crud,
            rights=rights,
            message=self._message,
            fresh=self._may_ask,
            clean=not self._heard_a_stranger(),
            language=lambda: language_of(self._name()),
            strangers=rights.heard_a_stranger(),
            card=self._on_card,
        )

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (_CHAT if self._calendar is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        if self._calendar is None:
            return super().schemas()
        return [*super().schemas(), *schemas(run=False, files=has(self._kernel, "files", "read"))]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name in _CHAT and self._calendar is not None:
            return self._calendar.do(name, arguments)
        return super()._do(name, arguments)

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what hz did in the calendar."""
        done = self._calendar.lines if self._calendar is not None else []
        if self._calendar is not None:
            self._calendar.ends()
        return "\n\n".join(filter(None, [*done, super().with_changes(without_repeating(text) if done else text)]))


class RunCalendarTools(RunSkillTools):
    """The tools of a run: it finds free times and suggests, and changes nothing."""

    calendar_rights: "TurnDataRights | None" = None
    """What the run may read; its turn sets it."""

    @cached_property
    def _calendar(self) -> CalendarKit | None:
        rights = self._rights or self.calendar_rights
        may = rights is not None and rights.holds("calendar")
        if self._kernel is None or not may or not has(self._kernel, "calendar", "read"):
            return None
        return CalendarKit(self._kernel, self.hand_turn(rights))

    def hand_turn(self, rights: "TurnDataRights | None") -> HandTurn:
        """This run, as the hands see it: nobody has asked for anything just now."""
        return HandTurn(
            session=self._session,
            turn=self._turn or "",
            crud=self._journal.crud,
            rights=rights,
            message="",
            fresh=lambda: False,
            clean=False,
            language=lambda: "",
            run=True,
        )

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has."""
        return super().names | (_RUN if self._calendar is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(schemas(run=True) if self._calendar is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name in _RUN and self._calendar is not None:
            return self._calendar.do(name, arguments)
        return super()._do(name, arguments)


__all__ = ["CalendarKit", "CalendarTools", "RunCalendarTools", "schemas"]
