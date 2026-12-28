"""A person's Stop counts from the moment they press it, wherever their answer stands at that moment.

The wish itself is a record that any process reads (`_turn_stop.py`). Beside it:

- An answer that runs in this process hears of it at once, not only when it looks for it the next time.
- A message whose answer has not begun, because hz still prepares it or it waits for its turn, gets its end from the
  Stop itself. The record decides which came first, so no AI is asked for a message that has its end.
- Whoever pressed gets that end back, with the words so far, or hears which step has to end first.
- The next message waits a moment for the conversation while a stopped answer puts its things away.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._turn_activity",
]

import asyncio
import contextlib
import hashlib
import threading
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from pydantic import Field

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import RequestId, SessionId, SessionMessage
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import StopWatch, TurnWork, stop_wanted
from heinzel.modules.heinzel._user_chat_models import UserChatAnswer
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic_ai.capabilities import AbstractCapability

    from heinzel.kernel import Emit
    from heinzel.modules.heinzel._engine import TurnDeps
    from heinzel.modules.heinzel._session_crud import SessionCrud

NOTHING_YET: Final = "You stopped this answer. Nothing was done yet."
"""The whole answer of a turn that was stopped before it did or said anything."""
_AT_ONCE = 0.3
"""How long a Stop waits before it says which step has to end first, in seconds."""
_AT_MOST = 1.5
"""How long a Stop waits for the end of the answer before it goes back without it."""
_PUTS_AWAY = 90.0
"""How long the next message waits for a stopped answer: a change that has begun gets a minute to end."""
_DAY = 86_400.0


class StoppedTurn(BaseModel):
    """What became of a Stop: the end of the answer, or what has to end first."""

    session_id: SessionId = Field(description="The authenticated owner's durable agent session.")
    request_id: RequestId = Field(description="The accepted request whose answer should stop.")
    stopping: bool = Field(description="This Stop ends the turn; false when it had already ended.")
    answer: SessionMessage | None = Field(
        default=None, description="The answer as it ended, with the words so far; absent while a step has to end first."
    )
    finishing: list[str] = Field(default=[], description="The changes that have begun and are finished first.")


class StoppableWork(TurnWork):
    """The work of one answer from its first moment on: also what comes before it begins can be left."""

    def __init__(self) -> None:
        """Nothing is known yet but that somebody waits for the answer."""
        super().__init__()
        self.over = threading.Event()
        """Whether the answer has its end and the conversation is free again."""
        self._watched = False

    def begins(self, ends: Callable[[], bool], tell: Callable[[int, str, bool], None] | None) -> "StoppableWork":
        """Everything is prepared: how the end of this process is noticed, and who hears of every step."""
        self._ends, self._tell_step = ends, tell
        return self

    def steers(
        self, crud: "SessionCrud", session: str, turn: str, emit: "Emit | None"
    ) -> "list[AbstractCapability[TurnDeps]]":
        """Hands this work what its person writes while it runs (`_steer.py`)."""
        from heinzel.modules.heinzel._steer import Steer  # noqa: PLC0415 - only during a turn

        return [Steer(crud, session, turn, self, emit)]

    @contextlib.asynccontextmanager
    async def watching(self, wanted: Callable[[], bool]) -> AsyncGenerator[None]:
        """Look for a Stop once, however many parts of the work ask for it.

        Yields:
            Nothing.
        """
        if self._watched:
            yield
            return
        self._watched = True
        async with super().watching(wanted):
            yield


_hears: dict[tuple[str, str], StoppableWork] = {}
"""The answers that this process works on, by conversation and turn."""


@contextlib.contextmanager
def _listening(session: str, turn: str, work: StoppableWork) -> Generator[None]:
    key = (session, turn)
    first = _hears.setdefault(key, work) is work  # a second request for the same answer is refused in a moment
    try:
        yield
    finally:
        if first:
            _hears.pop(key, None)
        work.over.set()


def asked_for(session: str, turn: str) -> bool:
    """Whether a request in this process waits for the answer of `turn`, or works on it."""
    return (session, turn) in _hears


def _ends_before_it_begins(crud: "SessionCrud", session: str, request: str) -> SessionMessage | None:
    """Give a message its end if its answer has not begun; None when it has, or when the message was set aside."""
    repo, turn = crud.repository, interactive_turn_id(request)
    with repo.control_writer(session) as writer:
        events = [event for event in repo.control_read(session).events if event.key == turn]
        if any(event.kind in {"interactive.started", "interactive.abandoned"} for event in events):
            return None
        ended = reply_in(events, turn)
        if ended is None:
            reply = SessionMessage(
                id="reply-" + hashlib.sha256(request.encode()).hexdigest(),
                seq=1,
                turn_id=turn,
                role="assistant",
                text=NOTHING_YET,
                at=datetime.now(UTC),
                status="interrupted",
                ending="stopped",
            )
            body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
            data = {"message_id": reply.id, **body.model_dump(mode="json")}
            ended = writer.append("message.replied", key=turn, turn=turn, data=data)
    return crud.read_message(session, ended)


def message_in(events: list[SessionEvent], request: str) -> SessionEvent | None:
    """The record of the message hz took under `request`, if it took one."""
    return next(
        (event for event in events if event.kind == "message.accepted" and event.key == f"message-{request}"), None
    )


def reply_in(events: list[SessionEvent], turn: str) -> SessionEvent | None:
    """The record of the answer of `turn`, if it has one."""
    return next((event for event in events if event.kind == "message.replied" and event.key == turn), None)


def reply_of(crud: "SessionCrud", session: str, turn: str) -> SessionMessage | None:
    """The answer of `turn`, if it has its end."""
    found = reply_in(list(crud.repository.control_read(session).events), turn)
    return crud.read_message(session, found) if found is not None else None


def end_now(
    crud: "SessionCrud", session: str, request: str, title: Callable[[str], str]
) -> tuple[SessionMessage | None, list[str]]:
    """End the answer to `request`, whose Stop is on record: how it ended, or the titles of what has to end first."""
    turn = interactive_turn_id(request)
    work = _hears.get((session, turn))
    ended = _ends_before_it_begins(crud, session, request)
    if work is not None:
        work.end("stopped")
        if ended is None and not work.over.wait(_AT_ONCE) and not work.writing():
            work.over.wait(_AT_MOST - _AT_ONCE)
        writing = [] if work.over.is_set() else work.writing()
        return ended or reply_of(crud, session, turn), [title(name) for name in writing]
    until = time.monotonic() + _AT_MOST  # another process works on it, and looks for the Stop
    while ended is None and time.monotonic() < until:
        ended = reply_of(crud, session, turn)
        if ended is None:
            time.sleep(0.05)
    return ended, []


async def unless_stopped(
    crud: "SessionCrud", session: str, request: str, work: StoppableWork, answer: Coroutine[Any, Any, UserChatAnswer]
) -> UserChatAnswer:
    """Await `answer`, and leave it at once when the person stopped it before it began."""
    turn = interactive_turn_id(request)
    with _listening(session, turn, work):
        task = asyncio.create_task(answer)  # its first step sets a Stop aside that meant an attempt from before
        try:
            async with work.watching(StopWatch(crud.repository, session, turn).wanted):
                await work.until(task, _DAY, lambda: work.ending == "stopped")
                if not task.done():
                    ended = await asyncio.to_thread(_ends_before_it_begins, crud, session, request)
                    if ended is not None:
                        return UserChatAnswer(session_id=session, request_id=request, message=ended)
                return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.wait({task}, timeout=_AT_ONCE)


async def once_free(repository: SessionRepository, session: str, work: StoppableWork | None) -> None:
    """Wait while a stopped or finished answer lets the conversation go; one that still works is refused as before.

    Only for an answer that a Stop reaches while it waits (`work`).
    """
    until = time.monotonic() + (_PUTS_AWAY if work is not None else 0)
    while time.monotonic() < until:
        with contextlib.suppress(HeinzelError), repository.main_writer(session):
            return
        events = repository.control_read(session).events
        last = next((event for event in reversed(events) if event.kind == "interactive.started"), None)
        if last is None or last.key is None:
            return
        if reply_in(list(events), last.key) is None and not stop_wanted(events, last.key):
            return
        await asyncio.sleep(0.02)


class _LetGo(ThreadPoolExecutor):
    """The threads of one answer: its end never waits for a question that nobody needs answered any more."""

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        del wait
        super().shutdown(wait=False, cancel_futures=cancel_futures)


def run_answer[T](answer: Coroutine[Any, Any, T]) -> T:
    """`asyncio.run` for one answer, which is over as soon as it has its end."""
    with asyncio.Runner() as runner:
        runner.get_loop().set_default_executor(_LetGo(thread_name_prefix="hz-answer"))
        return runner.run(answer)
