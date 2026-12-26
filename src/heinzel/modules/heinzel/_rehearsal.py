"""A turn that nobody asked for: what the first answer would load and build for the first time is done before it.

With all packages loaded, the first turn of a process still took twice as long as the next one: for the parts of them
that wait until they are used, the schemas of all tools and the agent's first run. So one turn is run ahead. It asks no
AI, for its answer comes from here; it reads no conversation, writes nothing down and calls no tool.

It waits while any Heinzel works, and gives way as soon as a turn begins in this process: that one is somebody's.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._activity",
    "heinzel.modules.heinzel._engine",
    "heinzel.modules.heinzel._reply_stream",
]

import asyncio
import contextlib
import threading
from collections.abc import AsyncIterator, Coroutine, Iterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel

from heinzel.kernel._exposure import exposed
from heinzel.modules.heinzel import _engine, _interactive_turn, _long_turn, _plugin_turn, _user_chat
from heinzel.modules.heinzel._activity import run_counts
from heinzel.modules.heinzel._engine import TurnAuthority, TurnDeps, TurnLimits, run_turn
from heinzel.modules.heinzel._reply_stream import reply_streams
from heinzel.services.session._chat_policy import ChatTool, pydantic_ai_tools
from heinzel.spec._chat_tool_contracts import HEAD

if TYPE_CHECKING:
    from types import ModuleType

    from pydantic_ai.tools import Tool

    from heinzel import Kernel
    from heinzel.modules.heinzel._session_protocol import SessionRepository

NAME: Final = "rehearsal"
PAUSES: Final = (1, 2, 4, 8, 16, 32, 64, 128, 256)
"""Seconds between two looks while a Heinzel works. After the last one there is no rehearsal."""
LOOKS: Final = 0.01
"""Seconds after which a rehearsal that runs is ended, at the latest, once somebody asks something."""


def nobody_works(repository: "SessionRepository", asked: threading.Event) -> bool:
    """Wait until no Heinzel has a turn under way, here or in another process; False once somebody asks something.

    The journals say it. The lock of a turn is not tried: a question that comes at that moment would find it taken.
    """
    for pause in PAUSES:
        now = datetime.now(UTC)
        chats = [head.session for head in repository.heads() if not head.problem]
        if asked.is_set():
            return False
        if not any(run_counts(repository.control_read(session).events, now).running for session in chats):
            return True
        if asked.wait(pause):
            return False
    return False


def rehearse(kernel: "Kernel | None", model: Model | None, asked: threading.Event) -> bool:
    """Run one turn with the tools of `kernel`, and let `model` prepare a request it doesn't send.

    Returns:
        Whether it came to its end; it breaks off, at a step of some milliseconds, once `asked` is set.
    """
    tools: list[Tool[Any]] = []
    for _step in _steps(kernel, tools):
        if asked.is_set():
            return False
    if not asyncio.run(_unless(asked, _run(tools))):
        return False
    if model is not None:
        model.prepare_request(None, ModelRequestParameters(function_tools=[tool.tool_def for tool in tools]))
    return True


def _steps(kernel: "Kernel | None", tools: "list[Tool[Any]]") -> Iterator[None]:
    """Load what the imports of a turn's own files left waiting, then build the schema of each tool of a chat."""
    modules: tuple[ModuleType, ...] = (_user_chat, _interactive_turn, _engine, _long_turn, _plugin_turn)
    for module in modules:
        for name in list(vars(module)):
            yield
            getattr(module, name)
    if kernel is None:
        return
    for item in exposed(kernel, HEAD):
        yield
        tools += pydantic_ai_tools([ChatTool(kernel, item, NAME, attended=True)], pictures=True, observe=_nothing)


def _nothing(*_asked: object) -> str:
    return "This is a rehearsal."


async def _unless(asked: threading.Event, turn: Coroutine[Any, Any, None]) -> bool:
    """Run `turn` to its end, or end it once `asked` is set."""
    running = asyncio.ensure_future(turn)
    while not running.done():
        if asked.is_set():
            running.cancel()
        await asyncio.wait({running}, timeout=LOOKS)
    with contextlib.suppress(asyncio.CancelledError):
        running.result()
        return True
    return False


async def _answer(_messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[DeltaToolCalls]:
    yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args='{"report": "Good')}
    yield {0: DeltaToolCall(json_args=' morning."}')}


async def _run(tools: "list[Tool[Any]]") -> None:
    model = FunctionModel(stream_function=_answer, model_name=NAME)
    authority = TurnAuthority(
        principal_id=NAME, backend_id=NAME, binding_revision=1, grant_revision=1, policy_revision=1
    )
    await run_turn(
        model,
        TurnDeps(NAME, NAME, "asked", authority),
        "Good morning",
        instructions="Say good morning.",
        limits=TurnLimits(requests=1, total_tokens=None, output_tokens=None, timeout_seconds=30),
        checkpoint=lambda _checkpoint: None,
        dispatch=_nothing,
        capabilities=reply_streams(lambda _kind, _data: None, model),
        tools=tools,
    )
