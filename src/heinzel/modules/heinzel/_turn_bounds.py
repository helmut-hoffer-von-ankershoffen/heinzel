"""What keeps a long turn going: old tool results shortened, a hung request ended, a loop noticed.

A turn sends its whole conversation with every model request, so tool results pile up until the model or its bridge
refuses the size. Above `SHORTEN_ABOVE` every result but the newest becomes one line, all at once. What was shortened
stays exactly as it is until the next such step: a provider's cache of the conversation's beginning then holds in
between, and a small change on every request would lose it each time. Only what is sent changes; the turn's own
messages and the journal keep every result whole (ADR 0122).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.capabilities.abstract import WrapModelRequestHandler
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext

from heinzel import HeinzelError
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.spec._ai_model_types import TOO_LONG, TOO_LONG_STATUS

SHORTEN_ABOVE = 160_000
"""The size of a turn's messages, as sent, above which its older tool results are shortened."""
KEEP_NEWEST = 40_000
"""How much of the newest tool results stays whole; the very newest always does."""
WORTH_IT = 20_000
"""A step that would free less than this waits: it would cost the cache more than it saves."""
SHORT = 500
"""A result this small is never shortened: its line would be hardly smaller."""
PICTURE = 8_000
"""What a picture weighs, in the same measure."""
PICTURE_GONE = "[An earlier picture, left out here to save room.]"
SAME_CALL = 5
"""The same call with the same arguments this often in a row is a loop, not work."""
_ARGUMENTS = 160


class RequestTimedOutError(HeinzelError):
    """One model request took longer than a turn allows; the turn ends with what it has."""

    def __init__(self, seconds: float) -> None:
        """Say how long it was waited for."""
        super().__init__(f"The AI did not answer within {seconds / 60:g} minutes")


def _sent(text: str) -> int:
    """The size of a text as the bridge sends it: JSON in ASCII, where an umlaut takes six bytes."""
    return len(json.dumps(text, ensure_ascii=True))


def _content(part: ToolReturnPart) -> str:
    return part.content if isinstance(part.content, str) else part.model_response_str()


def _pictures(part: object) -> int:
    """How many pictures a part shows the model."""
    if not isinstance(part, UserPromptPart) or isinstance(part.content, str):
        return 0
    return sum(isinstance(item, BinaryContent) for item in part.content)


def _weight(message: ModelMessage) -> int:
    total = 0
    for part in message.parts:
        if isinstance(part, ToolReturnPart):
            total += _sent(_content(part))
        elif isinstance(part, ToolCallPart):
            total += _sent(part.args_as_json_str())
        elif isinstance(part, UserPromptPart) and not isinstance(part.content, str):
            total += sum(PICTURE if isinstance(item, BinaryContent) else _sent(str(item)) for item in part.content)
        else:
            content = getattr(part, "content", "")
            total += _sent(content) if isinstance(content, str) else 0
    return total


def weight(messages: Sequence[ModelMessage]) -> int:
    """How large a turn's messages are, without its instructions and tools."""
    return sum(_weight(message) for message in messages)


Did = Callable[[str, Mapping[str, object], str], Literal["read", "change", "proposal"]]
"""What a call did, by its tool, its arguments and its answer (`_direct_tools.what_it_did`)."""


def _line(part: ToolReturnPart, call: ToolCallPart | None, did: Did) -> str | None:
    """What replaces a result: what was called, whether it worked and how large the answer was.

    None for a proposal: its own words say that it waits for the person and must not be called again. Only a look-up
    is offered again, never a change.
    """
    content = _content(part)
    kind = did(part.tool_name, call.args_as_dict() if call is not None else {}, content)
    if kind == "proposal":
        return None
    arguments = call.args_as_json_str() if call is not None else ""
    shown = arguments if len(arguments) <= _ARGUMENTS else arguments[:_ARGUMENTS] + "…"
    failed = content.startswith("Error: ")
    then = (
        " Call it again if you need it." if kind == "read" else "" if failed else " It is done; do not call it again."
    )
    return (
        f"[Left out here to save room: {part.tool_name} {shown} {'failed' if failed else 'worked'}, "
        f"its answer had {len(content)} characters.{then}]"
    )


def too_large(error: Exception) -> bool:
    """Whether a model refused a request for its size, by its kind and status only, never by showing its words."""
    if isinstance(error, ModelHTTPError):
        return error.status_code in TOO_LONG_STATUS and TOO_LONG.search(str(error.body)) is not None
    return str(getattr(error, "reason", "")) == "too-long"


def reopen(model: Model) -> None:
    """Let Claude Code take the turn's next request though an earlier one was interrupted.

    Any other model takes it anyway. That of an hz up to 0.9.98 that has replaced its files can't, so it refuses the
    request, and hz writes the closing answer itself.
    """
    if (allowed := getattr(model, "reopen", None)) is not None:
        allowed()


