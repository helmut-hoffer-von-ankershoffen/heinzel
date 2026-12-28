"""During long work a Heinzel hears of its surroundings behind a tool's result: one line, seldom, when it matters.

A question can take many minutes of work. Then hz looks behind each result whether something that matters to the work is
different: the net, the load, the power, the limit of the day, or the day itself. It says so at most once in ten minutes
and never asks an AI for it. The weather waits for the next question. The line lives as long as the turn: later turns
don't hear what a tool gave back, so the next question tells what is still so (`_senses`, ADR 0229).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._this_mac",
]

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ToolCallPart
from pydantic_ai.tools import ToolDefinition

from heinzel.modules.heinzel._beside import with_time
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._senses import SENSED, matters_now, news
from heinzel.modules.heinzel._this_mac import look_ahead

if TYPE_CHECKING:
    from pydantic_ai.capabilities.abstract import ValidatedToolArgs

    from heinzel.modules.heinzel._session_crud import SessionCrud

EVERY: Final = 600.0
"""Seconds from the start of the turn, or from the last line, until there may be one."""
_AT_WORK: Final = ("day", "load", "power", "net", "limit")
"""What matters to the work."""


@dataclass
class SensesAtWork(AbstractCapability[TurnDeps]):
    """Puts the line behind the result of a tool."""

    crud: "SessionCrud"
    session: str
    clock: Callable[[], float] = time.monotonic
    _said_at: float = field(default=0.0, init=False)
    _known: Mapping[str, Any] = field(default_factory=dict[str, Any], init=False)

    def __post_init__(self) -> None:
        """What the turn began with it has heard, or it was not worth a line."""
        self._said_at, self._known = self.clock(), matters_now(self.crud, self.session)

    async def after_tool_execute(
        self,
        ctx: RunContext[TurnDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: "ValidatedToolArgs",
        result: Any,  # noqa: ANN401 - Pydantic's own word for what a tool gives back
    ) -> Any:  # noqa: ANN401 - as above
        """The result, and behind it the line when there is one to say."""
        del ctx, call, tool_def, args
        look_ahead()  # so that one who looks itself up after minutes of work still finds its Mac as it is now
        return f"{result}\n\n{line}" if isinstance(result, str) and (line := self.line()) else result

    def line(self) -> str:
        """What is different and matters to the work; empty when nothing is, or it was said a moment ago."""
        if self.clock() - self._said_at < EVERY:
            return ""
        now = matters_now(self.crud, self.session)
        new = {what: said for what, said in news(now, self._known).items() if what in _AT_WORK}
        if now.get("day") != self._known.get("day"):
            new["day"] = now.get("day")
        if not new:
            return ""
        self._said_at, self._known = self.clock(), {**self._known, **new}
        return with_time(SENSED + json.dumps(new, ensure_ascii=False), self.crud.clock())
