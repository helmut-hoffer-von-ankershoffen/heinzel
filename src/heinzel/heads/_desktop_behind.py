"""What hz says while the open Mac app stays behind (ADR 0116): why, in its log, and after days to the person.

An open app is replaced only by a restart, and only the app may do that unasked, for it knows what is open: its page
while the window shows this Mac's own workspace, else the app itself. With every question it tells hz what holds it. hz
never restarts the app by itself: an app that stays old costs less than a sentence someone had begun.
"""

import fcntl
import os
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import private_write
from heinzel.services.core._remembered import remembered

type AppWord = Literal[
    "free",
    "unknown",
    "cancelled",
    "typing",
    "sound",
    "text",
    "draft",
    "dialog",
    "desktop",
    "seen",
    "call",
    "meeting",
    "download",
    "silent",
    "away",
]
"""What of the app is in use, as its page says (`appWord` in the web app) or the app itself (`AppUse` in the Mac app).

The words from "seen" on are the app's own: it asks while its window shows another computer or none.
"""

SAID: dict[AppWord | None, str] = {
    None: "it has said nothing yet; an older app says nothing while its window shows another computer",
    "free": "it restarts at the next quiet moment",
    "unknown": "its page does not know yet whether something is open in it",
    "cancelled": "its restart was cancelled for this version",
    "typing": "someone types in it",
    "sound": "it plays sound",
    "text": "text is left in one of its fields",
    "draft": "a message is not sent yet, or an answer still runs",
    "dialog": "a dialog or a terminal is open in it",
    "desktop": "something is typed or plays in its built-in browser",
    "seen": "one of its windows is in view",
    "call": "a microphone or a camera is in use",
    "meeting": "the countdown to a meeting is up or near",
    "download": "it downloads an album",
    "silent": "the page of the other computer in its window does not say whether it is in use",
    "away": "the other computer in its window can't be opened again now",
}
LONG = timedelta(days=3)
"""After this long, awake and with hz running, the person is told until they have read it once. A Mac asleep over the
weekend gave the page no moment to restart the app: only the time it had counts."""
_SAVED = timedelta(minutes=15)
"""How much of that time a restart of hz may lose, so that not every look writes."""
DAILY = timedelta(days=1)
"""How often the log repeats a reason that still holds."""
KEPT = "desktop-behind.json"
LOCK = "desktop-behind.lock"


class _Kept(BaseModel):
    """What outlasts a restart of hz."""

    app: str = ""
    behind: timedelta = timedelta()
    """How long the app at this version is too old, awake and with hz running."""
    told: bool = False
    failed: str = ""
    """The version whose failed start here was read last: the next one that does not start is news again."""
    logged: dict[str, datetime] = Field(default_factory=dict[str, datetime])
    """When the log last gave each reason."""
    cancelled: str = ""
    """The hz whose app somebody did not want to be restarted for."""


class AppBehind:
    """How long the open app is behind, and what was said about it."""

    def __init__(self, folder: Path, awake: Callable[[], float] = SYSTEM_CLOCK.monotonic) -> None:
        """`folder` is the web server's state; `awake` counts seconds and stands still while the Mac sleeps."""
        self._path, self._awake = folder / KEPT, awake
        self._looked: float | None = None
        self._lock = threading.RLock()
        """A person dismisses on the server's threads, the log is written on the updater's."""
        self.word: AppWord | None = None
        """The app's last word; for the log alone."""
        self._kept = self._noted() or _Kept()
        self._failed = self._kept.failed
        self._app, self._behind = self._kept.app, self._kept.behind
        """The app this server looks at, and how long it is behind by this server's own count."""
        self._saved = True
        """Whether the file has what is known here; on a full disk it falls behind."""

    def _noted(self) -> _Kept | None:
        try:
            return _Kept.model_validate_json(self._path.read_bytes())
        except (OSError, ValidationError):
            return None

    @contextmanager
    def _latest(self) -> Generator[None]:
        """The note as the file has it now, and no other server on this state folder changes it meanwhile.

        Each `hz ui serve` kept a copy of its own and wrote all of it: one that had not heard the OK undid it.
        """
        with self._lock:
            lock = None
            with suppress(OSError):  # a folder that takes no lock takes no note either
                lock = os.open(self._path.with_name(LOCK), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
                fcntl.flock(lock, fcntl.LOCK_EX)  # held for one small write
            try:
                self._kept = (self._noted() if self._saved else None) or self._kept
                yield
            finally:
                if lock is not None:
                    os.close(lock)

    def _keep(self, **change: object) -> None:
        self._kept, self._saved = self._kept.model_copy(update=change), False
        with suppress(OSError, HeinzelError):  # it is then said again after the next start of hz
            private_write(self._path, self._kept.model_dump_json() + "\n")
            self._saved = True

    def overdue(self, version: str, *, settled: bool = False, failed: str = "") -> bool:
        """Whether the app at `version`, looked at now, stays behind for `LONG`, and nobody has read that yet.

        `settled` when it stays for good, not for want of a quiet moment: that is said at once. `failed` is the version
        that did not start in its place: each one is said, for each time the person's app was quit.
        """
        with self._latest():
            before, self._looked = self._looked, self._awake()
            if self._kept.app != version:
                self._keep(app=version, behind=timedelta(), told=False, logged={})
                self._app = ""
            if self._app != version:  # new here; another server may have noted it already
                self._app, self._behind = version, self._kept.behind
            elif before is not None:
                self._behind += timedelta(seconds=self._looked - before)
            if self._behind - self._kept.behind >= _SAVED:
                self._keep(behind=self._behind)
            self._failed = failed or self._kept.failed
            if failed:
                return failed != self._kept.failed
            return (settled or self._behind >= LONG) and not self._kept.told

    def read(self) -> None:
        """A person read that the app stays behind: nothing more is said about this version of it."""
        with self._latest():
            if self._kept.app == self._app:  # else another one is here by now, and nobody read about that
                self._keep(told=True, failed=self._failed)

    def cancel(self, version: str) -> None:
        """Somebody cancelled the restart for the app of hz `version`; the page says so with each question."""
        with self._latest():
            if self._kept.cancelled != version:
                self._keep(cancelled=version)

    def cancelled(self, version: str) -> bool:
        """Whether somebody cancelled the restart for the app of hz `version`, in a page that may be gone by now."""
        with self._latest():
            return self._kept.cancelled == version

    def news(self, now: datetime) -> str | None:
        """Why the app stays, when the log should say it now: as the reason first appears, and then once a day."""
        with self._latest():
            reason = SAID[self.word]
            last = remembered(self._kept.logged.get(reason), now)
            if last is not None and now - last < DAILY:
                return None
            self._keep(logged=self._kept.logged | {reason: now})
            return reason
