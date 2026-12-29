"""The one tool with which a Heinzel keeps its own schedule, in a chat and in a run nobody watches (ADR 0206).

It counts at once, with Undo, for it stays inside what a day allows and gives the Heinzel nothing it does not have
already. Once it has heard words somebody else may have written, a new entry and other words or times wait on a card
(`_own_ask`). What the person paused, the Heinzel neither starts again nor takes out. What it sets while nobody watches
wakes it a few times a day only.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_word",
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._own_ask",
    "heinzel.modules.heinzel._own_end",
    "heinzel.modules.heinzel._own_entries",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_reach",
    "heinzel.modules.heinzel._own_standing",
    "heinzel.modules.heinzel._own_times",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._with_sound",
]

import json
import re
import secrets
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, get_args

from pydantic import BeforeValidator, ConfigDict, Field

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._alert_word import asks_sound
from heinzel.modules.heinzel._answer_said import is_stray
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._job_models import ClockTime, JobWhen, Tell, Weekday
from heinzel.modules.heinzel._job_times import changed, next_time
from heinzel.modules.heinzel._one_day import ONE_DAY, SaidDay, refuse_a_pause_for_one_day
from heinzel.modules.heinzel._own_ask import ask_for_wake, open_own_asks
from heinzel.modules.heinzel._own_end import Endings, named_end, refuse_to_end
from heinzel.modules.heinzel._own_entries import entries_of
from heinzel.modules.heinzel._own_journal import NO_ENTRY, THEIRS, OwnJournal
from heinzel.modules.heinzel._own_models import (
    A_DAY,
    ALL_DAY,
    LOOKS_EVERY,
    MAX_PROMPT,
    MAX_WHAT,
    OwnEntry,
    OwnPause,
    OwnWhen,
    Where,
)
from heinzel.modules.heinzel._own_months import MonthDay
from heinzel.modules.heinzel._own_reach import what_is_off
from heinzel.modules.heinzel._own_standing import standing_entry, switch_standing
from heinzel.modules.heinzel._own_times import Kept, line_of, moment_of, next_at, next_own, when_of, with_days
from heinzel.modules.heinzel._rule_wake import TriesRules, by_rule, rule_in, rule_schema, rule_text, with_rule_beside
from heinzel.modules.heinzel._said_changes import one_press
from heinzel.modules.heinzel._senses_so import CONDITIONS, IN_WORDS, Condition, cannot_tell
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import on_the_clock, person_zone, theirs
from heinzel.modules.heinzel._with_sound import SOUND, refuse_unheard
from heinzel.services.core import _jobs_changed
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._own_records import OwnFacts

HAVE: Final = "You have this already"
"""How the answer begins when an entry of the same words and times counts already."""
NAME: Final = "wake_me"
_DESCRIPTION: Final = (
    "Your own schedule: hz wakes you at these times with your own words, also when nobody is here. Use it when you "
    "yourself shall look, do, ask or say something later, again and again, or when something becomes so, like “look "
    "every hour until six”, “remind me tomorrow at 9” or “ask me every morning”. Do it even if you can't see the thing "
    "yourself, like a washing machine: ask your person each time, with tell every-time, and say so. It counts at once. "
    "Before you speak of your schedule, list it. “Just tomorrow at 8 instead” is change with one_day: every other day "
    "stays. The times of a job you have are heinzel_change."
)
_LEFT_OUT: Final = "left out here: it may repeat your person's own data"
_CLOCK: Final = re.compile(r"(\d{1,2}):(\d{2})")
_DAY_ONLY: Final = 10
"""How long a day without a time is, like 2026-12-28."""
_TIMES: Final = frozenset({"every_minutes", "from", "to", "at", "days", "one_day", "it_is"})
_NOBODY_HOME: Final = "net away"
"""Without a network no wake-up reaches the AI, so the promise to say so could not be kept."""
_READ_IT: Final = 0.5
"""Seconds in which no model has read an answer and called again."""
_ENDS: Final = frozenset({"once", "until", "times", "starts", "every_weeks", "of_month", "not_on"})

_TELLS: Final[dict[Tell, str]] = {
    "every-time": "Each time your person gets what you write then as a notification.",
    "needs-you": "Your person gets a notification only when you say then that you have something for them. Is it a "
    "reminder, a question or a greeting? Then change tell to every-time now.",
    "never": "Your person gets no notification.",
}
"""What the way of telling means, said back to the model: a reminder nobody gets is worth nothing."""

type _Moment = Annotated[str, Field(max_length=40)]


class Wake(BaseModel):
    """What the tool takes."""

    model_config = ConfigDict(extra="forbid")

    do: Literal["add", "change", "pause", "resume", "drop", "list"]
    entry: str = ""
    what: str | None = Field(default=None, max_length=MAX_WHAT)
    prompt: str | None = Field(default=None, max_length=MAX_PROMPT)
    every_minutes: int | None = None
    first: ClockTime | None = Field(default=None, alias="from")
    last: Annotated[ClockTime | None, BeforeValidator(lambda said: "00:00" if said == "24:00" else said)] = Field(
        default=None, alias="to"
    )
    at: list[ClockTime] = Field(default_factory=list[ClockTime])
    days: list[Weekday] = Field(default_factory=list[Weekday])
    one_day: list[SaidDay] = Field(default_factory=list[SaidDay])
    starts: date | None = None
    every_weeks: int | None = Field(default=None, ge=1, le=8)
    of_month: list[MonthDay] | None = None
    not_on: list[date] | None = None
    it_is: Condition | None = None
    rule: dict[str, Any] | None = None
    once: _Moment | None = None
    until: _Moment | None = None
    times: int | None = Field(default=None, ge=0, le=1000)
    tell: Tell | None = None
    where: Where | None = None
    with_sound: bool | None = None
    skill: str | None = Field(default=None, max_length=100)
    ends_when: str | None = Field(default=None, max_length=MAX_WHAT)
    paused_until: _Moment | None = None
    why: str = Field(default="", max_length=MAX_WHY)

    def when(self, before: OwnWhen | None, now: datetime) -> OwnWhen | None:
        """The times it names, on top of those `before`; None when it names none.

        Raises:
            HeinzelError: If a moment it names has passed, or it names one moment and more.
        """
        named = self.model_dump(by_alias=True, exclude_unset=True)
        if self.rule is None and not (_TIMES | _ENDS) & set(named):
            return None
        triggered, before = by_rule(self.rule, before, set(named), self._ends(before, now))
        if triggered is not None:
            return triggered
        if self.once:
            if self.every_minutes or self.at or self.it_is or self.one_day:
                msg = "Say either once, or every_minutes, at or it_is; one_day goes with every_minutes or at"
                raise HeinzelError(msg)
            return OwnWhen(once=moment(self.once, now))
        clock, it_is = (before.clock, before.it_is) if before is not None else (None, None)
        if _TIMES & set(named):
            it_is = self._waits_for(it_is, set(named))
            times = {name: named[name] for name in _TIMES & set(named) - {"it_is"}}
            if it_is is not None:
                clock, times = self._watches(clock, times)
            clock = changed(clock or _nothing(), times)
        if self.of_month and not self.days and clock is not None:
            clock = clock.model_copy(update={"days": []})  # they take the place of the days of the week
        when = OwnWhen.model_validate(
            {
                **(clock or _nothing()).model_dump(),
                **self._ends(before, now),
                "it_is": it_is,
                **self._days(before, now),
            }
        )
        stood = before is not None and before.every_weeks == when.every_weeks and before.starts == when.starts
        return when if stood else with_days(when, now)

    def _ends(self, before: OwnWhen | None, now: datetime) -> dict[str, Any]:
        """How often and until when: what it names, else what stood."""
        until, count = (before.until, before.count) if before is not None else (None, None)
        if self.until is not None:
            until = moment(self.until, now, end=True) if self.until.strip() else None
        return {"until": until, "count": (self.times or None) if self.times is not None else count}

    def _watches(self, clock: JobWhen | None, times: dict[str, Any]) -> tuple[JobWhen | None, dict[str, Any]]:
        """The clock before and the times named, as those hz looks at by itself.

        Raises:
            HeinzelError: If one day has times of its own.
        """
        if self.one_day:
            msg = "one_day goes with times, not with it_is; a day it shall not watch goes into not_on"
            raise HeinzelError(msg)
        times = times | {"every_minutes": LOOKS_EVERY, "at": []}
        if self.days and not self.first and (clock is None or clock.first is None):
            times |= {"from": ALL_DAY[0], "to": ALL_DAY[1]}  # days need hours
        return None if clock is None else clock.model_copy(update={"but": None}), times

    def _waits_for(self, before: Condition | None, named: set[str]) -> Condition | None:
        """What must turn so; None for plain times.

        Raises:
            HeinzelError: If it names both.
        """
        if self.it_is is None:
            return None if named & {"every_minutes", "at"} else before
        if self.every_minutes or self.at:
            msg = "Say either it_is, or every_minutes or at: hz looks by itself, every few minutes"
            raise HeinzelError(msg)
        return self.it_is

    def _days(self, before: OwnWhen | None, now: datetime) -> dict[str, Any]:
        """The first day, the weeks and the days left out: what it names, else what stood.

        Raises:
            HeinzelError: If a day to leave out has passed.
        """
        weeks = self.every_weeks or (before.every_weeks if before is not None else None)
        month = self.of_month if self.of_month is not None else before.of_month if before is not None else []
        if self.of_month is None and (self.days or self.every_weeks):
            month = []
        weeks = weeks if weeks != 1 and not (month and self.every_weeks is None) else None
        off = self.not_on if self.not_on is not None else before.not_on if before is not None else []
        if passed := [day for day in self.not_on or [] if day < now.astimezone().date()]:
            here = f"{now.astimezone():%Y-%m-%dT%H:%M}"
            msg = f"{passed[0]} in not_on has passed; it is {here} now by the workspace's clock"
            raise HeinzelError(msg)
        begins = before.starts if before is not None else None
        if before is not None and before.every_weeks != weeks and begins is not None and begins <= now.date():
            begins = None  # the weeks count anew, from its next time
        return {
            "starts": self.starts or begins,
            "every_weeks": weeks,
            "of_month": month,
            "not_on": sorted(set(off)),
        }


def _nothing() -> Any:  # noqa: ANN401 - a JobWhen without times
    from heinzel.modules.heinzel._job_models import JobWhen  # noqa: PLC0415 - beside the class it stands for

    return JobWhen()


def moment(said: str, now: datetime, *, end: bool = False) -> datetime:
    """A moment somebody names: a day and a time, a time alone (the next one), or with `end` a whole day.

    Without a zone it is on the person's clock (`_two_places`).

    Raises:
        HeinzelError: If it is none, or has passed.
    """
    zone = person_zone()
    said, here = said.strip().removeprefix("until ").strip(), now.astimezone(zone)
    if (clock := _CLOCK.fullmatch(said)) is not None and int(clock[1]) < 24 and int(clock[2]) < 60:  # noqa: PLR2004
        named = on_the_clock(datetime.combine(here.date(), time(int(clock[1]), int(clock[2]))), zone)
        return named if named > here else on_the_clock(named.replace(tzinfo=None) + timedelta(days=1), zone)
    try:
        named = datetime.fromisoformat(said)
    except ValueError:
        msg = f"“{said}” is no moment; write it like {here + timedelta(days=1):%Y-%m-%dT%H:%M}"
        raise HeinzelError(msg) from None
    if len(said) == _DAY_ONLY:
        named = named.replace(hour=23, minute=59) if end else named
    named = (named.astimezone(zone) if named.tzinfo else on_the_clock(named, zone)).replace(second=0, microsecond=0)
    if named <= here:
        msg = f"{named:%Y-%m-%dT%H:%M} has passed; it is {here:%Y-%m-%dT%H:%M} now"
        raise HeinzelError(msg)
    return named


def _schema() -> "dict[str, JsonValue]":
    def text(said: str, **more: "JsonValue") -> "JsonValue":
        return {"type": "string", **more, "description": said}

    fields: dict[str, JsonValue] = {
        "do": {"type": "string", "enum": ["add", "change", "pause", "resume", "drop", "list"]},
        "entry": text(
            "Which one, by its id from list; not with add. What your person paused, resume only when they ask you to."
        ),
        "what": text(
            f"With add: what you do then, a few words for your person, 10 words and {MAX_WHAT} letters at most, "
            "without when, for hz adds that: “looks whether the washing machine is done”, “asks what you are "
            "grateful for”, “tells you to take the washing in”.",
            maxLength=MAX_WHAT,
        ),
        "prompt": text(
            "With add: the words you wake with. You will know only these and the time, so say all of it: what to do, "
            "how it is now, what to tell your person. Your person can read them.",
            maxLength=MAX_PROMPT,
        ),
        "every_minutes": {
            "type": "integer",
            "minimum": 5,
            "maximum": 1440,
            "description": "60: every full hour. Day and night, unless from and to say otherwise.",
        },
        "from": text("With every_minutes: the first time of each day, like 08:00."),
        "to": text("With from: the last time of each day, like 22:00."),
        "at": {"type": "array", "items": {"type": "string"}, "description": "Instead: clock times, like 07:00."},
        "days": {
            "type": "array",
            "items": {"type": "string", "enum": list(get_args(Weekday))},
            "description": "Only on these days; leave it out for every day.",
        },
        "one_day": ONE_DAY,
        "starts": text("The first day, like 2027-01-05, when it doesn't begin at once."),
        "every_weeks": {
            "type": "integer",
            "minimum": 1,
            "maximum": 8,
            "description": "With days: 2 for every second week, counted from starts, else from its next time.",
        },
        "of_month": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Instead of days, with at: days of each month, like 1, 15, last (its last day), first mon, "
            "last fri, last workday. 31 is also the last day of a shorter month. Never check the calendar in prompt.",
        },
        "not_on": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Days it leaves out, like holidays, as 2027-02-02; with change, all of them anew.",
        },
        "once": text(
            "Instead: one moment, like 2027-01-04T15:30; then it is over, with all its other times. Never for one day "
            "that is different: that is one_day."
        ),
        "it_is": {
            "type": "string",
            "enum": [each for each in CONDITIONS if each != _NOBODY_HOME],
            "description": "Instead of times: hz watches without you and wakes you when this turns so, like “tell me "
            "when it rains”. from, to, days and until say when it watches; times 1: only the first time.",
        },
        "rule": rule_schema(),
        "until": text(
            "When all of it ends, like 2027-01-04T18:00, or a last day, like 2027-01-04. “Until six” is today at six."
        ),
        "times": {"type": "integer", "minimum": 1, "description": "Or it ends after so many times."},
        "ends_when": text(
            "Only if your person named an end that is no time, like “until the parcel is there”: exactly these words "
            "of theirs. When you wake and it is so, you may drop it then; without this only they end it. Empty: none.",
            maxLength=MAX_WHAT,
        ),
        "tell": {
            "type": "string",
            "enum": list(get_args(Tell)),
            "description": "every-time: what you write then goes to your person as a notification; for a reminder, a "
            "question or a greeting. needs-you: only when you have something for them; for looking at something.",
        },
        "where": {
            "type": "string",
            "enum": list(get_args(Where)),
            "description": "Where that notification comes, only when your person said so: “on my phone” is phone. "
            "Otherwise leave it out, and hz picks the place where they are.",
        },
        "with_sound": SOUND,
        "skill": text(
            "The skill whose steps you go by each time, by its name; then prompt says in one sentence what for. "
            "Empty: none any more."
        ),
        "paused_until": text("With pause: when it goes on by itself, if they said so."),
        "why": text("With pause, drop or change: why, in a few words your person reads."),
    }
    schema: JsonValue = {
        "type": "object",
        "properties": fields,
        "additionalProperties": False,
        "required": ["do"],
    }
    return {"name": NAME, "description": _DESCRIPTION, "schema": schema}


def _again(when: OwnWhen, now: datetime) -> bool:
    """Whether it comes more than once from now on."""
    if when.once is not None or when.count == 1:
        return False
    first = next_own(when, now)
    return first is not None and next_own(when, first) is not None


class OwnTools(TriesRules):
    """What one turn does with its Heinzel's own schedule."""

    def __init__(  # noqa: PLR0913 - whose schedule it is, and what this turn knows
        self,
        crud: SessionCrud,
        session: str,
        kernel: Kernel | None,
        *,
        of: str | None = None,
        turn: str | None = None,
        heard: Callable[[], bool] = lambda: False,
        theirs: Callable[[], bool] = lambda: False,
        read: Callable[[], str] = lambda: "something from outside",
        hears_all: bool = True,
        repeats: Callable[[], None] = lambda: None,
        words: str = "",
    ) -> None:
        """`of`: in a run, which job or entry it is of; None in a chat its person watches.

        `heard`: whether a stranger's words are in this turn by now; `theirs`: whether what this turn does can still
        only be the wish of its person; `read`: what it heard, in words. `hears_all`: also what may repeat private
        data, which another chat goes without (ADR 0193). `repeats`: told when the list has just repeated words that
        were written after a read.
        """
        self._crud, self._session, self._kernel, self._of = crud, session, kernel, of
        self._turn, self._heard, self._theirs, self._read = turn, heard, theirs, read
        self._words = words
        self._asked = dict[str, float]()
        """What the model was asked about in this turn, and when: a second call after it has read that is meant."""
        self._dropped: str = ""
        """What came again and again and was dropped last in this turn, with its times."""
        self._hears_all, self._repeats, self._journal = hears_all, repeats, OwnJournal(crud)
        self.endings = Endings(crud, self._journal, session)

    @property
    def names(self) -> frozenset[str]:
        """The tool, in a chat and where its schedule matters: a run of a job is cheaper without the words for it."""
        return frozenset({NAME}) if self._offered() else frozenset()

    def _offered(self) -> bool:
        if self._kernel is None:
            return False
        if self._of is None or self._of.startswith("own-"):
            return True
        try:
            now = datetime.now(UTC)
            return any(not each.over(now) for each in self._journal.kept(self._session))
        except (HeinzelError, OSError):
            return False

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees it."""
        return [_schema()] if self._offered() else []

    def knows(self, name: str) -> bool:
        """Whether it is this tool."""
        return name.replace(":", "_") in self.names

    def dispatch(self, _name: str, arguments: "Mapping[str, JsonValue]") -> str:
        """Do what the model says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        said = Wake.model_validate(dict(arguments))
        if said.do == "list":
            return self._listed()
        if said.do == "add":
            return self._add(said)
        if standing_entry(said.entry) is not None:
            return self._switch(said)
        if said.do == "drop":
            each, now = self._mine(said), datetime.now(UTC)
            if not self._watched:
                refuse_to_end(each, "drop", None, now)
                return self.endings.add(each.entry, self._author(said))
            self._dropped = self._line(each, now) if _again(each.entry.when, now) else ""
            self._journal.drop_entry(self._session, each.entry.entry_id, self._author(said), watched=not self._alone)
            self._tell_service()
            return "Dropped; it does not come again."
        return self._change(said)

    def came_to[T: Mapping[str, Any]](self, end: T) -> T:
        """Keep how the turn ended, as its answer says it."""
        self.endings.through = end["status"] == "completed"
        return end

    def carried_out(self, begins: str, report: str) -> str:
        """Take out what this run has ended, if it got through with a `report`; how that `begins`, hz's lines on top."""
        self.endings.through &= not is_stray(report)
        if lines := self.endings.carry_out(datetime.now(UTC)):
            self._tell_service()
        return "\n\n".join(filter(None, [*lines, begins]))

    # What stands ------------------------------------------------------------------------------------------------------

    @property
    def _watched(self) -> bool:
        return self._of is None

    @property
    def _alone(self) -> bool:
        """Whether this is not surely the wish of its person: nobody watches, or it read words from outside."""
        return not self._watched or self._asks

    @property
    def _asks(self) -> bool:
        """Whether a new entry or other words and times wait for its person: they may be somebody else's wish."""
        return self._heard() and not self._theirs()

    def _facts(self) -> "OwnFacts":
        return self._journal.facts(self._session)

    def _entries(self) -> list[Kept]:
        events = self._crud.repository.control_read(self._session).events
        return entries_of(self._crud, self._session, events, datetime.now(UTC))

    def _author(self, said: Wake) -> Author:
        heard = self._heard()
        return Author("heinzel", "" if heard else said.why, self._turn, after_reading=heard)

    def _tell_service(self) -> None:
        if self._kernel is not None:
            _jobs_changed.tell(self._kernel.settings.state_dir)

    def _mine(self, said: Wake) -> Kept:
        """The entry that is meant; the only one needs no id.

        Raises:
            HeinzelError: If there is none.
        """
        now = datetime.now(UTC)
        entries = [each for each in self._entries() if standing_entry(each.entry.entry_id) is None]
        going = [each for each in entries if not each.over(now)]
        if not said.entry and len(going) == 1:
            return going[0]
        found = next((each for each in entries if each.entry.entry_id == said.entry), None)
        if found is None:
            msg = f"{NO_ENTRY}. {self._listed()}"
            raise HeinzelError(msg)
        return found

    # Changes ----------------------------------------------------------------------------------------------------------

    def _add(self, said: Wake) -> str:
        now = datetime.now(UTC)
        said = said.model_copy(update=self._try(self._kernel, self._crud, self._session, said.rule))
        when = said.when(None, now)
        if not said.what or not said.prompt or when is None:
            msg = "An entry needs what, prompt and when: every_minutes, at, once or rule"
            raise HeinzelError(msg)
        entry = OwnEntry(
            entry_id=f"own-{secrets.token_hex(4)}",
            what=_bare(said.what),
            prompt=said.prompt,
            when=when,
            tell=said.tell or "needs-you",
            where=said.where,
            with_sound=self._sound(said) is True,
            skill=said.skill or None,
            ends_when=self._named_end(said) if when.once is None else None,
            after_reading=self._heard(),
            alone=self._alone,
        )
        if self._dropped and when.once is not None and not self._is_sure("add"):
            msg = (
                f"Nothing is added yet. You have just dropped this: {self._dropped}. If only one day is different, "
                "that was wrong: add it again with its old times and one_day. If your person wants it on no other day "
                "any more, make the same call again"
            )
            raise HeinzelError(msg)
        same = {"what", "when"}
        for each in self._entries():
            like = each.entry.what.casefold() == entry.what.casefold()
            if like and each.entry.held_by_its_person(now, watched=not self._alone):
                msg = f"{THEIRS}: {self._line(each, now)}"
                raise HeinzelError(msg)
            if each.entry.model_dump(include=same) == entry.model_dump(include=same) and not each.over(now):
                return f"{HAVE}: {self._line(each, now)}."
        refuse_unheard(entry, {"with_sound": entry.with_sound})
        self._refuse_never(entry, now)
        self._refuse_unknown(when)
        if self._asks:
            return self._card(entry, None, now)
        return self._kept(self._journal.save_entry(self._session, entry, self._author(said)))

    def _change(self, said: Wake) -> str:
        now, each = datetime.now(UTC), self._mine(said)
        if said.do == "resume" and not each.entry.rests(now):
            return "It is not paused."
        if said.do == "pause" and said.paused_until:
            refuse_a_pause_for_one_day(self._words)
        said = said.model_copy(update=self._try(self._kernel, self._crud, self._session, said.rule))
        before, heard, alone = each.entry.when, self._heard(), self._alone
        when = with_rule_beside(before, said.when(before, now))
        until = moment(said.paused_until, now) if said.paused_until else None
        if not self._watched:
            refuse_to_end(each, said.do, when, now, said.tell)
        fields = self._named(said, when) if said.do == "change" else {}
        refuse_unheard(each.entry, fields)

        def change(entry: OwnEntry) -> OwnEntry:
            if said.do == "pause":
                pause = OwnPause(by="heinzel", asked=not alone, why=_bare(said.why)[:MAX_WHAT], until=until)
                return entry.model_copy(update={"pause": pause})
            if said.do == "resume":
                if entry.pause != each.entry.pause:  # its person paused it this very moment
                    raise HeinzelError(THEIRS)
                return entry.model_copy(update={"pause": None})
            marks = {"after_reading": entry.after_reading or heard, "alone": alone if when else entry.alone or alone}
            return entry.model_copy(update=fields | marks)

        if when is not None:
            self._ask_if_all_ends(each, when, said, now)
            self._refuse_never(each.entry.model_copy(update={"when": when}), now)
            self._refuse_unknown(when)
        if said.do == "change" and self._asks:
            return self._card(change(each.entry), each.entry, now)
        entry = self._journal.change_entry(
            self._session, each.entry.entry_id, change, self._author(said), watched=not self._alone
        )
        return self._kept(entry)

    def _named(self, said: Wake, when: OwnWhen | None) -> dict[str, Any]:
        """What a change names, as the entry keeps it.

        Raises:
            HeinzelError: If it names nothing, or an end its person did not name.
        """
        named: dict[str, Any] = {"what": said.what, "prompt": said.prompt, "tell": said.tell, "when": when}
        named["where"] = (
            said.where if self._watched else None
        )  # only its person says where: a run could make it quieter
        named["with_sound"] = self._sound(said)
        fields: dict[str, Any] = {name: value for name, value in named.items() if value is not None}
        if said.skill is not None:
            fields["skill"] = said.skill or None
        if said.ends_when is not None and self._watched:
            fields["ends_when"] = self._named_end(said)
        if not fields:
            msg = "Say what changes: what, prompt, tell, where, with_sound, skill or the times"
            raise HeinzelError(msg)
        return fields

    def _sound(self, said: Wake) -> bool | None:
        """Whether a sound goes with it; None when nobody who may say so said it, and it stays as it is.

        Only its person asks for one, never a run. Once somebody else's words are here it stands on the card that waits
        for them, or in the message they have just typed.
        """
        if not self._watched or not said.with_sound:
            return said.with_sound if self._watched else None
        return True if self._asks or not self._heard() or asks_sound(self._words) else None

    def _named_end(self, said: Wake) -> str | None:
        """The end its person named in their own words; a run names none."""
        return named_end(self._crud, self._session, said.ends_when or "") if self._watched else None

    def _is_sure(self, about: str) -> bool:
        """Whether the model has read a question about this before; two calls of one step come at the same moment."""
        now = monotonic()
        return now - self._asked.setdefault(about, now) > _READ_IT

    def _ask_if_all_ends(self, each: Kept, when: OwnWhen, said: Wake, now: datetime) -> None:
        """“Just tomorrow at 8 instead” must not end what comes every day: the model says it twice if it means that.

        Raises:
            HeinzelError: The first time in a turn; it holds the call that changes one day alone.
        """
        before, last = each.entry.when, next_own(when, now)
        if last is None or when.it_is is not None or rule_in(when) is not None or not _again(before, now):
            return
        if not (said.once or said.times == 1 or (said.at and next_own(when, last) is None)):
            return
        if self._is_sure(each.entry.entry_id):
            return
        here = last.astimezone()
        one_day = json.dumps([{"day": f"{here:%Y-%m-%d}", "at": [f"{here:%H:%M}"]}])
        msg = (
            f"Nothing has changed yet. This entry comes {when_of(before, now)}, and your call would end all that and "
            f"leave {moment_of(last, now)} alone. If only that day is different, call do change again with entry "
            f"{each.entry.entry_id} and one_day {one_day}, without once and times. Only if your person wants it on no "
            "other day any more, make the same call again"
        )
        raise HeinzelError(msg)

    def _card(self, entry: OwnEntry, was: OwnEntry | None, now: datetime) -> str:
        """Let its person decide: what this turn heard may be behind it."""
        asked = ask_for_wake(self._crud, self._session, entry, was)
        line = self._line(Kept.new(asked.model_copy(update={"pause": None}), now), now)
        return (
            f"Not kept yet: you read {self._read()}, so it stands on a card right below your answer and waits for your "
            f"person: {line}. {self._as_tried()}{one_press('I would wake at these times')} To put it "
            "right, call this again with the same what; the new card takes the place of this one. "
            f"{what_is_off(self._kernel, asked.tell, asked.where)}"
        ).rstrip()

    def _switch(self, said: Wake) -> str:
        """Pause what hz set for every Heinzel, or let it go on; only in a chat its person watches.

        Raises:
            HeinzelError: If it is to be something else.
        """
        if said.do not in {"pause", "resume"} or self._alone:
            msg = "hz set this for every Heinzel: your person can have it paused or go on, and nothing else changes it"
            raise HeinzelError(msg)
        now, pause = datetime.now(UTC), None
        if said.do == "pause":
            until = moment(said.paused_until, now) if said.paused_until else None
            pause = OwnPause(by="heinzel", asked=True, why=_bare(said.why)[:MAX_WHAT], until=until)
        switch_standing(self._journal, self._session, said.entry, pause, self._author(said))
        self._tell_service()
        return "Paused." if pause is not None else "It goes on."

    @staticmethod
    def _refuse_never(entry: OwnEntry, now: datetime) -> None:
        """Keep nothing that would never come.

        Raises:
            HeinzelError: If its end is before its first time.
        """
        each = Kept.new(entry, now)
        if rule_in(entry.when) is not None and (entry.when.until is None or entry.when.until > now):
            return
        if next_at(each, now) is None and not entry.rests(now):
            first = next_time(entry.when, now)
            comes = f": the first time would be {moment_of(first, now)}" if first is not None else ""
            msg = f"Not kept: it would end before it ever comes{comes}"
            raise HeinzelError(msg)

    def _refuse_unknown(self, when: OwnWhen) -> None:
        """Keep nothing that hz can never see.

        Raises:
            HeinzelError: If this hz can't tell whether it is so.
        """
        if when.it_is == _NOBODY_HOME:
            msg = (
                "Not kept: while there is no network you can't be woken, so your person would hear nothing. Say so, "
                "and offer to tell them when it is back, which is net back"
            )
            raise HeinzelError(msg)
        if when.it_is is not None and self._kernel is not None and (why := cannot_tell(self._kernel, when.it_is)):
            msg = f"Not kept: {why}. Say so to your person"
            raise HeinzelError(msg)

    def _kept(self, entry: OwnEntry) -> str:
        """What stands now, for the model."""
        self._tell_service()
        now = datetime.now(UTC)
        each = self._journal.one(self._session, entry.entry_id)
        comes = next_at(each, now)
        said = [f"Kept as {entry.entry_id}: {self._line(each, now)}."]
        if when_so := entry.when.it_is:
            said.append(
                f"hz watches by itself and wakes you when it turns so: {IN_WORDS[when_so]}. What is so already "
                "now wakes you only the next time."
            )
        elif rule_in(entry.when) is not None:
            said.append(self._as_tried() or "hz watches by itself and wakes you when it turns so.")
        elif comes is not None:
            said.append(f"It comes next {moment_of(comes, now)}{self._then(entry.when, comes, now)}.")
        said.append(_TELLS[entry.tell])
        if self._watched and (off := what_is_off(self._kernel, entry.tell, entry.where)):
            said.append(off)
        if self._watched:
            said.append("Tell your person what, how often and until when in one short sentence, without ids or tools.")
        return " ".join(said)

    @staticmethod
    def _then(when: OwnWhen, comes: datetime, now: datetime) -> str:
        """The two times after the next one, where weeks or days are left out: so a wrong count is seen."""
        if when.every_weeks is None and not when.of_month and not when.not_on:
            return ""
        times, at = list[str](), comes
        while len(times) < 2 and (after := next_own(when, at)) is not None:  # noqa: PLR2004 - two are enough to see it
            times.append(moment_of(after, now))
            at = after
        return f", then {', '.join(times)}" if times else ""

    # In words ---------------------------------------------------------------------------------------------------------

    @staticmethod
    def _line(each: Kept, now: datetime) -> str:
        return line_of(each, now)

    def _listed(self) -> str:
        from heinzel.modules.heinzel._own_view import own_times  # noqa: PLC0415 - only a list needs it

        times = own_times(self._crud, self._session)
        lines = list[str]()
        for each in times.entries:
            if each.after_reading and not self._hears_all:
                lines.append(f"- {each.entry_id}: {_LEFT_OUT}")
                continue
            if each.after_reading:
                self._repeats()
            comes = f" Next {moment_of(each.next_at, datetime.now(UTC))}." if each.next_at is not None else ""
            prompt = f" Your words: {each.prompt}" if each.prompt else " hz set this for every Heinzel."
            lines.append(f"- {each.entry_id}: {each.line}.{comes}{prompt}")
            if each.rule is not None and self._kernel is not None:
                lines.append(rule_text(self._kernel, self._crud, self._session, each.entry_id))
        for ask in open_own_asks(self._crud, self._session):
            if (wake := ask.wake) is not None:
                if self._hears_all:
                    self._repeats()
                waits = wake.line if self._hears_all else _LEFT_OUT
                lines.append(f"- On a card, it waits for your person's yes and does not count yet: {waits}")
        head = f"It is {theirs(datetime.now(UTC)):%Y-%m-%d %H:%M}."
        if not lines:
            return f"{head} Your own schedule is empty."
        return "\n".join([head, *lines, f"This woke you {times.today} times today; {A_DAY} times a day is the most."])


def _bare(text: str) -> str:
    return " ".join(text.split()).rstrip(".")
