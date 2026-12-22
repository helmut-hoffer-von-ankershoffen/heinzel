"""How the resident supervisor sleeps: until a time, or until a child ended or a stop was asked for (ADR 0169).

A signal handler that sets a `threading.Event` can deadlock with the thread that waits on it, and SIGCHLD comes with
every run. The interpreter writes each signal to a pipe, which also keeps one that arrives just before the wait, or that
the system hands to another thread: the main thread then wakes and runs the handler.
"""

import contextlib
import os
import selectors
import signal
import threading
import time
from collections.abc import Callable, Mapping
from types import FrameType
from typing import Self

POLL_SECONDS = 1.0
"""How often `ready` is asked when the caller polls, or outside the main thread, where no signal can be handled."""


class Wakeups:
    """A sleep that signals end early; use it as a context manager in the thread that waits."""

    def __init__(self, on_stop: Callable[[], None]) -> None:
        """Call `on_stop` on SIGTERM and SIGINT, and end the sleep on them and on SIGCHLD."""
        self._on_stop = on_stop
        self._signals = threading.current_thread() is threading.main_thread()
        self._previous: Mapping[signal.Signals, object] = {}
        self._previous_fd = -1

    def __enter__(self) -> Self:
        """Take over the signals, if this is the main thread."""
        self._read, self._write = os.pipe()
        os.set_blocking(self._read, False)
        os.set_blocking(self._write, False)
        self._selector = selectors.DefaultSelector()
        self._selector.register(self._read, selectors.EVENT_READ)
        if self._signals:
            handlers = {signal.SIGTERM: self._stop, signal.SIGINT: self._stop, signal.SIGCHLD: _only_wake}
            self._previous = {sig: signal.signal(sig, handler) for sig, handler in handlers.items()}
            self._previous_fd = signal.set_wakeup_fd(self._write, warn_on_full_buffer=False)
        return self

    def __exit__(self, *_exc: object) -> None:
        """Put the old handlers back."""
        if self._signals:
            signal.set_wakeup_fd(self._previous_fd)
        for sig, old in self._previous.items():
            with contextlib.suppress(ValueError, TypeError):
                signal.signal(sig, old)  # type: ignore[arg-type]  # what signal.signal returned
        self._selector.close()
        os.close(self._read)
        os.close(self._write)

    def wait(self, seconds: float, ready: Callable[[], bool], *, poll: bool = False) -> None:
        """Sleep `seconds`, or less if `ready` holds; a signal that changes nothing does not end the sleep.

        `ready` is asked after every signal, and with `poll` also every second.
        """
        poll = poll or not self._signals
        deadline = time.monotonic() + seconds
        while not ready() and (left := deadline - time.monotonic()) > 0:
            if self._selector.select(min(left, POLL_SECONDS) if poll else left):
                with contextlib.suppress(BlockingIOError):
                    os.read(self._read, 4096)

    def _stop(self, _signum: int, _frame: FrameType | None) -> None:
        self._on_stop()


def _only_wake(_signum: int, _frame: FrameType | None) -> None:
    """A signal without a handler is not written to the pipe."""
