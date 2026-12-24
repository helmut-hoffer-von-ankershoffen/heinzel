"""Having the desktop app's release here before it is needed, and asking GitHub for it once.

The web server's check runs every minute on Dev. While the app is open it can't be replaced, so the check fetches the
release once, verified, and after that asks nothing until the countdown installs it. A try that failed waits, too.
No countdown starts before the release is here (`holds`): one that can't be had would count down for nothing.
"""

import errno
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import SubprocessError
from tempfile import TemporaryDirectory

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_report import SILENT
from heinzel.heads._desktop_seal import ForeignAppError
from heinzel.services.core._desktop_update_settled import desktop_update_settled
from heinzel.services.core._remembered import remembered

AGAIN = timedelta(minutes=30)
"""How long a failed try stands when GitHub doesn't say when to ask again."""


LATER = timedelta(hours=6)
"""The same after a whole download, up to 119 MB: when the app was refused, when this disk could not take it, and when
it could not be kept or is gone from the cache again. Half an hour later the same would hardly end better."""
FIRST = timedelta(minutes=10)
"""How long the countdown waits for the first try, which comes with the server's first check after its start."""
DOWNLOADS = "The new app is downloaded and checked first."
UNFINISHED = "The download of the new app ended without a result."
NO_PLACE = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.EACCES, errno.EPERM})
"""What a disk answers that can't take the app: no fault of the network."""


@dataclass(frozen=True, slots=True)
class _Result:
    """How the last try for `version` ended, and until when it stands; without `why` the app was downloaded."""

    version: str
    why: str | None
    until: datetime


class AppAhead:
    """What one server knows of the app's release for the hz it runs.

    One rule bounds what it downloads: every try leaves a result (`trying`), and until that is due there is no other.
    """

    def __init__(self) -> None:
        """Nothing was tried yet."""
        self._result: _Result | None = None
        self._asked: datetime | None = None

    def _last(self, version: str) -> _Result | None:
        return self._result if self._result is not None and self._result.version == version else None

    def waits(self, version: str, now: datetime) -> bool:
        """Whether no other try for `version` may start now; a download that is still here holds nothing up.

        None starts at all for an app that did not start here or needs a newer macOS (`desktop_update_settled`).
        """
        if desktop_update_settled(Path.home(), version) is not None:
            return True
        last = self._last(version)
        if last is None or now >= (remembered(last.until, now, LATER) or now):
            return False
        return last.why is not None or not _desktop_kept.ready(version, DesktopFlavor.NATIVE)

    @contextmanager
    def trying(self, version: str, now: datetime) -> Generator[None]:
        """One try to install or fetch the app; however it ends, its result is noted.

        Raises:
            HeinzelError: What the try raised, like the others here.
            OSError: As above.
            SubprocessError: As above.
        """
        before, begun = self._result, _Result(version, DOWNLOADS, now + LATER)
        self._result = begun
        try:
            yield
        except (HeinzelError, OSError, SubprocessError) as exc:
            self._result = _Result(version, str(exc), _due(exc, now))
            raise
        except BaseException:
            self._result = _Result(version, UNFINISHED, now + LATER)
            raise
        if self._result is begun:  # nothing was downloaded: the open app was only looked at
            self._result = before

    def holds(self, version: str, now: datetime) -> tuple[str, datetime | None] | None:
        """Why no countdown may start for `version`, and when it is tried again; None once its app can be had.

        A failed try holds until one succeeds. A download that could not be kept holds nothing: the installer loads the
        app itself. Without any try it holds for `FIRST` only: an app hz has no record of is never fetched ahead.
        """
        if _desktop_kept.ready(version, DesktopFlavor.NATIVE):
            return None
        if (last := self._last(version)) is not None:
            if last.why is None:
                return None
            due = remembered(last.until, now, LATER) or now
            return last.why, due if due > now and last.why != DOWNLOADS else None
        self._asked = remembered(self._asked, now) or now
        return (DOWNLOADS, None) if now - self._asked < FIRST else None

    def fetch(self, version: str, now: datetime) -> None:
        """Download and verify the native app's release, unless it is here already; inside `trying`.

        Raises:
            HeinzelError: If it can't be had or is not the expected app.
            OSError: If it can't be written.
        """
        if _desktop_kept.ready(version, DesktopFlavor.NATIVE):
            return
        from heinzel.heads._desktop_closing import verified_archive  # noqa: PLC0415 - only when there is one to fetch

        with TemporaryDirectory(prefix="heinzel-app-") as folder:
            verified_archive(version, Path(folder), SILENT)
        self._result = _Result(version, None, now + LATER)


def _due(why: Exception, now: datetime) -> datetime:
    """When to try again after `why`: GitHub's own time, or `LATER` where the same download would end the same way."""
    until = getattr(why, "until", None)
    if until is not None:
        return datetime.fromtimestamp(until, UTC)
    refused = isinstance(why, ForeignAppError) or getattr(why, "problem", None) == say.bad_archive()
    return now + (LATER if refused or _no_place(why) else AGAIN)


def _no_place(why: BaseException | None) -> bool:
    """Whether this disk could not take the app, also where the installer words that as a failed download."""
    while why is not None:
        if isinstance(why, OSError) and why.errno in NO_PLACE:
            return True
        why = why.__cause__
    return False
