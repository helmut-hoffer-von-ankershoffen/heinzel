"""The skills in a chat and in a run of a job, beside the tools those have already (ADR 0237).

In a chat what the person has just asked for counts at once, and hz says it above the answer. With a stranger's words
in the turn, and in a run, which nobody watches, it is a card. A skill that was brought in from elsewhere is good
advice and no more: its words are a stranger's in this turn and in all that hear its answer (ADR 0193), and in the
answer that opens it nothing counts at once but a change of this very skill.

From 0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answered_in",
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._crew_named",
    "heinzel.modules.heinzel._crew_undo",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._make_tools",
    "heinzel.modules.heinzel._named_wish",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._skill_ask",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._thing_models",
    "heinzel.modules.heinzel._undo_names",
    "heinzel.modules.heinzel._workspace_known",
]

import contextlib
import json
import logging
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._answered_in import answered
from heinzel.modules.heinzel._artifact_pages import Word
from heinzel.modules.heinzel._crew_named import own_job, plain
from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._crew_undo import (
    LATELY,
    TAKEN,
    Lasts,
)
from heinzel.modules.heinzel._data_journal import note_stranger
from heinzel.modules.heinzel._make_tools import its_owners
from heinzel.modules.heinzel._named_wish import UNSURE, Meant, names_the_wish
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_tools import RunNoteTools, or_none
from heinzel.modules.heinzel._run_files import NAME as OWN_FILE
from heinzel.modules.heinzel._run_files import RunFiles
from heinzel.modules.heinzel._said_changes import SAID, SAID_FOR_GOOD, one_press, without_repeating
from heinzel.modules.heinzel._said_language import language_of
from heinzel.modules.heinzel._skill_ask import ask_for_skill, open_skill_asks
from heinzel.modules.heinzel._skill_back import Did, SkillButtons, back, note
from heinzel.modules.heinzel._skill_kit import OPEN, RETIRE, WRITE, SkillKit, Turn, Wanted, schemas, wants
from heinzel.modules.heinzel._skill_learn import BY_ITSELF, Ideas
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._thing_models import switched_on as files_on
from heinzel.modules.heinzel._undo_names import naming
from heinzel.modules.heinzel._workspace_known import NOT_TOLD, all_told
from heinzel.modules.heinzel._workspace_known import TOOL as WORKSPACES
from heinzel.modules.heinzel._workspace_known import tool as workspace_tool
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._skill_declarations import Skills

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from heinzel import Kernel
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._job_models import JobRun
    from heinzel.modules.heinzel._long_turn import LongTurn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_models import SkillAsk, Went
    from heinzel.modules.heinzel._skill_shelf import Known
    from heinzel.modules.heinzel._turn_pace import TurnPace

logger = logging.getLogger(__name__)

ALL: Final = frozenset({OPEN, WRITE, RETIRE})
_IN_A_RUN: Final = frozenset({OPEN, WRITE})
_MARK: Final = "skill"
"""Where a stranger's words came from, in the record of the turn."""
_NAME_ONE: Final = frozenset({"heinzel_change", "heinzel_make", "wake_me"})
"""The tools that can say by which skill something is done at its times."""


def names_none(words: str) -> bool:
    """Whether an “undo” names nothing, or only that it is about a skill."""
    return not naming(words) - {"skill", "skills", "den"}


def kit_of(kernel: "Kernel", turn: Turn) -> SkillKit:
    """The skills of this hz for one turn."""
    return SkillKit(SkillShelf(kernel), turn, kernel.resolve(Skills) if kernel.provides(Skills) else None)


def skills_line(kernel: "Kernel | None", session: str) -> str | None:
    """The list of the skills, as the talk of this Heinzel hears it before everything that was said."""
    if kernel is None:
        return None
    turn = Turn(session, NoteBy, lambda _: False, lambda _: "")
    return or_none(lambda: kit_of(kernel, turn).line())


