"""What hz says while the open Mac app stays behind (ADR 0116): why, in its log, and after days to the person.

An open app is replaced only by a restart, and only its own page may do that unasked, for it knows what is open. With
every question it tells hz what holds it. hz never restarts the app itself: an app that stays old costs less than a
sentence someone had begun.
"""

import threading
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import private_write
from heinzel.services.core._remembered import remembered

type AppWord = Literal["free", "unknown", "cancelled", "typing", "sound", "text", "draft", "dialog", "desktop"]
"""What of the app is in use, as its own page says (`appWord` in the web app)."""

SAID: dict[AppWord | None, str] = {
    None: "its page has said nothing yet, as when its window shows another computer",
    "free": "its page restarts it at the next quiet moment",
    "unknown": "its page does not know yet whether something is open in it",
    "cancelled": "its restart was cancelled for this version",
    "typing": "someone types in it",
    "sound": "it plays sound",
    "text": "text is left in one of its fields",
    "draft": "a message is not sent yet, or an answer still runs",
    "dialog": "a dialog or a terminal is open in it",
    "desktop": "something is typed or plays in its built-in browser",
}
LONG = timedelta(days=3)
"""After this long the person is told, until they have read it once."""
DAILY = timedelta(days=1)
"""How often the log repeats a reason that still holds."""
KEPT = "desktop-behind.json"


class _Kept(BaseModel):
    """What outlasts a restart of hz."""

    app: str = ""
    since: datetime = datetime.min.replace(tzinfo=UTC)
    """When hz first found the app at this version too old."""
    told: bool = False
    logged: dict[str, datetime] = Field(default_factory=dict[str, datetime])
    """When the log last gave each reason."""


class AppBehind:
    """How long the open app is behind, and what was said about it."""

    def __init__(self, folder: Path) -> None:
        """`folder` is the web server's state."""
        self._path = folder / KEPT
        self._lock = threading.RLock()
        """A person dismisses on the server's threads, the log is written on the updater's."""
        self.word: AppWord | None = None
        """The page's last word; for the log alone."""
        try:
            self._kept = _Kept.model_validate_json(self._path.read_bytes())
        except (OSError, ValidationError):
            self._kept = _Kept()

    def _keep(self, **change: object) -> None:
        self._kept = self._kept.model_copy(update=change)
        with suppress(OSError, HeinzelError):  # it is then said again after the next start of hz
            private_write(self._path, self._kept.model_dump_json() + "\n")

    def overdue(self, version: str, now: datetime) -> bool:
        """Whether the app at `version` stays behind for `LONG` now, and nobody has read that yet."""
        with self._lock:
            since = remembered(self._kept.since, now)
            if self._kept.app != version or since is None:
                self._keep(app=version, since=now, told=False, logged={})
                return False
            return now - since >= LONG and not self._kept.told

    def read(self) -> None:
        """A person read that the app stays behind: nothing more is said about this version of it."""
        with self._lock:
            self._keep(told=True)

    def news(self, now: datetime) -> str | None:
        """Why the app stays, when the log should say it now: as the reason first appears, and then once a day."""
        with self._lock:
            reason = SAID[self.word]
            last = remembered(self._kept.logged.get(reason), now)
            if last is not None and now - last < DAILY:
                return None
            self._keep(logged=self._kept.logged | {reason: now})
            return reason
