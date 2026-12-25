"""What a Heinzel can do about jobs in a turn: see its own, change one, suggest another Heinzel, tell (ADR 0194).

In a chat its person watches it changes at once what it is there for and the words and times of its own jobs, and hz
says above its answer what stands now. Not once the turn read or heard private data, or anything from outside: a
mail, a calendar entry, a page and a tool's answer hold a stranger's words, and those must not become an order without
the person. Then the change is a stored question too, and the card says in hz's words that it was written after reading.
Another Heinzel, and anything it may use, is a stored question: only the person's press on its card is a yes. A run
nobody watches has none of this; it may only send its one notification.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._job_day_tool",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, get_args

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld, without_words
from heinzel.modules.heinzel._asked_for import asks_for
from heinzel.modules.heinzel._change_models import MAX_WHY, Author
from heinzel.modules.heinzel._job_day import Thinking
from heinzel.modules.heinzel._job_day_tool import NEW_THINKING, THINKING, Day, DayTool, day_tool, named_fields
from heinzel.modules.heinzel._job_fields import ChangedMeanwhileError
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import (
    Access,
    ClockTime,
    DataWord,
    HeinzelJob,
    JobWhen,
    MayFolder,
    MayRead,
    NewHeinzel,
    Tell,
    Weekday,
)
from heinzel.modules.heinzel._job_notice import MAX_NOTICE, RunNotice
from heinzel.modules.heinzel._job_reads import readable, refuse_unable
from heinzel.modules.heinzel._job_sources import what_is_missing
from heinzel.modules.heinzel._job_times import changed, next_time, when_in_words, zone_name
from heinzel.modules.heinzel._job_unread import Unread, said_first
from heinzel.modules.heinzel._older_in_memory import profile_of, refuse_until_restarted
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._other_models import MAX_ROLE, HeinzelRole, NewState
from heinzel.modules.heinzel._said_changes import (
    NAMELESS,
    SAID,
    job_line,
    one_press,
    role_line,
    without_repeating,
    would,
)
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId
from heinzel.services.core import _jobs_changed
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from pydantic_ai import Tool

    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.spec._private_data import DataKind

_HATS: Final = ("red", "rust", "ochre", "green", "teal", "blue", "purple", "slate")
_SHIRTS: Final = ("green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose")
_LOOK: Final[JsonValue] = {
    "type": "object",
    "properties": {
        "beard": {"type": "string", "enum": ["none", "short", "medium", "long"]},
        "hat": {"type": "string", "enum": [*_HATS]},
        "shirt": {"type": "string", "enum": [*_SHIRTS]},
    },
    "additionalProperties": False,
    "description": "How it looks. A beard only for a man's name, like Otto, or if the person said so; if you are not "
    "sure, leave it out: then it has none. Colours only if they named them.",
}
_CARD: Final = (
    "It stands on a card right below your answer. Nothing of it happens before the person presses the button on it; "
    "words in the chat are no yes. Say in one short sentence that the card is there and that its button starts it, and "
    "name what you chose yourself, like the time. Don't repeat what the card says."
)
_NOT_THIS: Final = (
    "If that is not what your person asked for, don't tell them to wait or to ask again: call this tool once more now"
)
_ANEW: Final = f"{_NOT_THIS}, with the same name and all they asked for, and the new card takes the place of this one."
_ONTO: Final = f"{_NOT_THIS}. What you name replaces what the card says, and what you leave out stays on it."
_TIMES: Final[dict[str, JsonValue]] = {
    "every_minutes": {
        "type": "integer",
        "minimum": 5,
        "maximum": 1440,
        "description": "60: every full hour, day and night; “every two hours” is 120. Leave out no hours yourself.",
    },
    "from": {
        "type": "string",
        "description": "With every_minutes, only if they said so: the first time of the day. “From 8 to 22” is 08:00 "
        "and 22:00, “never at night” 07:00 and 22:00. Leave both out for day and night.",
    },
    "to": {"type": "string", "description": "With from: the last time of the day."},
    "at": {"type": "array", "items": {"type": "string"}, "description": "Instead: clock times, like 07:00."},
    "days": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(Weekday))},
        "description": "With at, or with from and to; leave it out for every day.",
    },
}
_NEW_TIMES: Final[dict[str, JsonValue]] = _TIMES | {
    "from": {
        "type": "string",
        "description": "The first time of the day, with every_minutes: “never at night” is 07:00 and 22:00. Left out, "
        "the hours stay as they are; “day and night” again is 00:00 and 00:00.",
    },
    "days": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(Weekday))},
        "description": "Left out, the days stay as they are; “every day” again is an empty list.",
    },
}
"""The same for a change, where what is left out stays: so taking hours or days away has words of its own."""
_TITLE: Final[dict[str, JsonValue]] = {
    "type": "string",
    "maxLength": 80,
    "description": "A short name for the job, in the language of its reports: they stand under it.",
}
_NEW_TITLE: Final = _TITLE | {
    "description": "A short name for the job. Its reports stand under it: another language for them is one for it too.",
}
_TASK: Final[JsonValue] = {
    "type": "string",
    "description": "What to do in each run, in your person's words: two or three short sentences, no lists or "
    "brackets. Name the sources they named, such as the family calendar. A run hears only this and the time. "
    "hz sends the notification, so say what to find out or write, not that it must send something.",
}
_NEW_TASK: Final[JsonValue] = {
    "type": "string",
    "description": "The whole task as it stands now, word for word, with only the change they asked for: nothing else "
    "is added, shortened or left out.",
}
_TELLS: Final[JsonValue] = {
    "type": "string",
    "enum": list(get_args(Tell)),
    "description": "When it sends a notification. With every-time its report is the notification.",
}
_TODAY: Final[JsonValue] = {
    "type": "boolean",
    "description": "true if they speak of Today, a widget or their start page: its latest report stands there. Then it "
    "needs no notification, unless they want one too.",
}
_OTHER_WORDS: Final = 24_000
"""How many bytes of the other Heinzels' tasks one look at the jobs holds."""
_ITS_WORDS: Final = frozenset({"title", "task", "role"})
"""What of a Heinzel goes into its every answer in words a stranger may have written; no times, no yes and no."""
_WHY: Final[JsonValue] = {"type": "string", "maxLength": 600, "description": "Why, in one sentence the person reads."}


