"""Looking after Heinzel Notifier on macOS: the bundled app in place, no leftover processes, no stray copies."""

__lazy_modules__ = [
    "heinzel.modules.system._desktop_opener",
]

import logging
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel import HeadRefresh
from heinzel.kernel._desktop_isolation import desktop_isolated
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system._desktop_opener import launch_desktop_opener
from heinzel.modules.system.notify._macos import BUNDLED, EXECUTABLE, NotifierApp
from heinzel.modules.system.notify._models import Cleaned
from heinzel.modules.system.notify._native import HEINZEL, Native

logger = logging.getLogger("heinzel.modules.system.notify._service")
"""The logger these steps always wrote to, before they moved out of the service."""
_EVENTS = get_logger("system.notify")

STRAY_EVERY = timedelta(days=1)
"""How often the daemon asks macOS to forget copies of Heinzel Notifier it met at other paths (it takes seconds)."""


def refresh_notifier(site_packages: Path | None) -> HeadRefresh | None:
    """Replace an existing notifier from the installed Core bundle without launching it."""
    if str(sys.platform) != "darwin" or desktop_isolated():
        return None
    bundled = BUNDLED if site_packages is None else site_packages / BUNDLED.relative_to(Path(__file__).parents[4])
    app = NotifierApp(bundled=bundled)
    if not (app.path / EXECUTABLE).is_file():
        return None
    if (bundled / EXECUTABLE).is_file():
        try:
            installed = app.ensure()
        except OSError as exc:
            detail = str(exc)
        else:
            if installed.state in {"installed", "current"}:
                log_event(_EVENTS, "notify.notifier.refresh", outcome="ok", path=str(app.path), state=installed.state)
                return HeadRefresh(head="notifier", status="verified", detail="Matches the installed Core bundle.")
            detail = installed.detail
        detail = f"{detail.rstrip('.')}. Run `hz system notify install` to finish."
    else:
        detail = "The installed Core package has no bundled notifier. Use a build that includes Heinzel Notifier."
    log_event(_EVENTS, "notify.notifier.refresh", level=logging.WARNING, outcome="error", error=detail)
    return HeadRefresh(head="notifier", status="failed", detail=detail)


def look_after(notifier: Native, directory: Path, now: datetime, *, install: bool = True) -> None:
    """End Heinzel Notifier processes that outlived any notification: a build that couldn't end itself, or a hang.

    Every tick with native delivery enabled does it, so an installation heals itself after it is updated.
    Its failure is logged.
    """
    if notifier.name != HEINZEL or notifier.app is None:
        return
    try:
        if install:  # missing or an older build: put the bundled one in place, no command to type
            installed = notifier.app.ensure()
            if installed.state in {"outdated", "missing"} and installed.detail:
                log_event(
                    _EVENTS,
                    "notify.notifier.install_incomplete",
                    level=logging.WARNING,
                    state=installed.state,
                    detail=installed.detail,
                )
        ended = notifier.app.clean()
    except Exception:
        logger.exception("looking after Heinzel Notifier failed")
        return
    if ended:
        log_event(_EVENTS, "notify.notifier.ended_leftovers", level=logging.WARNING, count=ended)
    forget_strays(notifier.app, directory, now)


def forget_strays(app: NotifierApp, directory: Path, now: datetime) -> int:
    """Make macOS forget copies of the app it met elsewhere (a test, a worktree), at most once a day.

    macOS lists every path an app was launched from, under one name, in System Settings > Notifications.
    """
    marker = directory / "strays-forgotten-at"
    try:
        if now - STRAY_EVERY < datetime.fromisoformat(marker.read_text(encoding="utf-8")) <= now:
            return 0
    except (OSError, ValueError):
        pass
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker.write_text(now.isoformat(), encoding="utf-8")
        forgotten = app.unregister_strays()
    except Exception:
        logger.exception("making macOS forget stray Heinzel Notifier copies failed")
        return 0
    if forgotten:
        log_event(_EVENTS, "notify.notifier.forgot_strays", level=logging.WARNING, count=forgotten)
    return forgotten


def install_app(app: NotifierApp) -> tuple[str, str, str, str | None]:
    """Bring the bundled app up to date and in place: its path, state, the state before, and a detail.

    Raises:
        HeinzelError: If Heinzel Notifier can't be copied into ~/Applications.
    """
    previous = app.inspect().state
    failed = app.rebuild()  # a source checkout: the bundled app may predate its sources
    try:
        installed = app.ensure() if failed is None else None
    except OSError as exc:
        msg = f"Heinzel Notifier can't be installed in {app.path}: {exc.strerror or exc}"
        raise HeinzelError(msg) from exc
    if installed is None:  # never copy a bundle the rebuild could not bring up to date
        state = "outdated" if previous != "missing" else "missing"
        detail = f"building it failed ({failed}); install the Xcode Command Line Tools: xcode-select --install"
        return str(app.path), state, previous, detail
    return str(installed.path), installed.state, previous, installed.detail or None


def clean(notifier: Native) -> Cleaned:
    """End every leftover Heinzel Notifier process (ones that ran longer than five minutes)."""
    if notifier.name != HEINZEL or notifier.app is None:
        return Cleaned(ended=0, running=0, unregistered=0)
    ended = notifier.app.clean()
    return Cleaned(ended=ended, running=len(notifier.app.instances()), unregistered=notifier.app.unregister_strays())


def open_command(command: list[str]) -> None:
    """Start `command` (an argument list, no shell) without waiting for it.

    Raises:
        HeinzelError: If its program isn't on this machine's PATH.
    """
    executable = shutil.which(command[0])
    if executable is None:
        msg = f"{command[0]} isn't on this machine's PATH"
        raise HeinzelError(msg)
    launch_desktop_opener([executable, *command[1:]])
