"""What the schedule tells of each plugin's releases, and a look for news that someone asks for now (`UpdaterLooks`).

A part of `_schedule.Schedule`, which it extends. A look asked for is the schedule's own next look, only sooner: the
same thread takes it, so the channel, the waiting time, pins and the calm moment decide about what it finds as always.
"""

__lazy_modules__ = ["heinzel.modules.system.updater"]

import re
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version
from pydantic import JsonValue

from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.updater import _github_kept
from heinzel.modules.system.updater._schedule_plan import RECHECK_GAP, Plan, PluginHold
from heinzel.spec._updater_looks import ASK, PluginLooks, PluginOffer

log = get_logger("web.auto_update")
_WAITS = re.compile(r"(?P<name>[A-Za-z0-9][\w.-]*)(?: (?P<version>\S+))? waits(?P<other> for \S+)?: (?P<why>.+)")
"""A line of `Plan.held_plugins`: one plugin, the release it is about, and why that waits."""


def _sentence(words: str) -> str:
    return words[:1].upper() + words[1:]


def _version(text: str | None) -> Version:
    try:
        return Version(text or "0")
    except InvalidVersion:
        return Version("0")


def _alone(hold: PluginHold) -> str:
    """Why the updater leaves a plugin alone, for whoever waits for its release."""
    if hold.why == "kept":
        return f"You keep it as installed; `hz system keep {hold.name} --undo` lets it update again."
    if hold.why == "pinned":
        return (
            f"It is pinned to {hold.version}: only you move it." if hold.version else "It is pinned: only you move it."
        )
    source = {"git": "a git repository", "folder": "a folder", "link": "a link"}.get(hold.how or "", "its source")
    return f"It is installed from {source}, so hz does not look for it: only you update it."


def offers(plan: Plan, holds: list[PluginHold], calm: list[str]) -> dict[str, PluginOffer]:
    """Each plugin the updater can say something about: the newest release it found, and why that is not here yet.

    `calm` are the lines about the calm moment that all plugins wait for.
    """
    found: dict[str, PluginOffer] = {}
    for hold in holds:
        found[canonicalize_name(hold.name)] = PluginOffer(waits=_alone(hold))
    waiting: dict[str, tuple[Version, PluginOffer]] = {}
    for line in plan.held_plugins:
        if (told := _WAITS.fullmatch(line)) is None:
            continue
        name, version = canonicalize_name(told["name"]), _version(told["version"])
        if name not in waiting or version > waiting[name][0]:
            why = f"It waits{told['other']}: {told['why']}" if told["other"] else _sentence(told["why"])
            waiting[name] = (version, PluginOffer(offered=told["version"], waits=why))
    for held, (_, offer) in waiting.items():
        found[held] = offer
    everybody = _all_wait(plan, calm)
    for given, release in plan.plugins.items():
        name = canonicalize_name(given)
        if name not in waiting or _version(release) > waiting[name][0]:
            found[name] = PluginOffer(offered=release, waits=everybody)
    return found


def _all_wait(plan: Plan, calm: list[str]) -> str | None:
    """Why nothing that may install does so just now; None when it installs in a moment."""
    if plan.blocked is not None:
        return plan.blocked
    if plan.retry_at is not None:
        reason = (plan.failed_reason or "it did not work").removesuffix(".")
        return f"The last automatic update failed: {reason}. hz tries again at {_at(plan.retry_at)}."
    return calm[0] if calm else None


def _at(moment: datetime) -> str:
    return f"{moment.astimezone():%Y-%m-%d %H:%M %Z}"


class ScheduleAsked:
    """The side of the schedule that others ask; what it needs of the rest is declared here."""

    _clock: Callable[[], datetime]
    _lock: threading.Lock
    _looked: tuple[datetime, bool, bool] | None
    _next_check: datetime
    _held: bool
    _stop: threading.Event
    plan: Plan

    _plugins_error: str | None = None
    """Why the last look for plugin releases failed; this process only."""

    def reason(self) -> str | None:
        """Why automatic updates can't run here now."""
        raise NotImplementedError

    def holds(self) -> list[PluginHold]:
        """Every installed plugin automatic updates leave alone."""
        raise NotImplementedError

    def _calm_lines(self, plan: Plan, now: datetime) -> list[str]:
        """Why updates wait for a calm moment, for people."""
        raise NotImplementedError

    def plugin_looks(self, command: str) -> dict[str, JsonValue]:
        """The answer to `UpdaterLooks`: what is known of plugin releases, after moving the next look up if asked to."""
        reason, asked = self.reason(), False
        if command == ASK and reason is None:
            asked = self._look_soon()
        holds = self.holds()
        with self._lock:
            now, plan = self._clock(), self.plan
            if reason is None and self._stop.is_set():
                reason = "The web server stops, so it does not look again."
            return PluginLooks(
                last_look=self._looked[0] if self._looked else None,
                look_error=self._plugins_error,
                next_look=self._next_check if reason is None else None,
                no_look=reason,
                asked=asked,
                plugins=offers(plan, holds, self._calm_lines(plan, now)),
            ).answer()

    def _look_soon(self) -> bool:
        """Let the schedule's thread look at its next step; False when it did so less than a minute ago."""
        now = self._clock()
        if self._looked is not None and timedelta(0) <= now - self._looked[0] < RECHECK_GAP:
            return False
        _github_kept.ask_again()
        self._next_check = min(self._next_check, now)
        log_event(log, "update.auto.look_asked")
        return True
