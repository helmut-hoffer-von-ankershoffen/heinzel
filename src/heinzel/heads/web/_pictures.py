"""Sessions that may only look, each for one picture that `hz shot` takes of a page.

Only the private control socket makes one, and only the API takes it: the terminal, the browser bridge, the widget and
the MCP endpoint never hear of it. It opens every read the signed-in person's page makes and nothing that writes, and it
is no window of theirs: it pairs no device, claims no notice and does not count as someone using hz. What it may ask is
decided where requests are authenticated (`_kit.picture_refusal`).
"""

import secrets
import threading
import time
from collections.abc import Callable

from heinzel.heads._kit import PictureKey
from heinzel.heads.web._sign_ins import key_of
from heinzel.kernel._logging import get_logger, log_event
from heinzel.spec._picture_sessions import LASTS_SECONDS

log = get_logger("web.pictures")
AT_ONCE = 4
"""Pictures taken at the same time; the oldest session ends for one more."""


class Pictures:
    """The picture sessions of one server, by the digest of their token; in memory only."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """None is open yet."""
        self._clock, self._lock = clock, threading.Lock()
        self._until: dict[str, float] = {}

    def open(self) -> str:
        """A token for one more session."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._until = {key: until for key, until in self._until.items() if until > now}
            while len(self._until) >= AT_ONCE:
                del self._until[next(iter(self._until))]
            self._until[key_of(token)] = now + LASTS_SECONDS
        log_event(log, "web.picture.opened")
        return token

    def end(self, token: str) -> None:
        """End the session of `token`; an unknown one is over already."""
        with self._lock:
            self._until.pop(key_of(token), None)

    def accept(self, presented: str) -> PictureKey | None:
        """The session `presented` opens, or None."""
        key = key_of(presented)
        return PictureKey(key) if self.still(key) else None

    def still(self, key: str) -> bool:
        """Whether the session `key` still stands: what it has open ends with it."""
        with self._lock:
            return self._clock() < self._until.get(key, float("-inf"))
