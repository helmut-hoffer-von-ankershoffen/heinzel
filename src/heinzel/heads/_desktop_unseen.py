"""When the open Mac app may be restarted for its update without anyone seeing it, and why not yet (ADR 0116).

The app is in the menu bar always, so an update can only replace it by a restart. The app's own page does that in a
quiet moment. But there may be no such page: the window shows another computer's workspace, or the page is stuck. So
the web server looks as well, whenever it finds the app open and older than hz. It restarts the app only where nobody
can see it: the screen is locked, or nobody touched the Mac for hours. And it always knows why the app stays.
"""

import json
import os
import plistlib
import subprocess
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, NamedTuple, cast

from heinzel import HeinzelError
from heinzel.kernel import private_write
from heinzel.services.core._remembered import remembered

type AppWord = Literal["free", "cancelled", "typing", "sound", "text", "draft", "dialog", "desktop"]
"""What of the app is in use, as its own page says with every question (`appWord` in the web app)."""

SAID = {
    "cancelled": "its restart was cancelled for this version",
    "typing": "someone types in it",
    "sound": "it plays sound",
    "text": "text is left in one of its fields",
    "draft": "a message is not sent yet, or an answer still runs",
    "dialog": "a dialog or a terminal is open in it",
    "desktop": "something is typed or plays in its built-in browser",
}
PASSING = frozenset({"typing", "sound"})
"""Someone is there, or listens: this holds as long as it is so. What was only left open holds for `LEFT`."""
FRESH = timedelta(minutes=10)
"""How long the page's word about something passing counts: a hidden page speaks about once in 5 minutes."""
LEFT = timedelta(hours=24)
"""How long something left open keeps the app on its old version. Unsent messages are kept over the restart."""
PAGE_FIRST = timedelta(minutes=15)
"""How long the app's own page has to do it, which knows most about what is on screen."""
AWAY = timedelta(hours=4)
"""Without a locked screen: nobody touched the Mac for this long."""
MOMENT = timedelta(minutes=2)
"""Behind a locked screen: someone who just locked it may be back at once."""
_IOREG = "/usr/sbin/ioreg"
BEHIND = "desktop-behind.json"


class Why(NamedTuple):
    """Why the app stays: `kind` changes when the reason does, the words may count minutes."""

    kind: str
    words: str


@dataclass(frozen=True, slots=True)
class Seen:
    """Whether someone may look at this Mac: the time since the last key or pointer, and the lock."""

    idle: timedelta | None
    locked: bool


def look(run: Callable[..., "subprocess.CompletedProcess[bytes]"] = subprocess.run) -> Seen:
    """Ask macOS, without any permission; what it doesn't say counts as someone being there."""

    def ask(*arguments: str) -> object:
        try:
            done = run([_IOREG, *arguments, "-a"], capture_output=True, check=True, timeout=10)
            return plistlib.loads(done.stdout)
        except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException, ValueError):
            return None

    hid = _entries(ask("-r", "-c", "IOHIDSystem", "-d1"))
    nanoseconds = hid[0].get("HIDIdleTime") if hid else None
    idle = timedelta(microseconds=nanoseconds // 1000) if isinstance(nanoseconds, int) else None
    root = _entries([ask("-n", "Root", "-d1")])
    mine = [
        user
        for user in _entries(root[0].get("IOConsoleUsers") if root else None)
        if user.get("kCGSSessionUserIDKey") == os.getuid()
    ]
    return Seen(idle, locked=bool(mine) and all(user.get("CGSSessionScreenIsLocked") is True for user in mine))


def _entries(found: object) -> list[dict[str, object]]:
    """The property lists in `found`, which ioreg answers with."""
    items = cast("list[object]", found) if isinstance(found, list) else []
    return [cast("dict[str, object]", item) for item in items if isinstance(item, dict)]


def someone_there(seen: Seen) -> Why | None:
    """Why someone may see the app now; None when nobody can."""
    if seen.idle is None:
        return Why("unknown", "macOS does not say whether someone uses this Mac")
    if seen.idle < MOMENT or (not seen.locked and seen.idle < AWAY):
        return Why("used", f"someone used this Mac {_ago(seen.idle)} ago")
    return None


def _ago(time: timedelta) -> str:
    minutes = int(time.total_seconds() // 60)
    hours = minutes // 60
    if hours:
        return f"{hours} hour{'' if hours == 1 else 's'}"
    return f"{minutes} minute{'' if minutes == 1 else 's'}" if minutes else "less than a minute"


class AppUse:
    """What the app's page said last, and since when the app is behind."""

    def __init__(self, folder: Path) -> None:
        """`folder` is the web server's: how long the app is behind counts on over the server's own restarts."""
        self._path = folder / BEHIND
        self._word: AppWord | None = None
        self._at: datetime | None = None
        self._behind: tuple[str, datetime] | None = None
        """The noted version and time once more, for a disk that can't keep them."""

    def say(self, word: AppWord, now: datetime) -> None:
        """The page's word, with one of its questions."""
        self._word, self._at = word, now

    def behind_since(self, version: str, now: datetime) -> datetime:
        """Since when hz finds the app at `version` too old; from now on, if it did not before."""
        for noted in (self._behind, self._read()):
            if noted is not None and noted[0] == version and (since := remembered(noted[1], now)) is not None:
                self._behind = (version, since)
                return since
        self._behind = (version, now)
        with suppress(OSError, HeinzelError):  # then it counts for as long as this server runs
            private_write(self._path, json.dumps({"app": version, "since": now.astimezone(UTC).isoformat()}) + "\n")
        return now

    def _read(self) -> tuple[str, datetime] | None:
        try:
            [noted] = _entries([json.loads(self._path.read_text(encoding="utf-8"))])
            return str(noted.get("app")), datetime.fromisoformat(str(noted.get("since"))).astimezone(UTC)
        except (OSError, ValueError):
            return None

    def why_not(self, version: str, now: datetime, seen: Callable[[], Seen] = look) -> Why | None:
        """Why hz does not restart the app at `version` now, though its update is here; None when it may."""
        since = self.behind_since(version, now)
        word, at = self._word, remembered(self._at, now)
        if word in SAID and at is not None:
            holds = now - at < FRESH if word in PASSING else now - since < LEFT
            if holds or word == "cancelled":
                return Why(str(word), SAID[str(word)])
        if (there := someone_there(seen())) is not None:
            return there
        if now - since < PAGE_FIRST:
            return Why("soon", "the app restarts itself within a few minutes")
        return None
