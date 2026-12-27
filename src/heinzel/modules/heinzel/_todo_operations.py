"""The checklist of a Heinzel for its person: see it, add to it, tick and strike out (ADR 0206).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._todo",
]

from typing import Annotated, Final, Literal

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._todo import MAX_WHAT, TodoItem, Todos
from heinzel.spec._model import BaseModel

_HEADS: Final = frozenset({"cli", "web", "api-private"})
Whose = Annotated[str, Field(max_length=100, description="The Heinzel whose list it is.")]


class TodoList(BaseModel):
    """What a Heinzel has to do."""

    session_id: str = Field(description="The Heinzel.")
    items: list[TodoItem] = Field(description="Its list, in its order.")


def register_todo_operations(module: Module) -> None:
    """Declare how a person sees and changes the list."""

    @module.operation(private=True, heads=_HEADS, audience="everyday")
    def todo(current: CurrentUser, kernel: Kernel, session_id: Whose) -> TodoList:
        """Show what a Heinzel has to do."""
        items, _ = _todos(current, kernel, session_id).read(session_id)
        return TodoList(session_id=session_id, items=items)

    @module.operation(private=True, read_only=False, heads=_HEADS, audience="everyday", agents="never")
    def todo_change(
        current: CurrentUser,
        kernel: Kernel,
        session_id: Whose,
        do: Annotated[Literal["add", "tick", "untick", "strike"], Field(description="`strike` takes it out.")],
        what: Annotated[str, Field(min_length=1, max_length=MAX_WHAT, description="The words of the item.")],
    ) -> TodoList:
        """Add to a Heinzel's list, tick something, or strike it out."""
        return TodoList(session_id=session_id, items=_todos(current, kernel, session_id).change(session_id, do, what))


def _todos(current: CurrentUser, kernel: Kernel, session: str) -> Todos:
    """The lists of this person.

    Raises:
        HeinzelError: If there is no such Heinzel here, or somebody else asks.
    """
    owner_only(current)
    try:
        kernel.resolve(SessionCrud).repository.control_read(session)
    except (FileNotFoundError, ValueError):
        msg = "There is no such Heinzel here"
        raise HeinzelError(msg) from None
    return Todos(kernel)


__all__ = ["TodoList", "register_todo_operations"]
