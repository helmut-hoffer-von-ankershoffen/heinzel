"""The one tool for what a Heinzel has to do, and how a turn begins with the list (ADR 0206).

A list whose page may repeat private data or a stranger's words is not put before a turn: the turn hears that it is
there, and reading it with the tool marks the turn like any other read.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._todo"]

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import ConfigDict, Field, JsonValue

from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._todo import TodoItem, Todos, WaitsFor
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel

NAME: Final = "todo"
_SAYS: Final = (
    "Your own checklist. It stays on your page after this talk, and your person sees it tick. Send the whole list each "
    "time, also what is done; without items you read it. Write it first when a task has more than one step, set each "
    "item to doing when you begin it and to done when it is done, not before. Several may be doing at once. waiting "
    "is what only your person can go on with, an answer, a yes or a press: why says what you need from them. stuck is "
    "what nobody can go on with now, with a word why. Before you answer, send it once more as it stands then: nothing "
    "is doing after your answer that you don't go on with by yourself. Not for one single step, and not for reminders: "
    "those are wake_me."
)
_HEARD: Final = (
    "Your checklist, as it stands now; what is different from what you sent, your person added, ticked or took out. Go "
    "on with it where it fits, and change it with todo."
)
_TELL: Final = "Stuck for more than a day. Say this to your person now, once, in a short sentence:"
_LEFT_OUT: Final = "You have a checklist. It may repeat what you once read, so read it with todo if you need it."


class _One(BaseModel):
    """An item as the model sends it."""

    model_config = ConfigDict(extra="ignore")

    what: str = Field(min_length=1, max_length=200)
    state: Annotated[str, Field(pattern="^(open|doing|waiting|done|stuck)$")] = "open"
    why: str = Field(default="", max_length=80)
    waits_for: "WaitsFor | None" = None
    waits_on: str = Field(default="", max_length=80)


class _List(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[_One] | None = None


@dataclass(slots=True)
class TodoTurn:
    """What the list needs to know of the turn."""

    session: str
    by: Callable[[], NoteBy]
    mark: Callable[[], NoteMark]
    """What the turn has read or heard before."""
    hears: Callable[[NoteMark], None]
    """Told before the model hears what this says."""
    refuses: Callable[[NoteMark], str] = lambda _mark: ""
    """Why this turn may not hear a page with this mark."""
    keeps: Callable[[], bool] = lambda: False
    """Whether what is left out of the list stays on it: a message of somebody else takes nothing off."""


class TodoTool:
    """The checklist for one turn."""

    def __init__(self, kernel: "Kernel", turn: TodoTurn) -> None:
        """Nothing is read yet."""
        self._todos, self._turn = Todos(kernel), turn
        self._seen: list[TodoItem] = []

    @staticmethod
    def schema() -> dict[str, JsonValue]:
        """How the model sees it."""
        item: dict[str, JsonValue] = {
            "type": "object",
            "properties": {
                "what": {"type": "string", "maxLength": 200, "description": "A few words, in your person's language."},
                "state": {"type": "string", "enum": ["open", "doing", "waiting", "done", "stuck"]},
                "why": {"type": "string", "maxLength": 80, "description": "With stuck and waiting: a few words."},
                "waits_for": {"type": "string", "enum": ["command", "message", "time", "person"]},
                "waits_on": {"type": "string", "maxLength": 80, "description": "Which one: a name, a time."},
            },
            "required": ["what", "state"],
            "additionalProperties": False,
        }
        items: JsonValue = {"type": "array", "items": item, "maxItems": 30, "description": "The whole list, in order."}
        return {
            "name": NAME,
            "description": _SAYS,
            "schema": {"type": "object", "properties": {"items": items}, "additionalProperties": False},
        }

    def do(self, arguments: dict[str, JsonValue]) -> str:
        """Read the list, or keep it as the model sends it."""
        wanted = _List.model_validate(arguments).items
        if wanted is None:
            items, mark = self._todos.read(self._turn.session)
            if why := self._turn.refuses(mark):
                return f"Not read: your list {why}."
            if mark:
                self._turn.hears(mark)
            self._seen = items
            return _said(items) if items else "Your list is empty."
        new = [TodoItem.model_validate(each.model_dump()) for each in wanted]
        if self._turn.keeps():
            new += [item for item in self._seen if item.key not in {each.key for each in new}]
        before = {item.key for item in self._seen} | {item.key for item in new}
        self._seen = self._todos.write(self._turn.session, new, self._seen, self._turn.by(), self._turn.mark())
        more = [item for item in self._seen if item.key not in before]
        _, mark = self._todos.read(self._turn.session)
        if more and (why := self._turn.refuses(mark)):
            return f"Kept. There is more on it, which {why}."
        if more and mark:
            self._turn.hears(mark)
        return f"Kept. {_said(self._seen)}" if self._seen else "Kept; the list is empty."

    def heard(self) -> dict[str, JsonValue] | None:
        """The list for the beginning of a turn; None when nothing is left to do."""
        items, mark = self._todos.read(self._turn.session)
        if all(item.state == "done" for item in items):
            return None
        if mark:
            return {"role": "system", "text": _LEFT_OUT}
        self._seen = items
        late = [item for item in items if item.long_stuck(datetime.now(UTC))]
        if late:
            self._todos.told(self._turn.session, late)
        tell = f"\n{_TELL}\n{_lines(late)}" if late else ""
        return {"role": "system", "text": f"{_HEARD}\n{_lines(items)}{tell}"}


def _lines(items: list[TodoItem]) -> str:
    return "\n".join(item.line for item in items)


def _said(items: list[TodoItem]) -> str:
    return json.dumps(
        {"todo": [item.model_dump(mode="json", exclude_defaults=True, exclude={"said"}) for item in items]},
        ensure_ascii=False,
    )


__all__ = ["NAME", "TodoTool", "TodoTurn"]
