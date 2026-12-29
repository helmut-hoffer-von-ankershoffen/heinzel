"""What keeps a long turn going: room for what it read, a hung request ended, a loop noticed, words before a limit.

A turn sends its whole conversation with every model request, so tool results pile up until the model or its bridge
refuses the size. As long as they fit, all of them stay whole: each step is kept in the provider's cache, where the next
one reads it at a tenth of the price. Above `most` every result but the newest becomes its beginning behind one line,
all at once. That line says that it was read, and never invites to read it again: a model that was invited read 17
papers 53 times and had no money left for its answer. What was shortened stays exactly as it is until the next such
step, for a small change on every request would lose the cache each time. Only what is sent changes; the turn's own
messages and the journal keep every result whole (ADR 0122, ADR 0203).

What a server outside hz was asked once in a turn it is not asked again. hz's own tools are: they tell how things stand
at this moment, and a page or a job may have gone on since.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_limits",
    "heinzel.modules.heinzel._direct_tools",
    "heinzel.modules.heinzel._instruction_turn",
]

import asyncio
import dataclasses
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.capabilities.abstract import ValidatedToolArgs, WrapModelRequestHandler, WrapToolExecuteHandler
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    BinaryContent,
    ModelMessage,
    ModelRequest,
    ModelRequestPart,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    ToolSearchReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RunUsage

from heinzel import HeinzelError
from heinzel.modules.heinzel._answer_limits import counted
from heinzel.modules.heinzel._direct_tools import REFUSED
from heinzel.modules.heinzel._engine import TurnDeps, TurnLimits
from heinzel.modules.heinzel._instruction_turn import stays_whole
from heinzel.modules.heinzel._side_by_side import ALONE, Group, InOrder, in_the_record
from heinzel.modules.heinzel._turn_pace import TALK_ANYWHERE, WORK_ANYWHERE
from heinzel.spec._ai_model_types import TOO_LONG, TOO_LONG_STATUS

if TYPE_CHECKING:
    from pydantic_ai.settings import ModelSettings

KEEP: Final = 4
"""One part in so many of the room stays whole for the newest tool results; the very newest always does."""
WORTH_IT = 20_000
"""A step that would free less than this waits: it would cost the cache more than it saves."""
BEGINNING = 1_500
"""How many letters of an older result stay, so that the model still knows what it was."""
SHORT = 500
"""A result this much longer than that is worth its line; a smaller one stays whole."""
NEAR: Final = 0.8
"""From this share of the most tokens on a turn answers with what it has (in dollars: `_key_limit.NEAR`)."""
NOW: Final = (
    "hz says: this answer is about to reach one of the limits for what you may cost, so it ends here. Call no more "
    "tools. Answer the person now, in plain words and in the language of the conversation: what you found, what is "
    "still open, and in half a sentence that you stopped shortly before a limit for your costs; you don't know which "
    "one. Claim nothing that the results above do not show. The person can tell you to go on."
)
"""What a model hears that would otherwise reach a limit without a word for the person."""
TOO_LATE: Final = (
    "Not run: this answer is about to reach a limit for what you may cost. Answer the person now with what you have."
)
_OUTSIDE: Final = "mcp__"
_OWN: Final = "mcp__hz__"
"""A tool of a server outside hz has the first in its name, and not the second."""
AGAIN: Final = "You asked this before in this answer, so hz did not ask again. "
PICTURE = 8_000
"""What a picture weighs, in the same measure."""
PICTURE_GONE = "[An earlier picture, left out here to save room.]"
SAME_CALL = 5
"""The same call with the same arguments this often in a row is a loop, not work."""
_ARGUMENTS = 160
_SAID_OUTSIDE: Final = "Output of the MCP server "
_FRAME: Final = 3
"""How hz begins what a server outside it said, and how many lines stand before those words (`_chat_policy`)."""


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


def _long_talk(messages: Sequence[ModelMessage]) -> int:
    """How much larger the talk before the question is than it is with every model: no result is shortened for it."""
    first = messages[0].parts if messages else ()
    return max(
        0, sum(_weight(ModelRequest([part])) for part in first if isinstance(part, UserPromptPart)) - TALK_ANYWHERE
    )


def weight(messages: Sequence[ModelMessage]) -> int:
    """How large a turn's messages are, without its instructions and tools."""
    return sum(_weight(message) for message in messages)


