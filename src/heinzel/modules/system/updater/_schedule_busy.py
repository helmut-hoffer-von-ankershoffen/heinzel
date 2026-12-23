"""What the automatic update schedule does when another installation change holds the tool (ADR 0116).

A part of `_schedule.Schedule`, which it extends. The gates are only read here; an update that meets one tries again in
minutes (`_busy`).
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._download",
    "heinzel.modules.system.updater._schedule_plan",
    "heinzel.modules.system.updater._schedule_policy",
    "heinzel.modules.system.updater._schedule_state",
]

import logging
from collections.abc import Callable
from datetime import datetime
from typing import IO, Any

from heinzel.kernel import Installation
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._busy import BUSY, BUSY_LIMIT, BUSY_RETRY, InstallationBusyError, gate_present
from heinzel.modules.system.updater._download import NotThereYetError
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import Plan, failure_message, not_there_yet
from heinzel.modules.system.updater._schedule_policy import error_reason
from heinzel.modules.system.updater._schedule_state import unlock as _unlock

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""


class ScheduleBusy:
    """The busy side of the schedule; what it needs of the rest is declared here."""

    _kernel: UpdateKernel
    _version: str
    plan: Plan
    _applying: IO[str] | None
    _error: str | None
    _clock: Callable[[], datetime]
    _run_update: Callable[[dict[str, Any]], object]

    def _editing(self) -> Any:  # noqa: ANN401 - the plan's context manager, declared by `Schedule`
        """The saved plan, to change and save."""
        raise NotImplementedError

    def _fail(self, message: str, *, reason: str | None = None, gate: bool = False) -> None:
        """Record a failure."""
        raise NotImplementedError

    def _forget_history(self, now: datetime) -> None:
        """Drop a failure that is history (its retry time passed, or an older version ran) from the latest plan."""
        with self._editing() as plan:
            plan.expire(self._version, now)

    def _repair_plugins(self) -> None:
        """Install what plugins require but lack, declared by `Schedule`."""
        raise NotImplementedError

    def _after_quiet_check(self, *, busy: bool) -> None:
        """After a check that installs nothing: the desktop app and missing plugins, unless an update is pending.

        Then the app is only fetched: an update that stays pending must not keep the app from following for good. Not
        while a countdown runs, which a download would hold up.
        """
        plan = self.plan
        if not busy and not plan.core and not plan.plugins:
            self._refresh_desktop()
            self._repair_plugins()
        elif plan.apply_at is None:
            self._fetch_desktop()

    def _fetch_desktop(self) -> None:
        """Have this hz's desktop app here before it can be installed: the web head's `AutoUpdater` does."""

    def _refresh_desktop(self) -> None:
        """Bring an already installed desktop shell up to this running stable Core: the web head's `AutoUpdater` does.

        The desktop installation belongs to the heads, which this context does not import.
        """

    _gate_since: datetime | None = None
    """Since when a gate of another installation change has been there without a break; this process only."""
    _busy_since: datetime | None = None
    """Since when every update attempt met another installation change; this process only."""

    def _attempt(self, news: dict[str, Any]) -> object | None:
        """The update's answer, or None when it tries again in minutes.

        Then another change held the tool, or a release just published isn't in the package index yet.

        Raises:
            Exception: Whatever else the update raised; the schedule reports it as a failure.
        """
        try:
            result = self._run_update(news)
        except InstallationBusyError as exc:  # nothing was changed: another change holds the tool now
            self._wait_for_change(exc)
            return None
        except NotThereYetError as exc:  # nothing was changed: the package index is some minutes behind
            self._busy_since = None
            self._wait_for_release(exc.releases)
            return None
        except Exception:
            self._busy_since = None
            raise
        self._busy_since = None
        return result

    def _wait_for_release(self, releases: list[str]) -> None:
        """What was announced isn't in the package index yet: the same news waits some minutes, and nothing failed."""
        with self._editing() as plan:
            wait = not_there_yet(plan, releases, self._clock())
        minutes = round(wait.total_seconds() / 60)
        log_event(log, "update.auto.not_there_yet", releases=", ".join(releases), retry_in_minutes=minutes)
        _unlock(self._applying)
        self._applying = None

    def _busy_waits(self) -> list[str]:
        """What another installation change adds to what holds the countdown off: its name, or nothing."""
        return [BUSY] if self._installation_busy() else []

    def _installation_busy(self) -> bool:
        """Whether another installation change holds the tool now, and has for less than `BUSY_LIMIT`.

        Reading the gates changes nothing. A gate older than the limit no longer holds the countdown: the update then
        meets it and reports it the ordinary way, so the pane names it.
        """
        try:
            held = gate_present(self._kernel.resolve(Installation).prefix, self._kernel.settings.state_dir)
        except Exception:
            log.debug("the installation change gates couldn't be read", exc_info=True)
            held = False
        if not held:
            self._gate_since = None
            return False
        now = self._clock()
        self._gate_since = self._gate_since or now
        return now - self._gate_since < BUSY_LIMIT

    def _wait_for_change(self, exc: InstallationBusyError) -> None:
        """Another change met the update before it changed anything: try again in minutes, not after a failure.

        Once the change has held the tool for `BUSY_LIMIT`, the refusal is an ordinary failure, named in the pane.
        """
        now = self._clock()
        self._busy_since = min(since for since in (self._busy_since, self._gate_since, now) if since is not None)
        if now - self._busy_since >= BUSY_LIMIT:
            self._busy_since = None
            self._error = error_reason(exc)
            self._fail(failure_message(self._version), reason=self._error, gate=True)
            return
        log_event(log, "update.auto.busy", reason=str(exc), retry_in_minutes=round(BUSY_RETRY.total_seconds() / 60))
        with self._editing() as plan:
            plan.applying = False
            plan.apply_at = None
            plan.window_at = now + BUSY_RETRY
        _unlock(self._applying)
        self._applying = None
