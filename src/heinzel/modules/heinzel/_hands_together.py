"""Several things a Heinzel would do in its person's calendar and files, on one card with one press (ADR 0248).

Once an answer has looked at something somebody else may have written, whatever it changes waits on a card. A request
such as "find two hours, make a folder with a checklist and link it" is several changes, so they join: each new step
takes the place of the card before, and holds what stood on it. The press does exactly what the card says, in its
order; each step is checked again as if it stood alone and has an Undo of its own.

Files come first, then the calendar, so that an entry can link a file which the same press makes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_operations",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Annotated, Any, Final, Literal, cast

from pydantic import Field, JsonValue

from heinzel import HeinzelError, Kernel, Module
from heinzel.modules.heinzel._calendar_operations import Turn, Whose, inner
from heinzel.modules.heinzel._hands_journal import HandsJournal
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._files import StoredFile
from heinzel.spec._model import BaseModel
from heinzel.spec._outcomes import UnknownOutcomeError, nobody_knows

TOGETHER: Final = "hands-together"
MOST_STEPS: Final = 10
"""Steps on one card: more is not read before the press."""
_FULL: Final = f"Nothing was done: the card holds {MOST_STEPS} steps already. Tell your person what is still missing."
_CHANGED_CARD: Final = "Nothing was done: the card does not say what it would do. Ask your Heinzel for a new one"
_FILE: Final = "step:"
"""How a step names the file that an earlier step of the same card makes."""
_LINK: Final = re.compile(r"\(link of step (\d{1,2})\)")
_SAYS: Final[dict[str, str]] = {
    "calendar-put": "Put into your calendar",
    "calendar-change": "Change in your calendar",
    "calendar-cancel": "Cancel in your calendar",
    "files-make": "Make among your files",
    "files-change": "Change this file",
    "files-trash": "Put into the trash",
}
_NAMES: Final = frozenset({"entry", "inside", "into", "name"})
_LONGEST_NAME: Final = 160
_NOBODY_KNOWS: Final = (
    "Step {number} was begun, and nobody knows whether it was done. Look there yourself; nothing after it was done."
)


class HandStep(BaseModel):
    """One step, with everything its operation runs with."""

    operation: Literal[
        "calendar-put", "calendar-change", "calendar-cancel", "files-make", "files-change", "files-trash"
    ]
    arguments: dict[str, JsonValue]

    @property
    def makes(self) -> tuple[str, str, str | None]:
        """Of a file it makes: its name, its kind and its folder; of anything else nothing."""
        draft = self.arguments.get("expected_file")
        if self.operation != "files-make" or not isinstance(draft, dict):
            return "", "", None
        return str(draft.get("title", "")), str(draft.get("kind", "")), cast("str | None", draft.get("folder"))


class DidTogether(BaseModel):
    """What one press did."""

    lines: list[str] = Field(description="Each thing that was done, in hz's words.")


def _value(name: str, value: JsonValue) -> str:
    if isinstance(value, bool):
        return "Yes"
    said = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
    if name in _NAMES:
        said = " ".join(said.split())
        said = said if len(said) <= _LONGEST_NAME else f"{said[:_LONGEST_NAME]}…"
    # What a value holds stands further in, so that no line of it can pass for a step of its own.
    return "\n      ".join(said.splitlines()) if said else "empty"


def _whom(step: HandStep) -> str:
    """Everybody who gets a mail from the step; empty when nobody does."""
    state, more = step.arguments.get("expected_state"), step.arguments.get("guests")
    there = state.get("guests") if isinstance(state, dict) and step.arguments.get("guests_told") else None
    people = [*(there if isinstance(there, list) else []), *(more if isinstance(more, list) else [])]
    if not people and step.arguments.get("guests_told"):
        return "its guests"
    return ", ".join(dict.fromkeys(" ".join(str(each).split()) for each in people))


def _beyond(number: int, step: HandStep) -> list[str]:
    """What reaches others or takes something away: it stands at the top, in words of its own."""
    whom, said = _whom(step), list[str]()
    if step.operation == "calendar-cancel":
        said.append(f"Step {number} takes an entry out of your calendar" + (f" and mails {whom}." if whom else "."))
    elif whom:
        said.append(f"Step {number} sends a mail to {whom}.")
    if step.operation == "files-trash":
        said.append(f"Step {number} puts a file into the trash.")
    if any(
        "others can open it" in str(step.arguments.get(each, "")).casefold() for each in ("inside", "into", "seen_by")
    ):
        said.append(f"What step {number} writes can be opened by others.")
    return said


def _step_said(number: int, step: HandStep) -> str:
    lines = [f"{number}. {_SAYS[step.operation]}"]
    for name, value in step.arguments.items():
        if name == "session_id" or name.startswith("expected_"):
            continue
        # An empty new place takes the old one away: that is said, and nothing else that is empty.
        if value or (value == "" and name.startswith("new_")):
            words = name.replace("_", " ")
            lines.append(f"   {words[:1].upper()}{words[1:]}: {_value(name, value)}")
    return "\n".join(lines)


def steps_said(steps: Sequence[HandStep]) -> str:
    """What the card says: every step with all its values."""
    numbered = list(enumerate(steps, start=1))
    beyond = [f"! {line}" for number, step in numbered for line in _beyond(number, step)]
    return "\n".join([*beyond, *(_step_said(number, step) for number, step in numbered)])


@dataclass
class OnTheCard:
    """What one answer has put on its card so far."""

    files: tuple[HandStep, ...] = ()
    entries: tuple[HandStep, ...] = ()
    card: str = ""
    """The card that waits now; the next one takes its place."""
    chat: str = ""
    asked: bool = False
    """Whether the call at hand went on the card; the record of its step says so (ADR 0252)."""

    @property
    def steps(self) -> tuple[HandStep, ...]:
        """All of them, in the order they run in."""
        return (*self.files, *self.entries)

    def with_step(self, step: HandStep) -> "OnTheCard":
        """The same with one more; the same file or entry once more takes the place of the one before.

        Raises:
            HeinzelError: If there are too many.
        """
        of_files = step.operation.startswith("files-")
        there = self.files if of_files else self.entries
        at = next((at for at, each in enumerate(there) if _is_again(each, step)), len(there))
        now = (*there[:at], step, *there[at + 1 :])
        made = replace(self, files=now) if of_files else replace(self, entries=now)
        if len(made.steps) > MOST_STEPS:
            raise HeinzelError(_FULL)
        return made

    def made(self, name: str) -> tuple[int, str, str] | None:
        """The step that makes the file somebody means, with that file's name and kind."""
        wanted = name.strip().casefold()
        found = [(at, *each.makes[:2]) for at, each in enumerate(self.files, start=1) if each.makes[0]]
        return next((each for each in reversed(found) if each[1].strip().casefold() == wanted), None)

    def puts(self, title: str) -> bool:
        """Whether an entry with this title stands on the card and is not in the calendar yet."""
        wanted = title.strip().casefold()
        there = (each for each in self.entries if each.operation == "calendar-put")
        return any(str(each.arguments.get("title", "")).strip().casefold() == wanted for each in there)