def _failed(answer: str) -> bool:
    """Whether a call failed: hz says so first, for a server outside hz behind the frame around that server's words.

    A server that begins its words like that itself wins no more than a second question.
    """
    if answer.startswith(_SAID_OUTSIDE):
        answer = answer.split("\n", _FRAME)[-1]
    return answer.startswith(REFUSED)


Did = Callable[[str, Mapping[str, object], str], Literal["read", "change", "proposal"]]
"""What a call did, by its tool, its arguments and its answer (`_direct_tools.what_it_did`)."""


def _line(part: ToolReturnPart, call: ToolCallPart | None, did: Did, beginning: int) -> str | None:
    """What replaces a result: what was called, whether it worked, how large the answer was, and how it began.

    None for a proposal: its own words say that it waits for the person and must not be called again. Nothing is
    offered again: what a look-up said was read, and a change is done.
    """
    content = _content(part)
    kind = did(part.tool_name, call.args_as_dict() if call is not None else {}, content)
    if kind == "proposal":
        return None
    arguments = call.args_as_json_str() if call is not None else ""
    shown = arguments if len(arguments) <= _ARGUMENTS else arguments[:_ARGUMENTS] + "…"
    failed = _failed(content)
    then = "" if failed else "You have read it already." if kind == "read" else "It is done; do not call it again."
    said = (
        f"[Shortened here to save room: {part.tool_name} {shown} {'failed' if failed else 'worked'}, "
        f"its answer had {len(content)} characters. {then}".rstrip()
    )
    return f"{said} It began:]\n{content[:beginning].rstrip()}…" if beginning else f"{said}]"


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
    most: int = WORK_ANYWHERE
    """How large the turn's messages may be, as sent and with an ordinary talk, before older results are shortened."""
    near: Callable[[], bool] | None = None
    """Whether the person's limit in dollars is near; None where nobody pays for the answer by itself."""
    limits: TurnLimits | None = None
    """Those of the turn, for the most tokens it may use."""
    group: Callable[[str, Mapping[str, object]], Group] = lambda _tool, _arguments: ALONE
    """Which calls of one answer a call may run beside (`_side_by_side.py`)."""
    looped: bool = field(default=False, init=False)
    _lines: dict[str, str] = field(default_factory=dict[str, str], init=False)
    """What each shortened result became, by its call; changed only when a model refuses the whole for its size."""
    _asked: dict[str, tuple[str, object]] = field(default_factory=dict[str, tuple[str, object]], init=False)
    """What servers outside hz were asked since the turn last changed something: the call, and what it gave back."""
    _asking: dict[str, asyncio.Event] = field(default_factory=dict[str, asyncio.Event], init=False)
    """What they are being asked now; set when the answer is there, or when there is none."""
    _order: InOrder = field(default_factory=InOrder, init=False)
    _told: int | None = field(default=None, init=False)
    """Behind which message the model was told to answer now."""
    _used: int = field(default=0, init=False)
    _whole: Sequence[ModelMessage] = field(default=(), init=False)
    """The turn's messages up to the last request, every result whole."""
    _last: tuple[str, str] | None = field(default=None, init=False)
    _repeats: int = field(default=0, init=False)

    async def before_model_request(
        self, ctx: RunContext[TurnDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Send the conversation with its older results shortened, once it has grown past the bound.

        Near a limit the model is told to answer now, and from its second step on what it read is kept in the cache.
        """
        if self._told is None and await self._is_near(ctx.usage):
            self._told = len(request_context.messages) - 1
        self._whole = request_context.messages
        messages = self.shown(self._whole)
        if weight(messages) - _long_talk(messages) > self.most and self._shorten(
            self._whole, self.most // KEEP, WORTH_IT
        ):
            messages = self.shown(self._whole)
        settings = request_context.model_settings
        if len(messages) > 1 and request_context.model.system == "anthropic":
            settings = cast("ModelSettings", {**(settings or {}), "anthropic_cache_messages": True})
        return dataclasses.replace(request_context, messages=messages, model_settings=settings)

    async def _is_near(self, usage: RunUsage) -> bool:
        """Whether one step more could end the turn without a word: for the next one reads no less."""
        if not usage.total_tokens:
            return False  # nothing was asked yet
        if self.limits is not None and (most := self.limits.total_tokens) is not None:
            used = counted(self.limits, usage)
            last, self._used = used - self._used, used
            if used >= NEAR * most or used + last >= most:
                return True
        return self.near is not None and await asyncio.to_thread(self.near)

    async def wrap_tool_execute(
        self,
        ctx: RunContext[TurnDeps],
        *,
        call: ToolCallPart,
        tool_def: ToolDefinition,
        args: ValidatedToolArgs,
        handler: WrapToolExecuteHandler,
    ) -> Any:  # noqa: ANN401 - Pydantic's own word for what a tool gives back
        """Run a call, unless the turn is about to end or a server outside hz has answered the very same one.

        Looks run side by side; a call that may change something runs alone (`InOrder`).
        """
        del ctx
        if self._told is not None:
            return TOO_LATE
        name = tool_def.name
        async with self._order.turn(self.group(name, args), noted=name.startswith(_OUTSIDE)):
            if name.startswith(_OUTSIDE) and not name.startswith(_OWN):
                return await self._once(call, name, args, handler)
            given: Any = ""
            try:
                given = await handler(args)
            finally:
                if self.did(name, args, str(given)) == "change":
                    self._asked.clear()  # what is asked after a change may have another answer
            return given

    async def _once(
        self, call: ToolCallPart, name: str, args: ValidatedToolArgs, handler: WrapToolExecuteHandler
    ) -> Any:  # noqa: ANN401 - Pydantic's own word for what a tool gives back
        """Ask a server outside hz, or point to its answer when the turn has asked it the very same before."""
        asked = json.dumps([name, args], sort_keys=True, default=str)
        while (asking := self._asking.get(asked)) is not None:
            in_the_record()  # it may never ask itself: nobody behind it waits for that
            await asking.wait()  # the same look runs beside this one
        if asked in self._asked:
            first, kept = self._asked[asked]
            return f"{AGAIN}{kept if first in self._lines else 'The answer stands above, whole.'}"
        self._asking[asked] = there = asyncio.Event()
        try:
            given = await handler(args)
            if isinstance(given, str) and not _failed(given) and self.did(name, args, given) == "read":
                self._asked[asked] = (call.tool_call_id, given)
        finally:
            del self._asking[asked]
            there.set()
        return given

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
        refused = weight(request_context.messages)
        if not too_large(error) or not self._shorten(self._whole, 0, 1, 0):
            raise error
        if weight(messages := self.shown(self._whole)) >= refused:
            raise error
        return await request_context.model.request(
            messages,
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
        """The closing answer is no part of a loop, whatever was called before it, and is told why it ends."""
        self._last, self._repeats = None, 0
        self.near, self.limits = None, None

    def shown(self, messages: Sequence[ModelMessage]) -> list[ModelMessage]:
        """The messages as they are sent: copies where a result was shortened, never a change to the turn's own."""
        if not self._lines and self._told is None:
            return list(messages)
        shown: list[ModelMessage] = []
        for number, message in enumerate(messages):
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
            if number == self._told:
                parts.append(UserPromptPart(NOW))
            shown.append(dataclasses.replace(message, parts=parts))
        return shown

    def _shorten(self, messages: Sequence[ModelMessage], keep: int, worth: int, beginning: int = BEGINNING) -> bool:
        """Turn all results but the newest `keep` bytes into their beginning, if that frees at least `worth`.

        Without a `beginning` those go down to their line too that had kept theirs.
        """
        calls = {
            part.tool_call_id: part for message in messages for part in message.parts if isinstance(part, ToolCallPart)
        }
        kept = freed = 0
        newest = True
        lines: dict[str, str] = {}
        for message in reversed(messages):
            pictures = sum(_pictures(part) for part in message.parts) * PICTURE
            for part in reversed(message.parts):
                # What a search found stays: it is what makes those tools callable.
                if not isinstance(part, ToolReturnPart) or isinstance(part, ToolSearchReturnPart):
                    continue
                if beginning and part.tool_call_id in self._lines:
                    continue
                size = _sent(_content(part)) + pictures
                pictures = 0  # a picture weighs once, with the last of its message's results
                if newest or kept + size <= keep:
                    newest = False
                    kept += size
                    continue
                kept = keep  # everything older goes too: the whole part ahead of this one is one stable beginning
                # The instruction files of a folder count for the whole turn, so they stay as long as anything does.
                stays = beginning and not part.tool_name.startswith(_OUTSIDE) and stays_whole(_content(part))
                if size > beginning + stays + SHORT or any(_pictures(other) for other in message.parts):
                    line = _line(part, calls.get(part.tool_call_id), self.did, beginning + stays)
                    if line is not None:
                        lines[part.tool_call_id] = line
                        freed += size - _sent(line)
        if freed < worth:
            return False
        self._lines.update(lines)
        return True
