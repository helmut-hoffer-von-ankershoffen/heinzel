"""After a press hz looks once more, with the very look-up the run made before it prepared the change (ADR 0197).

“Reserve the book” was pressed: does the library answer something else now than before? hz asks with a tool that only
looks and stood on the person's yes, at the same place, with the same arguments, once, and the card says so before the
press. Only at hz itself and its plugins: that a tool of an MCP server only looks is that server's own word. Only that
the answer is another one is kept, never a word of it. Nothing is made of a look that fails or takes too long: the
change is done or not, and the card says that already.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.system.runner.chat._store"]

import contextvars
import logging
import threading
from datetime import datetime
from typing import TYPE_CHECKING, Final

from pydantic import Field, JsonValue

from heinzel import HeinzelError, Kernel
from heinzel.modules.system.runner.chat._store import now
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._model import BaseModel
from heinzel.spec._run_changes import FromRun, RunYes

if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._store import ChatStore

log = get_logger("cards")

PATIENCE: Final = 8.0
"""Seconds a press waits for the second look; one that takes longer ends by itself and is written down then."""


class ActionLook(BaseModel):
    """A look-up from before a change, and whether it answers something else after it."""

    tool: str = Field(description="The tool, as its place names it; one that only looks.")
    arguments: dict[str, JsonValue] = Field(default_factory=dict, description="What it was asked with.")
    sign: str = Field(description="A digest of what it answered before the change.")
    seen: datetime | None = Field(default=None, description="When hz looked again after the change; null: it did not.")
    differs: bool | None = Field(
        default=None, description="Whether the answer was another one then; null when that look failed."
    )


def look_of(made: FromRun | None) -> ActionLook | None:
    """The look-up a run made before the change, as the card keeps it."""
    before = getattr(made, "look", None)
    return None if before is None else ActionLook(tool=before.tool, arguments=dict(before.arguments), sign=before.sign)


def look_again(kernel: Kernel, store: "ChatStore", session: str, action: str) -> None:
    """Look once more after `action` was done, if its run had looked before; a press waits a moment for it.

    The change is done by now, so nothing here may make an error of it.
    """
    try:
        found = next((each for each in store.load(session).actions if each.id == action), None)
        heinzel = store.heinzel_of(session)
    except (HeinzelError, OSError) as exc:
        log_event(log, "heinzel.card.look_failed", level=logging.WARNING, error_type=type(exc).__name__)
        return
    if found is None or found.status != "done" or heinzel is None or not kernel.provides(RunYes):
        return
    if (before := found.look) is None or before.seen is not None:
        return
    place, stamp, tool, arguments = found.place, found.stamp, before.tool, dict(before.arguments)

    def looked() -> None:
        try:
            sign = kernel.resolve(RunYes).look(heinzel, place, stamp, tool, arguments)
        except Exception as exc:  # noqa: BLE001 - a change that is done stays done, whatever a look says
            log_event(log, "heinzel.card.look_failed", level=logging.WARNING, error_type=type(exc).__name__)
            sign = None
        try:
            with store.locked(session) as chat:
                for each in chat.actions:
                    if each.id == action and each.look is not None and each.look.seen is None:
                        each.look.seen = now()
                        each.look.differs = None if sign is None else sign != each.look.sign
                        store.save(chat)
        except (HeinzelError, OSError) as exc:
            log_event(log, "heinzel.card.look_unkept", level=logging.WARNING, error_type=type(exc).__name__)

    context = contextvars.copy_context()
    worker = threading.Thread(target=context.run, args=(looked,), name="second-look", daemon=True)
    worker.start()
    worker.join(PATIENCE)


__all__ = ["ActionLook", "look_again", "look_of"]
