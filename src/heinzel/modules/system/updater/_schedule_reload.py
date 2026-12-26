"""How a web server restarts into the hz that another process installed beneath it (ADR 0116, ADR 0174).

A part of `_schedule.Schedule`, which it extends.

- It restarts only into an hz that starts: the server's own restart starts the new one once in a process of its own
  (`_start_check`). While that fails the server stays, works from memory, and looks again every few seconds, then
  every minute. After ten minutes the log and Settings name the command that repairs the installation. An hz that is
  only slow to start, on a busy computer, is tried again with more time, and nobody is told to repair it; one that
  hangs, after the longest time a start gets and more than once, counts as one that doesn't start. The command then
  names a newer release as soon as there is one: nothing else asks for news while this restart is owed.
- Someone else's installation is loaded at once: the 12 hours between two restarts on Stable (`_schedule_calm`) are for
  what automatic updates install.
- It restarts in front of nothing: running work holds it off, and so does a meeting countdown that is on screen or
  about to be, as it holds off the Mac app's update.
"""

import logging
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime

from packaging.version import Version

from heinzel import HeinzelError
from heinzel.kernel import Installation, ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._schedule_plan import CHECK_EVERY, MEETING, RELOAD_RETRY, TIMEOUT, UpdateFailure
from heinzel.modules.system.updater._schedule_retry import ScheduleRetry
from heinzel.services.install import _replaced_files
from heinzel.services.install._channels import shown_version
from heinzel.services.install._reinstall_advice import repair_command
from heinzel.services.install._start_check import Looks, StillStartingError

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""

MEETING_AGAIN = 20
"""Seconds until a restart that waits only for a meeting countdown asks again; the calendar is read as often."""
AFTER_THE_MEETING = "Heinzelmännchen was updated. It restarts after the meeting countdown; try again then."
NOT_FINISHED = "An update of Heinzelmännchen did not finish. Run this in a terminal: {command}"
NEWER_IS_OUT = (
    "An update of Heinzelmännchen did not finish, and hz {version} is out, which is newer. Run this in a terminal: "
    "{command}"
)


