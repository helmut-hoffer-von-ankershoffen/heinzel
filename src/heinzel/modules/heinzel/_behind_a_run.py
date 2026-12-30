"""A message that comes while a run or another answer is at work waits for its end, and is answered then (ADR 0157).

A run holds the conversation like an answer does: a job at its time, a message from another Heinzel, a check-in. Nobody
cuts it off for the person, and their message is no mistake: the request for its answer waits here, the page hears what
for, and the answer begins when the run is over. What was asked for in the meantime is answered in the order it came.

An answer that is at work for another window or device is waited for in the same way: two that send at the same moment
both get their answer, one after the other, and neither has to press again.

What no request waits for any more, because the page was closed, is taken up at the end of the run (`_taken_up.py`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._session_protocol",
    "heinzel.modules.heinzel._stop_now",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_at_rest",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._unanswered",
]

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._never_answered import ANY_LENGTH
from heinzel.modules.heinzel._session_protocol import SessionRepository
from heinzel.modules.heinzel._stop_now import asked_for, message_in
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_at_rest import record_and_running
from heinzel.modules.heinzel._turn_stop import read_for_attempt
from heinzel.modules.heinzel._unanswered import never_answered

if TYPE_CHECKING:
    from heinzel.kernel import Emit

LOOKS: Final = 0.1
"""So many seconds until a message that waits looks again."""
AT_MOST: Final = 1800.0
"""So many seconds it waits; a run has about half of that."""
ASKS_WITHIN: Final = timedelta(seconds=5)
"""So long after a message was sent, or after the answer before it, its window may still be about to ask for its own."""
LETS_GO: Final = 10.0
"""So many seconds an answer that has its end may still hold the conversation."""
_ENDS: Final = frozenset({"message.replied", "interactive.abandoned"})


@dataclass(frozen=True, slots=True)
class RunAtWork:
    """The run that has the conversation now."""

    request_id: str
    """What a Stop names it by, as it does an answer."""
    began: datetime

    @property
    def seconds(self) -> int:
        """How long it has been at work."""
        return max(0, int((datetime.now(UTC) - self.began).total_seconds()))


def turns_of_runs(events: Sequence[SessionEvent]) -> set[str]:
    """The turns that were the Heinzel's own work: what they said answers nothing the person wrote."""
    lines = (
        event.key if event.kind == STARTED else event.data.get("message_id")
        for event in events
        if event.kind == STARTED or (event.kind == "message.accepted" and event.data.get("origin") == "daemon")
    )
    return {interactive_turn_id(str(line)) for line in lines}


def broken_off(repository: SessionRepository, session: str) -> set[str] | None:
    """The keys of the lines whose run broke off without an end; None while one is still at work."""
    events = repository.control_read(session).events
    ended = {event.key for event in events if event.kind in _ENDS}
    begun = {event.key: event for event in events if event.kind == "interactive.started" and event.key not in ended}
    broken = {turn: begun[turn] for turn in turns_of_runs(events) & begun.keys()}
    if any(record_and_running(repository, session, turn)[1] for turn in broken):
        return None
    return {f"message-{event.data.get('message_id')}" for event in broken.values()}


def is_run(events: Sequence[SessionEvent], request: str) -> bool:
    """Whether `request` is no message of the person but a run's own line: of a job, a waking or the background."""
    if any(event.kind == STARTED and event.key == request for event in events):
        return True
    line = message_in(list(events), request)
    return line is not None and line.data.get("origin") == "daemon"


def run_at_work(repository: SessionRepository, session: str) -> RunAtWork | None:
    """The run that holds this conversation now; None when an answer does, or nothing."""
    events = repository.control_read(session).events
    last = next((event for event in reversed(events) if event.kind == "interactive.started"), None)
    if last is None or last.key is None or any(e.kind in _ENDS and e.key == last.key for e in reversed(events)):
        return None
    request = str(last.data.get("message_id"))
    if not is_run(events, request) or not record_and_running(repository, session, last.key)[1]:
        return None
    return RunAtWork(request, last.ts)


def waits_for(run: RunAtWork | None) -> dict[str, Any]:
    """What the state of a message that waits says of the run before it."""
    return {} if run is None else {"waits_for": run.request_id, "seconds": run.seconds}


