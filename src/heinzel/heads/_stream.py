"""Streaming an operation's events to a browser as server-sent events: the web head's one stream mechanism.

`POST /api/stream/<path>` runs the operation at `/api/<path>` with the same parameters and the same checks (token,
Host, Origin), and answers `text/event-stream`: the events the operation emits through `Progress.emitter()` as they
happen (`text`, `tool`, `task`), then `result` with the operation's JSON result, or `error` with the message a
`HeinzelError` carried. The page reads the stream with `fetch`, not `EventSource`, because only `fetch` sends the
`Authorization` header (ADR 0039); `web/src/api/stream.ts` is the reader. Other server pushes (notifications) should
use this format and that reader too (ADR 0045).
"""

import asyncio
import contextlib
import contextvars
import json
import logging
from collections.abc import AsyncGenerator, Callable, Generator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from fastapi.responses import StreamingResponse
from pydantic_core import to_jsonable_python

from heinzel.heads._presence import mark_authenticated_presence
from heinzel.kernel import CurrentUser, Emit, HeinzelError, OperationLet, Progress
from heinzel.kernel._errors import NotSupportedError, SubscriptionUsageLimitError

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel._logging import log_event
from heinzel.kernel._progress import Advance
from heinzel.kernel.ai._agent_writes import Caller, calling, person_caller

log = logging.getLogger(__name__)
_SINK: contextvars.ContextVar[Emit | None] = contextvars.ContextVar("hz_stream_sink", default=None)
WORK: contextvars.ContextVar[tuple[Callable[[], None], Callable[[], None]] | None] = contextvars.ContextVar(
    "hz_stream_work", default=None
)
"""Set by a head that must know while work runs (the web head's automatic updates, ADR 0116): called with the
operation's start and end in its worker thread, which can outlive the stream when the browser leaves."""
END = "end"
HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
HEARTBEAT_SECONDS = 15
"""Keep authenticated operation streams alive across proxies while their work is quiet."""


class StreamProgress(Progress):
    """The web head's `Progress`: events go to the stream of the request whose operation emits them, else nowhere."""

    @contextmanager
    def task(self, description: str, total: float | None = None) -> Generator[Advance]:
        """Announce `description` to the stream, if any.

        Yields:
            A function that drops the amount of work done; the stream shows the task, not a bar.
        """
        del total
        sink = _SINK.get()
        if sink is not None:
            sink("task", {"text": description})
        yield lambda _amount: None

    def emitter(self) -> Emit:
        """The stream of the request running on this thread, or a function that drops events."""
        sink = _SINK.get()
        return sink if sink is not None else _drop


def _drop(kind: str, data: Mapping[str, object]) -> None:
    del kind, data


def error_body(exc: HeinzelError, *, private: bool) -> dict[str, str]:
    """What a call answers for `exc`: its message, and the code the app acts on; the same on a stream (`error`)."""
    if private and isinstance(exc, SubscriptionUsageLimitError):
        return {"error": SubscriptionUsageLimitError.message, "code": "subscription_usage_limit"}
    if isinstance(exc, NotSupportedError):
        return {"error": str(exc), "code": "not_supported", "capability": exc.capability, "method": exc.method}
    return {"error": str(exc)}


def frame(kind: str, data: object) -> str:
    """One server-sent event: `event: <kind>` and its data as one line of JSON."""
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


def _hold() -> Callable[[], None]:
    """Tell the head that work starts (`WORK`); the function that says it ended."""
    hold = WORK.get()
    if hold is None:
        return lambda: None
    hold[0]()
    return hold[1]


def request_person(kernel: "_head_view.HeadKernel") -> Caller | None:
    """The signed-in person as caller; a request without a human authentication has no caller (ADR 0162)."""
    try:
        return person_caller(kernel.resolve(CurrentUser).context().authentication)
    except HeinzelError:
        return None


def streamed(
    kernel: "_head_view.HeadKernel", operation: OperationLet, arguments: dict[str, Any], *, module: str = ""
) -> StreamingResponse:
    """Run `operation` in a worker thread and stream its events, then its result or error."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue()
    caller = request_person(kernel)  # read on the request's own thread, where the head authenticated it

    def emit(kind: str, data: Mapping[str, object]) -> None:
        with contextlib.suppress(RuntimeError):  # the loop closed: the browser left, nobody reads any more
            loop.call_soon_threadsafe(queue.put_nowait, (kind, dict(data)))

    release = _hold()

    def work() -> None:
        _SINK.set(emit)
        try:
            mark_authenticated_presence(kernel, module)
            with calling(caller):
                result = kernel.invoke(operation, **arguments)
            emit("result", {"data": to_jsonable_python(result, fallback=str)})
        except HeinzelError as exc:
            emit("error", error_body(exc, private=operation.private))
        except Exception:  # noqa: BLE001 - the browser gets a plain error; the event keeps the trace
            log_event(log, "stream.operation.failed", level=logging.ERROR, exc_info=True, operation=operation.name)
            emit("error", {"error": f"{operation.name} failed with a bug; the log of `hz ui serve` says why."})
        finally:
            emit(END, {})
            release()

    loop.run_in_executor(None, contextvars.copy_context().run, work)

    async def events() -> AsyncGenerator[str]:
        while True:
            try:
                kind, data = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
            except TimeoutError:
                # A task event starts the response promptly; comments keep an otherwise quiet, long install alive
                # without exposing synthetic progress to the operation's event consumer.
                yield ": keep-alive\n\n"
                continue
            if kind == END:
                return
            yield frame(kind, data)

    return StreamingResponse(events(), media_type="text/event-stream", headers=HEADERS)
