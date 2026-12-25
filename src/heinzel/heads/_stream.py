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

from heinzel.heads._error_body import error_body
from heinzel.heads._presence import mark_authenticated_presence
from heinzel.kernel import CurrentUser, Emit, HeinzelError, OperationLet, Progress
from heinzel.services.core._error_kind import broke

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel._logging import log_event
from heinzel.kernel._progress import Advance
from heinzel.kernel.ai._agent_writes import Caller, calling, person_caller
from heinzel.services.core import _activity_recorder as activity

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

    def __init__(self, ends: Callable[[], bool] | None = None) -> None:
        """`ends` says that the server is about to stop, so long work closes by itself (`ending`)."""
        self._ends = ends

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

    def ending(self) -> Callable[[], bool]:
        """Whether the server that runs this request is about to stop."""
        return self._ends if self._ends is not None else super().ending()


def _drop(kind: str, data: Mapping[str, object]) -> None:
    del kind, data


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
            # The stream endpoint's work runs here, on the worker thread its CPU time is read from (ADR 0184).
            with calling(caller), activity.head("rest"):
                result = kernel.invoke(operation, **arguments)
            emit("result", {"data": to_jsonable_python(result, fallback=str)})
        except HeinzelError as exc:
            emit("error", error_body(exc, private=operation.private))
        except Exception as exc:  # noqa: BLE001 - the browser gets a plain error; the event says which and where
            log_event(log, "stream.operation.failed", level=logging.ERROR, operation=operation.name, error=broke(exc))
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
