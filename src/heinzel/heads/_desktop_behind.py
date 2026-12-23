"""What hz says while the open Mac app stays behind (ADR 0116): why, in its log, and after days to the person.

An open app is replaced only by a restart, and only its own page may do that unasked, for it knows what is open. With
every question it tells hz what holds it. hz never restarts the app itself: an app that stays old costs less than a
sentence someone had begun.
"""

import threading
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_CLOCK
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
"""After this long, awake and with hz running, the person is told until they have read it once. A Mac asleep over the
weekend gave the page no moment to restart the app: only the time it had counts."""
_SAVED = timedelta(minutes=15)
"""How much of that time a restart of hz may lose, so that not every look writes."""
DAILY = timedelta(days=1)
"""How often the log repeats a reason that still holds."""
KEPT = "desktop-behind.json"


class _Kept(BaseModel):
    """What outlasts a restart of hz."""

    app: str = ""
    behind: timedelta = timedelta()
    """How long the app at this version is too old, awake and with hz running."""
    told: bool = False
    logged: dict[str, datetime] = Field(default_factory=dict[str, datetime])
    """When the log last gave each reason."""


class AppBehind:
    """How long the open app is behind, and what was said about it."""

    def __init__(self, folder: Path, awake: Callable[[], float] = SYSTEM_CLOCK.monotonic) -> None:
        """`folder` is the web server's state; `awake` counts seconds and stands still while the Mac sleeps."""
        self._path, self._awake = folder / KEPT, awake
        self._looked: float | None = None
        self._lock = threading.RLock()
        """A person dismisses on the server's threads, the log is written on the updater's."""
        self.word: AppWord | None = None
        """The page's last word; for the log alone."""
        try:
            self._kept = _Kept.model_validate_json(self._path.read_bytes())
        except (OSError, ValidationError):
            self._kept = _Kept()
        self._behind = self._kept.behind

    def _keep(self, **change: object) -> None:
        self._kept = self._kept.model_copy(update=change)
        with suppress(OSError, HeinzelError):  # it is then said again after the next start of hz
            private_write(self._path, self._kept.model_dump_json() + "\n")

    def overdue(self, version: str) -> bool:
        """Whether the app at `version`, looked at now, stays behind for `LONG`, and nobody has read that yet."""
        with self._lock:
            before, self._looked = self._looked, self._awake()
            if self._kept.app != version:
                self._behind = timedelta()
                self._keep(app=version, behind=self._behind, told=False, logged={})
                return False
            if before is not None:
                self._behind += timedelta(seconds=self._looked - before)
            if self._behind - self._kept.behind >= _SAVED:
                self._keep(behind=self._behind)
            return self._behind >= LONG and not self._kept.told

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
