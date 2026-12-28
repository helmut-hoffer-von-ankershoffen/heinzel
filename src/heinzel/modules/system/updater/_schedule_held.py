"""What the automatic update schedule does about plugins: news that stays as installed, and news that waits.

A part of `_schedule.Schedule`, which it extends; the engine is only asked through `ScheduledPlugins`.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._schedule_policy", "heinzel.modules.system.updater._schedule_state"]

import logging
from contextlib import AbstractContextManager
from datetime import datetime
from typing import IO

from heinzel.kernel import Installation, PluginNews, PluginReleases, Settings
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import TIMEOUT, Plan, PluginHold
from heinzel.modules.system.updater._schedule_plan import block as _block
from heinzel.modules.system.updater._schedule_plan import not_newer as _not_newer
from heinzel.modules.system.updater._schedule_plan import unblock as _unblock
from heinzel.modules.system.updater._schedule_plugins import ScheduledPlugins
from heinzel.modules.system.updater._schedule_policy import AgeGate, plugin_holds, source_plugins
from heinzel.modules.system.updater._schedule_state import unlock as _unlock

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had: log names stay as they were before the plan moved here."""
events = get_logger("web.auto_update")


class SchedulePluginNews:
    """The plugin side of the schedule; what it needs of the rest is declared here."""

    _kernel: UpdateKernel
    _version: str
    _applying: IO[str] | None
    plan: Plan
    _repositories: tuple[list[str], dict[str, str]]
    """What the last look of this server read: repositories that tag nothing, and those it couldn't read."""

    def waiting_for(self) -> list[str]:
        """What holds off the countdown now."""
        raise NotImplementedError

    def _editing(self) -> AbstractContextManager[Plan]:
        """The saved plan, to change and save."""
        raise NotImplementedError

    def _check_plugins(self, settings: Settings, now: datetime, core: str | None = None) -> PluginNews:
        """The newest plugin releases old enough to install that fit hz and can move with what they need.

        `core` is the hz release this check found, which installs with them; else they have to fit the running one.

        On Dev, a release of a plugin pinned to a commit of one of the maintainer's repositories (by its release tag)
        or a first-party one from PyPI is old enough at once (ADR 0137, amended 18 Dec); every other release, and every
        one on stable, waits the minimum age.
        """
        if not self._kernel.provides(PluginReleases):
            return PluginNews({})
        dev, stable = settings.update_channel == "dev", settings.update_channel == "stable"
        hours = settings.auto_update_plugin_min_age_hours
        gate = AgeGate(hours, now, dev=dev, core=core or self._version, ask_withdrawn=stable)
        return self._kernel.resolve(PluginReleases).announceable(TIMEOUT, gate)

    def _forget_installed_plugins(self, plan: Plan) -> None:
        """Drop plugin news the installation already has or holds as it is: no needless restart."""
        if not plan.plugins or plan.applying or plan.restarting_to is not None:
            return
        try:
            installation = self._kernel.resolve(Installation)
            installed = installation.installed_versions(list(plan.plugins))
            engine = self._plugins()
            held = engine.held_names(installation.plugin_pins()) if engine else frozenset[str]()
        except Exception:  # noqa: BLE001 - unreadable metadata keeps the news; the next check asks again
            return
        remaining = {
            name: version
            for name, version in plan.plugins.items()
            if name not in held and not (name in installed and _not_newer(version, installed[name]))
        }
        if remaining != plan.plugins:
            plan.failed_handover = None  # a receipt only covers the original selection, even across a restart
            plan.plugins = remaining
        if not plan.pending:
            plan.window_at = plan.apply_at = None
            plan.postponements = 0

    def _plugins(self) -> ScheduledPlugins | None:
        """The update engine's say about plugins; None where the running kernel provides none."""
        return self._kernel.resolve(ScheduledPlugins) if self._kernel.provides(ScheduledPlugins) else None

    def by_hand(self) -> list[str]:
        """Installed plugins from git, a folder or a URL: automatic updates leave them exactly as they are (ADR 0116).

        hz and the plugins from PyPI update around them; a person updates these. A plugin pinned to a GitHub commit
        whose repository tags its releases updates by itself (ADR 0137), once a check could read those tags.
        """
        followed = set(self.plan.followed)
        try:
            pins = self._kernel.resolve(Installation).plugin_pins()
            engine = self._plugins()
            original = engine.original_pins(pins) if engine else pins
            return source_plugins(original, followed, self._repositories[0])
        except Exception:  # noqa: BLE001 - an unreadable receipt holds updates as well
            return ["the plugins (the uv receipt can't be read)"]

    def holds(self) -> list[PluginHold]:
        """Every installed plugin automatic updates leave alone: held to one version, or installed from a source."""
        try:
            pins = self._kernel.resolve(Installation).plugin_pins()
            engine = self._plugins()
            original = engine.original_pins(pins) if engine else pins
            kept = engine.kept_names(pins) if engine else frozenset[str]()
        except Exception:  # noqa: BLE001 - an unreadable receipt holds updates as well
            return []
        return plugin_holds(original, set(self.plan.followed), kept, *self._repositories)

    def _left_to_apply(self) -> bool:
        """Whether news is left once what stays as installed is dropped; if none is, nothing installs or restarts."""
        with self._editing() as plan:
            plan.applying = False
            self._forget_installed_plugins(plan)
            plan.applying = plan.pending
        if not self.plan.pending:
            _unlock(self._applying)
            self._applying = None
        return self.plan.pending

    def _block(self, why: str) -> None:
        with self._editing() as plan:
            _block(plan, why)
        log_event(events, "update.auto.blocked", level=logging.WARNING, reason=why)
        _unlock(self._applying)
        self._applying = None

    def _release_skipped(self) -> None:
        """A plugin skipped once updates again as soon as its repository can be read, while nothing is busy."""
        if not self._kernel.provides(ScheduledPlugins) or self.waiting_for():
            return
        try:
            released = self._kernel.resolve(ScheduledPlugins).release_readable()
        except Exception:  # noqa: BLE001 - it stays as installed and listed; the next check asks again
            log_event(log, "update.auto.release", level=logging.WARNING, outcome="error", exc_info=True)
            return
        if released:
            log_event(log, "update.auto.release", outcome="ok", plugins=", ".join(released))

    def _recheck_blocked(self, now: datetime) -> None:
        """Whether what blocked news waited for is gone; a changed reason is said once."""
        if self.plan.blocked is None or not self._kernel.provides(ScheduledPlugins):
            return
        try:
            why = self._kernel.resolve(ScheduledPlugins).blocker(self.plan.core, self._version)
        except Exception:  # noqa: BLE001 - an unreadable installation keeps waiting; the next check asks again
            log_event(log, "update.auto.blocked", level=logging.DEBUG, outcome="unreadable", exc_info=True)
            return
        if why == self.plan.blocked:
            return
        with self._editing() as plan:
            if why is None:
                _unblock(plan, now)
            else:
                _block(plan, why)
        log_event(log, "update.auto.blocked", reason=why or "no longer")
