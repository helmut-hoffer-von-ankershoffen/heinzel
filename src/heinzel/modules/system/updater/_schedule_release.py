"""The release side of an automatic update: whether the announced tags still hold, and the operation that installs.

`Schedule` asks these through its own methods (`_tag_moved`, `_plugin_tag_moved`, `_hold_moved_plugins`, `_update`),
which tests replace.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._download",
    "heinzel.modules.system.updater._plugin_closure",
    "heinzel.modules.system.updater._schedule_kernel",
    "heinzel.modules.system.updater._schedule_plan",
    "heinzel.modules.system.updater._schedule_policy",
]

import logging
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from typing import Any, cast

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import (
    CurrentUser,
    Installation,
    OperationLet,
    PluginNews,
    PluginRelease,
    PluginReleases,
    ReleaseSource,
)
from heinzel.kernel._logging import log_event
from heinzel.modules.system.updater._announced import plugin_requires
from heinzel.modules.system.updater._download import DownloadFailedError, server_away
from heinzel.modules.system.updater._plugin_closure import closure
from heinzel.modules.system.updater._schedule_kernel import UpdateKernel
from heinzel.modules.system.updater._schedule_plan import (
    TIMEOUT,
    UPDATE_MODULE,
    UPDATE_OPERATION,
    Plan,
    failure_message,
)
from heinzel.modules.system.updater._schedule_policy import error_reason
from heinzel.services.core._error_kind import broke

log = logging.getLogger("heinzel.heads.web._auto_update")
"""The logger the web head's updater always had, shared with `_schedule`."""


def _said(error: Exception) -> str:
    """What the log says of `error`: hz's own words, but of anybody else's error only its kind and place."""
    return str(error) if isinstance(error, HeinzelError) else broke(error)


def core_tag_moved(
    kernel: UpdateKernel, news: dict[str, Any], version: str, from_tag: Callable[[], bool], *, early: bool = False
) -> str | None:
    """Why hz's tag or release wheel can't be trusted now: it changed since it was announced, or can't be asked.

    `early` says whether this installation follows Dev or Beta now; news with a digest is checked by it.

    Raises:
        DownloadFailedError: If GitHub couldn't be reached.
    """
    if news.get("digest") is not None:
        return core_wheel_changed(kernel, news, version, early=early)
    core, commit = news["core"], news["commit"]
    if core is None or commit is None or not from_tag():  # from PyPI: no tag, GitHub isn't asked
        return None
    try:
        now = kernel.resolve(ReleaseSource).release_facts(core, TIMEOUT).commit
    except Exception as exc:
        log_event(log, "updater.schedule.tag_unknown", package="hz", version=core, error=_said(exc))
        if server_away(exc):
            raise DownloadFailedError from exc
        return failure_message(version)
    if now == commit:
        return None
    return (
        f"The tag of hz {core} names another commit than when it was announced, so nothing was installed and "
        f"hz {version} keeps running. It will look again in 6 hours."
    )


def core_wheel_changed(kernel: UpdateKernel, news: dict[str, Any], version: str, *, early: bool) -> str | None:
    """Why hz's release wheel can't be trusted now: its digest changed, its release is gone, or it can't be asked.

    It is asked again by its version just before installing (ADR 0114): a release withdrawn since it was announced
    (made a draft) is not found, and a wheel with another digest is never installed. A server no longer on Dev
    or Beta installs no wheel announced there.

    Raises:
        DownloadFailedError: If GitHub couldn't be reached.
    """
    core, digest = news["core"], news["digest"]
    if not early:
        return (
            f"hz {core} was found on Beta or Dev, which this installation no longer follows, so nothing was "
            f"installed and hz {version} keeps running."
        )
    try:
        now = kernel.resolve(ReleaseSource).release_wheel(core, TIMEOUT)
    except Exception as exc:
        log_event(log, "updater.schedule.wheel_unknown", package="hz", version=core, error=_said(exc))
        if server_away(exc):
            raise DownloadFailedError from exc
        return failure_message(version)
    if now.sha256 == digest:
        return None
    return (
        f"The wheel of hz {core} changed since it was announced, so nothing was installed and hz {version} keeps "
        "running. It will look again in 6 hours."
    )


