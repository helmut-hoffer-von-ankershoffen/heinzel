"""Whether the model has read what a tool answer told it of the instruction files (`_instruction_turn`).

An answer of the model may name several calls. What the first one hears, the others beside it have not read.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._instruction_turn",
]

from typing import TYPE_CHECKING, override

from pydantic_ai.capabilities import AbstractCapability

from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._instruction_turn import TurnInstructions

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.models import ModelRequestContext


class Reads(AbstractCapability[TurnDeps]):
    """Counts the requests of a turn."""

    def __init__(self, turn: TurnInstructions) -> None:
        """`turn`: what this turn hears."""
        self._turn = turn

    @override
    async def before_model_request(
        self, ctx: "RunContext[TurnDeps]", request_context: "ModelRequestContext"
    ) -> "ModelRequestContext":
        """One more; the request goes out as it is."""
        del ctx
        self._turn.request = (self._turn.request or 0) + 1
        return request_context


def reads(tools: object) -> list[AbstractCapability[TurnDeps]]:
    """What a turn with these tools needs to know what its model has read."""
    turn = getattr(tools, "instructions", None)
    return [Reads(turn)] if isinstance(turn, TurnInstructions) else []


__all__ = ["Reads", "reads"]