def real_name(kernel: "Kernel", session: str, skill: str) -> str:
    """What a skill that somebody named is really called.

    Raises:
        HeinzelError: If there is none for this Heinzel.
    """
    turn = Turn(session, NoteBy, lambda _: False, lambda _: "")
    return str(with_real_skills(kit_of(kernel, turn), {"skill": skill})["skill"])


def run_ended(kernel: "Kernel", run: "JobRun") -> None:
    """Keep how a run went for the skills it used; no run may fail on it."""
    went: Went = "well" if run.outcome == "done" else "wrong" if run.limit is None else "unknown"
    try:
        SkillShelf(kernel).ended(run.run_id, went, run.reason)
    except Exception as exc:  # noqa: BLE001 - the run is over, and the log says why this is missing
        log_event(logger, "heinzel.skills.not.there", level=logging.WARNING, error=broke(exc))


def _note(crud: "SessionCrud", session: str, turn: str | None, rights: "TurnDataRights | None") -> None:
    """Keep that the turn hears a skill somebody else wrote: its answer may repeat it, and so may all that follows."""
    if rights is not None:
        rights.note_stranger(_MARK)
    elif turn:
        note_stranger(crud.repository, session, turn, _MARK)


_UNDO_HERE: Final = (
    "But your person wrote this at another computer, where they can't press it: say that Undo is where you live."
)