def plan_news(plan: Plan) -> dict[str, Any]:
    """What the plan announces: hz (on Dev and Beta with its wheel's digest), plugins, commits and at-once cutoffs."""
    news: dict[str, Any] = {"core": plan.core, "plugins": dict(plan.plugins), "commit": plan.commit}
    if plan.core is not None and plan.digest is not None:
        news["digest"] = plan.digest
    for key, held in (("plugin_commits", plan.plugin_commits), ("plugin_cutoffs", plan.plugin_cutoffs)):
        if kept := {n: v for n, v in held.items() if n in plan.plugins}:
            news[key] = kept
    return news


def record_plugins(plan: Plan, news: PluginNews) -> None:
    """Keep provenance for this selection. A changed commit or upload invalidates a prior handover."""
    sources = plan.plugin_commits, plan.plugin_cutoffs
    commits = {n: r.commit for n, r in news.releases.items() if r.commit is not None}
    plan.plugin_commits = {n: c for n, c in commits.items() if n in plan.plugins}
    plan.plugin_cutoffs = at_once_cutoffs(news.releases, plan.plugins)
    if (plan.plugin_commits, plan.plugin_cutoffs) != sources:
        plan.failed_handover = None
    plan.followed = list(news.followed)
    if news.held != plan.held_plugins:
        for line in news.held:
            log_event(log, "update.auto.plugin_held", reason=line)
    plan.held_plugins = list(news.held)


def at_once_cutoffs(releases: Mapping[str, PluginRelease], plugins: Mapping[str, str]) -> dict[str, str]:
    """The checked upload time of each plugin in `plugins` that installs at once, as the plan keeps it."""
    return {
        n: r.attested_until.isoformat() for n, r in releases.items() if r.attested_until is not None and n in plugins
    }