class _Described(BaseModel):
    """One tool as the model sees it."""

    name: str
    description: str
    takes: dict[str, JsonValue] = Field(validation_alias="schema")


class _Words(BaseModel):
    """What the arguments of every tool have in common."""

    model_config = ConfigDict(extra="forbid")


class _Times(_Words):
    every_minutes: int | None = None
    first: ClockTime | None = Field(default=None, alias="from")
    last: Annotated[ClockTime | None, BeforeValidator(lambda said: "00:00" if said == "24:00" else said)] = Field(
        default=None, alias="to"
    )
    at: list[ClockTime] = Field(default_factory=list[ClockTime])
    days: list[Weekday] = Field(default_factory=list[Weekday])

    def when(self, before: JobWhen | None = None) -> JobWhen:
        """The times it names; what it leaves out stays as it was `before`."""
        named = self.model_dump(by_alias=True, include={*_Times.model_fields} & self.model_fields_set)
        return changed(before or JobWhen(), named)


class _Change(_Times):
    job_id: RequestId | None = None
    title: str | None = None
    task: str | None = None
    today: bool | None = None
    paused: bool | None = None
    thinking: Thinking | Literal["auto"] | None = None
    why: str = Field(default="", max_length=MAX_WHY)


class _Other(_Times):
    name: str
    job: str = ""
    title: str | None = None
    task: str | None = None
    tell: Tell | None = None
    today: bool | None = None
    thinking: Thinking | Literal["auto"] | None = None
    state: NewState | None = None


