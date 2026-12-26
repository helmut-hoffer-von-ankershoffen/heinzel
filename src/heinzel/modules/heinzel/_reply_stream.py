"""A Heinzel's reply as the model writes it: the fields of the outcome people read, relayed while they stream.

A turn's model answers with hz's typed `Outcome`: through Pydantic AI's output tool, or as JSON text when the model
takes no forced tool choice, as Claude doesn't once it thinks for itself. Either way the reply people read is in
fields of that JSON (`_answer_said`). This capability listens to Pydantic AI's own run events (listening is what makes
`AgentRun.next()` stream each model request), parses the outcome so far as partial JSON and relays the new text to the
screen (`_reply_shown`), the same event the old general chat streamed (ADR 0045, ADR 0159). When something comes in
front of what stands there, or a retried request starts the reply over, the whole text is sent again. What a request
leaves on the screen goes with the next one, and so do words beside the call of a tool: hz carries out the call and
drops them.

Nothing here is persisted: the journal keeps only the final, validated message (ADR 0122). A model that can't stream
gets no capability and answers whole; Claude Code's own words are read from its events (`_claude_pieces`).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._answer_said"]

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, cast

from pydantic_ai import RunContext
from pydantic_ai.messages import (
    AgentStreamEvent,
    FinalResultEvent,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ToolCallPart,
    ToolCallPartDelta,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import FunctionModel
from pydantic_core import from_json

from heinzel.kernel import Emit
from heinzel.modules.heinzel._answer_said import growing
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._reply_shown import ReplyShown

if TYPE_CHECKING:
    from pydantic_ai.models import ModelRequestContext


def streams(model: Model) -> bool:
    """Whether `model` answers a streamed request: it implements `request_stream`, with a function if it needs one."""
    if isinstance(model, FunctionModel):
        return model.stream_function is not None
    return type(model).request_stream is not Model.request_stream


def _fields(arguments: str, partial: "bool | Literal['trailing-strings']") -> dict[str, object]:
    try:
        value: object = from_json(arguments, allow_partial=partial)
    except ValueError:
        return {}
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def reply_text(arguments: str) -> str | None:
    """The reply in the outcome's JSON so far; None while none of its fields has begun, and for text that is no JSON."""
    return growing(_fields(arguments, "trailing-strings"), _fields(arguments, partial=True)) or None


@dataclass
class ReplyStream(ReplyShown):
    """Relay the reply of a streamed turn as it grows; drop everything else the model streams."""

    _arguments: dict[int, str] = field(default_factory=dict[int, str], init=False)
    """What was written so far, by part: a tool call's arguments or a text."""
    _calls: dict[int, str | None] = field(default_factory=dict[int, str | None], init=False)
    """The tool call each part is, None for a text."""
    _output: int | None = field(default=None, init=False)

    async def before_model_request(
        self, ctx: RunContext[TurnDeps], request_context: "ModelRequestContext"
    ) -> "ModelRequestContext":
        """Another request is made: whatever stands on the screen was no answer, and its parts are counted anew."""
        del ctx
        self._arguments.clear()
        self._calls.clear()
        self._output = None
        self.show("")
        return request_context

    async def on_event(self, ctx: RunContext[TurnDeps], *, event: AgentStreamEvent) -> None:
        """Follow the part that holds the outcome and relay the reply's new text."""
        del ctx  # The keyword names are fixed by Pydantic's public protocol.
        if isinstance(event, PartStartEvent):
            self._start(event)
        elif isinstance(event, PartDeltaEvent) and isinstance(event.delta, ToolCallPartDelta | TextPartDelta):
            self._delta(event.index, event.delta)
        elif isinstance(event, FinalResultEvent):
            texts = [index for index, call in self._calls.items() if call is None]
            called = [index for index, call in self._calls.items() if call is not None and call == event.tool_call_id]
            anyone = texts if event.tool_name is None else called or list(self._arguments)
            self._output = max(anyone, default=None)
            self._relay()

    def _start(self, event: PartStartEvent) -> None:
        if event.index == self._output:  # a new response reuses the index: its own output call is announced again
            self._output = None
        if isinstance(event.part, ToolCallPart):
            args = event.part.args  # the raw text so far: `args_as_json_str` would wrap a partial call as invalid
            self._arguments[event.index] = (
                args if isinstance(args, str) else "" if args is None else event.part.args_as_json_str()
            )
            self._calls[event.index] = event.part.tool_call_id
            self._relay()
        elif isinstance(event.part, TextPart):
            self._arguments[event.index], self._calls[event.index] = event.part.content, None
        else:
            self._arguments.pop(event.index, None)
            self._calls.pop(event.index, None)

    def _delta(self, index: int, delta: ToolCallPartDelta | TextPartDelta) -> None:
        if index not in self._arguments or (self._calls[index] is None) != isinstance(delta, TextPartDelta):
            return
        if isinstance(delta, TextPartDelta):
            self._arguments[index] += delta.content_delta
        elif isinstance(delta.args_delta, dict):
            self._arguments[index] = json.dumps(delta.args_delta)
        elif delta.args_delta:
            self._arguments[index] += delta.args_delta
        if isinstance(delta, ToolCallPartDelta) and delta.tool_call_id:
            self._calls[index] = delta.tool_call_id
        if index == self._output:
            self._relay()

    def _relay(self) -> None:
        if self._output is None:
            return
        if self._calls.get(self._output) is None and any(call is not None for call in self._calls.values()):
            self.show("")  # Pydantic AI carries out the calls of an answer and drops a text beside them
            return
        text = reply_text(self._arguments.get(self._output, ""))
        if text is not None:
            self.show(text)


def reply_streams(emit: Emit | None, model: Model) -> list[ReplyStream]:
    """The capability that relays `model`'s reply to `emit`, if anyone listens and the model streams; else none."""
    return [ReplyStream(emit)] if emit is not None and streams(model) else []
