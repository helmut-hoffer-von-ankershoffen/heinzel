"""What a Heinzel did for its person outside hz, and what it only suggested: kept in its own journal (ADR 0248).

Each record holds how the thing stood before and after, so that one press takes it back. A suggestion is a record here
and nothing in the calendar: only the person's yes makes an entry of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._session_bodies"]

import secrets
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal

from pydantic import AwareDatetime, Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_hands import Done, Entry, Kept
from heinzel.modules.heinzel._file_hands import FileDone
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

DID: Final = "hand.did"
UNDONE: Final = "hand.undone"
SUGGESTED: Final = "hand.suggested"
ANSWERED: Final = "hand.answered"
UNSURE: Final = "hand.unsure"
"""That a suggestion was taken and nobody knows whether the calendar has it."""
SAID: Final = "hand.said"
"""That the answer itself says it: a card's press comes after the answer, which says nothing of it."""
STEP: Final = "hand.step"
"""A step of a card with several: that it begins, and how it ended."""
MOST_WAITING: Final = 20
"""Suggestions of one Heinzel that may wait; more would hide the calendar."""
NOT_THERE: Final = "There is nothing like this in the list any more; reload to see how it stands"

HandId = Annotated[str, Field(pattern=r"^hand-[0-9a-f]{12}$", description="The record, as the list names it.")]


class HandSuggestion(BaseModel):
    """What a Heinzel would put into the calendar, or how it would change an entry there."""

    entry: Entry = Field(description="What would stand there.")
    event: str | None = Field(default=None, description="The entry it would move; none for a new one.")
    seen: Kept | None = Field(default=None, description="How that entry stood when it was suggested.")
    why: str = Field(default="", max_length=300, description="Why, in one sentence.")
    guests_told: int = Field(default=0, description="How many guests get a mail when it is taken.")


class Hand(BaseModel):
    """One record, as it stands now."""

    hand_id: str = Field(description="Its name.")
    turn: str = Field(default="", description="The turn it was done in.")
    at: AwareDatetime = Field(description="When.")
    line: str = Field(description="What was done, in hz's words.")
    done: Done | None = Field(default=None, description="What was done in the calendar.")
    file: FileDone | None = Field(default=None, description="What was done with a file.")
    suggested: HandSuggestion | None = Field(default=None, description="What it suggests.")
    said: bool = Field(default=False, description="Whether the answer of that turn says it.")
    state: Literal["done", "undone", "waits", "taken", "refused", "unsure"] = Field(
        default="done", description="How it stands now."
    )

    @property
    def undo(self) -> str:
        """What Undo does to others."""
        return self.done.undo if self.done is not None and self.state == "done" else ""


