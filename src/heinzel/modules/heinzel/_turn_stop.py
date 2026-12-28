"""Ending a running chat turn: who may ask for it, how the turn hears of it, and what it never cuts off.

The wish to stop is one short record in the conversation's control journal. It never waits for the turn's own lock and
reaches a turn that runs in any process: the web server, the terminal, the helper that answers from chat. The turn looks
for it five times a second (`TurnWork.watching`), and hears of one in its own process at once (`_stop_now.py`). Then it
begins nothing new, drops the model request and every read, waits for a write that has begun, and closes with an answer
(`_long_turn.py`). The end of the process it runs in is noticed in the same way, and then it waits only as long as that
process still has.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and these names are in none of those (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_at_rest",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._turn_words",
]

import asyncio
import contextlib
import logging
import sqlite3
import threading
from collections.abc import AsyncGenerator, Callable, Generator, Iterable
from datetime import UTC, datetime
from typing import Any, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.kernel import Progress
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_at_rest import record_and_running
from heinzel.modules.heinzel._turn_now import WORK
from heinzel.modules.heinzel._turn_words import TurnEnding

STOP = "interactive.stop"
"""The control event that asks a turn to end, or says that an earlier wish is over; the newest one counts."""
JUST_BEFORE = 3.0
"""How long before a turn a wish to stop may have come and still mean it, in seconds: the message and the request for
its answer are two. An older one ended an attempt that never began, and says nothing about the next."""
LOOK_SECONDS = 0.2
"""How often a running turn looks for a wish to stop that another process recorded; its own tells it at once."""
HALTS: frozenset[TurnEnding | None] = frozenset({"stopped", "restart"})
"""The endings after which the model is not asked for a closing answer: it must end now."""
_PAGE = 100
logger = logging.getLogger(__name__)


def stop_wanted(events: Iterable[SessionEvent], turn: str) -> bool | None:
    """What the newest word in `events` about stopping `turn` says; None when there is none."""
    said = None
    for event in events:
        if event.kind == STOP and event.turn == turn:
            said = event.data.get("over") is not True
    return said


def _say(repository: SessionRepository, session: str, turn: str, *, wanted: bool, data: dict[str, str]) -> None:
    """Record a wish to stop, or that it is over; nothing when that is what the newest word says already."""
    with repository.control_writer(session) as writer:
        events = repository.control_read(session).events
        if bool(stop_wanted(events, turn)) is wanted:
            return
        before = sum(event.kind == STOP and event.turn == turn for event in events)
        key = f"{turn}-{before}" if before else turn
        writer.append(STOP, key=key, turn=turn, data={**data, **({} if wanted else {"over": True})})


def read_for_attempt(repository: SessionRepository, session: str, turn: str) -> list[SessionEvent]:
    """The control journal as an attempt at `turn` finds it, which a wish to stop from long before must not end."""
    events = repository.control_read(session).events
    asked = [event for event in events if event.kind == STOP and event.turn == turn]
    begun = any(event.kind == "interactive.started" and event.key == turn for event in events)
    if not begun and stop_wanted(asked, turn) and (datetime.now(UTC) - asked[-1].ts).total_seconds() > JUST_BEFORE:
        _say(repository, session, turn, wanted=False, data={})
    return events


class Tail:
    """Reads a conversation's journal once whole, and after that only what is new in it, a page at a time."""

    def __init__(self, repository: SessionRepository, session: str) -> None:
        """Nothing is read yet."""
        self._repository, self._session = repository, session
        self._position: tuple[int, str | None] | None = None

    def new(self) -> list[SessionEvent]:
        """What the journal got since the last call.

        Raises:
            HeinzelError: If it can't be read now; the next call reads it whole.
            OSError: The same, from the disk.
            Error: The same, from its index.
        """
        try:
            if self._position is None:
                record = self._repository.control_read(self._session)
                if record.events:
                    self._position = (record.events[-1].seq, record.hashes[-1])
                return list(record.events)
            found = list[SessionEvent]()
            while True:
                page, _anchor = self._repository.control_indexed_page(
                    self._session, position=self._position, anchor=None, limit=_PAGE
                )
                found += page.events
                if page.events:
                    self._position = (page.events[-1].seq, page.hashes[-1])
                if len(page.events) < _PAGE:
                    return found
        except (HeinzelError, OSError, sqlite3.Error):
            self._position = None  # an index that is being rebuilt: read the journal itself next time
            raise


class StopWatch:
    """Looks for a wish to stop in what the conversation's journal got since the turn began."""

    def __init__(self, repository: SessionRepository, session: str, turn: str) -> None:
        """Begin with the whole conversation: a person may press Stop before the turn has started."""
        self._tail, self._turn = Tail(repository, session), turn

    def wanted(self) -> bool:
        """Whether the person asked this turn to stop; False while the journal can't be read."""
        try:
            return stop_wanted(self._tail.new(), self._turn) is True
        except (HeinzelError, OSError, sqlite3.Error):
            return False