@dataclass
class TurnBounds(AbstractCapability[TurnDeps]):
    """The bounds of one turn, shared by its work and its closing answer so the beginning they send is the same."""

    request_seconds: float
    did: Did = lambda _tool, _arguments, _answer: "change"
    looped: bool = field(default=False, init=False)
    _lines: dict[str, str] = field(default_factory=dict[str, str], init=False)
    """The one line each shortened result became, by its call; never changed once written."""
    _last: tuple[str, str] | None = field(default=None, init=False)
    _repeats: int = field(default=0, init=False)

    async def before_model_request(
        self, ctx: RunContext[TurnDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Send the conversation with its older results shortened, once it has grown past the bound."""
        del ctx  # The keyword names are fixed by Pydantic's public protocol.
        messages = self.shown(request_context.messages)
        if weight(messages) > SHORTEN_ABOVE and self._shorten(request_context.messages, KEEP_NEWEST, WORTH_IT):
            messages = self.shown(request_context.messages)
        return dataclasses.replace(request_context, messages=messages)

    async def wrap_model_request(
        self, ctx: RunContext[TurnDeps], *, request_context: ModelRequestContext, handler: WrapModelRequestHandler
    ) -> ModelResponse:
        """End one request that hangs.

        Raises:
            RequestTimedOutError: If the model did not answer in time.
            TimeoutError: If the model's own transport gave up; its kind is judged where every failure is.
        """
        del ctx
        limit = asyncio.timeout(self.request_seconds)
        try:
            async with limit:
                return await handler(request_context)
        except TimeoutError:
            if not limit.expired():
                raise
            raise RequestTimedOutError(self.request_seconds) from None

    async def on_model_request_error(
        self, ctx: RunContext[TurnDeps], *, request_context: ModelRequestContext, error: Exception
    ) -> ModelResponse:
        """A request refused for its size is shortened as far as it goes and sent once more; anything else stays."""
        del ctx
        # The context already went through `before_model_request`: what it holds is what was refused.
        if not too_large(error) or not self._shorten(request_context.messages, 0, 1):
            raise error
        return await request_context.model.request(
            self.shown(request_context.messages),
            request_context.model_settings,
            request_context.model_request_parameters,
        )

    async def after_model_request(
        self, ctx: RunContext[TurnDeps], *, request_context: ModelRequestContext, response: ModelResponse
    ) -> ModelResponse:
        """End the work when the model keeps asking for the very same call."""
        del request_context
        for part in response.parts:
            if not isinstance(part, ToolCallPart):
                continue
            call = (part.tool_name, json.dumps(part.args_as_dict(), sort_keys=True, default=str))
            self._repeats = self._repeats + 1 if call == self._last else 1
            self._last = call
            if self._repeats >= SAME_CALL:
                self.looped = True
                ctx.cancel()
                break
        return response

    def start_closing(self) -> None:
        """The closing answer is no part of a loop, whatever was called before it."""
        self._last, self._repeats = None, 0

    def shown(self, messages: Sequence[ModelMessage]) -> list[ModelMessage]:
        """The messages as they are sent: copies where a result was shortened, never a change to the turn's own."""
        if not self._lines:
            return list(messages)
        shown: list[ModelMessage] = []
        for message in messages:
            if not isinstance(message, ModelRequest):
                shown.append(message)
                continue
            results = [part for part in message.parts if isinstance(part, ToolReturnPart)]
            gone = bool(results) and all(part.tool_call_id in self._lines for part in results)
            parts: list[ModelRequestPart] = []
            for part in message.parts:
                if isinstance(part, ToolReturnPart) and part.tool_call_id in self._lines:
                    line = self._lines[part.tool_call_id]
                    short = ToolReturnPart(part.tool_name, line, part.tool_call_id, timestamp=part.timestamp)
                    short.outcome = part.outcome
                    parts.append(short)
                elif isinstance(part, UserPromptPart) and gone and _pictures(part):
                    parts.append(UserPromptPart(PICTURE_GONE, timestamp=part.timestamp))
                else:
                    parts.append(part)
            shown.append(dataclasses.replace(message, parts=parts))
        return shown

    def _shorten(self, messages: Sequence[ModelMessage], keep: int, worth: int) -> bool:
        """Turn all results but the newest `keep` bytes into lines, if that frees at least `worth`."""
        calls = {
            part.tool_call_id: part for message in messages for part in message.parts if isinstance(part, ToolCallPart)
        }
        kept = freed = 0
        newest = True
        lines: dict[str, str] = {}
        for message in reversed(messages):
            pictures = sum(_pictures(part) for part in message.parts) * PICTURE
            for part in reversed(message.parts):
                if not isinstance(part, ToolReturnPart) or part.tool_call_id in self._lines:
                    continue
                size = _sent(_content(part)) + pictures
                pictures = 0  # a picture weighs once, with the last of its message's results
                if newest or kept + size <= keep:
                    newest = False
                    kept += size
                    continue
                kept = keep  # everything older goes too: the whole part ahead of this one is one stable beginning
                if size > SHORT or any(_pictures(other) for other in message.parts):
                    line = _line(part, calls.get(part.tool_call_id), self.did)
                    if line is not None:
                        lines[part.tool_call_id] = line
                        freed += size - _sent(line)
        if freed < worth:
            return False
        self._lines.update(lines)
        return True