class _Role(_Words):
    role: Annotated[str, Field(min_length=1, max_length=MAX_ROLE)]
    why: str = Field(default="", max_length=MAX_WHY)


class _Uses(_Words):
    reads: list[DataWord] = Field(default_factory=list[DataWord])
    folder: str = ""

    def access(self) -> list[MayRead | MayFolder]:
        """The entries it names."""
        return [
            *(MayRead(data=kind) for kind in dict.fromkeys(self.reads)),
            *([MayFolder(folder=self.folder)] if self.folder else []),
        ]


class _AskAccess(_Uses):
    why: str = Field(default="", max_length=600)


class _Propose(_Times, _Uses):
    name: str
    role: str
    title: str
    task: str
    tell: Tell = "needs-you"
    thinking: Thinking | None = None
    today: bool = False
    look: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    why: str = Field(default="", max_length=600)


class _Notice(_Words):
    text: Annotated[str, Field(min_length=1, max_length=MAX_NOTICE)]


_IN_A_CHAT: Final = frozenset(
    {"job_list", "job_change", "role_change", "day_limit", "heinzel_propose", "heinzel_change", "access_ask"}
)


def _short(
    name: str, description: str, properties: "dict[str, JsonValue]", required: "list[JsonValue] | None" = None
) -> "dict[str, JsonValue]":
    schema: dict[str, JsonValue] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "schema": schema}


def _access(kinds: "frozenset[DataKind] | None") -> "dict[str, JsonValue]":
    """How a tool asks for access: only for `kinds`, what can be read here, when hz can tell.

    A folder is not offered: `refuse_unable` refuses it while no run can work in one.
    """
    every = list(get_args(DataWord))
    here = every if kinds is None else [kind for kind in every if kind in kinds]
    missing = [kind for kind in every if kind not in here]
    if not here:
        return {}
    said = "Kinds of the person's data it must read by itself. Leave it out if it needs none."
    if missing:
        said += f" Nothing here can read {', '.join(missing)}: if they want that, say so in your answer."
    return {"reads": {"type": "array", "items": {"type": "string", "enum": list(here)}, "description": said}}


