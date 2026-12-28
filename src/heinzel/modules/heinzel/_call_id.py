"""Which call of the model hz is answering right now, so that the journal can say it (ADR 0242).

A Heinzel asks for several things at once, and they end in any order. The id the model gave each call goes into the
journal beside its name and its end. So whoever looks later finds what went into exactly this call and what came back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from pydantic import JsonValue
from pydantic_ai.capabilities import AbstractCapability

if TYPE_CHECKING:
    from pydantic_ai import RunContext, ToolDefinition
    from pydantic_ai.messages import ToolCallPart

_NOW: Final[ContextVar[str]] = ContextVar("heinzel_call_id", default="")
_VALID: Final = re.compile(r"[A-Za-z0-9_.:-]{1,128}")


@dataclass
class SaysWhichCall(AbstractCapability[Any]):
    """Says which call is being answered, for as long as its tool runs; each call has a task of its own."""

    async def before_tool_execute(
        self, ctx: "RunContext[Any]", *, call: "ToolCallPart", tool_def: "ToolDefinition", args: dict[str, Any]
    ) -> dict[str, Any]:
        """Keep the id; the arguments stay as they are."""
        del ctx, tool_def
        _NOW.set(call.tool_call_id if _VALID.fullmatch(call.tool_call_id) else "")
        return args


def call_id() -> dict[str, JsonValue]:
    """What the record of a call says beside its name: the id, when there is one."""
    now = _NOW.get()
    return {"id": now} if now else {}


__all__ = ["SaysWhichCall", "call_id"]
