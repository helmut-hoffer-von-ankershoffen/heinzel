"""Having the desktop app's release here before it is needed, and asking GitHub for it once.

The web server's check runs every minute on Dev. While the app is open it can't be replaced, so the check fetches the
release once, verified, and after that asks nothing until the countdown installs it. A try that failed waits, too.
No countdown starts before the release is here (`holds`): one that can't be had would count down for nothing.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_report import SILENT
from heinzel.heads._desktop_seal import ForeignAppError
from heinzel.kernel._desktop_app import desktop_app_here

AGAIN = timedelta(minutes=30)
"""How long a failed try stands when GitHub doesn't say when to ask again."""


REFUSED_AGAIN = timedelta(hours=6)
"""The same for an app that was refused: the same download, up to 119 MB, is hardly another one half an hour later."""
FIRST = timedelta(minutes=10)
"""How long the countdown waits for the first try, which comes with the server's first check after its start."""
DOWNLOADS = "The new app is downloaded and checked first."


class AppAhead:
    """What one server knows of the app's release for the hz it runs."""

    def __init__(self) -> None:
        """Nothing was tried yet."""
        self._failed: str | None = None
        self._why = ""
        self._until = datetime.min.replace(tzinfo=UTC)
        self._asked: datetime | None = None

    def waits(self, version: str, now: datetime) -> bool:
        """Whether the last try for `version` failed and the next is not due."""
        return self._failed == version and now < self._until

    def failed(self, version: str, now: datetime, why: Exception) -> None:
        """No try before GitHub's own time, or before `AGAIN` or `REFUSED_AGAIN`."""
        refused = isinstance(why, ForeignAppError) or getattr(why, "problem", None) == say.bad_archive()
        until = getattr(why, "until", None)
        self._failed, self._why = version, str(why)
        self._until = (
            now + (REFUSED_AGAIN if refused else AGAIN) if until is None else datetime.fromtimestamp(until, UTC)
        )

    def holds(self, version: str, flavor: str, now: datetime) -> tuple[str, datetime | None] | None:
        """Why no countdown may start for `version`, and when it is tried again; None once its app is here.

        A failed try holds until one succeeds. Without any try it holds for `FIRST` only: an app hz has no record of is
        never fetched ahead.
        """
        if _desktop_kept.ready(version, flavor):
            return None
        if self._failed == version:
            return self._why, self._until if self._until > now else None
        self._asked = self._asked or now
        return (DOWNLOADS, None) if now - self._asked < FIRST else None

    @staticmethod
    def fetch(version: str) -> None:
        """Download and verify the release for the installed app's flavor, unless it is here already.

        Raises:
            HeinzelError: If it can't be had or is not the expected app.
            OSError: If it can't be written.
        """
        app = desktop_app_here()
        flavor = DesktopFlavor((app and app.variant) or DesktopFlavor.NATIVE)
        if _desktop_kept.ready(version, flavor):
            return
        from heinzel.heads._desktop_closing import verified_archive  # noqa: PLC0415 - only when there is one to fetch

        with TemporaryDirectory(prefix="heinzel-app-") as folder:
            verified_archive(version, Path(folder), SILENT, flavor)
