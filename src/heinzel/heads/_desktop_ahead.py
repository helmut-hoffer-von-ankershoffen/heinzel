"""Having the desktop app's release here before it is needed, and asking GitHub for it once.

The web server's check runs every minute on Dev. While the app is open it can't be replaced, so the check fetches the
release once, verified, and after that asks nothing until the countdown installs it. A try that failed waits, too.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from heinzel.heads import _desktop_kept
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_report import SILENT
from heinzel.kernel._desktop_app import desktop_app_here

AGAIN = timedelta(minutes=30)
"""How long a failed try stands when GitHub doesn't say when to ask again."""


class AppAhead:
    """What one server knows of the app's release for the hz it runs."""

    def __init__(self) -> None:
        """Nothing was tried yet."""
        self._failed: str | None = None
        self._until = datetime.min.replace(tzinfo=UTC)

    def waits(self, version: str, now: datetime) -> bool:
        """Whether the last try for `version` failed and the next is not due."""
        return self._failed == version and now < self._until

    def failed(self, version: str, now: datetime, why: Exception) -> None:
        """No try before GitHub's own time, or before `AGAIN`."""
        until = getattr(why, "until", None)
        self._failed = version
        self._until = now + AGAIN if until is None else datetime.fromtimestamp(until, UTC)

    @staticmethod
    def fetch(version: str) -> None:
        """Download and verify the release for the installed app's flavor, unless it is here already.

        Raises:
            HeinzelError: If it can't be had or is not the expected app.
            OSError: If it can't be written.
        """
        app = desktop_app_here()
        flavor = DesktopFlavor((app and app.variant) or DesktopFlavor.NATIVE)
        if _desktop_kept.has(version, flavor):
            return
        from heinzel.heads._desktop_closing import verified_archive  # noqa: PLC0415 - only when there is one to fetch

        with TemporaryDirectory(prefix="heinzel-app-") as folder:
            verified_archive(version, Path(folder), SILENT, flavor)