class TurnWork:
    """What a running turn is doing now, and whether it may begin anything else."""

    def __init__(
        self, ends: Callable[[], bool] = lambda: False, tell: Callable[[int, str, bool], None] | None = None
    ) -> None:
        """`ends` says that the process which runs the turn is about to end; `tell` hears of each step twice."""
        self._ends, self._tell_step = ends, tell
        self._lock, self._telling = threading.Lock(), threading.Lock()
        self._open: dict[int, tuple[str, bool]] = {}
        self._next = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._news: asyncio.Event | None = None
        self.ending: TurnEnding | None = None
        self.leaving = False
        """Whether the process is about to end, whatever the turn ends for."""
        self.closed = False
        """Whether the turn has its answer: a read that comes back after this is not recorded any more."""

    def end(self, why: TurnEnding) -> None:
        """Begin nothing new from now on. The first reason counts, but a person's Stop always does."""
        with self._lock:
            if self.ending is None or (why in HALTS and self.ending not in HALTS):
                self.ending = why
        self._tell()

    def announce(self, name: str) -> None:
        """Tell the window that waits what hz does between two steps; an empty name says that it is over."""
        if self._tell_step is not None:
            self._tell_step(0, name, False)  # noqa: FBT003 - a step is told by its place

    @property
    def begun(self) -> bool:
        """Whether any tool has run: until then nothing the turn did can be uncertain."""
        return self._next > 0

    @property
    def halted(self) -> bool:
        """Whether nothing more may be asked of the model either: no closing answer of its own."""
        return self.ending in HALTS

    def _tell(self) -> None:
        loop, news = self._loop, self._news
        if loop is not None and news is not None:
            with contextlib.suppress(RuntimeError):  # the turn is over and its loop closed: nobody waits
                loop.call_soon_threadsafe(news.set)

    def _tell_where(self) -> None:
        """Tell which step it is at: the newest that runs, for several can run at once; without a name it is at none."""
        if self._tell_step is None:
            return
        with self._telling:  # what is told last is how it stands, whichever of two steps ended first
            with self._lock:
                step, (name, writes) = next(reversed(self._open.items()), (self._next, ("", False)))
            self._tell_step(step, name, writes)

    @contextlib.contextmanager
    def step(self, name: str, *, writes: bool) -> Generator[Callable[[], bool] | None]:
        """One tool call, by its activity name. None when the turn is ending and the call must not begin.

        Yields:
            Whether the end of the call is still worth recording, asked when it has come back.
        """
        with self._lock:
            if self.ending is not None:
                call = None
            else:
                self._next += 1
                call = self._next
                self._open[call] = (name, writes)
        if call is None:
            yield None
            return
        self._tell_where()
        now = WORK.set(self)
        try:
            yield lambda: writes or not self.closed
        finally:
            with contextlib.suppress(ValueError):  # it was closed in another context, which never had it
                WORK.reset(now)
            with self._lock:
                self._open.pop(call, None)
            self._tell_where()
            self._tell()

    def writing(self) -> list[str]:
        """The calls that change something and have begun but not come back."""
        with self._lock:
            return [name for name, writes in self._open.values() if writes]

    @contextlib.asynccontextmanager
    async def watching(self, wanted: Callable[[], bool]) -> AsyncGenerator[None]:
        """Look five times a second whether the person stopped the turn or the process is about to end.

        Yields:
            Nothing; the looking ends with the block.
        """
        self._loop, self._news = asyncio.get_running_loop(), asyncio.Event()

        async def look() -> None:
            while not self.leaving:
                # Neither a finished answer nor the next look may be lost to a look that fails.
                try:
                    if self._ends():
                        self.leaving = True
                        self.end("restart")
                    elif not self.halted and await asyncio.to_thread(wanted):
                        self.end("stopped")
                except Exception as exc:  # noqa: BLE001 - see above; the next look comes in a moment
                    logger.warning("chat.stop.look_failed", extra={"reason": type(exc).__name__})
                await asyncio.sleep(LOOK_SECONDS)

        looking = asyncio.create_task(look())
        try:
            yield
        finally:
            looking.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await looking

    async def finish(
        self, task: "asyncio.Task[Any]", seconds: float, write_seconds: float, leaving_seconds: float
    ) -> None:
        """Let `task` work for `seconds`, less if the turn is ended; then wait for a begun write and cancel it.

        The write gets `write_seconds`, but only `leaving_seconds` from the moment the process is about to end.
        """
        await self.until(task, seconds, lambda: self.ending is not None)
        if task.done():
            return
        self.end("time")
        await self.until(task, write_seconds, lambda: self.leaving or not self.writing())
        if self.leaving:
            await self.until(task, leaving_seconds, lambda: not self.writing())
        task.cancel()

    async def until(self, task: "asyncio.Task[Any]", seconds: float, met: Callable[[], bool]) -> None:
        """Wait until `task` is done or `met` says so, at most `seconds`; every new fact asks `met` again."""
        news = self._news
        if news is None:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        while not task.done() and not met() and loop.time() < deadline:
            news.clear()
            if met():  # it came between the question and the clearing
                return
            waiting = asyncio.create_task(news.wait())
            try:
                await asyncio.wait({task, waiting}, timeout=deadline - loop.time(), return_when=asyncio.FIRST_COMPLETED)
            finally:
                waiting.cancel()


def process_ends(progress: Progress) -> Callable[[], bool]:
    """How work that began on this thread learns that its process is about to end; a kernel without it never says so."""
    ending = getattr(progress, "ending", None)  # one that updated in place still has the class it loaded before
    return cast("Callable[[], bool]", ending()) if callable(ending) else lambda: False


def ask_to_stop(repository: SessionRepository, session: str, request: str, origin: str) -> bool:
    """Record the wish to stop the turn that answers `request`; False when it has nothing left to stop.

    The caller has checked that the person may write in the conversation and sent the message in question.

    Raises:
        HeinzelError: If an agent asks, which may end nobody's turn.
    """
    caller = caller_or_none()
    if caller is not None and caller.agent:
        msg = "Only the person can stop an answer"
        raise HeinzelError(msg)
    turn = interactive_turn_id(request)
    events, running = record_and_running(repository, session, turn)
    if any(event.key == turn and event.kind in {"message.replied", "interactive.abandoned"} for event in events):
        return False
    if any(event.key == turn and event.kind == "interactive.started" for event in events) and not running:
        return False  # its process is gone: the person sets the turn aside, as before
    _say(repository, session, turn, wanted=True, data={"message_id": request, "origin": origin})
    return True
