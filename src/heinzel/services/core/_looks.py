"""One look at a time: whoever asks while one is at work shares the answer of the look that comes next.

Doctor, the connectors and a playbook's checklist look at health checks this way.
"""

import threading
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from contextvars import ContextVar
from typing import Protocol

from heinzel.services.core._identity import CurrentUser
from heinzel.spec._errors import HeinzelError

LIMIT = 15.0
"""Seconds the look at work may hold up the next one. A look takes a few; one that takes longer may never come back."""
_at_work: ContextVar[tuple[object, ...]] = ContextVar("looks_at_work", default=())
"""Every `Looks` whose look runs here, so a health check that asks for one is not left waiting for itself."""


class _Kernel(Protocol):
    def resolve[S](self, kind: type[S]) -> S: ...


def reader(kernel: _Kernel) -> frozenset[str] | None:
    """What the asker may read: some checks say less to one who may not read private details."""
    try:
        return kernel.resolve(CurrentUser).context().permissions
    except HeinzelError:
        return None


class Looks[T]:
    """Runs one look at a time and gives its answer to everyone who asked before it began.

    Every open page asks the doctor, and a page that closes does not end its question. Looks that ran side by side
    read the same thousands of files at once and held up every other answer. An asker never gets the answer of a look
    that had already begun: it may have read a file before the asker changed it.

    Nobody waits without end: a health check, a plugin's too, may never come back. After `LIMIT` seconds its look
    holds nobody any longer and the next one begins, so at most one more runs beside it every `LIMIT` seconds. The look
    itself goes on without such a check (`_health_runs`), so it comes to its end as well.
    """

    def __init__(self, who: str = "The Doctor") -> None:
        """Nobody looks yet; `who` is the one asked, as a refusal names it."""
        self._who = who
        self._guard = threading.Lock()
        self._working = threading.Lock()
        self._next: dict[Hashable, Future[T]] = {}

    def share(self, reader: Hashable, look: Callable[[], T]) -> T:
        """The answer of a look that begins now or after the one at work; askers with one `reader` share it.

        Raises:
            HeinzelError: If a health check asks, or no look came back in time.
        """
        if self in _at_work.get():
            msg = f"{self._who} was asked by a health check it is waiting for."
            raise HeinzelError(msg)
        mine = Future[T]()
        with self._guard:
            answer = self._next.setdefault(reader, mine)
        if answer is not mine:
            return self._shared(reader, answer)
        try:
            turn = self._turn()
            mark = _at_work.set((*_at_work.get(), self))
            try:
                self._begin(reader)
                answer.set_result(look())
            finally:
                _at_work.reset(mark)
                turn.release()
        except BaseException as exc:
            self._begin(reader, answer)
            # an exit or an interrupt is for this asker alone
            answer.set_exception(exc if isinstance(exc, Exception) else HeinzelError(f"{self._who} was stopped."))
            raise
        return answer.result()

    def _shared(self, reader: Hashable, coming: Future[T]) -> T:
        """The answer another asker's look will bring: that one waits for its turn first, then looks.

        Raises:
            HeinzelError: If it does not come in time.
            TimeoutError: If the look itself ended with one.
        """
        try:
            return coming.result(2 * LIMIT)
        except TimeoutError as exc:
            if coming.done():  # it came at the last moment, or the look itself ended with this error
                return coming.result()
            self._begin(reader, coming)
            msg = (
                f"{self._who} has not answered in {2 * LIMIT:g} seconds: a health check is slow or does not come back. "
                "Ask again, or restart hz."
            )
            raise HeinzelError(msg) from exc

    def _turn(self) -> threading.Lock:
        """Wait until no look is at work, or the one at work has had its time; returns the lock to release."""
        while True:
            turn = self._working
            if not turn.acquire(timeout=LIMIT):
                with self._guard:
                    if self._working is turn:
                        self._working = threading.Lock()
            elif turn is self._working:
                return turn
            else:  # a look that had lost its hold came back
                turn.release()

    def _begin(self, reader: Hashable, only: Future[T] | None = None) -> None:
        """From here on a new asker needs a new look."""
        with self._guard:
            if only is None or self._next.get(reader) is only:
                self._next.pop(reader, None)