def plugin_tag_moved(kernel: UpdateKernel, news: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    """Each tagged plugin that can't be trusted now, with one line why and whether its tag moved (else unasked)."""
    commits: dict[str, str] = news.get("plugin_commits") or {}
    untrusted: dict[str, tuple[str, bool]] = {}
    for name, commit in commits.items():
        version = news["plugins"][name]
        try:
            now = kernel.resolve(PluginReleases).tag_commit(name, version, TIMEOUT)
        except Exception as exc:  # noqa: BLE001 - offline: not now, and say so
            log_event(log, "updater.schedule.tag_unknown", package=name, version=version, error=_said(exc))
            untrusted[name] = (f"{name} {version} waits: its tag couldn't be asked ({error_reason(exc)}).", False)
            continue
        if now != commit:
            untrusted[name] = (
                f"{name} {version} waits: its tag names another commit than when it was announced.",
                True,
            )
    untrusted.update(release_files_changed(kernel, news))
    return untrusted


def release_files_changed(kernel: UpdateKernel, news: dict[str, Any]) -> dict[str, tuple[str, bool]]:
    """Each plugin installing at once from PyPI on Dev whose files are not, now, the ones checked when announced.

    Its PyPI files must still be exactly files of its first-party GitHub Release, the last uploaded at the cutoff the
    plan keeps (`PluginReleases.released_until`, asked again just before installing); else it waits, as a moved tag.
    """
    untrusted: dict[str, tuple[str, bool]] = {}
    cutoffs: dict[str, str] = news.get("plugin_cutoffs") or {}
    for name, cutoff in cutoffs.items():
        version = news["plugins"][name]
        try:
            now = kernel.resolve(PluginReleases).released_until(name, version, TIMEOUT)
        # Offline or any failure: not now, and say so.
        except Exception as exc:  # noqa: BLE001
            untrusted[name] = (f"{name} {version} waits: its release couldn't be asked ({error_reason(exc)}).", False)
            continue
        if now is None or now.isoformat() != cutoff:
            line = (
                f"{name} {version} waits: its files are no longer the ones of its GitHub Release when it was announced."
            )
            untrusted[name] = (line, True)
    return untrusted


def hold_moved_plugins(
    kernel: UpdateKernel,
    news: dict[str, Any],
    version: str,
    untrusted: dict[str, tuple[str, bool]],
    editing: Callable[[], AbstractContextManager[Plan]],
) -> str | None:
    """Take each untrusted tagged plugin, and every announced plugin that needs it, out of `news` (ADR 0137).

    Only that closure waits; one line each goes to `plugins_held`. A failure message instead, changing nothing,
    when nothing is left to apply.

    Raises:
        DownloadFailedError: If nothing is left to apply because the releases couldn't be reached.
    """
    if not untrusted:
        return None
    plugins: dict[str, str] = news["plugins"]
    commits: dict[str, str] = news.get("plugin_commits") or {}
    moving = {name: release for name, release in plugins.items() if name not in untrusted}
    needs = release_needs(kernel, moving, commits)
    installed, requires = installed_plugins(kernel)
    order, waiting = closure(installed, requires, moving, needs, dict(plugins))
    lines = [line for line, _ in untrusted.values()] + waiting
    if news["core"] is None and not order:
        name, (line, moved) = next(iter(untrusted.items()))
        if not moved:
            if server_away(line):
                raise DownloadFailedError
            return failure_message(version)
        if name not in commits:  # an at-once plugin from PyPI whose files changed
            return f"{line} Nothing was installed and hz {version} keeps running. It will look again in 6 hours."
        return (
            f"The tag of {name} {plugins[name]} names another commit than when it was announced, so nothing was "
            f"installed and hz {version} keeps running. It will look again in 6 hours."
        )
    for line in lines:
        log_event(log, "updater.schedule.held_back", requirement=line)
    news["plugins"] = {name: moving[name] for name in order}
    if kept := {name: commit for name, commit in commits.items() if name in news["plugins"]}:
        news["plugin_commits"] = kept
    else:
        news.pop("plugin_commits", None)
    cutoffs: dict[str, str] = news.get("plugin_cutoffs") or {}
    if kept_cutoffs := {name: at for name, at in cutoffs.items() if name in news["plugins"]}:
        news["plugin_cutoffs"] = kept_cutoffs
    else:
        news.pop("plugin_cutoffs", None)
    with editing() as plan:
        plan.held_plugins = [*plan.held_plugins, *(line for line in lines if line not in plan.held_plugins)]
    return None


def release_needs(kernel: UpdateKernel, moving: dict[str, str], commits: dict[str, str]) -> dict[str, list[str]]:
    """What each announced release needs of other plugins; a release whose needs can't be read needs nothing.

    uv then holds every other plugin at its version, so a release that needed a held one fails the install, and
    everything is put back.
    """
    reader = getattr(kernel.resolve(PluginReleases), "release_requires", None)
    needs: dict[str, list[str]] = {}
    for name, version in moving.items():
        try:
            release = PluginRelease(version, None, commit=commits.get(name))
            lines = cast("list[str] | None", reader(name, release, TIMEOUT)) if reader else []
        except Exception:  # noqa: BLE001 - offline: what it needs is unknown, and uv decides
            lines = []
        needs[name] = list(lines or [])
    return needs


def installed_plugins(kernel: UpdateKernel) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The installed plugins' versions and what each requires, read from metadata; empty if they can't be read."""
    try:
        installation = kernel.resolve(Installation)
        names = [str(canonicalize_name(Requirement(pin.requirement).name)) for pin in installation.plugin_pins()]
        installed = installation.installed_versions(names)
    except Exception:  # noqa: BLE001 - unreadable metadata: nothing is known to wait
        return {}, {}
    requires: dict[str, list[str]] = {}
    for name in installed:
        try:
            requires[name] = plugin_requires(installation.prefix.resolve(strict=True), name)
        except Exception:  # noqa: BLE001 - one unreadable plugin requires nothing that is known
            requires[name] = []
    return installed, requires


def run_update(kernel: UpdateKernel, news: dict[str, Any]) -> object:
    """Install exactly the announced versions with `system.update`, as the daemon.

    Raises:
        RuntimeError: If the system module is off.
    """
    plugins = [f"{name}=={version}" for name, version in news["plugins"].items()]
    tagged: dict[str, str] = news.get("plugin_commits") or {}
    commits = [f"{name}@{commit}" for name, commit in tagged.items()]
    at_once: dict[str, str] = news.get("plugin_cutoffs") or {}
    cutoffs = [f"{name}@{at}" for name, at in at_once.items()]
    wheel = {"digest": news["digest"]} if news.get("digest") is not None else {}
    for record, operation in kernel.lets(OperationLet):
        if record.qualname == UPDATE_MODULE and operation.name == UPDATE_OPERATION:
            with kernel.resolve(CurrentUser).local("daemon"):
                return kernel.invoke(
                    operation,
                    core=news["core"],
                    plugins=plugins,
                    commit=news["commit"],
                    plugin_commits=commits,
                    plugin_cutoffs=cutoffs,
                    **wheel,
                )
    msg = "The system module is off, so hz can't update itself."
    raise RuntimeError(msg)