class HandsJournal:
    """Reads and writes the records of the Heinzels of one person."""

    def __init__(self, crud: "SessionCrud") -> None:
        """Keep them in `crud`'s control journals."""
        self._crud = crud

    def of(self, session: str) -> list[Hand]:
        """All records of one Heinzel, the newest first; one that can't be read is left out."""
        events: Sequence[SessionEvent] = self._crud.repository.control_read(session).events
        ends = {str(each.data.get("hand_id")): each for each in events if each.kind in {UNDONE, ANSWERED}}
        said, unsure = (
            {str(each.data.get("hand_id")) for each in events if each.kind == kind} for kind in (SAID, UNSURE)
        )
        found = list[Hand]()
        for event in events:
            if event.kind not in {DID, SUGGESTED}:
                continue
            hand_id = str(event.data.get("hand_id"))
            state = "done" if event.kind == DID else "waits"
            if (end := ends.get(hand_id)) is not None:
                taken = "unsure" if hand_id in unsure else "taken"
                state = "undone" if end.kind == UNDONE else taken if end.data.get("take") else "refused"
            try:
                body = self._crud.read_body(session, event)
                what = "file" if event.data.get("of") == "file" else "done" if event.kind == DID else "suggested"
                line = str(event.data.get("line", ""))
                found.append(
                    Hand.model_validate(
                        {"hand_id": hand_id, "turn": event.turn or "", "at": event.ts, "line": line, "state": state}
                        | {"said": hand_id in said}
                        | {what: body}
                    )
                )
            except (HeinzelError, OSError, ValidationError):
                continue
        return found[::-1]

    def one(self, session: str, hand_id: str, *states: str) -> Hand:
        """One record that stands as one of `states`.

        Raises:
            HeinzelError: If there is none.
        """
        found = next((each for each in self.of(session) if each.hand_id == hand_id and each.state in states), None)
        if found is None:
            raise HeinzelError(NOT_THERE)
        return found

    def did(self, session: str, turn: str, done: Done | FileDone, line: str) -> str:
        """Keep what was done, and return the name of the record."""
        return self._write(session, turn, DID, done, line)

    def say(self, session: str, hand_id: str) -> None:
        """Note that the answer says what was done."""
        with self._crud.repository.control_writer(session) as writer:
            writer.append(SAID, data={"hand_id": hand_id})

    def suggest(self, session: str, turn: str, suggested: HandSuggestion, line: str) -> str:
        """Keep a suggestion; the same one is not kept twice.

        Raises:
            HeinzelError: If it waits already, was refused, or too many wait.
        """
        there = [each for each in self.of(session) if each.suggested is not None]
        for each in there:
            same = each.suggested is not None and each.suggested.entry == suggested.entry
            if same and each.state in {"waits", "refused", "unsure"}:
                msg = (
                    "Nothing was done: this suggestion stands in the calendar already"
                    if each.state != "refused"
                    else "Nothing was done: your person said no to exactly this suggestion; don't make it again"
                )
                raise HeinzelError(msg)
        if len([each for each in there if each.state == "waits"]) >= MOST_WAITING:
            msg = f"Nothing was done: {MOST_WAITING} of your suggestions wait already. Tell your person."
            raise HeinzelError(msg)
        return self._write(session, turn, SUGGESTED, suggested, line)

    def unsure(self, session: str, hand_id: str) -> None:
        """Note that nobody knows whether the suggestion that was taken is in the calendar."""
        with self._crud.repository.control_writer(session) as writer:
            writer.append(UNSURE, data={"hand_id": hand_id})

    def end(self, session: str, hand_id: str, *, take: bool | None = None) -> None:
        """Record that it was undone, or how a suggestion was answered.

        Raises:
            HeinzelError: If somebody was faster.
        """
        with self._crud.repository.control_writer(session) as writer:
            self.one(session, hand_id, *(("done",) if take is None else ("waits",) if take else ("waits", "unsure")))
            answer: dict[str, Any] = {"hand_id": hand_id} | ({} if take is None else {"take": take})
            writer.append(UNDONE if take is None else ANSWERED, data=answer)

    def steps(self, session: str, card: str) -> dict[int, tuple[str, str]]:
        """How far the press on `card` came: each step's state (`begun`, `done`, `failed`) and its record."""
        events = self._crud.repository.control_read(session).events
        return {
            int(str(each.data["step"])): (str(each.data["state"]), str(each.data.get("hand_id", "")))
            for each in events
            if each.kind == STEP and each.data.get("card") == card
        }

    def step(self, session: str, card: str, number: int, state: Literal["begun", "done", "failed"], hand: str) -> None:
        """Note it before the step is done and after, so that a second press does nothing twice."""
        with self._crud.repository.control_writer(session) as writer:
            writer.append(STEP, data={"card": card, "step": number, "state": state, "hand_id": hand})

    def _write(self, session: str, turn: str, kind: str, what: Done | FileDone | HandSuggestion, line: str) -> str:
        hand_id = f"hand-{secrets.token_hex(6)}"
        with self._crud.repository.control_writer(session) as writer:
            body = immutable_body(writer, "hand", what.model_dump(mode="json"), control=True)
            data = {**body.model_dump(mode="json"), "hand_id": hand_id, "line": line}
            if isinstance(what, FileDone):
                data["of"] = "file"
            writer.append(kind, turn=turn or None, data=data)
        return hand_id


__all__ = ["Hand", "HandId", "HandSuggestion", "HandsJournal"]
