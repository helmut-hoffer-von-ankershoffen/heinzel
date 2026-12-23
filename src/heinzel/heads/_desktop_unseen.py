"""Whether the web server may restart the open Mac app for its update, and why not (ADR 0116).

The app is in the menu bar always, so an update can only replace it by a restart. Its own page does that in a quiet
moment, for it knows what is open. The server steps in only where the page said "free" and then did nothing, and only
when all of `why_not` holds. What nobody knows counts as no: an app that stays old for longer costs less than a
sentence someone had begun.
"""

import os
import plistlib
import re
import subprocess
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import private_write
from heinzel.services.core._remembered import remembered

type AppWord = Literal["free", "unknown", "cancelled", "typing", "sound", "text", "draft", "dialog", "desktop"]
"""What of the app is in use, as its own page says with every question (`appWord` in the web app)."""

SAID: dict[str, str] = {
    "unknown": "its page does not know yet whether something is open in it",
    "cancelled": "its restart was cancelled for this version",
    "typing": "someone types in it",
    "sound": "it plays sound",
    "text": "text is left in one of its fields",
    "draft": "a message is not sent yet, or an answer still runs",
    "dialog": "a dialog or a terminal is open in it",
    "desktop": "something is typed or plays in its built-in browser",
}
SILENT = "its page said nothing since someone last used this Mac"
"""Also when the window shows another computer: that page speaks to the other hz."""
PAGE_FIRST = timedelta(minutes=15)
"""How long the app's own page has after each start of hz."""
AWAY = timedelta(hours=4)
"""Nobody touched the Mac for this long, behind a locked screen."""
LONG = timedelta(days=3)
"""After this long the person is told, until they have read it once."""
DAILY = timedelta(days=1)
"""How often the log repeats a reason that still holds."""
KEPT = "desktop-behind.json"
_SAY_AGAIN = timedelta(minutes=5)
"""How old the kept word may get while the page repeats it: a page that asks every two seconds then rarely writes."""
_SOUND = re.compile(r"^\s*Resources:.*\baudio-(?:in|out)\b", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class Seen:
    """What macOS says of this Mac; None is unknown."""

    idle: timedelta | None
    """Since the last key or pointer."""
    locked: bool
    sound: bool | None
    """Whether any program holds a sound input or output open: music, a film, a call."""


def look(run: Callable[..., "subprocess.CompletedProcess[bytes]"] = subprocess.run) -> Seen:
    """Ask macOS, without any permission."""

    def ask(*command: str) -> bytes | None:
        try:
            return run(command, capture_output=True, check=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return None

    hid = _properties(ask("/usr/sbin/ioreg", "-r", "-c", "IOHIDSystem", "-d1", "-a"))
    nanoseconds = None if hid is None else hid.get("HIDIdleTime")
    root = _properties(ask("/usr/sbin/ioreg", "-n", "Root", "-d1", "-a"))
    users = None if root is None else root.get("IOConsoleUsers")
    known = [cast("dict[str, object]", user) for user in cast("list[object]", users or []) if isinstance(user, dict)]
    mine = [user for user in known if user.get("kCGSSessionUserIDKey") == os.getuid()]
    held = ask("/usr/bin/pmset", "-g", "assertions")
    return Seen(
        idle=timedelta(microseconds=nanoseconds // 1000) if isinstance(nanoseconds, int) else None,
        locked=bool(mine) and all(user.get("CGSSessionScreenIsLocked") is True for user in mine),
        sound=None if not held else _SOUND.search(held.decode(errors="replace")) is not None,
    )


def _properties(answer: bytes | None) -> dict[str, object] | None:
    """The first property list ioreg answered with; None when it said nothing of use."""
    try:
        found: object = plistlib.loads(answer or b"")
    except (plistlib.InvalidFileException, ValueError):
        return None
    items = cast("list[object]", found if isinstance(found, list) else [found])
    return cast("dict[str, object]", items[0]) if items and isinstance(items[0], dict) else None


class _Kept(BaseModel):
    """What outlasts a restart of hz: it often restarts at night, just when nobody is there."""

    app: str
    since: datetime
    """When hz first found the app at this version too old."""
    word: AppWord | None = None
    at: datetime | None = None
    """The page's last word, and when it said it."""
    told: bool = False
    logged: dict[str, datetime] = {}
    """When the log last gave each reason."""


class AppUse:
    """What the app's page said last, and since when the app is behind."""

    def __init__(self, folder: Path) -> None:
        """`folder` is the web server's state."""
        self._path = folder / KEPT
        self._lock = threading.RLock()
        """The page speaks on the server's threads, the log on the updater's: no word may be lost between them."""
        self._began: datetime | None = None
        try:
            self._kept = _Kept.model_validate_json(self._path.read_bytes())
        except (OSError, ValidationError):
            self._kept = _Kept(app="", since=datetime.min.replace(tzinfo=UTC))
        self._written: tuple[AppWord, datetime] | None = None
        """The word on the disk and its time, once this server wrote one."""

    def _keep(self, **change: object) -> None:
        with self._lock:
            self._kept = self._kept.model_copy(update=change)
            with suppress(OSError, HeinzelError):  # a word that can't be kept is unknown after the next start
                private_write(self._path, self._kept.model_dump_json() + "\n")

    def say(self, word: AppWord, now: datetime) -> None:
        """The page's word, with one of its questions."""
        with self._lock:
            kept = self._written
            if kept is None or word != kept[0] or not timedelta() <= now - kept[1] < _SAY_AGAIN:
                self._written = (word, now)
                self._keep(word=word, at=now)
            else:
                self._kept = self._kept.model_copy(update={"at": now})

    def behind(self, version: str, now: datetime) -> timedelta:
        """How long hz finds the app at `version` too old."""
        since = remembered(self._kept.since, now)
        if self._kept.app != version or since is None:
            self._keep(app=version, since=now, told=False, logged={})
            return timedelta()
        return now - since

    def why_not(self, now: datetime, seen: Callable[[], Seen] = look) -> str | None:
        """Why the server does not restart the app now; None when all it takes is known and holds."""
        began = self._began = self._began or now
        word, at, mac = self._kept.word, remembered(self._kept.at, now), seen()
        if mac.idle is None:
            return "macOS does not say when someone last used this Mac"
        refusals = {
            SILENT: word is None or at is None or at <= now - mac.idle,
            "the screen is not locked": not mac.locked,
            "someone used this Mac in the last 4 hours": mac.idle < AWAY,
            "sound plays or a call runs on this Mac": mac.sound is not False,
            "its page may still do it": now - began < PAGE_FIRST,
        }
        return SAID.get(word or "free") or next((why for why, holds in refusals.items() if holds), None)

    def overdue(self, version: str, now: datetime) -> bool:
        """Whether the app at `version` stays behind for `LONG` now, and nobody has read that yet."""
        return self.behind(version, now) >= LONG and not self._kept.told

    def read(self) -> None:
        """A person read that the app stays behind: nothing more is said about this version of it."""
        self._keep(told=True)

    def news(self, reason: str, now: datetime) -> bool:
        """Whether the log should give `reason` now: when it first appears, and then once a day."""
        last = remembered(self._kept.logged.get(reason), now)
        if last is not None and now - last < DAILY:
            return False
        self._keep(logged=self._kept.logged | {reason: now})
        return True
