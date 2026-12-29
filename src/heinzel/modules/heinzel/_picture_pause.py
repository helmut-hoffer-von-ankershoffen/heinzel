"""When a host asks hz to come less often, all looks for pictures leave it alone, as long as it says (ADR 0257).

Several looks of one answer, and several chats, ask the same host at the same time. If each waited for itself, they
would all come again too early, and the host would keep hz out for longer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import time
from collections.abc import Callable
from threading import Lock
from typing import Final

UNSAID: Final = (1.0, 2.0, 4.0)
"""After how many seconds hz asks a host again that does not say how long; and how often it asks one again at all."""


class Pauses:
    """Until when each host is left alone."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """`clock`: the seconds that go on."""
        self._clock, self._lock = clock, Lock()
        self._until = dict[str, float]()

    def left(self, host: str) -> float:
        """For how many seconds hz still leaves `host` alone; 0 when it may ask."""
        with self._lock:
            until = self._until.get(host, 0.0)
            if (left := until - self._clock()) <= 0:
                self._until.pop(host, None)
                return 0.0
            return left

    def rest(self, host: str, seconds: float) -> None:
        """Leave `host` alone for so long from now; a longer pause there is stays."""
        with self._lock:
            self._until[host] = max(self._until.get(host, 0.0), self._clock() + seconds)


ALL: Final = Pauses()
"""The pauses of this process: they hold for the next answer and for every other chat, too."""

__all__ = ["ALL", "UNSAID", "Pauses"]
