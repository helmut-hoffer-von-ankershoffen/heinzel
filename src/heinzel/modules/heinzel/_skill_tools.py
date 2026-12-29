"""The skills in a chat and in a run of a job, beside the tools those have already (ADR 0237).

In a chat what the person has just asked for counts at once, and hz says it above the answer. With a stranger's words
in the turn, and in a run, which nobody watches, it is a card. A skill that was brought in from elsewhere is good
advice and no more: its words are a stranger's in this turn and in all that hear its answer (ADR 0193), and in the
answer that opens it nothing counts at once but a change of this very skill.

From 0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._crew_undo",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._skill_ask",
    "heinzel.modules.heinzel._skill_shelf",
]

import logging
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, override

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_pages import Word
from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._crew_undo import (
    _NO_NAME as SAYS_NOTHING,  # pyright: ignore[reportPrivateUsage] - as above
)
from heinzel.modules.heinzel._crew_undo import (
    LATELY,
    TAKEN,
    Lasts,
    _words,  # pyright: ignore[reportPrivateUsage] - one rule for an Undo in words
)
from heinzel.modules.heinzel._data_journal import note_stranger
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_tools import RunNoteTools, or_none
from heinzel.modules.heinzel._said_changes import SAID, SAID_FOR_GOOD, one_press, without_repeating
from heinzel.modules.heinzel._said_language import language_of
from heinzel.modules.heinzel._skill_ask import ask_for_skill, open_skill_asks
from heinzel.modules.heinzel._skill_back import Did, SkillButtons, back, note
from heinzel.modules.heinzel._skill_kit import OPEN, RETIRE, WRITE, SkillKit, Turn, Wanted, schemas, wants
from heinzel.modules.heinzel._skill_learn import BY_ITSELF, Ideas
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._skill_declarations import Skills

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel import Kernel
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._job_models import JobRun
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_models import SkillAsk, Went
    from heinzel.modules.heinzel._skill_shelf import Known

logger = logging.getLogger(__name__)

ALL: Final = frozenset({OPEN, WRITE, RETIRE})
_IN_A_RUN: Final = frozenset({OPEN, WRITE})
_MARK: Final = "skill"
"""Where a stranger's words came from, in the record of the turn."""
_NAME_ONE: Final = frozenset({"heinzel_change", "heinzel_make", "wake_me"})
"""The tools that can say by which skill something is done at its times."""


def names_none(words: str) -> bool:
    """Whether an “undo” names nothing, or only that it is about a skill."""
    return not _words(words) - SAYS_NOTHING - {"skill", "skills", "den"}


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
        if self._elsewhere or not self._message.strip():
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
        return super()._heard_a_stranger() or self._elsewhere

    @override
    def _heard_others(self) -> bool:
        return super()._heard_others() or bool(getattr(self, "_from_elsewhere", None))

    @override
    def _may_ask(self) -> bool:
        return not self._steered() and not self._elsewhere

    @override
    def _steered(self) -> bool:
        return not super()._may_ask() or bool(getattr(self, "_from_elsewhere", None))

    @override
    def _typed(self) -> bool:
        return super()._typed() and not self._elsewhere  # whoever asks for the answer may sit here, its writer does not

    @override
    def _word(self) -> Word:
        return super()._word() if not self._elsewhere else Word()

    @override
    def _own_word(self) -> bool:
        return super()._own_word() and not self._elsewhere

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
        said = self._skills.said() if self._skills is not None else []
        return "\n\n".join(filter(None, [*said, super().with_changes(without_repeating(text) if said else text)]))


def _on_a_card(crud: "SessionCrud", session: str, turn: str | None, wanted: Wanted, *, heard: bool) -> None:
    """Store the question with whose idea it was. It is marked when it may repeat what somebody read."""
    marked = heard or wanted.after_reading
    ask_for_skill(crud, session, wanted.ask, why=wanted.why, after_reading=marked, turn=turn, reason=wanted.reason)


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

    def _opened(self, _skill: str) -> None:
        self.hears_a_stranger()
        rights = self._rights or self.run_rights
        _note(self._journal.crud, self._session, self._turn, None if rights == "not known" else rights)

    def _asks(self, wanted: Wanted) -> str:
        _on_a_card(self._journal.crud, self._session, self._turn, wanted, heard=self._heard_a_stranger())
        return "It stands on a card in your chat and waits for your person's yes. Go on by the skill as it is today."

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has."""
        return super().names | (_IN_A_RUN if self._skills is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(schemas(run=True) if self._skills is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if self._skills is not None and name in _IN_A_RUN:
            return self._skills.do(name, arguments)
        if self._skills is not None and name in _NAME_ONE:
            arguments = with_real_skills(self._skills, arguments)
        return super()._do(name, arguments)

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
