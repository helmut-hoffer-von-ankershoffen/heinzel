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
    "heinzel.modules.heinzel._artifact_tools",
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_card_words",
    "heinzel.modules.heinzel._job_day_tool",
    "heinzel.modules.heinzel._job_fields",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_reads",
    "heinzel.modules.heinzel._job_runs_on",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_sources",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_tool_words",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._job_uses",
    "heinzel.modules.heinzel._new_look",
    "heinzel.modules.heinzel._new_self",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._other_models",
    "heinzel.modules.heinzel._own_tools",
    "heinzel.modules.heinzel._place_tool",
    "heinzel.modules.heinzel._rule_tool_words",
    "heinzel.modules.heinzel._rule_wake",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._task_times",
    "heinzel.modules.heinzel._turn_mark",
    "heinzel.modules.heinzel._turn_words",
]

import contextlib
import hashlib
import json
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, get_args

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld, without_words
from heinzel.modules.heinzel._artifact_pages import Word
from heinzel.modules.heinzel._artifact_tools import ArtifactTools
from heinzel.modules.heinzel._asked_for import asks_for
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_card_words import ANEW, CARD, ONTO
from heinzel.modules.heinzel._job_day_tool import NEW_THINKING, THINKING, Day, DayTool, day_tool, named_fields
from heinzel.modules.heinzel._job_fields import ChangedMeanwhileError, different
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, NewHeinzel, Tell
from heinzel.modules.heinzel._job_notice import MAX_NOTICE, RunNotice
from heinzel.modules.heinzel._job_places import looked_up, places
from heinzel.modules.heinzel._job_reads import readable, refuse_unable
from heinzel.modules.heinzel._job_runs_on import change_as_it_runs
from heinzel.modules.heinzel._job_setup import SETUP_TOOLS, changed_setup, with_setup
from heinzel.modules.heinzel._job_sources import what_is_missing
from heinzel.modules.heinzel._job_times import next_time, zone_name
from heinzel.modules.heinzel._job_tool_words import NEW_TIMES, TIMES, OtherChange
from heinzel.modules.heinzel._job_tool_words import AskAccess as _AskAccess
from heinzel.modules.heinzel._job_tool_words import Change as _Change
from heinzel.modules.heinzel._job_tool_words import Described as _Described
from heinzel.modules.heinzel._job_tool_words import Notice as _Notice
from heinzel.modules.heinzel._job_tool_words import Propose as _Propose
from heinzel.modules.heinzel._job_tool_words import Role as _Role
from heinzel.modules.heinzel._job_unread import Unread, said_first
from heinzel.modules.heinzel._job_uses import (
    FILLED_IN,
    access_schema,
    found,
    needing_a_yes,
    only_what_is_there,
    with_more,
)
from heinzel.modules.heinzel._new_look import LOOK, look_for
from heinzel.modules.heinzel._new_self import SO_ALREADY
from heinzel.modules.heinzel._older_in_memory import refuse_until_restarted
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._other_models import MAX_ROLE, HeinzelRole, NewState
from heinzel.modules.heinzel._own_tools import OwnTools
from heinzel.modules.heinzel._place_tool import PlaceTool
from heinzel.modules.heinzel._rule_tool_words import FACT_READ, fact_schema
from heinzel.modules.heinzel._rule_wake import as_listed, rule_in
from heinzel.modules.heinzel._said_changes import (
    SAID,
    job_line,
    one_press,
    role_line,
    runs_when,
    without_repeating,
    would,
)
from heinzel.modules.heinzel._said_language import called, spoken_as
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._task_times import freed, timeless
from heinzel.modules.heinzel._turn_mark import repeated
from heinzel.modules.heinzel._turn_words import reason_of
from heinzel.modules.heinzel._with_sound import SOUND, hearable, refuse_unheard
from heinzel.services.core import _jobs_changed
from heinzel.spec._place import from_outside

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from pydantic_ai import Tool

    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._long_turn import LongTurn
    from heinzel.modules.heinzel._turn_pace import TurnPace
    from heinzel.spec._private_data import DataKind

    type NewTimes = Callable[[JobWhen], JobWhen] | None

