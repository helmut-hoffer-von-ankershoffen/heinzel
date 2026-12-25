"""What a Heinzel can do about jobs in a turn: see its own, change one, suggest another Heinzel, tell (ADR 0194).

In a chat its person watches it changes the words and times of its own jobs at once. Another Heinzel, and anything it
may use, is a stored question: only the person's press on its card is a yes. A run nobody watches has none of this; it
may only send its one notification.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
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
from heinzel.modules.heinzel._job_records import PAUSED, RESUMED
from heinzel.modules.heinzel._job_times import next_time, when_in_words, zone_name
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId
from heinzel.services.core import _jobs_changed
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping

_HATS: Final = ("red", "rust", "ochre", "green", "teal", "blue", "purple", "slate")
_SHIRTS: Final = ("green", "blue", "purple", "red-brown", "ochre", "teal", "slate", "rose")
_CARD: Final = (
    "It stands on a card in this chat. Nothing of it happens before the person presses the button there; words in the "
    "chat are no yes. Say in one short sentence that the card is there, and name what you chose yourself, like the "
    "name or the time."
)
_TIMES: Final[dict[str, JsonValue]] = {
    "every_minutes": {
        "type": "integer",
        "minimum": 5,
        "maximum": 1440,
        "description": "60: every full hour, day and night.",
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
_TITLE: Final[JsonValue] = {"type": "string", "maxLength": 80, "description": "A short name for the job."}
_TASK: Final[JsonValue] = {
    "type": "string",
    "description": "What to do in each run, in plain words to the Heinzel. A run hears only this and the time.",
}
_TELLS: Final[JsonValue] = {
    "type": "string",
    "enum": list(get_args(Tell)),
    "description": "When it sends a notification. With every-time its text is the notification.",
}
_ACCESS: Final[dict[str, JsonValue]] = {
    "reads": {
        "type": "array",
        "items": {"type": "string", "enum": list(get_args(DataWord))},
        "description": "Kinds of the person's data it must read by itself. Leave it out if it needs none.",
    },
    "folder": {"type": "string", "description": "Or one folder it works in by itself, as a full path."},
}
_WHY: Final[JsonValue] = {"type": "string", "maxLength": 600, "description": "Why, in one sentence the person reads."}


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
    paused: bool | None = None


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


def look_for(name: str, said: "Mapping[str, JsonValue]") -> HeinzelAppearance:
    """A look for a new Heinzel: what was said, and colours picked by its name for the rest."""
    number = int(hashlib.sha256(name.casefold().encode()).hexdigest()[:8], 16)
    picked: dict[str, JsonValue] = {
        "hat": _HATS[number % len(_HATS)],
        "shirt": _SHIRTS[number // len(_HATS) % len(_SHIRTS)],
    }
    return HeinzelAppearance.model_validate(picked | dict(said))


def job_id_for(title: str) -> str:
    """The id of a new job, the same for the same name."""
    return f"job-{hashlib.sha256(title.strip().casefold().encode()).hexdigest()[:16]}"


class JobTools:
    """The tools of one turn: a chat the person watches, or a run of a job."""

    def __init__(
        self,
        crud: SessionCrud,
        session: str,
        kernel: Kernel | None,
        notice: RunNotice | None = None,
        *,
        run: bool = False,
    ) -> None:
        """`run`: this turn is a run of a job, which may send `notice` if there is one."""
        self._journal, self._session, self._kernel = JobJournal(crud), session, kernel
        self._notice, self._run = notice, run

    @property
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        if not self._run:
            return frozenset({"job:list", "job:change", "heinzel:propose", "access:ask"})
        return frozenset({"job:tell"}) if self._notice is not None else frozenset()

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        if self._run:
            text: dict[str, JsonValue] = {
                "text": {"type": "string", "maxLength": MAX_NOTICE, "description": "One or two plain sentences."}
            }
            tell = _short("job:tell", "Send your person one notification; there is only one for each run.", text)
            return [tell] if self._notice is not None else []
        name: JsonValue = {"type": "string", "description": "Its name; choose a short first name if nobody said one."}
        role: JsonValue = {"type": "string", "maxLength": 600, "description": "What it is there for, in a sentence."}
        look: JsonValue = {"type": "object", "description": "Leave it out unless the person said how it looks."}
        new = {"name": name, "role": role, "title": _TITLE, "task": _TASK, **_TIMES, "tell": _TELLS, "look": look}
        change: dict[str, JsonValue] = {
            "job_id": {"type": "string", "description": "Which one; leave it out if you have only one."},
            "title": _TITLE,
            "task": _TASK,
            **_TIMES,
            "paused": {"type": "boolean", "description": "true: it stops for now; false: it goes on."},
        }
        return [
            _short(
                "job:list", "Your own jobs, what you may use, the time now and the kinds of data you can ask for.", {}
            ),
            _short(
                "job:change",
                "Change the words or the times of one of your own jobs, as your person just said. It counts at once. "
                "Name only what changes.",
                change,
            ),
            _short(
                "heinzel:propose",
                "Suggest another Heinzel: a helper with a name and one job it does by itself, at its times, also when "
                "nobody is there. The person gets one card and one press; then it runs for the first time at once. "
                "Use it when they ask for a Heinzel, or for something to happen again and again. Don't ask back: "
                "choose what was not said, and the person sees it on the card.",
                {**new, **_ACCESS, "why": _WHY},
                ["name", "role", "title", "task"],
            ),
            _short(
                "access:ask",
                "Ask your person to let you read one more kind of their data by yourself, or work in a folder, in the "
                "runs of your jobs.",
                {**_ACCESS, "why": _WHY},
            ),
        ]

    def dispatch(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        """Do what one of `names` says.

        Raises:
            HeinzelError: If the turn has no such tool, or it was refused; the text is for the model.
        """
        if name not in self.names:
            msg = "This turn has no such tool"
            raise HeinzelError(msg)
        arguments = {key: value for key, value in arguments.items() if value is not None}  # models fill in all
        try:
            match name:
                case "job:tell":
                    return self._tell(_Notice.model_validate(arguments).text)
                case "job:change":
                    return self._change(_Change.model_validate(arguments), arguments)
                case "heinzel:propose":
                    return self._propose(_Propose.model_validate(arguments))
                case "access:ask":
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
        jobs = {each.job.job_id: each.job for each in self._journal.standing(self._session).jobs}
        wanted = change.job_id or (next(iter(jobs)) if len(jobs) == 1 else "")
        if wanted not in jobs:
            msg = "You have no such job; job:list names yours"
            raise HeinzelError(msg)
        fields: dict[str, Any] = {name: said[name] for name in ("title", "task") if name in said}
        if {"every_minutes", "at", "days"} & set(said):
            fields["when"] = change.when().model_dump()
        job = self._journal.save(self._session, HeinzelJob.model_validate(jobs[wanted].model_dump() | fields))
        if change.paused is not None:
            self._journal.change(self._session, wanted, PAUSED if change.paused else RESUMED)
        self._changed()
        stands = "is paused" if change.paused else f"runs {when_in_words(job.when)}"
        return (
            f"Done, and it counts at once. Tell your person in one line what is different now: “{job.title}” {stands}."
        )

    def _changed(self) -> None:
        """Tell the background service that a job is another one now."""
        if self._kernel is not None:
            _jobs_changed.tell(self._kernel.settings.state_dir)

    def _propose(self, new: _Propose) -> str:
        when = new.when()
        if not when.times and when.every_minutes is None:
            msg = "Say when it runs: every_minutes, or at"
            raise HeinzelError(msg)
        job = HeinzelJob(job_id=job_id_for(new.title), title=new.title, task=new.task, when=when, tell=new.tell)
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
        self._journal.ask(self._session, asked, by="heinzel", why=why)
        return _CARD

    def _listed(self) -> str:
        now = self._journal.standing(self._session)
        said: dict[str, Any] = {
            "you_are_there_for": now.role,
            "jobs": [self._job(job) for job in now.jobs],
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
