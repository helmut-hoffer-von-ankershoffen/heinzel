"""How a run learns that the background service asks it to end, so that it can close what it began (ADR 0194).

The service sends SIGTERM and gives its runs a minute. Most work needs no word of it and ends at once, as before. Work
that asked `Progress.ending` is told instead: it ends the program it started, writes down how far it came, and returns.
Then the run ends by the same signal, so that the service knows it as the end it asked for.
"""

import os
import signal
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager


class Ending:
    """Whether this process was asked to end, for the work that wants to know."""

    def __init__(self) -> None:
        """Nobody asked yet, and nobody listens."""
        self._asked = self._heard = False

    def listen(self) -> Callable[[], bool]:
        """From now on the signal is an answer of this function; any thread may call both."""
        self._heard = True
        return lambda: self._asked

    @contextmanager
    def watched(self) -> Generator[None]:
        """Take SIGTERM while the block runs, and end by it afterwards if it came.

        Yields:
            Nothing. Outside the main thread, where no signal can be taken, nothing changes.
        """
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        before = signal.signal(signal.SIGTERM, self._on_signal)
        try:
            yield
        finally:
            signal.signal(signal.SIGTERM, before)
            if self._asked:
                _end()

    def _on_signal(self, _number: int, _frame: object) -> None:
        self._asked = True
        if not self._heard:
            _end()


def _end() -> None:
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.kill(os.getpid(), signal.SIGTERM)
