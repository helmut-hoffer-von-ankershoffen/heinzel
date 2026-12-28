"""How long hz leaves an MCP server alone that broke, so that no answer waits for the same trouble again (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import math
import threading
from collections.abc import Callable
from dataclasses import dataclass

PAUSES = (30.0, 120.0, 600.0, 3600.0)
"""Seconds until a server that broke is started again, each time it breaks once more; the person's own start is at once.

One that worked and broke for the first time is started again when it is needed. The last pause stays."""


@dataclass(frozen=True, slots=True)
class _Broken:
    """How often one server broke since it last answered, and until when hz leaves it alone."""

    digest: str
    times: int
    until: float
    why: str


class Pauses:
    """The servers that broke, each with the entry it broke with: a changed entry is tried at once."""

    def __init__(self, clock: Callable[[], float]) -> None:
        """Measure by `clock`, in seconds."""
        self._clock = clock
        self._broken: dict[str, _Broken] = {}
        self._lock = threading.Lock()

    def broke(self, server: str, digest: str, why: str, *, worked: bool) -> None:
        """A server broke; the first time it `worked` before, it is not left alone."""
        with self._lock:
            before = self._broken.get(server)
            times = 1 + (before.times if before is not None and before.digest == digest else 0)
            step = times - 1 - worked
            pause = PAUSES[min(step, len(PAUSES) - 1)] if step >= 0 else 0.0
            self._broken[server] = _Broken(digest, times, self._clock() + pause, why)

    def left(self, server: str, digest: str) -> str | None:
        """Why a server is left alone, and until when; None when it may be started."""
        with self._lock:
            broken = self._broken.get(server)
        if broken is None or broken.digest != digest or (left := broken.until - self._clock()) <= 0:
            return None
        minutes = math.ceil(left / 60)
        when = f"in {minutes} minutes" if minutes > 1 else "in a moment"
        return f"{broken.why}; hz tries it again {when}"

    def over(self, server: str | None = None) -> None:
        """It answered, or the person wants it now; None means every one."""
        with self._lock:
            if server is None:
                self._broken.clear()
            else:
                self._broken.pop(server, None)


__all__ = ["PAUSES", "Pauses"]