def told_to(emit: "Emit | None") -> Callable[[RunAtWork | None], None]:
    """Tells the window that waits which run comes first, and with None that nothing does any more."""

    def tell(run: RunAtWork | None) -> None:
        if emit is not None:
            waits = (None, 0) if run is None else (run.request_id, run.seconds)
            with contextlib.suppress(Exception):  # nobody looks any more: the message waits all the same
                emit("waits", {"request_id": waits[0], "seconds": waits[1]})

    return tell


class ItsTurn:
    """One request for an answer, and what it waits for before the answer begins."""

    def __init__(
        self,
        repository: SessionRepository,
        session: str,
        request: str,
        ends: Callable[[], bool],
        tell: Callable[[RunAtWork | None], None],
    ) -> None:
        """`ends` says that this process is about to; `tell` hears of each run it waits for, and None at the end."""
        self._repository, self._session, self._request = repository, session, request
        self._ends, self._tell = ends, tell
        self._told = ""

    async def answered[T](self, answer: Callable[[], Awaitable[T]]) -> T:
        """`answer`, as soon as nothing is in its way; it is begun again only when another was faster, so never twice.

        Raises:
            HeinzelError: If it can't be answered, hz ends before, or something is in its way for longer than `AT_MOST`.
        """
        until, free_since = time.monotonic() + AT_MOST, time.monotonic()
        # First of all, before anybody looks for a Stop: one from long ago meant an attempt that never began.
        read_for_attempt(self._repository, self._session, interactive_turn_id(self._request))
        while True:
            while await asyncio.to_thread(self._in_the_way) and time.monotonic() < until:
                if self._ends():
                    msg = "hz is about to restart; this message is answered after that"
                    raise HeinzelError(msg)
                await asyncio.sleep(LOOKS)
                free_since = time.monotonic()
            if self._told:
                self._told = ""
                self._tell(None)
            try:
                return await answer()
            except HeinzelError as exc:
                # Another one was a moment faster, and nothing of this answer has begun.
                if not getattr(exc, "busy", False):
                    raise
                still = time.monotonic() < until and await asyncio.to_thread(self._in_the_way)
                if not still and time.monotonic() - free_since > LETS_GO:
                    msg = "Another message here is still being answered. Try again in a moment"
                    raise HeinzelError(msg) from None
                await asyncio.sleep(LOOKS)

    def _in_the_way(self) -> bool:
        """Whether something that ends by itself comes first: a run, an answer, or what was sent before this one."""
        events = self._repository.control_read(self._session).events
        turn = interactive_turn_id(self._request)
        if any(event.key == turn and event.kind in _ENDS for event in events):
            return False  # it has its end, which only has to be read
        run = run_at_work(self._repository, self._session)
        if run is not None:
            if run.request_id != self._told:
                self._told = run.request_id
                self._tell(run)
            return True
        last = next((event for event in reversed(events) if event.kind == "interactive.started"), None)
        if last is not None and last.key is not None and not any(e.kind in _ENDS and e.key == last.key for e in events):
            # An answer: to a message of another window, or to this very one, which another request asked for before.
            now, running = record_and_running(self._repository, self._session, last.key)
            if running or not any(e.kind in _ENDS and e.key == last.key for e in now):
                return running
            return self._in_the_way()  # it ended while this looked: another message may come before this one now
        return self._behind_another(events)

    def _behind_another(self, events: Sequence[SessionEvent]) -> bool:
        """Whether an earlier message is about to be answered."""
        ended = {event.key: event.ts for event in events if event.kind in _ENDS}
        # What was written while an answer came is asked for when that one has its end.
        free = max(ended.values(), default=None)
        for event in events:
            if event.kind != "message.accepted":
                continue
            if event.key == f"message-{self._request}":
                return False
            turn = interactive_turn_id(str(event.data.get("message_id")))
            if turn in ended or never_answered(event):
                continue
            asks_from = event.ts if free is None else max(event.ts, free)
            by_a_window = event.data.get("origin") != "daemon" and ANY_LENGTH in event.data  # not from an older hz
            sent_now = by_a_window and datetime.now(UTC) - asks_from < ASKS_WITHIN
            if sent_now or asked_for(self._session, turn):
                return True
        return False


__all__ = ["ItsTurn", "RunAtWork", "broken_off", "is_run", "run_at_work", "told_to", "turns_of_runs", "waits_for"]