_STATE: Final[dict[bool, NewState]] = {True: "pause", False: "resume"}
_TITLE: Final[dict[str, JsonValue]] = {
    "type": "string",
    "maxLength": 80,
    "description": "A short name for the job, in the language of its reports: they stand under it.",
}
_NEW_TITLE: Final[dict[str, JsonValue]] = {
    **_TITLE,
    "description": "A short name for the job. Its reports stand under it: another language for them is one for it too.",
}
_TASK: Final[JsonValue] = {
    "type": "string",
    "description": "What to do in each run, in your person's words: two or three short sentences, no lists or "
    "brackets. Name the sources they named, such as the family calendar. A run hears only this and the time. "
    "No time or day stands in it: hz knows when it runs. "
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
_REACHES: Final[dict[str, JsonValue]] = {"tell": _TELLS, "today": _TODAY, "with_sound": SOUND}
_OTHER_WORDS: Final = 24_000
"""How many bytes of the other Heinzels' tasks one look at the jobs holds."""
_ITS_WORDS: Final = frozenset({"title", "task", "role"})
"""What of a Heinzel goes into its every answer in words a stranger may have written; no times, no yes and no."""
_SKILL: Final[JsonValue] = {
    "type": "string",
    "description": "The skill whose steps each run goes by, by its name; then the task says in one sentence what for. "
    "Empty: none any more.",
}
_WHY: Final[JsonValue] = {"type": "string", "maxLength": 600, "description": "Why, in one sentence the person reads."}


_BY_A_PRESS: Final = (
    "Your job is not changed yet: what stands fixed for its runs counts only by your person's press, so the change "
    "stands on a card right below your answer."
)
_IN_A_CHAT: Final = frozenset(
    {"job_list", "job_change", "role_change", "day_limit", "heinzel_propose", "heinzel_change", "access_ask"}
)


def short(
    name: str, description: str, properties: "dict[str, JsonValue]", required: "list[JsonValue] | None" = None
) -> "dict[str, JsonValue]":
    schema: dict[str, JsonValue] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "schema": schema}


