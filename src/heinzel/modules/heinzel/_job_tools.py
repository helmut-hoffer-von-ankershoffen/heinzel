"""What a Heinzel can do about jobs in a turn: see its own, change one, suggest another Heinzel, tell (ADR 0194).

In a chat its person watches it changes the words and times of its own jobs at once, and hz writes under its answer what
is different. Not once the turn read or heard private data: a mail or a calendar entry holds a stranger's words, and
those must not become the order of a job without the person. Then the change is a stored question too, and the card says
in hz's words that it was written after reading. Another Heinzel, and anything it
may use, is a stored question: only the person's press on its card is a yes. A run nobody watches has none of this; it
may only send its one notification.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit, Thinking
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_limit import LEAST, ask_day, dollars, limit_of, set_limit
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
from heinzel.modules.heinzel._job_records import PAUSED, RESUMED
from heinzel.modules.heinzel._job_sources import what_is_missing
from heinzel.modules.heinzel._job_times import next_time, when_in_words, zone_name
from heinzel.modules.heinzel._job_unread import Unread, said_first, unmarked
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
_TIMES: Final[dict[str, JsonValue]] = {
    "every_minutes": {
        "type": "integer",
        "minimum": 5,
        "maximum": 1440,
        "description": "60: every full hour, day and night; “every two hours” is 120. Leave out no hours yourself.",
    },
    "at": {
        "type": "array",
        "items": {"type": "string"},
        "description": "Instead: clock times. From 8 to 22 is 08:00, 09:00 and so on to 22:00.",
    },
    "days": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(Weekday))},
        "description": "With clock times; leave it out for every day.",
    },
}
_TITLE: Final[JsonValue] = {
    "type": "string",
    "maxLength": 80,
    "description": "A short name for the job.",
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
_THINKING_SAYS: Final = (
    "How hard it thinks in each run. Leave it out unless your person spoke of that, like “use the thorough one” or "
    "“the cheap one will do”; hz chooses by what the job needs."
)
_THINKING: Final[JsonValue] = {
    "type": "string",
    "enum": list(get_args(Thinking)),
    "description": _THINKING_SAYS,
}
_TODAY: Final[JsonValue] = {
    "type": "boolean",
    "description": "true if they speak of Today, a widget or their start page: its latest report stands there. Then it "
    "needs no notification, unless they want one too.",
}
_QUOTED: Final = 200
"""How much of a job's words hz repeats when it says what it changed."""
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
    at: list[ClockTime] = Field(default_factory=list[ClockTime])
    days: list[Weekday] = Field(default_factory=list[Weekday])

    def when(self) -> JobWhen:
        return JobWhen(every_minutes=self.every_minutes, times=self.at, days=self.days)


class _Change(_Times):
    job_id: RequestId | None = None
    title: str | None = None
    task: str | None = None
    today: bool | None = None
    paused: bool | None = None
    thinking: Thinking | Literal["auto"] | None = None


class _Uses(_Words):
    reads: list[DataWord] = Field(default_factory=list[DataWord])
    folder: str = ""

    def access(self) -> list[MayRead | MayFolder]:
        """The entries it names."""
        return [
            *(MayRead(data=kind) for kind in dict.fromkeys(self.reads)),
            *([MayFolder(folder=self.folder)] if self.folder else []),
        ]


class _DayLimit(_Words):
    usd: Annotated[float, Field(ge=0.01, le=1000, allow_inf_nan=False)] | None = None
    no_limit: bool = False
    go_on: bool = False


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


