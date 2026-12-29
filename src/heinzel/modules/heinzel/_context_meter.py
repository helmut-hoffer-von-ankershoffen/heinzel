"""Measures what goes to the AI with each request of a chat, so that a person sees how full its memory is (ADR 0203).

The AI counts the tokens of a request itself and says so with its answer. hz knows how long each part of that request
was. Both together say about how many tokens each part took, and how many the next question will take. No request is
made for it, and nothing of what was said is kept: lengths, counts and the names of the places tools come from.

The last measure of a turn stays in the conversation's journal; the ones before it only pass by on the answer's stream.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._claude_subscription_model",
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._context_kept",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._tool_words",
    "heinzel.modules.heinzel._turn_talk",
]

import asyncio
import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import ModelRequestContext, RunContext
from pydantic_ai._instrumentation import get_instructions
from pydantic_ai.capabilities import AbstractCapability, WrapModelRequestHandler
from pydantic_ai.messages import ModelResponse, UserPromptPart
from pydantic_ai.run import AgentRunResult

from heinzel.kernel import Emit
from heinzel.modules.heinzel._chat_diagnostics import TurnDiagnostics, instruction_length
from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
from heinzel.modules.heinzel._context_had import Heard, Taken, keep_had
from heinzel.modules.heinzel._context_kept import ANSWERING, CLAUDE_WINDOW, CONTEXT, OWN, Measured, Place
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._tool_words import ToolWords, tool_lines
from heinzel.modules.heinzel._turn_talk import files_in, length_of
from heinzel.modules.heinzel._turn_use import TurnMeter
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from pydantic_ai.tools import ToolDefinition

    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

_PARTS: Final = 3
"""`mcp__server__tool`: how a tool of an MCP server is named for a model."""


def _place_of(tool: str, sources: Mapping[str, tuple[str, str]]) -> str:
    if tool in sources:
        return sources[tool][0]
    parts = tool.split("__", _PARTS - 1)
    # What `mcp__external__` offers is hz's own way to the servers it only tells of.
    return parts[1] if len(parts) == _PARTS and parts[0] == "mcp" and parts[1] not in {OWN, "external"} else OWN


def _length_of(tools: "Iterable[ToolDefinition]", *, in_lines: bool) -> int:
    """How long the tools are for the AI; the way to Claude Code writes most of them in one line each."""
    if in_lines:
        return len(tool_lines(map(ToolWords.of, tools)))
    return sum(
        len(tool.name) + len(tool.description or "") + len(json.dumps(tool.parameters_json_schema)) for tool in tools
    )


@dataclass(eq=False)
class ContextMeter(AbstractCapability[TurnDeps]):
    """The measures of one turn of a chat, for its stream while it answers and for its journal at the end."""

    crud: "SessionCrud"
    meter: TurnMeter
    """Holds what the AI counted of each request, whichever way it came."""
    emit: Emit | None = None
    diagnostics: TurnDiagnostics | None = None
    """Knows which plugin or server a tool came from, and which servers the AI is only told of."""
    last: Measured | None = field(default=None, init=False)
    heard: Heard | None = field(default=None, init=False)
    _taken: Taken | None = field(default=None, init=False)
    """The request `last` measured."""

    def __post_init__(self) -> None:
        """Be found by whoever asks for this chat's context while it answers."""
        ANSWERING[self.meter.session] = self

    async def wrap_model_request(
        self, ctx: RunContext[TurnDeps], *, request_context: ModelRequestContext, handler: WrapModelRequestHandler
    ) -> ModelResponse:
        """Let the request pass, then keep what it was; a measure that fails never fails an answer."""
        del ctx
        before = len(self.meter.entries)
        response = await handler(request_context)
        try:
            if len(self.meter.entries) > before:
                self._measure(request_context)
        except Exception as exc:  # noqa: BLE001 - see above
            log_event(logger, "heinzel.context.unmeasured", level=logging.WARNING, error=broke(exc))
        return response

    def _measure(self, request: ModelRequestContext) -> None:
        entry = self.meter.entries[-1]
        tokens = self.meter.read
        if not tokens:
            return  # it said nothing of what it read
        by_plan = isinstance(request.model, ClaudeSubscriptionModel)
        parts = [part for message in request.messages for part in message.parts]
        asked = next((part for part in parts if isinstance(part, UserPromptPart)), None)
        said = asked.content if asked is not None else ""
        others = [part for part in parts if part is not asked]
        work = sum(len(str(getattr(part, "content", ""))) + len(str(getattr(part, "args", ""))) for part in others)
        offered = request.model_request_parameters
        rules = (instruction_length(request) or 0) + _length_of(offered.output_tools, in_lines=by_plan)
        by_place = self._by_place(offered.function_tools)
        places = self._places(by_place, in_lines=by_plan)
        # What a tool gives back counts otherwise than a talk, so the turn's first request says how hz's own part does.
        length = rules + length_of(said) + work + sum(place.length for place in places)
        rate = self.last.rate if self.last is not None else tokens / max(1, length)
        self.last = Measured(
            at=datetime.now(UTC),
            model=entry.model,
            access=entry.access,
            asked=getattr(self.meter, "asked", None),
            limit=getattr(request.model, "context_window", None) or (CLAUDE_WINDOW if by_plan else None),
            tokens=tokens,
            cached=entry.cache_read_tokens + entry.cache_write_tokens > 0,
            rules=rules,
            talk=length_of(said),
            files=files_in(said),
            work=work,
            places=places,
            rate=rate,
        )
        self._taken = Taken(
            rules=get_instructions(request.messages, offered) or "",
            form=list(offered.output_tools),
            places=by_place,
            waits=[place for place in places if place.name not in by_place],
            as_lines=by_plan,
            said=said,
            work=work,
        )
        if self.emit is not None:
            self.emit("context", {"turn": self.meter.turn, "used": tokens, "limit": self.last.limit})

    def _by_place(self, tools: "list[ToolDefinition]") -> "dict[str, list[ToolDefinition]]":
        sources: Mapping[str, tuple[str, str]] = getattr(self.diagnostics, "tool_sources", {})
        by_place: dict[str, list[ToolDefinition]] = {}
        for tool in tools:
            by_place.setdefault(_place_of(tool.name, sources), []).append(tool)
        return by_place

    def _places(self, by_place: "dict[str, list[ToolDefinition]]", *, in_lines: bool) -> list[Place]:
        found = [Place(name=n, tools=len(t), length=_length_of(t, in_lines=in_lines)) for n, t in by_place.items()]
        told_of: list[dict[str, Any]] = getattr(self.diagnostics, "servers", [])
        return found + [
            Place(
                name=str(each["name"]),
                tools=each.get("cached_tool_count") or 0,
                length=0,
                waits=each.get("cached_tool_letters"),
            )
            for each in told_of
            if not each["internal"] and not each["offered"] and str(each["name"]) not in by_place
        ]

    async def after_run(self, ctx: RunContext[TurnDeps], *, result: AgentRunResult[Any]) -> AgentRunResult[Any]:
        """Write the last measure into the conversation's journal; the answer is there already, so it never fails."""
        del ctx
        if self.last is not None:
            await asyncio.to_thread(self._keep, self.last)
        return result

    def _keep(self, last: Measured) -> None:
        turn = self.meter.turn
        try:
            with self.crud.repository.control_writer(self.meter.session) as writer:
                body = immutable_body(writer, "chat-context", last.model_dump(mode="json"), control=True)
                key = f"context-{turn}-{len(self.meter.entries)}"  # a closing answer is a run of its own
                writer.append(CONTEXT, key=key, turn=turn, data=body.model_dump(mode="json"))
        except Exception as exc:  # noqa: BLE001 - see above
            log_event(logger, "heinzel.context.unkept", level=logging.WARNING, error=broke(exc))
        try:
            if self._taken is not None:
                keep_had(
                    self.crud,
                    self.meter.session,
                    turn,
                    self._taken,
                    last,
                    self.heard,
                    f"had-{turn}-{len(self.meter.entries)}",
                )
        except Exception as exc:  # noqa: BLE001 - see above
            log_event(logger, "heinzel.context.had_unkept", level=logging.WARNING, error=broke(exc))