def look_for(name: str, said: "Mapping[str, JsonValue]") -> HeinzelAppearance:
    """A look for a new Heinzel: what was said, and colours picked by its name for the rest."""
    number = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    picked: dict[str, JsonValue] = {
        "beard": "none",  # else the age decides, and a grown one has a full beard, whatever it is called
        "hat": _HATS[number % len(_HATS)],
        "shirt": _SHIRTS[number // len(_HATS) % len(_SHIRTS)],
    }
    return HeinzelAppearance.model_validate(picked | dict(said))


def job_id_for(title: str) -> str:
    """The id of a new job, the same for the same name."""
    return f"job-{hashlib.sha256(title.strip().casefold().encode()).hexdigest()[:16]}"


def no_such_tool(offered: "Iterable[Mapping[str, object]]") -> str:
    """What the model hears when `use_tool` names something that is not there: the turn goes on, nothing was done."""
    names = ", ".join(str(each["name"]) for each in offered)
    return f"Nothing was done: there is no such tool. use_tool takes these: {names or 'none'}."


class JobTools:
    """The tools of one turn: a chat the person watches, or a run of a job."""

    def __init__(  # noqa: PLR0913 - whose turn, and what sets a run apart from a chat
        self,
        crud: SessionCrud,
        session: str,
        kernel: Kernel | None,
        notice: RunNotice | None = None,
        *,
        run: bool = False,
        rights: "TurnDataRights | None" = None,
        turn: str | None = None,
        stranger: bool = False,
        hears_all: bool = True,
        message: str = "",
    ) -> None:
        """`run`: this turn is a run of a job, which may send `notice` if there is one; `rights`: what a chat read.

        `stranger`: the turn's history repeats words from outside, whatever its rights know of them. `hears_all`: also
        what may repeat private data, which another chat goes without (ADR 0193). `message`: what the person has just
        written themselves, and nothing they passed on.
        """
        self._journal, self._session, self._kernel = JobJournal(crud), session, kernel
        self._notice, self._run, self._rights, self._turn = notice, run, rights, turn
        self._message, self._reads_now, self._saw_role = message, False, ""
        self._saw = {} if run else self._as_the_turn_began()
        words = frozenset[tuple[str, str]]() if run else withheld(crud, session)
        self._hears_all, self._hidden = hears_all, words if not hears_all else frozenset[tuple[str, str]]()
        # Its own words go into every answer: those it wrote after it had read something are the stranger's again.
        self._stranger = stranger or any(what in _ITS_WORDS for _, what in words)
        self._changes: dict[str, tuple[StandingJob, StandingJob]] = {}
        self._day = DayTool(crud, session)
        self._roles: tuple[str, str] | None = None
        self._called, self._alone = "", True
        """Its name, and whether it has one job: read with a change, for the end of an answer must not fail on it."""
        self._cards = dict[str, str]()
        """The cards for a new Heinzel that this turn made, by its name."""
        self.unread = Unread()
        self.expected: frozenset[DataKind] = frozenset()
        """In a run: the kinds it is named for when it does not look at them."""
        self.still: Callable[[], None] = lambda: None
        """In a run: raises when it may not go on; asked once more before its answer stands anywhere."""
        self.not_asked: list[str] = []
        """In a run: the lines about connectors nobody asked."""
        self.report = ""
        """The answer of the turn in the model's words alone."""

    def _as_the_turn_began(self) -> dict[str, HeinzelJob]:
        """The jobs a change is written over: what somebody else writes from now on must not get lost."""
        try:
            now = self._journal.standing(self._session)
            self._saw_role = now.role
            return {each.job.job_id: each.job for each in now.jobs}
        except (HeinzelError, OSError):
            return {}  # its page says what is damaged; the talk goes on

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        if not self._run:
            return _IN_A_CHAT
        return frozenset({"job_tell"}) if self._notice is not None else frozenset()

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        if self._run:
            text: dict[str, JsonValue] = {
                "text": {"type": "string", "maxLength": MAX_NOTICE, "description": "One or two plain sentences."}
            }
            tell = _short("job_tell", "Send your person one notification; there is only one for each run.", text)
            return [tell] if self._notice is not None else []
        name: JsonValue = {
            "type": "string",
            "description": "The name they gave it. If they gave none, an ordinary first name people have, each time "
            "another one, never a word about the job.",
        }
        role: JsonValue = {
            "type": "string",
            "maxLength": 600,
            "description": "What it is there for, in a sentence.",
        }
        job: dict[str, JsonValue] = {
            "title": _TITLE,
            "task": _TASK,
            **_TIMES,
            "tell": _TELLS,
            "today": _TODAY,
            "thinking": THINKING,
        }
        access = _access(readable(self._kernel) if self._kernel is not None else None)
        change: dict[str, JsonValue] = {
            "job_id": {"type": "string", "description": "Which one; leave it out if you have only one."},
            "title": _NEW_TITLE,
            "task": _NEW_TASK,
            **_NEW_TIMES,
            "thinking": NEW_THINKING,
            "today": _TODAY,
            "paused": {"type": "boolean", "description": "true: it stops for now; false: it goes on."},
            "why": _WHY,
        }
        other: dict[str, JsonValue] = {
            "name": {"type": "string", "description": "What the person calls it."},
            "job": {"type": "string", "description": "Which job, by its name; only when it has several."},
            "title": _NEW_TITLE,
            "task": {
                "type": "string",
                "description": "The whole task as it would be, word for word, with only the change they asked for. "
                "Read the task of today with job_list first.",
            },
            **_NEW_TIMES,
            "tell": _TELLS,
            "today": _TODAY,
            "thinking": NEW_THINKING,
            "state": {
                "type": "string",
                "enum": list(get_args(NewState)),
                "description": "pause: it stops for now. resume: it goes on. retire: it leaves; only if they want it "
                "gone for good.",
            },
        }
        works_by: JsonValue = {
            "type": "string",
            "maxLength": MAX_ROLE,
            "description": "All of it, in your person's words: what you keep of it, and what is new.",
        }
        return [
            _short(
                "job_list",
                "Your own jobs, what you may use, the time now, the kinds of data you can ask for, and the jobs of the "
                "person's other Heinzels word for word.",
                {},
            ),
            _short(
                "job_change",
                "Change the words or the times of one of your own jobs. Use it for every wish about your own work, "
                "like “only from 8 to 22” or “write it shorter”. It counts at once. Name only what changes.",
                change,
            ),
            _short(
                "role_change",
                "Change what you are there for: the words you work by, in every answer here and in every run of your "
                "jobs. Use it when your person tells you how to be from now on, like “always answer in German”, "
                "“be shorter” or “look after my garden too”; not for a wish about this one answer. What is about one "
                "job is job_change. It counts at once.",
                {"role": works_by, "why": _WHY},
                ["role"],
            ),
            day_tool(),
            _short(
                "heinzel_propose",
                "Suggest another Heinzel: a helper with a name and one job it does by itself, at its times, also when "
                "nobody is there. The person gets one card and one press; then it runs for the first time at once. "
                "Use it when they ask for a Heinzel, or for something new to happen again and again; what is about "
                "your own jobs is job_change. Don't ask back: choose what was not said, and they see it on the card. "
                "Its reports stand in its own chat, and on Today if they want that. "
                "Write every text in the language of your person's last message: English for an English one, wherever "
                "they are. If they want its reports in another one, the task says so.",
                {"name": name, "role": role, **job, "look": _LOOK, **access, "why": _WHY},
                ["name", "role", "title", "task"],
            ),
            _short(
                "heinzel_change",
                "Change one of the person's other Heinzels that exists already. Use it for every wish that names one "
                "or means one, like “Anton should only come every two hours, and never at night”, “pause Helga” or "
                "“I don't need Anton any more”; never suggest a new Heinzel for that. It stands on a card here, and "
                "one press changes that one. Name only what changes. What it may read is asked in its own chat.",
                other,
                ["name"],
            ),
            _short(
                "access_ask",
                "Ask your person to let you read one more kind of their data by yourself, in the runs of your jobs.",
                {**access, "why": _WHY},
            ),
        ]

    def tools(self, call: "Callable[[str, dict[str, JsonValue]], str]") -> "list[Tool[Any]]":
        """These tools under their own names, each through `call`, which records it and then asks `dispatch`."""
        from pydantic_ai import Tool  # noqa: PLC0415 - only a turn needs the engine

        def one(name: str) -> "Callable[..., str]":
            def called(**arguments: JsonValue) -> str:
                return call(name, arguments)

            return called

        return [
            Tool.from_schema(one(each.name), each.name, each.description, dict(each.takes), sequential=True)
            for each in map(_Described.model_validate, self.schemas())
        ]

    def _name(self) -> str:
        """What the person calls this Heinzel, for hz's line in this chat; it never stops a change."""
        if ("", "name") not in self._hidden:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                return profile_of(self._journal.crud, self._session).name
        return NAMELESS

    def knows(self, name: str) -> bool:
        """Whether it is one of `names`, also written like the other tools of a turn, `heinzel:propose`."""
        return name.replace(":", "_") in self.names

    def dispatch(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        """Do what one of `names` says.

        Raises:
            HeinzelError: If the turn has no such tool, or it was refused; the text is for the model.
        """
        if not self.knows(name):
            msg = "This turn has no such tool"
            raise HeinzelError(msg)
        if name[-4:] not in {"tell", "list"}:  # the two that change nothing
            refuse_until_restarted()
        arguments = {key: value for key, value in arguments.items() if value is not None}  # models fill in all
        try:
            return self._do(name.replace(":", "_"), arguments)
        except ValidationError as exc:
            wrong = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()[:8]
            )
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None

    def _do(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        match name:
            case "job_tell":
                return self._tell(_Notice.model_validate(arguments).text)
            case "job_change":
                return self._change(_Change.model_validate(arguments), arguments)
            case "role_change":
                return self._change_role(_Role.model_validate(arguments))
            case "day_limit":
                return self._change_day(Day.model_validate(arguments))
            case "heinzel_propose" | "heinzel_change" | "access_ask":
                return self._put_on_a_card(name, arguments)
            case _:
                return self._listed()

    def _put_on_a_card(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        if name == "heinzel_propose":
            return self._propose(_Propose.model_validate(arguments))
        if name == "heinzel_change":
            return self._change_other(_Other.model_validate(arguments), arguments)
        return self._ask_access(_AskAccess.model_validate(arguments))

    def _tell(self, text: str) -> str:
        if self._notice is None:
            msg = "This job sends no notifications"
            raise HeinzelError(msg)
        return self._notice.send(text)

    def _change(self, change: _Change, said: "Mapping[str, JsonValue]") -> str:
        jobs = {each.job.job_id: each for each in self._journal.standing(self._session).jobs}
        wanted = change.job_id or (next(iter(jobs)) if len(jobs) == 1 else "")
        if wanted not in jobs:
            msg = "You have no such job; job_list names yours"
            raise HeinzelError(msg)
        before = jobs[wanted]
        fields = named_fields(said, "title", "task", "today", "thinking")
        if {"every_minutes", "from", "to", "at", "days"} & set(said):
            fields["when"] = change.when(before.job.when).model_dump()
        job = HeinzelJob.model_validate(before.job.model_dump() | fields)
        heard = self._heard_a_stranger()
        theirs = heard and change.paused is None and self._may_ask() and asks_for(self._message, before.job, job)
        if heard and not theirs and (fields or change.paused is not True):
            return self._ask_change(before.job, job, change)
        why = "" if heard else change.why
        author = Author("heinzel", why, self._turn, after_reading=heard and not theirs)
        saw = self._saw.get(wanted, before.job)
        self._called, self._alone = self._name(), len(jobs) == 1  # before it is saved: after it, nothing may fail
        with self._refused_in_words_it_may_hear(wanted):
            before, now = self._journal.update(self._session, wanted, fields, author, paused=change.paused, saw=saw)
        self._saw[wanted] = now.job
        before, now = (
            without_words(before, self._hidden),
            without_words(now, self._hidden - {(wanted, f) for f in fields}),
        )
        self._changed()
        self._changes[wanted] = (self._changes.get(wanted, (before, before))[0], now)
        if line := job_line(self._called, *self._changes[wanted], only=self._alone):
            return f"Done, and it counts at once. {line} {SAID}"
        return f"Done: “{now.job.title}” is again as it was before this answer. Say so in one line."

    @contextlib.contextmanager
    def _refused_in_words_it_may_hear(self, job: str) -> Iterator[None]:
        """What stands now may have come from a card since this turn began, and hold what this chat may not hear.

        Raises:
            HeinzelError: Instead of those words.
            ChangedMeanwhileError: With them, where they may be heard.
        """
        try:
            yield
        except ChangedMeanwhileError as refused:
            if self._hears_all or (job, refused.what) not in withheld(self._journal.crud, self._session):
                raise
            msg = (
                "Somebody changed this in the meantime, so yours is not saved. What stands there now is "
                f"{LEFT_OUT}. Say so, and ask your person whether you shall write it anew"
            )
            raise HeinzelError(msg) from None

    def _ask_change(self, before: HeinzelJob, job: HeinzelJob, change: _Change) -> str:
        """Store a changed job as a question, for this turn has read what a stranger may have written.

        Raises:
            HeinzelError: If the job would also be paused or started; only the person starts one now.
        """
        if change.paused is not None:
            msg = (
                f"you read or heard {self._read()} in this chat, so here you can pause a job by itself, but "
                "not start one again; your person starts it on your page in the app"
            )
            raise HeinzelError(msg)
        self._journal.ask(self._session, job, by="heinzel", after_reading=True)
        runs = when_in_words(job.when)
        said = f"{runs[:1].upper()}{runs[1:]}" if job.when != before.when else ""
        return f"{self._waits('Your job is', said)} It would run {runs}. {_ANEW}"

    def _change_other(self, change: _Other, said: "Mapping[str, JsonValue]") -> str:
        fields = named_fields(said, "title", "task", "tell", "today", "thinking")
        times = change.when if set(_TIMES) & set(said) else None
        ask = Others(self._journal, self._session, hears_all=self._hears_all).propose(
            change.name, change.job, fields, times, change.state, after_reading=self._heard_a_stranger()
        )
        if (other := ask.other) is None:  # a question about another one always says about whom
            return _CARD
        # Its title and its own way to write its name may be a stranger's words, so this chat hears only its own.
        stands = f" The job would run {when_in_words(other.job.when)}. {_ONTO}" if other.job else ""
        head = f"The change of {change.name} stands on a card right below your answer.{stands}"
        return f"{head} {one_press(would(change.name, ask, other))}"

    def _change_day(self, day: Day) -> str:
        heard, counts = self._day.change(day, self._name(), heard=self._heard_a_stranger())
        if counts:
            self._changed()
        return heard

    def _change_role(self, change: _Role) -> str:
        before = LEFT_OUT if ("", "role") in self._hidden else self._journal.standing(self._session).role
        if self._heard_a_stranger():
            self._journal.ask(self._session, HeinzelRole(words=change.role), by="heinzel", after_reading=True)
            return self._waits("What you are there for is")
        author = Author("heinzel", change.why, self._turn)
        self._called = self._name()
        with self._refused_in_words_it_may_hear(""):
            now = self._saw_role = self._journal.set_role(self._session, change.role, author, saw=self._saw_role)
        self._roles = (self._roles or (before, before))[0], now
        return f"Done, and it counts at once, also for this answer. {SAID}"

    def _read(self) -> str:
        """Whose words this turn heard, for the model."""
        return "your person's data" if self._read_data() else "something from outside"

    def _waits(self, what: str, will_be: str = "") -> str:
        return (
            f"{what} not changed yet: you read {self._read()} in this chat, so the change stands on a card right "
            f"below your answer. {one_press(will_be or 'That would count from now on')}"
        )

    def hears_a_stranger(self) -> None:
        """Count what the turn has just heard as somebody else's words, also in a turn without rights."""
        self._stranger = self._reads_now = True

    def _may_ask(self) -> bool:
        """Whether the person's own message can still open what waits: not once this turn itself has read something."""
        rights = self._rights
        return self._reads_now is False and (
            rights is None or getattr(rights, "reads_now", lambda: True)() is False  # an older hz in memory can't tell
        )

    def _heard_a_stranger(self) -> bool:
        """Whether words somebody else may have written are in this turn; an older hz in memory can't tell."""
        heard = self._rights is not None and bool(getattr(self._rights, "heard_a_stranger", lambda: True)())
        return self._stranger or heard or self._read_data()

    def _read_data(self) -> bool:
        return self._rights is not None and bool(getattr(self._rights, "has_read", lambda: True)())

    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what hz has to say itself, whatever the answer says of it.

        In a chat: what is different about the Heinzel and its jobs. In a run: what was not read. It comes first
        because an open comment in the answer hides everything behind it.

        Raises:
            HeinzelError: If this is a run, and the person took back what it may use or stopped its job meanwhile.
        """
        self.still()
        self.report = text
        role = role_line(self._called, *self._roles) if self._roles is not None else ""
        jobs = (job_line(self._called, *change, only=self._alone) for change in self._changes.values())
        said = [*filter(None, [role, *jobs, self._day.words])]
        text = without_repeating(text) if said else text
        return "\n\n".join(filter(None, [said_first(self.missing()), *said, text]))

    def missing(self) -> list[str]:
        """What a run did not read, in hz's own words."""
        return [*self.unread.before_report(self.expected), *self.not_asked]

    def _changed(self) -> None:
        """Tell the background service that a job is another one now."""
        if self._kernel is not None:
            _jobs_changed.tell(self._kernel.settings.state_dir)

    def _propose(self, new: _Propose) -> str:
        when = new.when()
        if not when.times and when.every_minutes is None:
            msg = "Say when it runs: every_minutes, or at"
            raise HeinzelError(msg)
        job = HeinzelJob(
            job_id=job_id_for(new.title),
            title=new.title,
            task=new.task,
            when=when,
            tell=new.tell,
            today=new.today,
            **(
                {"thinking": new.thinking} if new.thinking is not None else {}
            ),  # an older hz in memory has no such field
        )
        access = Access(may=new.access())
        look = look_for(new.name, new.look)
        asked = NewHeinzel(name=new.name, role=new.role, appearance=look, jobs=[job], access=access)
        holds = f"The card says: {new.name}, “{job.title}” runs {when_in_words(when)}. {_ANEW}"
        return f"{self._ask(asked, access, new.why)} {holds}"

    def _ask_access(self, more: _AskAccess) -> str:
        now = self._journal.access(self._session)
        access = Access(may=[*now.may, *(may for may in more.access() if may not in now.may)])
        return self._ask(access, access, more.why)

    def _ask(self, asked: Access | NewHeinzel, access: Access, why: str) -> str:
        """Store the question, if a run could use this `access` here.

        Raises:
            HeinzelError: If it could not, or hz can't tell.
        """
        if access.may:
            if self._kernel is None:
                msg = "hz can't tell here what a Heinzel could use by itself; leave that out"
                raise HeinzelError(msg)
            refuse_unable(self._kernel, access)
        name = asked.name.casefold() if isinstance(asked, NewHeinzel) else ""
        heard, instead = self._heard_a_stranger(), self._cards.get(name, "")
        ask = self._journal.ask(self._session, asked, by="heinzel", why=why, after_reading=heard, instead=instead)
        if name:
            self._cards[name] = ask.ask_id
        missing = what_is_missing(self._kernel, access) if self._kernel is not None else []
        return " ".join([_CARD, *([f"Say this too: {' '.join(missing)}"] if missing else [])])

    def _listed(self) -> str:
        now = self._journal.standing(self._session)
        self._saw, self._saw_role = {each.job.job_id: each.job for each in now.jobs}, now.role
        said: dict[str, Any] = {
            "you_are_there_for": LEFT_OUT if ("", "role") in self._hidden else now.role,
            "jobs": [self._job(without_words(job, self._hidden)) for job in now.jobs],
            "a_day": self._day.stands(),
            "you_may_use": now.access.model_dump(mode="json")["may"],
            "now": datetime.now().astimezone().isoformat(timespec="minutes"),
            "time_zone": zone_name(),
            "home_folder": str(Path.home()),
            "can_be_read": sorted(readable(self._kernel)) if self._kernel is not None else None,
            "other_heinzels": Others(self._journal, self._session, hears_all=self._hears_all).as_heard(
                words=_OTHER_WORDS
            ),
        }
        return json.dumps(said, ensure_ascii=False)

    def _job(self, job: StandingJob) -> dict[str, Any]:
        last = next(iter(self._journal.runs(self._session, job.job.job_id)), None)
        due = next_time(job.job.when, datetime.now(UTC)) if not job.paused else None
        return {
            "job": job.job.model_dump(mode="json"),
            "state": "paused" if job.paused else "on",
            "when": when_in_words(job.job.when),
            "next_run": due.astimezone().isoformat(timespec="minutes") if due is not None else None,
            "last_run": last.model_dump(mode="json", include={"outcome", "meant_for", "reason"}) if last else None,
        }