def _is_again(one: HandStep, other: HandStep) -> bool:
    if one.operation != other.operation:
        return False
    if one.operation == "files-make":
        return one.makes == other.makes
    same = ("title", "expected_start") if one.operation == "calendar-put" else ("expected_event", "expected_state")
    # Two changes of one file are two steps; of an entry the last word counts.
    return not one.operation.startswith("files-") and all(
        one.arguments.get(each) == other.arguments.get(each) for each in same
    )


def file_of(step: int) -> str:
    """How a later step names the file which `step` makes."""
    return f"{_FILE}{step}"


def link_of(step: int) -> str:
    """What stands on the card where the address of that file will be."""
    return f"(link of step {step})"


def has_link(text: str) -> bool:
    """Whether a text waits for the address of a file that is not made yet."""
    return _LINK.search(text) is not None


def _filled(arguments: Mapping[str, JsonValue], made: Mapping[int, StoredFile]) -> dict[str, JsonValue]:
    """The step's arguments, with the files that were made meanwhile in the places kept for them.

    Raises:
        HeinzelError: If a file it needs was not made.
    """

    def address(found: re.Match[str]) -> str:
        file = made.get(int(found[1]))
        return file.url if file is not None else found[0]

    filled = dict(arguments)
    for name in ("notes", "new_notes", "add_notes"):
        if isinstance(text := filled.get(name), str):
            filled[name] = _LINK.sub(address, text)
    for name in ("expected_file", "expected_change"):
        inside = filled.get(name)
        folder = inside.get("folder") if isinstance(inside, dict) else None
        if isinstance(inside, dict) and isinstance(folder, str) and folder.startswith(_FILE):
            number = folder.removeprefix(_FILE)
            if not number.isdecimal() or int(number) not in made:
                raise HeinzelError(_CHANGED_CARD)
            filled[name] = {**inside, "folder": made[int(number)].ref}
    return filled