def _difference(before: StandingJob, now: StandingJob) -> str:
    """What is different about a job, old and new, in hz's words; empty when nothing is."""

    def quoted(text: str, start: int = 0) -> str:
        said, more = text[start : start + _QUOTED].strip(), len(text) > start + _QUOTED
        return f"“{'… ' if start else ''}{unmarked(said)}{' …' if more else ''}”"

    old, new = before.job, now.job
    tasks = [" ".join(each.task.split()) for each in (old, new)]
    # From shortly before the first letter that differs, so that a line added at the end of a long task is seen too.
    at = next((n for n, (a, b) in enumerate(zip(*tasks, strict=False)) if a != b), min(map(len, tasks)))
    start = 0 if at < _QUOTED // 2 else max(tasks[0].rfind(" ", 0, at) + 1, at - _QUOTED // 2)
    lines = [
        f"- {what}: {is_now}. Before: {was}."
        for what, was, is_now in (
            ("Name", quoted(old.title), quoted(new.title)),
            ("Times", when_in_words(old.when), when_in_words(new.when)),
            ("Task", *(quoted(each, start) for each in tasks)),
            ("Thinking", *(getattr(each, "thinking", None) or "as hz chooses" for each in (old, new))),
            ("On Today", *("yes" if each.today else "no" for each in (old, new))),
            ("State", *("paused" if each.paused else "on" for each in (before, now))),
        )
        if was != is_now
    ]
    return "\n".join([f"The job {quoted(old.title)} is different now:", "", *lines]) if lines else ""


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
    ) -> None:
        """`run`: this turn is a run of a job, which may send `notice` if there is one; `rights`: what a chat read."""
        self._journal, self._session, self._kernel = JobJournal(crud), session, kernel
        self._notice, self._run, self._rights = notice, run, rights
        self._changes: dict[str, tuple[StandingJob, StandingJob]] = {}
        self._day_before: DayLimit | None = None
        self.unread = Unread()
        self.expected: frozenset[DataKind] = frozenset()
        """In a run: the kinds it is named for when it does not look at them."""
        self.not_asked: list[str] = []
        """In a run: the lines about connectors nobody asked."""
        self.report = ""
        """The answer of the turn in the model's words alone."""

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        if not self._run:
            return frozenset({"job_list", "job_change", "day_limit", "heinzel_propose", "access_ask"})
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
            "thinking": _THINKING,
        }
        access = _access(readable(self._kernel) if self._kernel is not None else None)
        change: dict[str, JsonValue] = {
            "job_id": {"type": "string", "description": "Which one; leave it out if you have only one."},
            "title": _TITLE,
            "task": _NEW_TASK,
            **_TIMES,
            "thinking": {
                "type": "string",
                "enum": [*get_args(Thinking), "auto"],
                "description": f"{_THINKING_SAYS} auto: hz chooses again.",
            },
            "today": _TODAY,
            "paused": {"type": "boolean", "description": "true: it stops for now; false: it goes on."},
        }
        return [
            _short(
                "job_list", "Your own jobs, what you may use, the time now and the kinds of data you can ask for.", {}
            ),
            _short(
                "job_change",
                "Change the words or the times of one of your own jobs. Use it for every wish about your own work, "
                "like “only from 8 to 22” or “write it shorter”. It counts at once. Name only what changes.",
                change,
            ),
            _short(
                "day_limit",
                "What all your own jobs together may use in a day; then they pause until tomorrow. Only when your "
                "person speaks of money or a limit, or lets paused jobs go on. Less counts at once; anything else is "
                "a card your person presses. To use nothing at all, pause your jobs with job_change.",
                {
                    "usd": {"type": "number", "minimum": LEAST, "description": "US dollars a day."},
                    "no_limit": {"type": "boolean", "description": "true: they may use as much as they need."},
                    "go_on": {
                        "type": "boolean",
                        "description": "true: they go on today although the limit is reached.",
                    },
                },
            ),
            _short(
                "heinzel_propose",
                "Suggest another Heinzel: a helper with a name and one job it does by itself, at its times, also when "
                "nobody is there. The person gets one card and one press; then it runs for the first time at once. "
                "Use it when they ask for a Heinzel, or for something new to happen again and again; what is about "
                "your own jobs is job_change. Don't ask back: choose what was not said, and they see it on the card. "
                "Its reports stand in its own chat, and on Today if they want that. "
                "Write every text in the language of your person's last message: English for an English one, wherever "
                "they are.",
                {"name": name, "role": role, **job, "look": _LOOK, **access, "why": _WHY},
                ["name", "role", "title", "task"],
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
        arguments = {key: value for key, value in arguments.items() if value is not None}  # models fill in all
        try:
            match name.replace(":", "_"):
                case "job_tell":
                    return self._tell(_Notice.model_validate(arguments).text)
                case "job_change":
                    return self._change(_Change.model_validate(arguments), arguments)
                case "day_limit":
                    return self._day_limit(_DayLimit.model_validate(arguments))
                case "heinzel_propose":
                    return self._propose(_Propose.model_validate(arguments))
                case "access_ask":
                    return self._ask_access(_AskAccess.model_validate(arguments))
                case _:
                    return self._listed()
        except ValidationError as exc:
            wrong = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}" for error in exc.errors()[:8]
            )
            msg = f"This does not fit: {wrong}"
            raise HeinzelError(msg) from None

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
        fields: dict[str, Any] = {name: said[name] for name in ("title", "task", "today", "thinking") if name in said}
        if change.thinking == "auto":
            fields["thinking"] = None
        if {"every_minutes", "at", "days"} & set(said):
            fields["when"] = change.when().model_dump()
        job = HeinzelJob.model_validate(before.job.model_dump() | fields)
        if self._heard_a_stranger() and (fields or change.paused is not True):
            return self._ask_change(job, change)
        job = self._journal.save(self._session, job)
        if change.paused is not None:
            self._journal.change(self._session, wanted, PAUSED if change.paused else RESUMED)
        self._changed()
        now = StandingJob(job, before.paused if change.paused is None else change.paused)
        self._changes[wanted] = (self._changes.get(wanted, (before, before))[0], now)
        stands = "is paused" if change.paused else f"runs {when_in_words(job.when)}"
        return (
            f"Done, and it counts at once: “{job.title}” {stands}. Tell your person in one line what they asked to "
            "change, and nothing else."
        )

    def _ask_change(self, job: HeinzelJob, change: _Change) -> str:
        """Store a changed job as a question, for this turn has read what a stranger may have written.

        Raises:
            HeinzelError: If the job would also be paused or started; only the person starts one now.
        """
        if change.paused is not None:
            msg = (
                "you read or heard your person's private data in this chat, so here you can pause a job by itself, but "
                "not start one again; your person starts it on your page in the app"
            )
            raise HeinzelError(msg)
        self._journal.ask(self._session, job, by="heinzel", after_reading=True)
        return (
            "Your job is not changed yet: you read your person's data in this chat, so the change stands on a card "
            "right below your answer and counts once they press its button. Say so in one short sentence, with only "
            "what they asked to change."
        )

    def _day_limit(self, day: _DayLimit) -> str:
        """Lower what the jobs may use in a day; more, no limit or going on today waits for the person's press.

        Raises:
            HeinzelError: If nothing would change.
        """
        crud, before = self._journal.crud, limit_of(self._journal.crud, self._session)
        go_on, usd = day.go_on and before.until is not None, None if day.no_limit else day.usd
        lowers = usd is not None and (before.usd is None or usd < before.usd)
        if not go_on and (before.usd is None if day.no_limit else usd in {None, before.usd}):
            msg = "Nothing would change: job_list says how the day stands"
            raise HeinzelError(msg)
        if go_on or not lowers or self._heard_a_stranger():
            asked = DayAsk(usd=usd, no_limit=day.no_limit, go_on=go_on)
            ask_day(crud, self._session, asked, after_reading=self._heard_a_stranger())
            return (
                "Nothing has changed yet: this stands on a card right below your answer and counts once your person "
                "presses its button. Say so in one short sentence."
            )
        set_limit(crud, self._session, usd)
        self._changed()
        self._day_before = self._day_before or before
        now = limit_of(crud, self._session)
        stands = "your jobs are paused until tomorrow" if now.until is not None else "your jobs run at their times"
        used = f"about {dollars(now.used_usd)} used today at list prices"
        return f"It counts at once: at most {dollars(now.usd or 0)} a day, {used}, and {stands}."

    def _limit_words(self) -> str:
        """What this turn changed about the day's limit, in hz's words; empty when nothing."""
        if (before := self._day_before) is None:
            return ""
        now = limit_of(self._journal.crud, self._session)
        was, is_now = (dollars(each.usd) if each.usd is not None else "no limit" for each in (before, now))
        return f"Its jobs may use in a day: {is_now}. Before: {was}." if was != is_now else ""

    def _heard_a_stranger(self) -> bool:
        """Whether words somebody else may have written are in this turn; an older hz in memory can't tell."""
        return self._rights is not None and bool(getattr(self._rights, "has_read", lambda: True)())

    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what hz has to say itself, whatever the answer says of it.

        In a chat: what is different about the Heinzel's jobs. In a run: what was not read. It comes first because an
        open comment in the answer hides everything behind it.
        """
        self.report = text
        said = [
            said_first(self.missing()),
            *(_difference(*c) for c in self._changes.values()),
            self._limit_words(),
        ]
        return "\n\n".join([*filter(None, said), text])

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
        return self._ask(asked, access, new.why)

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
        self._journal.ask(self._session, asked, by="heinzel", why=why, after_reading=self._heard_a_stranger())
        missing = what_is_missing(self._kernel, access) if self._kernel is not None else []
        return " ".join([_CARD, *([f"Say this too: {' '.join(missing)}"] if missing else [])])

    def _listed(self) -> str:
        now = self._journal.standing(self._session)
        said: dict[str, Any] = {
            "you_are_there_for": now.role,
            "jobs": [self._job(job) for job in now.jobs],
            "a_day": limit_of(self._journal.crud, self._session).model_dump(mode="json", exclude={"went_on"}),
            "you_may_use": now.access.model_dump(mode="json")["may"],
            "now": datetime.now().astimezone().isoformat(timespec="minutes"),
            "time_zone": zone_name(),
            "home_folder": str(Path.home()),
            "can_be_read": sorted(readable(self._kernel)) if self._kernel is not None else None,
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