def job_id_for(title: str) -> str:
    """The id of a new job, the same for the same name."""
    return f"job-{hashlib.sha256(title.strip().casefold().encode()).hexdigest()[:16]}"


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
        entry: str = "",
    ) -> None:
        """`run`: this turn is a run of a job, which may send `notice` if there is one; `rights`: what a chat read.

        `stranger`: the turn's history repeats words from outside, whatever its rights know of them. `hears_all`: also
        what may repeat private data, which another chat goes without (ADR 0193). `message`: what the person has just
        written themselves, and nothing they passed on. `entry`: in a run, the job or the entry it is of.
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
        typed = lambda: bool(message) and self._may_ask()  # noqa: E731 - one line for both
        self._places = PlaceTool(
            crud, session, kernel, turn=turn, run=run, theirs=self._leads, heard=self._heard_a_stranger, words=message
        )
        self._own = OwnTools(
            crud,
            session,
            kernel,
            of=entry if run else None,
            turn=turn,
            heard=self._heard_a_stranger,
            theirs=typed,
            read=self._read,
            hears_all=hears_all,
            repeats=self.hears_a_stranger,
            words=message,
        )
        """Its own schedule (ADR 0206)."""
        self._own.rights = rights
        self._artifacts = ArtifactTools(
            crud,
            session,
            kernel=kernel,
            word=self._word,
            rights=self._rights,
            run=run,
            turn=turn,
            heard=self._heard_others,
            hears_all=hears_all,
            repeats=self.repeats_a_stranger,
        )
        """What it makes for its person (ADR 0238)."""
        self.unread = Unread()
        self.expected: frozenset[DataKind] = frozenset()
        """In a run: the kinds it is named for when it does not look at them."""
        self.still: Callable[[], None] = lambda: None
        """In a run: raises when it may not go on; asked once more before its answer stands anywhere."""
        self.not_asked: list[str] = []
        """In a run: the lines about connectors nobody asked."""
        self.report = self.begins = self.told_here = ""
        """The answer of the turn in the model's words alone, and what hz writes above it in a run that is a sample.
        `told_here`: what a run in a folder says of it because no notice went out."""
        self.instead: Callable[[], str] = str
        """In a run: why it is on another model than somebody chose for its job, said in one report."""
        self.cut = ""
        """The limit a run reached once it had written answers: a sentence instead of its report."""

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
        tell = frozenset({"job_tell"}) if self._notice is not None else frozenset[str]()
        facts = frozenset({FACT_READ}) if self._offers_facts() else frozenset[str]()
        other = tell if self._run else _IN_A_CHAT
        return self._own.names | self._artifacts.names | self._places.names | facts | other

    def _offers_facts(self) -> bool:
        from heinzel.modules.heinzel._rule_runs import switched_on  # noqa: PLC0415 - the runner uses the chat tools

        return (
            not self._run
            and self._kernel is not None
            and self._hears_all
            and getattr(self._rights, "attended", False) is True
            and not from_outside()
            and switched_on()
        )

    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        if self._run:
            text: dict[str, JsonValue] = {
                "text": {"type": "string", "maxLength": MAX_NOTICE, "description": "One or two plain sentences."}
            }
            tell = short("job_tell", "Send your person one notification; there is only one for each run.", text)
            return [*([tell] if self._notice is not None else []), *self._own.schemas(), *self._artifacts.schemas()]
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
            **TIMES,
            **_REACHES,
            "thinking": THINKING,
            "skill": _SKILL,
            **SETUP_TOOLS,
        }
        access = access_schema(self._kernel)
        change: dict[str, JsonValue] = {
            "job_id": {"type": "string", "description": "Which one; leave it out if you have only one."},
            "title": _NEW_TITLE,
            "task": _NEW_TASK,
            **NEW_TIMES,
            "thinking": NEW_THINKING,
            "skill": _SKILL,
            **SETUP_TOOLS,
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
            **NEW_TIMES,
            **_REACHES,
            "thinking": NEW_THINKING,
            "skill": _SKILL,
            **SETUP_TOOLS,
            "state": {
                "type": "string",
                "enum": list(get_args(NewState)),
                "description": "pause: it stops for now. resume: it wakes up and goes on. retire: it leaves; only if "
                "they want it gone for good.",
            },
        }
        works_by: JsonValue = {
            "type": "string",
            "maxLength": MAX_ROLE,
            "description": "All of it, in your person's words: what you keep of it, and what is new.",
        }
        return [
            short(
                "job_list",
                "Your own jobs, what you may use, the time now, the kinds of data and the places you can ask for, and "
                "the jobs of the person's other Heinzels word for word.",
                {},
            ),
            short(
                "job_change",
                "Change the words or the times of one of your own jobs. Use it for every wish about your own work, "
                "like “only from 8 to 22” or “write it shorter”. It counts at once. Name only what changes.",
                change,
            ),
            short(
                "role_change",
                "Change what you are there for: the words you work by, in every answer here and in every run of your "
                "jobs. Use it when your person tells you how to be from now on, like “always answer in German”, "
                "“be shorter” or “look after my garden too”; not for a wish about this one answer, nor for a fact to "
                "remember or a wish for all Heinzels: note_write. About one job: job_change. It counts at once.",
                {"role": works_by, "why": _WHY},
                ["role"],
            ),
            day_tool(),
            *([fact_schema()] if self._offers_facts() else []),
            short(
                "heinzel_propose",
                "Suggest another Heinzel, not a sub-Heinzel (that is the tool helper): it has a name and one job it "
                "does by itself, at its times, also when "
                "nobody is there. The person gets one card and one press; then it runs for the first time at once. "
                "Use it when they ask for a Heinzel; what you yourself shall do at times is wake_me, and "
                "what is about your own jobs job_change. Don't ask back: choose what was not said, and they see it on "
                "the card. "
                "Its reports stand in its own chat, and on Today if they want that. "
                "Write every text in the language of your person's last message: English for an English one, wherever "
                "they are. If they want its reports in another one, the task says so.",
                {"name": name, "role": role, **job, "look": LOOK, **access, "why": _WHY},
                ["name", "role", "title", "task"],
            ),
            short(
                "heinzel_change",
                "Change one of the person's other Heinzels that exists already. Use it for every wish that names one "
                "or means one, like “Anton should only come every two hours, and never at night”, “pause Helga” or "
                "“I don't need Anton any more”; never suggest a new Heinzel for that. It stands on a card here, and "
                "one press changes that one. Name only what changes. What it may read is asked in its own chat.",
                other,
                ["name"],
            ),
            short(
                "access_ask",
                "Ask your person to let you read one more kind of their data, or use the tools of one more place, by "
                "yourself, in the runs of your jobs.",
                {**access, "why": _WHY},
            ),
            *self._own.schemas(),
            *self._artifacts.schemas(),
            *self._places.schemas(),
        ]

    def tools(self, call: "Callable[[str, dict[str, JsonValue]], str]") -> "list[Tool[Any]]":
        """These tools under their own names, each through `call`, which records it and then asks `dispatch`."""
        from pydantic_ai import Tool  # noqa: PLC0415 - only a turn needs the engine

        def one(name: str) -> "Callable[..., str]":
            def called(**arguments: JsonValue) -> str:
                return call(name, arguments)

            return called

        # Every word here is hz's own; what a plugin or a server says of its tools goes into the talk, marked as theirs.
        # The list changes nothing, so it may be read beside other looks; every other one runs alone.
        return [
            Tool.from_schema(
                one(each.name), each.name, each.description, dict(each.takes), sequential=each.name != "job_list"
            )
            for each in map(_Described.model_validate, self.schemas())
        ]

    def _name(self) -> str:
        """What the person calls this Heinzel, for hz's line in this chat; it never stops a change."""
        return called(self._journal.crud, self._session, self._message, by_name=("", "name") not in self._hidden)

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
        self.still()  # a run its person has stopped meanwhile tells nothing and sets itself nothing
        if name[-4:] not in {"tell", "list", "read"}:  # what changes nothing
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
        if name == FACT_READ:
            blocked = self._read_data() or self._heard_others()
            return self._own.read_fact(arguments, block_tool_args=blocked)
        return self._own.with_rule_tried(self._as_job, name, arguments)

    def _as_job(self, name: str, arguments: "dict[str, JsonValue]") -> str:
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
                its = next((each for each in (self._own, self._artifacts, self._places) if each.knows(name)), None)
                return its.dispatch(name, arguments) if its is not None else self._listed()

    def _put_on_a_card(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        if name == "heinzel_propose":
            return self._propose(_Propose.model_validate(arguments))
        if name == "heinzel_change":
            return self._change_other(OtherChange.model_validate(arguments), arguments)
        return self._ask_access(_AskAccess.model_validate(arguments))

    def _tell(self, text: str) -> str:
        if self._notice is None:
            msg = "This job sends no notifications"
            raise HeinzelError(msg)
        return self._notice.send(f"{self.begins} {text}".strip())

    def _change(self, change: _Change, said: "Mapping[str, JsonValue]") -> str:
        jobs = {each.job.job_id: each for each in self._journal.standing(self._session).jobs}
        wanted = change.job_id or (next(iter(jobs)) if len(jobs) == 1 else "")
        if wanted not in jobs:
            msg = "You have no such job; heinzel_read names yours"
            raise HeinzelError(msg)
        before = jobs[wanted]
        fields = with_setup(before.job, named_fields(said))
        if {*TIMES, "one_day"} & set(said):
            fields["when"] = change.when(before.job.when).model_dump()
        fields = freed(before.job, fields)
        refuse_unheard(before.job, fields)
        job = HeinzelJob.model_validate(before.job.model_dump() | fields)
        heard = self._heard_a_stranger()
        if job.setup != before.job.setup:  # these count by a press alone, whoever asked for them
            return self._ask_change(before.job, job, change, heard=heard)
        if heard and before.paused and change.until is not None:  # else a stranger could have it start again soon
            return self._ask_change(before.job, job, change)
        theirs = heard and change.paused is None and self._may_ask() and asks_for(self._message, before.job, job)
        if heard and not theirs and (fields or change.paused is not True):
            return self._ask_change(before.job, job, change)
        why = "" if heard else change.why
        author = Author("heinzel", why, self._turn, after_reading=heard and not theirs)
        saw = self._saw.get(wanted, before.job)
        self._called, self._alone = self._name(), len(jobs) == 1  # before it is saved: after it, nothing may fail
        with self._refused_in_words_it_may_hear(wanted):
            before, now = self._journal.update(
                self._session, wanted, fields, author, paused=change.paused, until=change.until, saw=saw
            )
        self._saw[wanted], same = now.job, now == before
        now = without_words(now, self._hidden - {(wanted, f) for f in fields})
        self._changed()
        first = self._changes.get(wanted, (without_words(before, self._hidden),))[0]
        where = (self._kernel, self._journal.crud, self._session)
        self._changes[wanted] = change_as_it_runs(*where, self._called, first, now)
        if line := job_line(self._called, *self._changes[wanted], only=self._alone):
            return f"Done, and it counts at once. {line} {SAID}"
        return SO_ALREADY if same else f"Done: “{now.job.title}” is again as it was before this answer. Say so."

    @contextlib.contextmanager
    def _refused_in_words_it_may_hear(self, job: str) -> Generator[None]:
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

    def _ask_change(self, before: HeinzelJob, job: HeinzelJob, change: _Change, *, heard: bool = True) -> str:
        """Store a changed job as a question: this turn has `heard` what a stranger may have written, or it has to."""
        if change.paused is not None:
            wish = OtherChange(name=self._name(), job=before.job_id, state=_STATE[change.paused], until=change.until)
            return self._card(wish, different(before, job), None, itself=True)
        self._journal.ask(self._session, job, by="heinzel", why=change.why, after_reading=heard)
        runs = runs_when(job.when)
        said = f"{runs[:1].upper()}{runs[1:]}" if job.when != before.when else ""
        if not heard:
            return f"{_BY_A_PRESS} {one_press(said or 'That would count from the next run on')} {ANEW}"
        return f"{self._waits('Your job is', said)} It would run {runs}. {ANEW}"

    def _change_other(self, change: OtherChange, said: "Mapping[str, JsonValue]") -> str:
        fields = named_fields(said)
        return self._card(change, fields, change.when if {*TIMES, "one_day"} & set(said) else None)

    def _card(self, change: OtherChange, fields: "dict[str, Any]", times: "NewTimes", *, itself: bool = False) -> str:
        """A change of another one, or a start of its own job (`itself`), on a card in this chat."""
        others = Others(self._journal, self._session, hears_all=self._hears_all)
        ask = others.propose(
            change.name,
            change.job,
            fields,
            times,
            change.state,
            until=change.until,
            after_reading=self._heard_a_stranger(),
            itself=itself,
        )
        if (other := ask.other) is None:  # a question about another one always says about whom
            return CARD
        # Its title and its own way to write its name may be a stranger's words, so this chat hears only its own.
        stands = f" The job would run {runs_when(other.job.when)}. {ONTO}" if other.job else ""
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
        author, self._called = Author("heinzel", change.why, self._turn), self._name()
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

    def repeats_a_stranger(self) -> None:
        """Count it, and write it down: whoever hears this answer later hears those words too."""
        self.hears_a_stranger()
        repeated(self._rights, self._journal.crud.repository, self._session, self._turn)

    def _may_ask(self) -> bool:
        """Whether the person's own message can still open what waits: not once this turn itself has read something."""
        read = getattr(self._rights, "reads_now", lambda: self._rights is not None)  # an older hz can't tell
        return self._reads_now is False and read() is False

    def _leads(self) -> bool:
        """Whether the person's own message, typed here, still leads this turn: then it may name a place of theirs."""
        return bool(self._message) and self._may_ask()

    def _heard_a_stranger(self) -> bool:
        """Whether what this turn changes waits for its person."""
        return self._heard_others()

    def _heard_others(self) -> bool:
        """Whether words somebody else may have written are in this turn; an older hz in memory can't tell."""
        heard = self._rights is not None and bool(getattr(self._rights, "heard_a_stranger", lambda: True)())
        words = self._read_data() and bool(getattr(self._rights, "has_read_words", lambda: True)())
        return self._stranger or heard or words or bool(self.unread.read())

    def _word(self) -> Word:
        """What the person typed in this turn, if they did, and whose words are in it beside theirs."""
        there = self._rights is not None and bool(getattr(self._rights, "attended", False))
        return Word(self._message if there else "", not there or self._heard_a_stranger(), self._read_data())

    def _read_data(self) -> bool:
        return self._rights is not None and bool(getattr(self._rights, "has_read", lambda: True)())

    def ended(self, ended: "LongTurn", pace: "TurnPace") -> dict[str, Any]:
        """How the turn ended; a run that wrote answers up to its limit did its work, and the next one goes on."""
        if not self._run or not self.unread.wrote or ended.ending not in {"requests", "calls", "time"}:
            return self._own.came_to(ended.said())
        self.cut = f"The run ended here, for {reason_of(ended.ending, pace)}."
        return {"status": "completed"}

    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what hz has to say itself, whatever the answer says of it.

        In a chat: what is different about the Heinzel and its jobs. In a run: what was not read. It comes first
        because an open comment in the answer hides everything behind it.

        Raises:
            HeinzelError: If this is a run, and the person took back what it may use or stopped its job meanwhile.
        """
        self.still()
        self.report = text = self.cut or text
        who = spoken_as(self._called, self._message)  # by now the answer may tell the language
        role = role_line(who, *self._roles) if self._roles is not None else ""
        jobs = (job_line(who, *change, only=self._alone) for change in self._changes.values())
        said = [*filter(None, [role, *jobs, self._day.said(self._message)])]
        text = without_repeating(text) if said else text
        self.begins = self._own.carried_out(self.begins, text)
        return "\n\n".join(
            filter(None, [said_first(self.missing()), self.unread.waiting(), self.instead(), self.begins, *said, text])
        )

    def reported(self) -> str:
        """The report of a run as it is kept: before the model's words, what waits for the person's press."""
        return "\n\n".join(filter(None, [self.unread.waiting(), self.instead(), self.report]))

    def missing(self) -> list[str]:
        """What a run did not read, in hz's own words."""
        return [*self.unread.before_report(self.expected), *self.not_asked]

    def _changed(self) -> None:
        """Tell the background service that a job is another one now."""
        if self._kernel is not None:
            _jobs_changed.tell(self._kernel.settings.state_dir)

    def _propose(self, new: _Propose) -> str:
        when = new.when()
        if not when.times and when.every_minutes is None and rule_in(when) is None:
            msg = "Say when it runs: every_minutes, at or rule"
            raise HeinzelError(msg)
        job = HeinzelJob(
            job_id=job_id_for(new.title),
            title=new.title,
            task=new.task,
            when=when,
            tell=new.tell,
            today=new.today,
            with_sound=new.with_sound,
            thinking=new.thinking,
            skill=new.skill or None,
            setup=changed_setup(None, new.fixed, new.ask_first),
        )
        new = needing_a_yes(new, self._kernel, self._journal, self._session, f"{new.role} {new.title} {new.task}")
        job, access = timeless(hearable(job)), Access(may=new.access())
        look = look_for(new.name, new.look)
        asked = NewHeinzel(name=new.name, role=new.role, appearance=look, jobs=[job], access=access)
        holds = f"The card says: {new.name}, “{job.title}” runs {runs_when(when)}. {ANEW}"
        return f"{self._ask(asked, access, new.why, new.needs())} {holds}"

    def _ask_access(self, more: _AskAccess) -> str:
        more = needing_a_yes(more, self._kernel, self._journal, self._session)
        access = with_more(self._journal.access(self._session), more.access())
        return self._ask(access, access, more.why, more.needs())

    def _ask(self, asked: Access | NewHeinzel, access: Access, why: str, needs: "Mapping[str, Sequence[str]]") -> str:
        """Store the question, if a run could use this `access` here, with the tools it `needs` at each place.

        Raises:
            HeinzelError: If it could not, or hz can't tell.
        """
        if access.may:
            if self._kernel is None:
                msg = "hz can't tell here what a Heinzel could use by itself; leave that out"
                raise HeinzelError(msg)
            has = self._journal.access(self._session) if isinstance(asked, Access) else Access()
            access = looked_up(self._kernel, access, has)
            refuse_unable(self._kernel, access)
            only_what_is_there(access, needs)
            asked = access if isinstance(asked, Access) else asked.model_copy(update={"access": access})
        name = asked.name.casefold() if isinstance(asked, NewHeinzel) else ""
        heard, instead = self._heard_a_stranger(), self._cards.get(name, "")
        private = getattr(self, "holds_something_private", lambda: True)() is not False
        ask = self._journal.ask(
            self._session, asked, by="heinzel", why=why, after_reading=heard, instead=instead, private=private
        )
        if name:
            self._cards[name] = ask.ask_id
        missing = what_is_missing(self._kernel, access) if self._kernel is not None else []
        return " ".join([CARD, *([f"Say this too: {' '.join(missing)}"] if missing else [])]) + found(access)

    def _listed(self) -> str:
        now = self._journal.standing(self._session)
        self._saw, self._saw_role = {each.job.job_id: each.job for each in now.jobs}, now.role
        said: dict[str, Any] = {
            "you_are_there_for": LEFT_OUT if ("", "role") in self._hidden else now.role,
            "jobs": [self._job(without_words(job, self._hidden)) for job in now.jobs],
            "a_day": self._day.stands(),
            "you_may_use": now.access.model_dump(mode="json", exclude={"may": {"__all__": FILLED_IN}})["may"],
            "now": datetime.now().astimezone().isoformat(timespec="minutes"),
            "time_zone": zone_name(),
            "home_folder": str(Path.home()),
            "can_be_read": sorted(readable(self._kernel)) if self._kernel is not None else None,
            "places": [each.model_dump() for each in places(self._kernel)] if self._kernel is not None else None,
            "other_heinzels": Others(self._journal, self._session, hears_all=self._hears_all).as_heard(
                words=_OTHER_WORDS
            ),
        }
        return json.dumps(said, ensure_ascii=False)

    def _job(self, job: StandingJob) -> dict[str, Any]:
        last = next(iter(self._journal.runs(self._session, job.job.job_id)), None)
        due = next_time(job.job.when, datetime.now(UTC)) if not job.paused else None
        return {
            **as_listed(self._kernel, self._journal.crud, self._session, job, "" if self._hears_all else LEFT_OUT),
            "state": "paused" if job.paused else "on",
            "next_run": due.astimezone().isoformat(timespec="minutes") if due is not None else None,
            "last_run": last.model_dump(mode="json", include={"outcome", "meant_for", "reason"}) if last else None,
        }