class ScheduleReload(ScheduleRetry):
    """The restart into another hz; what it needs of the rest is declared here."""

    _restart: Callable[[], None] | None
    _read_settings: Callable[[], Settings]

    meeting: Callable[[float], bool] | None = None
    """Whether a meeting countdown is on screen or soon to be, waiting at most the seconds given; the web head's."""
    _reloading: str | None = None
    """The installed hz this process asked to restart into; asked once, the restart replaces the process."""
    _stuck: UpdateFailure | None = None
    """Since when no hz starts from the installed files, and what a person can do about it."""
    _stuck_read: bool = False
    _looks: Looks

    def waiting_for(self) -> list[str]:
        """What work holds off a restart now, declared by `Schedule`."""
        raise NotImplementedError

    def _in_a_meeting(self) -> bool:
        """Whether a meeting countdown is on screen or about to be; this reads the calendar."""
        return self.meeting is not None and self.meeting(1.0)

    def _meeting_over(self) -> bool:
        """Wait until no meeting countdown is in the way of a restart that ends an installation; False when stopped."""
        while self._in_a_meeting():
            if self._stop.wait(MEETING_AGAIN):
                return False
        return True

    def _installed_elsewhere(self) -> str | None:
        """The hz version installed now when it isn't the one this process runs; None when it is, or can't be read.

        `hz system update`, the footer of another window, another `hz ui serve` on this state folder or the desktop
        app may have installed a release since this process started. Doubt counts as none: no restart on a guess.
        Every check asks, so the tool is read again only once it changed, and always before a restart into it.
        """
        try:
            installation, running = self._kernel.resolve(Installation), Version(self._version)
            if Version(installation.checked_core_version()) == running:
                return None
            installed = installation.installed_core_version()
            return installed if Version(installed) != running else None
        except Exception:  # noqa: BLE001 - unreadable metadata keeps this process; the next check asks again
            log_event(log, "update.auto.installed_version", level=logging.DEBUG, outcome="unreadable", exc_info=True)
            return None

    def _load_installed(self, now: datetime) -> bool:
        """Restart into the hz installed under this process, once idle; True while the installed one differs.

        This process can't apply news then: `system.apply-announced` refuses an outdated process ("reload before
        updating"), and that failure would hold every server on this state folder off for six hours, while the
        footer keeps saying an update is available. The process that starts runs what is installed and asks for
        news itself.
        """
        installed = self._installed_elsewhere()
        if installed is None or self._restart is None:
            return False
        if self._reloading == installed or not self._looks.due(now):
            return True
        waiting = self.waiting_for() or ([MEETING] if self._in_a_meeting() else [])
        if self._stuck is None:
            _replaced_files.say(AFTER_THE_MEETING if waiting == [MEETING] else _replaced_files.UPDATING)
        if waiting:
            self._looks.pause(now)
            self._next_check = now + RELOAD_RETRY
            log_event(log, "update.auto.reload", outcome="waiting", installed=installed, waiting=", ".join(waiting))
            return True
        log_event(log, "update.auto.reload", outcome="restarting", installed=installed, running=self._version)
        self._reloading = installed
        try:
            self._restart()
        except Exception as exc:  # noqa: BLE001 - this process keeps running; the next look tries again
            self._reloading = None
            self._next_check = now + RELOAD_RETRY
            log_event(
                log, "update.auto.reload", level=logging.WARNING, outcome="error", installed=installed, error=str(exc)
            )
            if isinstance(exc, StillStartingError):
                _replaced_files.notice()  # asked again soon, not at the next check
                self._looks.pause(self._clock())
            else:
                self._not_yet(self._clock(), installed)
        return True

    def _files_replaced(self, now: datetime) -> bool:
        """Whether this step was about a restart that something needs now, not only at the next check.

        A request or a step of the updater failed on the files another process replaced, or a restart into them did
        not work. With automatic updates off too: nothing is installed. Until it has happened there is no other step:
        what it needs may be gone, and news is for the hz that starts.
        """
        if self._restart is None or (not _replaced_files.noticed() and self._looks.began is None):
            return False
        if not _replaced_files.replaced() and self._installed_elsewhere() is None:
            self._looks, self._stuck = Looks(), None  # what this process runs is back
            _replaced_files.forget()
            _replaced_files.say(_replaced_files.UPDATING)
            return False
        if self._looks.ahead(now):  # a clock that was ahead wrote them (`_right_clock`)
            self._looks = Looks()
        if self._looks.due(now) and not self._load_installed(now):
            self._not_yet(now, None)  # its version can't be read: uv is at it, or was stopped halfway
        return True

    def _stuck_or(self, message: str | None) -> str | None:
        """`message`, or the command that repairs the installation until a person read it; Settings keeps that one."""
        return message if self._stuck is None or self._stuck_read else self._stuck.reason

    def _not_yet(self, now: datetime, installed: str | None) -> None:
        """No hz started from the installed files at `now`: look again soon, and say so to a person after a while."""
        self._looks.later(now)
        if self._looks.began is None or not self._looks.overdue(now):
            return
        news = self._newer_than(installed)
        command = repair_command(news or installed or self._version)
        words = NOT_FINISHED.format(command=command)
        if news is not None:
            words = NEWER_IS_OUT.format(version=shown_version(news), command=command)
        if self._stuck is None or self._stuck.reason != words:
            self._stuck, self._stuck_read = UpdateFailure(at=self._looks.began, reason=words), False
            _replaced_files.say(words)
            log_event(log, "update.auto.reload", level=logging.ERROR, outcome="stuck", repair=words)

    def _newer_than(self, installed: str | None) -> str | None:
        """A release newer than the hz that doesn't start here; asked for as often as at other times."""
        with suppress(HeinzelError, OSError, ValueError, ImportError):  # its files may be gone: the command stays
            settings, cache = self._read_settings(), ReleaseCache(self._kernel.settings.cache_dir)
            if settings.update_check and not cache.is_fresh(CHECK_EVERY, channel=settings.update_channel):
                cache.refresh(self._kernel.resolve(ReleaseSource), TIMEOUT)
            return cache.newer_than(installed or self._version, settings.update_channel)
        return None
