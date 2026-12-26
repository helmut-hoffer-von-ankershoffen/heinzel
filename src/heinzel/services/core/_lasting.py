"""Which findings have stood for a while: what passes by itself within a minute is no news for anybody.

After an update hz restarts its services, and for some seconds a look finds them down. A card or a notice about that is
gone before a person has read it, or worse, stays and names what is long over.
"""

import threading
import time
from collections.abc import Callable, Iterable

LASTS = 60.0
"""Seconds a finding has to stand before a head raises it by itself; whoever asks the doctor sees it at once."""


class Lasting:
    """When this process saw each finding first; one that was gone in between begins anew."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Nothing seen yet."""
        self._clock = clock
        self._guard = threading.Lock()
        self._since: dict[str, float] = {}

    def among(self, found: Iterable[str]) -> set[str]:
        """Those of `found`, all that is wrong now, that have stood for `LASTS` seconds."""
        now = self._clock()
        with self._guard:
            self._since = {name: self._since.get(name, now) for name in found}
            return {name for name, since in self._since.items() if now - since >= LASTS}
