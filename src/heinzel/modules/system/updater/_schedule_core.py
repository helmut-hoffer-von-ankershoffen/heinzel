"""hz itself on Stable, for the schedule: which release automatic updates take or hold (ADR 0116).

Dev and Beta are judged in `_schedule_early`.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_policy",
]

from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

from packaging.version import Version

from heinzel.kernel import Installation, PluginRelease, PluginReleases, ReleaseCache, ReleaseSource, Settings
from heinzel.kernel._logging import get_logger
from heinzel.kernel._logging import step as log_step
from heinzel.modules.system.updater._schedule_early import CoreCheck, check_early_core, with_young
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import ACCEPTANCE_EVENT, TIMEOUT, Plan, forget_refusal
from heinzel.modules.system.updater._schedule_policy import (
    CORE_FALLBACKS,
    core_candidates,
    core_withdrawn,
    old_enough,
)
from heinzel.services.install._channels import CANDIDATE_CHANNELS, shown_version

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

events = get_logger("web.auto_update")


class ScheduleCore:
    """hz's own side of the schedule; what it needs of the rest is declared here."""

    _kernel: UpdateKernel
    _version: str
    plan: Plan

    if TYPE_CHECKING:

        def _tool(self) -> str | None: ...
        def _editing(self) -> AbstractContextManager[Plan]: ...

    def _core_news(self, settings: Settings, now: datetime) -> CoreCheck:
        """What `_check_core` found, without an hz that was refused: the plugins then go on for the running one.

        It is held with the reason, until a newer one comes. One that a plugin updated by hand stood in the way of is
        tried again once the installation is another.
        """
        found, plan = self._check_core(settings, now), self.plan
        if found.core is None or found.core != plan.refused_core:
            return found
        if plan.refused_tool is not None and plan.refused_tool != self._tool():
            with self._editing() as edited:
                forget_refusal(edited)
            return found
        reason = (plan.refused_core_reason or f"hz {shown_version(found.core)} didn't start here").rstrip(".")
        line = f"{reason}. It is not tried again by itself; a newer hz is, and plugins go on updating."
        held, why = (found.core, line) if found.held is None else (found.held, found.reason)
        return replace(found, core=None, commit=None, digest=None, held=held, reason=why)

    def _check_core(self, settings: Settings, now: datetime) -> CoreCheck:
        """A newer stable, accepted hz old enough to install, its tag's commit, and a newer one held back.

        The commit is the one its tag names, for an installation from a tag; the held one is a release that is
        not accepted (yet).

        Acceptance is the release train's verdict on the published wheel, uploaded with the release; a release
        without it never installs itself, however old. `hz system update` doesn't ask.

        While the newest release is too new or not accepted, the newest older one between the running hz and it that
        is both counts: releases a few hours apart would otherwise keep every installation on its version for good.
        """
        if settings.update_channel in CANDIDATE_CHANNELS:
            return check_early_core(self._kernel, settings, now, self._version, self.plan, events)
        source = self._kernel.resolve(ReleaseSource)
        latest = source.latest_version(TIMEOUT)
        ReleaseCache(self._kernel.settings.cache_dir).remember(latest, now)
        version = Version(latest)
        if version.is_prerelease or version.is_devrelease or version <= Version(self._version):
            return CoreCheck()
        index = self._kernel.resolve(PluginReleases) if self._kernel.provides(PluginReleases) else None
        if index is None:
            return CoreCheck()
        held: str | None = None
        young: list[PluginRelease] = []
        asked, hours = 0, settings.auto_update_min_age_hours
        for candidate in core_candidates(index, version, Version(self._version)):
            if not old_enough(candidate.uploaded_at, hours, now):
                young.append(candidate)
                continue
            verdict, commit = self._core_verdict(source, candidate.version)
            if verdict == "accepted":
                gone = core_withdrawn(index, Version(self._version))
                check = CoreCheck(candidate.version, commit, withdrawn=gone)
                return with_young(check, young, hours)
            if verdict == "held" and held is None:
                held = candidate.version
            asked += 1
            if asked >= CORE_FALLBACKS:
                break
        return with_young(CoreCheck(held=held), young, hours)

    def _core_verdict(self, source: ReleaseSource, version: str) -> tuple[str, str | None]:
        """Whether hz `version` may install itself ("accepted"), waits for acceptance ("held") or never ("pre-release").

        With "accepted", the commit its tag names for an installation from a tag, else None.
        """
        with log_step(events, ACCEPTANCE_EVENT, operation="auto_update", step="acceptance", version=version) as s:
            if not source.accepted(version, TIMEOUT):
                s.skip("not accepted")
                return "held", None
        if not self._from_tag():
            return "accepted", None  # from PyPI: its release there is what counts, GitHub isn't asked again
        facts = source.release_facts(version, TIMEOUT)
        return ("pre-release", None) if facts.prerelease else ("accepted", facts.commit)

    def _from_tag(self) -> bool:
        """Whether hz is installed from a release tag (else from PyPI)."""
        pin = self._kernel.resolve(Installation).core_pin()
        return pin is not None and pin.kind == "release" and pin.git is not None