class _Press:
    """One press on the card; a second one, also after hz ended in the middle, goes on where the first one stopped."""

    def __init__(self, kernel: Kernel, journal: HandsJournal, whose: tuple[str, str], steps: str) -> None:
        self._kernel, self._journal, (self._session, self._turn) = kernel, journal, whose
        self._card = hashlib.sha256(json.dumps([self._turn, steps]).encode(errors="surrogatepass")).hexdigest()[:32]
        self._before = journal.steps(self._session, self._card)
        self._made, self._lines = dict[int, StoredFile](), list[str]()

    def do(self, number: int, step: HandStep) -> str:
        """Do one step, unless it was done before; hz looks again whether everything is still as the card says.

        Raises:
            HeinzelError: If it can't be done; it says what was done before it.
            UnknownOutcomeError: If nobody knows whether it was done.
        """
        state, hand_id = self._before.get(number, ("", ""))
        if state == "begun":
            raise UnknownOutcomeError(self._stopped(_NOBODY_KNOWS.format(number=number)))
        if state == "done":
            hand = next(each for each in self._journal.of(self._session) if each.hand_id == hand_id)
            return self._note(number, hand.line, hand.file.after if hand.file is not None else None)
        self._journal.step(self._session, self._card, number, "begun", "")
        try:
            whose = {"session_id": self._session, "expected_request_id": self._turn}
            arguments: dict[str, Any] = {**_filled(step.arguments, self._made), **whose}
            did = self._kernel.invoke(inner(self._kernel, step.operation), **arguments)
        except HeinzelError as exc:
            if nobody_knows(exc):
                raise UnknownOutcomeError(self._stopped(f"Step {number}: {exc}")) from exc
            self._journal.step(self._session, self._card, number, "failed", "")
            raise HeinzelError(self._stopped(f"Step {number} was not done, and nothing after it: {exc}")) from exc
        self._journal.step(self._session, self._card, number, "done", did.hand_id)
        return self._note(number, did.line, did.done.after if step.operation.startswith("files-") else None)

    def _note(self, number: int, line: str, file: StoredFile | None) -> str:
        if file is not None:
            self._made[number] = file
        self._lines.append(line)
        return line

    def _stopped(self, why: str) -> str:
        done = [f"Done, each with its Undo: {' '.join(self._lines)}"] if self._lines else []
        return " ".join([*done, why])


def register_together_operation(module: Module) -> None:
    """Declare it."""

    @module.operation(
        private=True,
        read_only=False,
        heads=set(),
        agents="never",
    )
    def hands_together(  # noqa: PLR0913, PLR0917 - what is injected, and all that stands on the card
        kernel: Kernel,
        crud: SessionCrud,
        session_id: Whose,
        steps: Annotated[str, Field(max_length=200_000, description="Everything it does, in this order.")],
        expected_steps: Annotated[list[HandStep], Field(min_length=1, max_length=MOST_STEPS)],
        expected_request_id: Turn = "",
    ) -> DidTogether:
        """Do all of this in your calendar and your files, in this order.

        Raises:
            HeinzelError: If the card did not say what it does, or a step fails: what was done before it stays.
            UnknownOutcomeError: If nobody knows whether the last step was done.
        """
        if steps != steps_said(expected_steps):
            raise HeinzelError(_CHANGED_CARD)
        run = _Press(kernel, HandsJournal(crud), (session_id, expected_request_id), steps)
        return DidTogether(lines=[run.do(number, step) for number, step in enumerate(expected_steps, start=1)])


__all__ = [
    "TOGETHER",
    "HandStep",
    "OnTheCard",
    "file_of",
    "has_link",
    "link_of",
    "register_together_operation",
    "steps_said",
]
