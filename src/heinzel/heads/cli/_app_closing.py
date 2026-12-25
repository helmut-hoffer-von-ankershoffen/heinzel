"""How `hz app install --restart` closes the open app: last, and only if it may be replaced."""

import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

import typer
from rich.console import Console

from heinzel import __version__
from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_closing import closes_late, ended, own_copy_open, verified_archive
from heinzel.heads._desktop_release import DesktopFlavor
from heinzel.heads._desktop_report import Reporter
from heinzel.kernel._desktop_app import read_bundle
from heinzel.kernel._desktop_update_failure import desktop_update_failed, may_replace_app
from heinzel.services.core import _github_limit

RESTART_DEFERRED = 75
"""The exit code when `--restart` found the app still open (EX_TEMPFAIL); `hz system update` reads it as deferred."""


def _to_close(*, switching: bool) -> Path | None:
    """The app that needs the update or the flavor switch and that this account has open; None if there is none."""
    from heinzel.heads._desktop_installation import desktop_to_update  # noqa: PLC0415 - native install only

    installed = desktop_to_update()
    if installed is None or (installed[1] == __version__ and not switching) or not own_copy_open(installed[0]):
        return None
    return installed[0]


class Closing:
    """Closes the open app for its update when `wanted`, always after its replacement was downloaded and verified.

    The installer calls it once the new app is ready. An app it can't close that late is closed by `early`.
    """

    def __init__(
        self,
        error: Console,
        flavor: DesktopFlavor | None,
        *,
        restart: bool,
        switching: bool,
        reopen: Callable[[], None],
    ) -> None:
        """For `--restart`, or a switch to the other flavor; `reopen` opens the app that is installed."""
        self.error, self.flavor, self.restart, self.switching = error, flavor, restart, switching
        self.wanted, self._reopen = restart or switching, reopen
        self.asked = False
        """Whether the app was asked to quit."""
        self.quit = False
        """Whether this command quit the app, so that it opens it again."""
        self.archive: Path | None = None
        self._folder: TemporaryDirectory[str] | None = None

    def early(self, reporter: Reporter) -> None:
        """Close an app the installer can't close itself (`closes_late`), once its release is here and verified.

        Raises:
            HeinzelError: If the release can't be had, or this account may not replace the app; it is not closed then.
            typer.Exit: With `RESTART_DEFERRED` if the app does not quit.
        """
        if (
            not self.wanted
            or self.archive is not None
            or closes_late()
            or (bundle := _to_close(switching=self.switching)) is None
        ):
            return
        self._may_replace(bundle)
        found = read_bundle(bundle)
        flavor = self.flavor or DesktopFlavor((found and found.variant) or DesktopFlavor.NATIVE)
        self._folder = TemporaryDirectory(prefix="heinzel-app-")
        self.archive = verified_archive(__version__, Path(self._folder.name), reporter, flavor)
        self._close(bundle)

    def __call__(self, bundle: Path) -> bool:
        """The installer's call when the new app is ready; whether the open one is gone."""
        from heinzel.heads._desktop_installation import is_open  # noqa: PLC0415 - native install only

        if not is_open(bundle):
            return ended(bundle)
        if not own_copy_open(bundle):
            return False  # another account's session runs it: nothing of this one to quit
        self._may_replace(bundle)
        return self._close(bundle)

    def record(self, why: Exception | say.Problem) -> None:
        """Keep why the app stays behind, for `hz system update`, doctor and the limit of automatic attempts.

        Only for `--restart`: a person's plain install that finds the app open is no failed update of the app.
        """
        problem = why if isinstance(why, say.Problem) else getattr(why, "problem", None)
        reason = str(why) if problem is None else problem.happened
        if self.restart:
            if (until := getattr(why, "until", None)) is not None:
                reason = _github_limit.USED_UP  # when hz goes on is told beside it
            desktop_update_failed(Path.home(), __version__, reason, time.time(), touched=self.asked, until=until)

    def close(self) -> None:
        """Remove the downloaded release."""
        if self._folder is not None:
            self._folder.cleanup()

    @staticmethod
    def _may_replace(bundle: Path) -> None:
        if not may_replace_app(bundle):
            from heinzel.heads._desktop_installation import DesktopInstallationError  # noqa: PLC0415 - native only

            msg = f"This account may not replace {bundle}."
            raise DesktopInstallationError(msg, say.other_account(bundle))

    def _close(self, bundle: Path) -> bool:
        """Ask the app to quit and wait until nothing runs from it any more; whether that is so.

        Raises:
            typer.Exit: With `RESTART_DEFERRED` if it refused, or is still open after `QUIT_SECONDS`.
        """
        from heinzel.heads._desktop_installation import QUIT_SECONDS, quit_app  # noqa: PLC0415 - native install only

        self.asked = True
        gone = quit_app(bundle)
        if gone:
            self.quit = True
            return ended(bundle)
        refused = gone is None
        problem = say.restart_refused() if refused else say.restart_deferred(QUIT_SECONDS)
        self.record(problem)
        for line in problem.lines():
            self.error.print(line, markup=False)
        # It did quit, but too late, or another account's session still runs the same app: it comes back as it was. One
        # that refused was quit by the person after that, and stays closed.
        if not refused and not own_copy_open(bundle):
            self._reopen()
        raise typer.Exit(RESTART_DEFERRED)
