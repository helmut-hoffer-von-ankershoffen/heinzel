"""Taking back what an answer did with skills: one Undo button under it, and a bare “undo” in the chat (ADR 0237).

Each answer that wrote, changed or put away skills at once leaves a record in its chat: which skill, which version, and
no word of either. The button stands while every one of them is still that very version, so a press that comes late
takes nothing of anybody's away. It stands nowhere where somebody else wrote a version between two of that answer. The
press goes through the Undo of the skills themselves.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._skill_learn",
    "heinzel.modules.heinzel._skill_text",
]

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._change_models import UndoHere
from heinzel.modules.heinzel._move_marks import moved_at
from heinzel.modules.heinzel._skill_learn import WROTE
from heinzel.modules.heinzel._skill_text import title_of

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._note_models import NoteBy
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_shelf import Known, SkillShelf

UNDO_ASKED: Final = "skill.undo-asked"
"""The model was told to ask whether what came before the last undo shall go too."""
_LOOKED_AT: Final = 60
_MANY: Final = 3
"""So many skills are named on a button; of more it says how many there are."""
_LOOK_AGAIN: Final = "This is not what you saw, so nothing was undone; look again"
_SAYS: Final[Mapping[str, Mapping[str, tuple[str, str, str]]]] = {
    "": {
        "new": (
            "New skill: {skills}",
            "It goes to the trash and can come back for 30 days.",
            "It went to the trash and can come back for 30 days.",
        ),
        "change": ("Skill changed: {skills}", "It is as it was before.", "It is as it was before again."),
        "retire": ("Skill retired: {skills}", "It is there again.", "It is back again."),
        "several": ("Skills: {skills}", "All of them are as they were before.", "All of them are as they were again."),
    },
    "German": {
        "new": (
            "Neuer Skill: {skills}",
            "Er kommt in den Papierkorb und kann 30 Tage lang zurückkommen.",
            "Er liegt im Papierkorb und kann 30 Tage lang zurückkommen.",
        ),
        "change": ("Skill geändert: {skills}", "Er ist wie vorher.", "Er ist wieder wie vorher."),
        "retire": ("Skill in den Papierkorb gelegt: {skills}", "Er ist wieder da.", "Er ist wieder da."),
        "several": ("Skills: {skills}", "Alle sind wie vorher.", "Alle sind wieder wie vorher."),
    },
}
"""What the button says, what a press does, and what stands there after it."""


@dataclass(frozen=True, slots=True)
class Did:
    """What one answer did with one skill, as it stands today."""

    known: "Known"
    did: str
    """`new`, `change`, `retire`, or `undone` when this answer took something back itself."""
    was: int
    """The version before this answer; 0 for a new one."""


@dataclass(frozen=True, slots=True)
class Answer:
    """All one answer did with skills."""

    turn: str
    at: datetime
    did: tuple[Did, ...]
    language: str

    @property
    def names(self) -> str:
        """The skills as people write them."""
        said = [title_of(each.known.name) for each in self.did]
        more = len(said) - _MANY
        return ", ".join(said) if more <= 0 else f"{', '.join(said[:_MANY])} +{more}"


def note(  # noqa: PLR0913 - what was done, in which answer, and whose idea it was
    crud: "SessionCrud", session: str, turn: str, one: Did, *, how: str, language: str
) -> None:
    """Keep that this answer did something with a skill at once; the page looks for its Undo by this record."""
    data: dict[str, JsonValue] = {"by": "heinzel", "skill": one.known.id, "version": one.known.version}
    data |= {"was": one.was, "did": one.did, "how": how, "language": language}
    with crud.repository.control_writer(session) as writer:
        writer.append(WROTE, turn=turn, data=data)


def back(shelf: "SkillShelf", by: "NoteBy", known: "Known", was: int, did: str) -> "Known":
    """Take back what an answer did with a skill, step by step from the version that is meant.

    Raises:
        HeinzelError: If another one counts by now.
    """
    for _ in range(1 if did == "retire" else known.version - was):
        known = shelf.undo(by, known, known.version)
    return known


class SkillButtons:
    """What the answers of one chat did with skills, and which of it can be taken back."""

    def __init__(self, crud: "SessionCrud", shelf: "SkillShelf", session: str) -> None:
        """Nothing is read before somebody asks."""
        self._crud, self._shelf, self._session = crud, shelf, session

    @cached_property
    def _records(self) -> list[SessionEvent]:
        events = self._crud.repository.control_read(self._session).events
        came = moved_at(events)  # what it did on another computer is taken back there: the versions here are others
        return [event for event in events if event.kind == WROTE and event.turn and event.seq > came][-_LOOKED_AT:]

    @cached_property
    def _there(self) -> "dict[str, Known]":
        return {each.id: each for each in self._shelf.all()} if self._records else {}

    def answers(self) -> list[Answer]:
        """The answers all of whose skills are still as they left them, the oldest first."""
        by_turn = dict[str, list[SessionEvent]]()
        for event in self._records:
            by_turn.setdefault(event.turn or "", []).append(event)
        return [answer for turn, of in by_turn.items() if (answer := self._answer(turn, of)) is not None]

    def _answer(self, turn: str, events: list[SessionEvent]) -> Answer | None:
        by_skill = dict[str, list[SessionEvent]]()
        for event in events:
            by_skill.setdefault(str(event.data.get("skill")), []).append(event)
        found = list[Did]()
        for skill, of in by_skill.items():
            if any(each.data.get("did") == "undone" for each in of):
                continue  # this answer took something back itself, and says so
            first, last = cast("dict[str, Any]", of[0].data), cast("dict[str, Any]", of[-1].data)
            did = "new" if first["did"] == "new" and last["did"] != "retire" else str(last["did"])
            known = self._there.get(skill)
            if known is None or known.version != last["version"] or (known.state == "retired") is not (did == "retire"):
                return None
            written = [each.data.get("version") for each in of]
            if did != "retire" and any(each not in written for each in range(first["was"] + 1, last["version"] + 1)):
                return None  # a press would take away what the person wrote in between, too
            found.append(Did(known, did, int(first["was"])))
        if not found:
            return None
        return Answer(turn, events[-1].ts, tuple(found), str(events[-1].data.get("language") or ""))

    @cached_property
    def undone_at(self) -> datetime | None:
        """When what an answer here did with a skill was taken back for the last time, in the chat or by a press."""
        found = list[datetime]()
        for event in self._records:
            known = self._there.get(str(event.data.get("skill")))
            if known is None or event.data.get("did") == "retire":
                continue
            if known.state == "retired" and event.data.get("did") == "new" and known.gone is not None:
                found.append(known.gone)
            version = event.data.get("version")
            found += [each.at for each in self._shelf.versions(known) if each.undoes == version]
        return max(found, default=None)

    def may_ask_again(self, turn: str) -> bool:
        """Whether the person was asked, after the last undo, if something older shall go too; this is their answer."""
        events = self._crud.repository.control_read(self._session).events
        asked = next((each for each in reversed(events) if each.kind == UNDO_ASKED), None)
        return asked is not None and asked.turn != turn and (self.undone_at is None or asked.ts > self.undone_at)

    def ask_first(self, turn: str) -> None:
        """Keep that the person is asked now."""
        with self._crud.repository.control_writer(self._session) as writer:
            writer.append(UNDO_ASKED, turn=turn)

    # The button -------------------------------------------------------------------------------------------------------

    def seen(self) -> list[UndoHere]:
        """One button for each answer, as it stands now."""
        return [self._button(each) for each in self.answers()]

    def _button(self, answer: Answer) -> UndoHere:
        kinds = {each.did for each in answer.did}
        kind = kinds.pop() if len(answer.did) == 1 else "several"
        label, will_be, done = _SAYS.get(answer.language, _SAYS[""])[kind]
        label = label.format(skills=answer.names)
        ids: Iterable[object] = [[each.known.id, each.known.version, each.did] for each in answer.did]
        what = json.dumps([answer.turn, *ids, label, will_be, done], ensure_ascii=False)
        return UndoHere(
            turn_id=answer.turn,
            session_id=self._session,
            label=label,
            will_be=will_be,
            done=done,
            digest=hashlib.sha256(what.encode()).hexdigest(),
        )

    def press(self, by: "NoteBy", turn: str, digest: str) -> bool:
        """Take back what the button says; False when it is none of these.

        Raises:
            HeinzelError: If the button of this answer says something else by now, or is gone.
        """
        answer = next((each for each in self.answers() if each.turn == turn), None)
        if answer is not None and self._button(answer).digest == digest:
            for each in answer.did:
                back(self._shelf, by, each.known, each.was, each.did)
            return True
        if any(each.turn == turn for each in self._records):
            raise HeinzelError(_LOOK_AGAIN)
        return False


__all__ = ["Answer", "Did", "SkillButtons", "back", "note"]