class SkillTools(CrewTools):
    """The tools of a chat, with the three for skills."""

    _elsewhere = False
    """Whether its person wrote at another computer: what would stay waits for their press here (ADR 0243)."""
    _names_it = False
    """Whether the message typed here names itself what is being done now (`_named_wish.py`)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - what `CrewTools` takes
        """No skill is open yet."""
        super().__init__(*args, **kwargs)
        self._from_elsewhere = set[str]()
        """The skills this answer opened that somebody else wrote, by their id."""
        self._was_clean = False
        """Whether nobody else's words were in the turn before the first of them."""

    @override
    def written_elsewhere(self) -> None:
        """No commands, and nothing that stays counts at once: it is a card, whose yes is pressed here."""
        super().written_elsewhere()
        self._elsewhere = True
        self.says += NOT_TOLD

    @property
    def _maybe_from_there(self) -> bool:
        """Whether this may be the wish of words from another computer: those answered now, or those in the talk."""
        return self._elsewhere or (self.from_elsewhere and not self._names_it)

    @override
    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Do what one of `names` says."""
        tool = name.replace(":", "_")
        self._names_it = self.from_elsewhere and names_the_wish(
            self._message, tool, arguments, self._meant(tool, arguments)
        )
        try:
            return super().dispatch(name, arguments)
        finally:
            self._names_it = False

    # What a wish is about, as it stands there -------------------------------------------------------------------------

    def _meant(self, tool: str, wish: "Mapping[str, JsonValue]") -> Meant:
        """Whether it was there when this answer began; what hz can't tell is a card."""
        with contextlib.suppress(HeinzelError, OSError):
            match tool:
                case "heinzel_make" | "heinzel_propose":
                    return self._meant_heinzels(wish)
                case "heinzel_change":
                    return self._meant_job(wish, _text(wish, "name"), _text(wish, "job"))
                case "job_change":
                    return self._meant_job(wish, "", _text(wish, "job_id"))
                case "wake_me":
                    return self._meant_waking(wish)
                case _ if tool in {WRITE, RETIRE} and self._skills is not None:
                    return self._skills.meant(_text(wish, "name"), _text(wish, "new_name"))
                case _:
                    pass
        return UNSURE

    def _meant_heinzels(self, wish: "Mapping[str, JsonValue]") -> Meant:
        many = wish.get("heinzels", [dict(wish)])
        names = (
            {plain(_text(each, "name")) for each in many if isinstance(each, dict)} if isinstance(many, list) else ()
        )
        made = {session for session, told in self._did.items() if told.before is None}
        others = self._crew.others
        there = {plain(each.name) for each in [*others.living(), others.one(self._session)] if each is not None}
        there -= {plain(self._crew.stand(session).profile.name) for session in made}
        # One that this answer has renamed or retired was there when it began.
        there |= {plain(told.before.profile.name) for told in self._did.values() if told.before is not None}
        return UNSURE if there.intersection(names) else Meant("new", len(made))

    def _meant_job(self, wish: "Mapping[str, JsonValue]", name: str, job: str) -> Meant:
        """The job of one Heinzel: “your job” is only surely the one that is meant when there is no other."""
        session = self._session if self._is_itself(name) else self._crew.others.named(name, job).session
        now, told = self._crew.stand(session), self._did.get(session)
        made = set(now.jobs) - set(told.before.jobs) if told is not None and told.before is not None else set[str]()
        if wish.get("job_is") == "new":
            return Meant("new", len(made))
        return _one_of(set(now.jobs), made, own_job(now, job))

    def _meant_waking(self, wish: "Mapping[str, JsonValue]") -> Meant:
        made = self._own.added
        if wish.get("do") == "add":
            return Meant("new", len(made))
        going = self._own.going()
        return _one_of(set(going), made, _text(wish, "entry") or (going[0] if len(going) == 1 else ""))

    @override
    def _was_written_elsewhere(self) -> bool:
        return self._elsewhere

    @cached_property
    def _skills(self) -> SkillKit | None:
        if (kernel := self._kernel) is None:
            return None
        turn = Turn(
            self._session,
            by=lambda: NoteBy(heinzel=self._session, name=str(self._name()), turn=self._turn or ""),
            at_once=self._counts_now,
            ask=self._asks,
            language=lambda: language_of(self._name()),
            opened=self._opened,
            hands=self._hands is not None,
            turn=self._turn or "",
            says=SAID_FOR_GOOD,
            says_undo=SAID,
            ideas=self._ideas,
            wrote=self._wrote,
            by_itself=self._by_itself,
            cards=self._on_cards,
        )
        return or_none(lambda: kit_of(kernel, turn))

    @cached_property
    def _ideas(self) -> Ideas:
        heard = str(getattr(self._things, "about", ""))
        return Ideas(self._journal.crud, self._session, message=self._message, heard=heard, called=self._name())

    def _wrote(self, one: Did, how: str) -> bool:
        """Keep what counted at once, for the button below this answer; no button without a turn or for an undo."""
        if not self._turn:
            return False
        note(self._journal.crud, self._session, self._turn, one, how=how, language=language_of(self._name()))
        return one.did != "undone"

    def _by_itself(self, says: str) -> None:
        with self._journal.crud.repository.control_writer(self._session) as writer:
            writer.append(BY_ITSELF, turn=self._turn, data={"says": says})

    def _on_cards(self) -> list[str]:
        crud = self._journal.crud
        return or_none(lambda: [each.skill.name for each in open_skill_asks(crud, self._session) if each.skill]) or []

    def _opened(self, skill: str) -> None:
        if not self._from_elsewhere:
            self._was_clean = not super()._heard_a_stranger()
        self._from_elsewhere.add(skill)
        _note(self._journal.crud, self._session, self._turn, self._rights)

    def _counts_now(self, known: "Known | None") -> bool:
        """Whether the person asked for this here, with nobody else's words in the turn but those of this very skill."""
        if self._maybe_from_there or not self._message.strip():
            return False
        if not self._from_elsewhere:
            return not super()._heard_a_stranger()
        only = known is not None and self._from_elsewhere == {known.id} and self._was_clean
        return only and not self._heard_more()

    def _heard_more(self) -> bool:
        """Whether something else than that skill came into the turn after it."""
        rights = self._rights
        where = getattr(rights, "strangers", lambda: {"not known"})() if rights is not None else {_MARK}
        return self._stranger or self._read_data() or bool(self.unread.read()) or bool(set(where) - {_MARK})

    @override
    def _heard_a_stranger(self) -> bool:
        return super()._heard_a_stranger() or self._maybe_from_there

    @override
    def _heard_others(self) -> bool:
        return super()._heard_others() or bool(getattr(self, "_from_elsewhere", None))

    @override
    def _may_ask(self) -> bool:
        return not self._steered() and not self._maybe_from_there

    @override
    def _leads(self) -> bool:
        """Also with words from another computer in the talk: a place has no card, so the message must name it."""
        return bool(self._message) and not self._elsewhere and not self._steered()

    @override
    def _steered(self) -> bool:
        return not super()._may_ask() or bool(getattr(self, "_from_elsewhere", None))

    @override
    def _typed_here(self) -> str:
        return super()._typed_here() if not self._maybe_from_there else ""

    @override
    def _typed(self) -> bool:
        return super()._typed() and not self._elsewhere  # whoever asks for the answer may sit here, its writer does not

    @override
    def _word(self) -> Word:
        return super()._word() if not self._elsewhere else Word()

    @override
    def _own_word(self) -> bool:
        return super()._own_word() and not self._maybe_from_there

    @override
    def _read(self) -> str:
        return super()._read() if self._heard_others() else "what your person wrote at another computer"

    @override
    def _offer_undo(self, words: str) -> str:
        said = super()._offer_undo(words)
        return said if not self._elsewhere else f"{said} {_UNDO_HERE}"

    def _asks(self, wanted: Wanted) -> str:
        """Put it on a card, and say so to the model."""
        heard = self._heard_a_stranger()
        _on_a_card(self._journal.crud, self._session, self._turn, wanted, heard=heard)
        because = (
            f"you read or heard {self._read()} in this chat"
            if heard
            else wanted.because or "your person did not just ask for it"
        )
        would = one_press(_would(wanted.ask))
        return f"Not done yet: {because}, so it stands on a card right below your answer. {would}"

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (ALL if self._skills is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(self._its_schemas() if self._skills is not None else [])]

    def _its_schemas(self) -> list[dict[str, JsonValue]]:
        return schemas(by_itself=or_none(self._ideas.learns) == "on")

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if self._skills is None:
            return super()._do(name, arguments)
        if name in ALL:
            return self._skills.do(name, arguments)
        if name in _NAME_ONE:
            if name == "heinzel_change" and (said := self._undo_of_a_skill(self._skills, arguments)) is not None:
                return said
            arguments = with_real_skills(self._skills, arguments)
        return super()._do(name, arguments)

    def _undo_of_a_skill(self, kit: SkillKit, arguments: "Mapping[str, JsonValue]") -> str | None:
        """A bare “undo” takes a skill back when that was the last thing done here; None when it is not about one.

        Raises:
            HeinzelError: If it has to be a press, or the person has to be asked first.
        """
        words = arguments.get("undo")
        if not isinstance(words, str) or set(arguments) - {"undo", "why"} or not names_none(words) or self._taken:
            return None
        crud, turn, now = self._journal.crud, self._turn or "", datetime.now(UTC)
        buttons = SkillButtons(crud, kit.shelf, self._session)
        last = max(buttons.answers(), key=lambda each: each.at, default=None)
        lasts = Lasts(crud, self._session, self._turn)
        others = max((each.at for each in lasts.here() if not each.by_undo), default=None)
        is_last = last is not None and now - last.at <= LATELY and (others is None or last.at > others)
        if not self._at_once():
            if not is_last:
                return None
            msg = (
                f"Nothing was taken back: what was done here last was with a skill, {last.names if last else ''}. Its "
                "Undo button stands below that answer; tell your person to press it"
            )
            raise HeinzelError(f"{msg}. {_UNDO_HERE}" if self._elsewhere else msg)
        undone = max(filter(None, (lasts.undone_at, buttons.undone_at)), default=None)
        newest = last.at if is_last and last is not None else others
        by_a_skill = undone is not None and undone == buttons.undone_at
        if undone is not None and (newest is None or undone > newest) and (is_last or by_a_skill):
            if newest is None:
                msg = "What was done here last is taken back already. Nothing more was taken back; say so"
                raise HeinzelError(msg)
            if not buttons.may_ask_again(turn):
                buttons.ask_first(turn)
                before = f"the skill {last.names}" if is_last and last is not None else "a change of a Heinzel"
                msg = (
                    f"Nothing was taken back now: the last thing here was an undo already. Before it came {before}. "
                    "Ask your person in one short sentence whether that shall go too. Only when their next message "
                    "wants it, call this again in the same way"
                )
                raise HeinzelError(msg)
        if not is_last or last is None:
            return None
        self._taken = TAKEN
        by = kit.turn.by()
        said = [
            kit.taken_back(back(kit.shelf, by, each.known, each.was, each.did), each.known.version) for each in last.did
        ]
        return said[-1]

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what is different about skills."""
        self._message = answered(self._message, text)
        said = self._skills.said() if self._skills is not None else []
        return "\n\n".join(filter(None, [*said, super().with_changes(without_repeating(text) if said else text)]))


def _on_a_card(crud: "SessionCrud", session: str, turn: str | None, wanted: Wanted, *, heard: bool) -> None:
    """Store the question with whose idea it was. It is marked when it may repeat what somebody read."""
    marked = heard or wanted.after_reading
    ask_for_skill(crud, session, wanted.ask, why=wanted.why, after_reading=marked, turn=turn, reason=wanted.reason)


def _text(wish: "Mapping[str, JsonValue]", key: str) -> str:
    return str(wish.get(key) or "")


def _one_of(now: set[str], made: set[str], one: str) -> Meant:
    """What a change of `one` is about, among those there are `now`."""
    if one in made:
        return Meant("made", len(made) - 1)
    return Meant("there") if now - made == {one} else UNSURE


def _would(wanted: "SkillAsk") -> str:
    """What would be after a yes, as the model could say it."""
    if wanted.did == "retire":
        return f"The skill {wanted.name} would go to the trash"
    asks = f", and it asks for {wants(wanted.needs)}, which it does not get by that" if wanted.needs else ""
    return f"The skill {wanted.name} would be {'there for every Heinzel' if wanted.did == 'new' else 'different'}{asks}"


def with_real_skills(kit: SkillKit, arguments: "Mapping[str, JsonValue]") -> dict[str, JsonValue]:
    """What is said about a job, with the skill it names as it is really called.

    Raises:
        HeinzelError: If there is no such skill for this Heinzel.
    """
    said = dict(arguments)
    if isinstance(skill := said.get("skill"), str) and skill.strip():
        with_hz = {name for name, _ in kit.entries()}
        said["skill"] = skill if skill in with_hz else kit.mine(skill).name
    if isinstance(many := said.get("heinzels"), list):
        said["heinzels"] = [with_real_skills(kit, each) if isinstance(each, dict) else each for each in many]
    return said


class RunSkillTools(RunNoteTools):
    """The tools of a run, which goes by its job's skill and can suggest what to mend in one."""

    def __init__(self, *args: Any, skill: str | None = None, run_id: str = "", **kwargs: Any) -> None:  # noqa: ANN401 - what `RunNoteTools` takes
        """`skill`: the one its job names. `run_id`: this run, for the record of what it used."""
        super().__init__(*args, **kwargs)
        self._skill, self._of, self._run_id = skill, str(kwargs.get("entry") or ""), run_id
        self.again: Callable[[], str] = str
        """Why this run ends here and another one takes its place at once, in hz's words; empty: it does not."""
        self.anew = ""
        """That, once the turn has ended so (ADR 0256)."""

    @cached_property
    def _skills(self) -> SkillKit | None:
        """The skills for this run; None when there is none to go by."""
        if (kernel := self._kernel) is None:
            return None
        turn = Turn(
            self._session,
            by=lambda: NoteBy(heinzel=self._session, name=str(self._name()), turn=self._turn or ""),
            at_once=lambda _: False,
            ask=self._asks,
            hands=self._hands is not None,
            opened=self._opened,
            turn=self._turn or "",
            job=self._of,
            run=self._run_id,
            ideas=Ideas(self._journal.crud, self._session, run=True),
        )
        kit = or_none(lambda: kit_of(kernel, turn))
        return kit if kit is not None and (self._skill or or_none(kit.entries)) else None

    observations: tuple[str, ...] = ()
    """Timestamped changes for this run, never provided by the model."""

    keeps_files = False
    """Whether this run is of its own task on a trigger: a job has only what its card names."""

    @cached_property
    def _task_files(self) -> RunFiles | None:
        """The text files it keeps for a task on a trigger; None where hz makes none for this Heinzel."""
        if (kernel := self._kernel) is None or not self.keeps_files or not self._turn or not files_on():
            return None
        crud, turn = self._journal.crud, self._turn
        if not or_none(lambda: its_owners(kernel, crud)):
            return None
        return RunFiles(
            kernel,
            crud,
            self._session,
            turn,
            heard=self.repeats_a_stranger,
            strangers=self._heard_a_stranger,
            private=self.holds_something_private,
            observations=self.observations,
            check_topic=self.check_observation_topic,
            post=self.post_observation,
        )

    def weather_unfinished(self) -> bool:
        """Whether a valid weather action started and still needs a retry."""
        return bool(self.observations and self._task_files and self._task_files.pending_weather)

    def _opened(self, _skill: str) -> None:
        self.hears_a_stranger()
        rights = self._rights or self.run_rights
        _note(self._journal.crud, self._session, self._turn, None if rights == "not known" else rights)

    def _asks(self, wanted: Wanted) -> str:
        _on_a_card(self._journal.crud, self._session, self._turn, wanted, heard=self._heard_a_stranger())
        return "It stands on a card in your chat and waits for your person's yes. Go on by the skill as it is today."

    def _workspaces(self) -> list[dict[str, JsonValue]]:
        """Its person set the job up, so it may tell them of their workspaces; whoever wrote a mail is not told."""
        return workspace_tool(self._kernel, hears=not self.begins_with_mails)

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has."""
        files = {OWN_FILE} if self._task_files is not None else set[str]()
        more = files | {str(each["name"]) for each in self._workspaces()}
        return super().names | more | (_IN_A_RUN if self._skills is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        skills = schemas(run=True) if self._skills is not None else []
        files = [self._task_files.schema(weather=bool(self.observations))] if self._task_files is not None else []
        return [*super().schemas(), *skills, *files, *self._workspaces()]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name == WORKSPACES and self._workspaces():
            return json.dumps(all_told(self._kernel), ensure_ascii=False)
        if self._skills is not None and name in _IN_A_RUN:
            return self._skills.do(name, arguments)
        if self._task_files is not None and name == OWN_FILE:
            return self._task_files.do(arguments)
        if self._skills is not None and name in _NAME_ONE:
            arguments = with_real_skills(self._skills, arguments)
        return super()._do(name, arguments)

    @override
    def ended(self, ended: "LongTurn", pace: "TurnPace") -> dict[str, Any]:
        """How the turn ended; one whose model was gone leaves nothing to go on with, for another run does the job."""
        said = super().ended(ended, pace)
        self.anew = self.again() if ended.ending == "provider" else ""
        return {"status": "completed"} if self.anew else said

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer; of a run that begins again only why."""
        return f"{self.anew}." if self.anew else super().with_changes(text)

    @override
    def notes_for(self, said: str) -> str:
        """What a run hears: its job, the steps it goes by, or else the list of all skills, and the notes that fit.

        Raises:
            HeinzelError: If the skill of the job is not there for this Heinzel.
        """
        if self._skill and self._kernel is not None:
            if self._skills is None:
                msg = f"The skills can't be read now, and this job goes by “{self._skill}”"
                raise HeinzelError(msg)
            return super().notes_for(f"{said}\n\nThis job goes by a skill.\n{self._skills.for_a_run(self._skill)}\n")
        line = or_none(self._skills.line) if self._skills is not None else None
        return super().notes_for(f"{said}\n{line}" if line else said)


__all__ = ["RunSkillTools", "SkillTools", "kit_of", "real_name", "run_ended", "skills_line"]
