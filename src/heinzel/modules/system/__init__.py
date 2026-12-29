"""The system module: what is installed and how it is configured."""

__lazy_modules__ = [
    "heinzel.modules.system._models",
    "heinzel.modules.system._startup_adoption",
    "heinzel.modules.system._tools",
    "heinzel.modules.system.config._service",
    "heinzel.modules.system.plugin._follow",
    "heinzel.modules.system.plugin._probe",
    "heinzel.modules.system.updater._adapter_state",
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._earlier_names",
    "heinzel.modules.system.updater._schedule_early",
    "heinzel.modules.system.updater._standing",
    "heinzel.modules.system.updater._trial",
    "heinzel.modules.system.updater._trial_check",
]

import logging
import os
import re
from datetime import UTC, datetime, timedelta
from subprocess import SubprocessError
from typing import Annotated, Literal

from pydantic import Field, JsonValue
from rich.console import RenderableType

from heinzel import HeinzelError, Homebrew, Kernel, ManualInstall, Module, Progress, __version__
from heinzel.kernel import (
    KERNEL_SECTION,
    Check,
    CoreMetadataVerifier,
    DaemonAttestation,
    DaemonInstallationLifecycle,
    Installation,
    NotifierHeadRefresh,
    OfflineUninstall,
    PluginReleases,
    Prompter,
    ReleaseSource,
    Settings,
    UninstallResult,
    WebHeadRefresh,
)
from heinzel.kernel._lifecycle_repair import LifecycleRepair
from heinzel.kernel.install._tool_python import PythonNeed
from heinzel.modules.system._metadata_identity import CoreMetadataIdentity
from heinzel.modules.system._models import (
    AnnouncedUpdate,
    AutomaticUpdates,
    ChannelReport,
    KeptReport,
    ModuleInfo,
    PluginUpdate,
    ReleaseCheck,
    ReleaseNotes,
    ReleaseTime,
    SystemInfo,
    ToolReference,
    UpdatePlan,
    UpdateResult,
)
from heinzel.modules.system._repair import finish_left, lifecycle_repair
from heinzel.modules.system._service import GitHubReleases, SystemService, github_releases
from heinzel.modules.system._startup_adoption import HISTORY
from heinzel.modules.system._tools import render as render_tools_text
from heinzel.modules.system._tools import tools as tool_list
from heinzel.modules.system._uninstall import SystemOfflineUninstall
from heinzel.modules.system.config._service import ConfigService
from heinzel.modules.system.plugin._follow import follow
from heinzel.modules.system.plugin._probe import probe_github
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, cutoffs
from heinzel.modules.system.updater._earlier_names import retire_earlier_names
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases, plugin_releases
from heinzel.modules.system.updater._schedule_early import core_min_age_hours
from heinzel.modules.system.updater._schedule_plugins import ScheduledPlugins
from heinzel.modules.system.updater._standing import PlanStanding
from heinzel.modules.system.updater._trial import ready_trial
from heinzel.modules.system.updater._trial_check import update_trial_checks
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install._bytecode import web_cache
from heinzel.services.install._channels import CANDIDATE_CHANNELS, shown_version
from heinzel.services.install._compile_ahead import LISTS as COMPILE_LISTS
from heinzel.services.install._own_wheel import OwnWheel
from heinzel.services.install._passed import Named
from heinzel.services.install._updates_itself import updates_itself
from heinzel.spec._update_standing import UpdateStanding
from heinzel.spec._updater_looks import UpdaterLooks


def render_channel(report: ChannelReport) -> RenderableType:
    """The channel and what a switch changes, with how to confirm one that hasn't happened."""
    from heinzel.modules.system._render import render_channel  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_channel(report)


def render_info(info: SystemInfo) -> RenderableType:
    """An overview panel, the modules, plugin errors and the module sections."""
    from heinzel.modules.system._render import render_info  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_info(info)


def render_modules(modules: list[ModuleInfo]) -> RenderableType:
    """A table of modules and their lets."""
    from heinzel.modules.system._render import render_modules  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_modules(modules)


def render_release(check: ReleaseCheck) -> RenderableType:
    """One line: the update and where to read about it, that this is the latest, or why nobody could tell."""
    from heinzel.modules.system._render import render_release  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_release(check)


def render_update(result: UpdateResult) -> RenderableType:
    """What the update did, or what the installation is pinned to and the command that moves it."""
    from heinzel.modules.system._render import render_update  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_update(result)


module = Module("system", "Inspect, configure, diagnose and update Heinzelmännchen itself.", essential=True)
module.service(SystemService)
module.service(OfflineUninstall, SystemOfflineUninstall)
module.service(CoreMetadataVerifier, CoreMetadataIdentity)
module.service(LifecycleRepair, lifecycle_repair)  # what `hz system doctor fix` walks


def _update_service(installation: Installation, releases: ReleaseSource, kernel: Kernel) -> UpdateService:
    lifecycle = kernel.resolve(DaemonInstallationLifecycle) if kernel.provides(DaemonInstallationLifecycle) else None
    web = kernel.resolve(WebHeadRefresh) if kernel.provides(WebHeadRefresh) else None
    notifier = kernel.resolve(NotifierHeadRefresh) if kernel.provides(NotifierHeadRefresh) else None
    plugins = kernel.resolve(PluginReleases) if kernel.provides(PluginReleases) else None
    daemon = kernel.resolve(DaemonAttestation) if kernel.provides(DaemonAttestation) else None
    installation.own_wheel = OwnWheel(kernel.settings.cache_dir)
    installation.web_bytecode = web_cache(kernel.settings.cache_dir)
    installation.compile_lists = kernel.settings.state_dir / COMPILE_LISTS
    return UpdateService(
        installation,
        releases,
        lifecycle=lifecycle,
        require_lifecycle=True,
        web=web,
        notifier=notifier,
        progress=kernel.resolve(Progress),
        pinned=plugins.pinned if isinstance(plugins, PyPIPluginReleases) else None,
        newer=plugins.newer if plugins is not None else None,
        need=PythonNeed(kernel.settings.cache_dir),
        daemon=daemon,
        state=FileInstallationState(kernel.settings.state_dir),
        probe=probe_github,
        data=kernel.settings.data_dir,
        follow=lambda settled: follow(installation, kernel.settings.data_dir / HISTORY, settled=settled),
    )


module.service(UpdateService, _update_service)


def _scheduled_plugins(service: UpdateService) -> ScheduledPlugins:
    return service


module.service(ScheduledPlugins, _scheduled_plugins)  # what the schedule asks, without importing the engine
module.service(ReleaseSource, github_releases)  # what the CLI's hourly update check asks
module.service(PluginReleases, plugin_releases)  # what automatic updates ask about plugins (ADR 0116)


def _updater_looks(kernel: Kernel) -> UpdaterLooks:
    """The verified running web server's word, over its private control socket, as `_with_schedule` asks it."""

    def send(command: str) -> dict[str, JsonValue] | None:
        from heinzel.modules.system.lifecycle._service import WebService  # noqa: PLC0415 - only when asked

        try:
            answer = kernel.resolve(WebService).verified_answer(command) if kernel.provides(WebService) else None
        except (OSError, ValueError, HeinzelError, SubprocessError):
            return None
        looks = answer.get("looks") if answer else None
        return looks if isinstance(looks, dict) else None

    return UpdaterLooks(send)


module.service(UpdaterLooks, _updater_looks)


def _update_standing(kernel: Kernel) -> UpdateStanding:
    """Whether the last automatic update failed, for what the Heinzels know of the workspaces (ADR 0265)."""
    return PlanStanding(kernel.settings.state_dir)


module.service(UpdateStanding, _update_standing)

# The baseline of the standard app (ADR 0112); installing them never signs anyone in.
module.prerequisite(
    "git",
    title="Git",
    purpose="Clones team repositories and plugin sources and keeps shared state in version control.",
    when="install",
    macos=Homebrew("git"),
    requires_apple_developer_tools=True,
    linux=ManualInstall(
        "Install Git with your distribution's package manager, e.g. `sudo apt install git` or `sudo dnf install git`.",
        "https://git-scm.com/downloads/linux",
    ),
)
module.prerequisite(
    "gh",
    title="GitHub CLI",
    purpose="Reads team rosters and plugin sources on GitHub and opens pull requests as you; "
    "sign in separately with `gh auth login`.",
    when="install",
    macos=Homebrew("gh"),
    linux=ManualInstall(
        "Install the GitHub CLI for your distribution (https://github.com/cli/cli/blob/trunk/docs/install_linux.md).",
        "https://cli.github.com",
    ),
)


@module.operation(render=render_info)
def info(service: SystemService) -> SystemInfo:
    """Show versions, interpreter, settings, modules and what modules report."""
    return service.info()


@module.operation(render=render_modules)
def modules(service: SystemService) -> list[ModuleInfo]:
    """List every module and the lets it advertises."""
    return service.modules()


def render_tools(reference: ToolReference) -> RenderableType:
    """The reference as plain text, unwrapped, so it pipes into a file."""
    from heinzel.modules.system._render import render_tools  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_tools(reference)


@module.operation(render=render_tools)
def tools(
    kernel: Kernel,
    output: Annotated[
        Literal["text", "markdown", "yaml", "json"],
        Field(description="How to write the list; the CLI's own `--format json` wraps the whole result instead."),
    ] = "text",
    head: Annotated[
        Literal["all", "cli", "mcp", "rest", "web"],
        Field(description="Only what this head exposes; its input schemas too."),
    ] = "all",
    module: Annotated[
        list[str] | None, Field(description="Only these modules and the ones under them, e.g. `system.config`.")
    ] = None,
) -> ToolReference:
    """List every operation and tool with its heads, parameters and result, in four formats."""
    entries = tool_list(kernel, modules=module or (), head=head)
    return ToolReference(format=output, count=len(entries), text=render_tools_text(entries, output, head))


@module.operation(render=render_release)
def release(service: SystemService, installation: Installation) -> ReleaseCheck:
    """Ask where Heinzelmännchen was installed from for its latest release, and whether to update.

    One unauthenticated GET to the GitHub releases API of the repository in the uv tool receipt (or the default
    repository) with only a `heinzel/<version>` User-Agent; offline or rate-limited, the result carries a
    warning. Always asks, even when the hourly check (setting `update_check`) asked a minute ago; the answer is
    cached for the update notice.
    """
    requirements = installation.requirements()
    return service.release(requirements[0] if requirements else None)


APP_CALLER = "desktop-app"
"""The value of `HZ_CALLER` the desktop app sets for the service it starts: that service never quits the app."""


@module.operation(read_only=False, audience="everyday", render=render_update, agents="approve")
def update(  # noqa: PLR0913 - the service, where to install from, and each answer a person can give in advance
    service: UpdateService,
    kernel: Kernel,
    version: Annotated[
        str | None,
        Field(
            description="Only on Dev: exactly this version, e.g. 0.9.99rc76, also one that did not pass its tests; hz "
            "then says so and asks first in a terminal, else it needs `--yes`. Never an older one than installed.",
            json_schema_extra={"positional": True},
        ),
    ] = None,
    source: Annotated[
        str | None,
        Field(description="Install from here instead, e.g. git+https://github.com/org/heinzel@v1.2.0 or a wheel."),
    ] = None,
    channel: Annotated[
        Literal["stable", "beta", "dev", "main", "release"] | None,
        Field(
            description="Follow `stable` (the default, setting `update_channel`; `release` is its earlier name): the "
            "newest final release that passed its tests, also from the other channels once it is as new; `beta`: the "
            "newest accepted candidate, or stable once it is newer; `dev`: the newest "
            "build or candidate that passed its tests, or stable once it is newer; or `main`: its newest commit."
        ),
    ] = None,
    *,
    yes: Annotated[
        bool,
        Field(
            description="Agrees to install the named version though it did not pass its tests, or not yet. Without "
            "one accepted and ignored: that update never asks, so there is nothing to agree to.",
            json_schema_extra={"hidden": True},
        ),
    ] = False,
    plan: Annotated[
        str | None,
        Field(
            description="The `token` of the plan that was shown (`--preview`). The update then installs exactly "
            "that plan; if a release appeared since, it changes nothing and answers with the new plan."
        ),
    ] = None,
    preview: Annotated[
        bool, Field(description="Only show what the update would change (`plan`); nothing is installed.")
    ] = False,
    keep_pins: Annotated[
        bool, Field(description="Leave plugins pinned to an exact version or a commit where they are.")
    ] = False,
    desktop: Annotated[
        bool | None,
        Field(
            description="Earlier name of `desktop_app`: false leaves the desktop app alone.",
            json_schema_extra={"hidden": True},
        ),
    ] = None,
    skip: Annotated[
        list[str],
        Field(
            description="Skip this plugin from git: it stays at its installed version, installed from its own files, "
            "and its repository is not needed; hz and the other plugins update. Repeatable. Once its repository can "
            "be read again, an update (automatic ones too) takes it from there. `hz system keep` keeps it for good."
        ),
    ] = [],  # noqa: B006 - never changed
    desktop_app: Annotated[
        bool,
        Field(
            description="Whether to bring an installed desktop app along with `hz app install`; "
            "`--no-desktop-app` leaves it."
        ),
    ] = True,
    desktop_app_restart: Annotated[
        bool,
        Field(
            description="Whether an open desktop app is quit and reopened so it can be replaced. "
            "`--no-desktop-app-restart` never quits it: it then installs when you quit it. The app's own service "
            "never quits the app, whatever this says."
        ),
    ] = True,
    daemon: Annotated[
        bool,
        Field(
            description="Whether the daemon and the web server are restarted onto what was installed. "
            "`--no-daemon` leaves them running and says which version they still run."
        ),
    ] = True,
) -> UpdateResult:
    """Update Heinzelmännchen, every plugin and the desktop app in one pass, without asking anything.

    See what the releases bring with `hz system changelog --newer`. The output is one checklist: hz, each plugin that
    changed (the ones that did not are one row), the daemon and web server, and the desktop app. `--preview` shows
    the plan and installs nothing. Pins move by default: a plugin that `hz system plugin add` pinned to the exact
    version or GitHub commit it installed moves to the newest release on the package index, which it follows from
    then on, or to the commit of its newest release tag (`<distribution>/vX.Y.Z`). A plugin from a branch, a folder,
    a URL, or a commit of a repository that tags no releases stays as it is, as does every pin with `--keep-pins`.
    The terminal, `--json`, the REST API and MCP all run these defaults and never ask; `--yes` is accepted and does
    nothing.

    On every channel but `main` it installs the newest release that passed its tests and says in one line what is newer
    and left out: one that did not pass, or one still being tested. If hz can't ask, it says so and installs nothing
    newer. On Dev, `hz system update 0.9.99rc76` installs exactly that version all the same: the only update that asks,
    and only when that version did not pass (without a terminal it needs `--yes`).

    On Stable that is GitHub's latest release, exactly, wherever hz was installed from: a release tag (`@vX.Y.Z`), the
    package index, or a wheel of Beta or Dev. With `--channel main` (or the setting
    `update_channel`) it updates to the newest commit of `main`. Pinned to another branch, a commit or a local source,
    it changes nothing and says which `--source` moves it. It never moves or suggests a release older than the
    installed version.

    Plugins are updated in the same run, each from the install spec it was added with (a git spec pinned to `@main`
    gets its newest commit). A plugin that doesn't allow the new hz is kept at its version if that still works, else
    taken out with the command that brings it back; a skipped or kept one is never taken out (below). The result
    reports each plugin.
    Following a repository's default branch or the package index, uv upgrades it. If a plugin doesn't allow the new
    version, the error names it and the previous version stays installed.

    The daemon and the web server restart onto the new version when hz or a plugin changed, or when the daemon runs
    older code than is installed (`--no-daemon` leaves them). The desktop app is replaced with `hz app install`; an open
    app is quit and reopened (`--no-desktop-app-restart`: it installs when you quit it, `--no-desktop-app`: left alone).

    A plugin whose GitHub repository can't be read (private, deleted, no access, no network) stops the update before
    anything changes and is named with why. `--skip NAME` updates everything else and keeps that plugin as installed;
    `hz system keep NAME` does so in every update, automatic ones too. A skipped or kept plugin is never taken out: when
    it doesn't allow the new hz, the update is refused, naming it and the two ways out (let it update again, or remove
    it yourself).

    Why it is not always automatic: automatic updates (setting `hz.auto_update`, on with
    `hz system config set hz.auto_update true`) run in the web server. About every 30 minutes it looks for the newest
    published stable release (not a draft or prerelease) and installs it once it is `auto_update_min_age_hours` old
    (plugins: `auto_update_plugin_min_age_hours`); this command installs that same release now, without the wait. On Dev
    it looks every minute and a new release, prereleases included, installs once it passed its tests, unless a minimum
    age is set by hand. The output names the web server's next automatic check and each release it holds back, as the
    running server says them.

    Each step shows as it runs, on stderr: the checklist on a terminal, a line per step otherwise. With `--json`
    stdout holds only the result and each step goes to stderr as one JSON object per line; with `2>&1` the steps are
    left out so the output still parses.

    Raises:
        HeinzelError: If Heinzelmännchen wasn't installed with `uv tool install`, or the update fails.
    """
    settings = kernel.settings
    dev = settings.update_channel == "dev"  # Beta gets a release about once a day: every 30 minutes is enough
    automatic = AutomaticUpdates(
        enabled=settings.auto_update,
        channel=settings.update_channel,
        check_every_minutes=DEV_CHECK_MINUTES if dev else AUTOMATIC_CHECK_MINUTES,
        core_min_age_hours=core_min_age_hours(settings),
        plugin_min_age_hours=settings.auto_update_plugin_min_age_hours,
    )
    chosen = channel or settings.update_channel
    named = None if version is None else _by_number(service, version, source, {chosen, settings.update_channel})
    shown = service.plan(channel=chosen, skip=skip, named=named) if source is None else None
    command = "hz system update" + (f" --source {source}" if source else "") + (f" {version}" if version else "")
    if preview:
        return _previewed(shown, "This was a preview; nothing was changed.", command)
    if shown is not None and plan is not None and plan != shown.token:
        return _previewed(shown, PLAN_CHANGED, command)
    if named is not None and not yes and not _agreed_to(named, kernel):
        return _unchanged(f"hz {shown_version(__version__)} stays; nothing was changed.", shown)
    result = service.update(
        source,
        channel=chosen,
        agreed=None if keep_pins else shown,
        shown=shown,
        desktop=desktop_app and desktop is not False,
        restart=desktop_app_restart,
        from_app=os.environ.get("HZ_CALLER") == APP_CALLER,
        daemon=daemon,
        skip=skip,
        named=named,
    )
    retire_earlier_names(kernel, __version__, logging.getLogger(__name__))  # a computer without a web server
    return result.model_copy(update={"automatic": _with_schedule(kernel, automatic), "plan": shown})


def _with_schedule(kernel: Kernel, automatic: AutomaticUpdates) -> AutomaticUpdates:
    """`automatic` with what the owned running web server says of its next check and of what it holds back.

    Only the web server knows its next check (it adds a random delay); a time worked out from the interval would be
    a guess. It is asked over its private control socket, after the same checks as `hz ui status`.
    """
    if not automatic.enabled:
        return automatic
    from heinzel.modules.system.lifecycle._service import WebService  # noqa: PLC0415 - asked only after an update
    from heinzel.modules.system.lifecycle._web_models import SCHEDULE_UNAVAILABLE  # noqa: PLC0415 - the same

    try:
        schedule = kernel.resolve(WebService).update_schedule() if kernel.provides(WebService) else None
    except (OSError, ValueError, HeinzelError, SubprocessError):
        schedule = None
    if schedule is None:
        return automatic.model_copy(update={"check_hold": SCHEDULE_UNAVAILABLE})
    return automatic.model_copy(
        update={"next_check_at": schedule.next_check_at, "check_hold": schedule.hold, "not_accepted": schedule.held}
    )


PLAN_CHANGED = "The plan changed since it was shown, so nothing was changed. This is the plan now."


def _by_number(service: UpdateService, version: str, source: str | None, channels: set[str]) -> Named:
    """The release a person asked for by its number, and why hz does not offer it by itself.

    Raises:
        HeinzelError: If a `source` is named as well, if `channels`, the one followed and the one asked for, are not
            both Dev, or if it can't be installed (`UpdateChannels.named`).
    """
    if source is not None:
        msg = "Name a version or a `--source`, not both; nothing was changed."
        raise HeinzelError(msg)
    if channels != {"dev"}:
        msg = (
            "Only Dev takes a version by its number, and this hz does not follow Dev; nothing was changed. "
            "What passed its tests on your channel comes with: hz system update"
        )
        raise HeinzelError(msg)
    return service.named(version)


def _agreed_to(named: Named, kernel: Kernel) -> bool:
    """Whether the person at the terminal wants this release although it did not pass its tests; asked only then.

    Raises:
        HeinzelError: If nobody is there to answer.
    """
    if named.doubt is None:
        return True
    prompter = kernel.resolve(Prompter)
    if not prompter.interactive:
        msg = f"{named.doubt} To install it all the same: hz system update {named.release.version} --yes"
        raise HeinzelError(msg)
    return prompter.confirm(f"{named.doubt} Install it all the same?", default=False)


def _previewed(plan: UpdatePlan | None, message: str, command: str) -> UpdateResult:
    """The answer of an update that only showed its plan; `command` runs it."""
    said = message if plan is not None else f"{message} `--source` installs exactly what it names."
    return _unchanged(said, plan).model_copy(update={"next": [command], "plan": plan})


def _unchanged(message: str, plan: UpdatePlan | None) -> UpdateResult:
    """The answer of an update that installed nothing."""
    return UpdateResult(
        before=__version__,
        after=__version__,
        latest=plan.latest if plan else None,
        pinned_to=None,
        updated=False,
        message=message,
        next=[],
        previewed=True,
    )


def render_plan(plan: UpdatePlan) -> RenderableType:
    """What the update would change: hz, each plugin, the desktop app and the daemon."""
    from heinzel.modules.system._render import render_plan  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_plan(plan)


AUTOMATIC_CHECK_MINUTES = 30
"""How often the web server checks for updates (`updater._schedule.CHECK_EVERY`; a test checks)."""
DEV_CHECK_MINUTES = 1
"""How often it checks on Dev (`updater._schedule_plan.DEV_CHECK_EVERY`; a test checks)."""


def render_kept(report: KeptReport) -> RenderableType:
    """The kept plugins and what changed."""
    from heinzel.modules.system._render import render_kept  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_kept(report)


@module.operation(read_only=False, audience="everyday", render=render_kept, agents="approve")
def keep(
    service: UpdateService,
    plugin: Annotated[
        str | None,
        Field(
            description="The plugin from git to keep as installed; without it, lists the kept ones.",
            json_schema_extra={"positional": True},
        ),
    ] = None,
    *,
    undo: Annotated[bool, Field(description="Let the plugin update again.")] = False,
) -> KeptReport:
    """Keep a plugin from git at its installed version in every update, or undo that with `--undo`.

    Without a name, lists the kept and the skipped ones. At once, the plugin is installed from its own installed
    files, so its repository is not needed any more: not to update hz or other plugins, automatically too, nor to add
    or remove a plugin. Use it for a repository that became private or was deleted. Undoing takes it from its
    repository again, which must be readable.

    Raises:
        HeinzelError: If no installed plugin from git has that name, or its repository can't be read on `--undo`.
    """
    return service.keep(plugin, undo=undo)


@module.operation(read_only=False, heads={"cli"}, audience="everyday")
def uninstall(
    *,
    dry_run: Annotated[bool, Field(description="Show what would go and what would stay; change nothing.")] = False,
    yes: Annotated[bool, Field(description="Do not ask for confirmation at a terminal.")] = False,
) -> UninstallResult:
    """Uninstall the verified Heinzel tool offline, keeping your data and configuration.

    The command line answers `hz system uninstall` itself, before discovery (ADR 0131): it previews and asks. This
    operation documents its options; reached any other way it takes none of them.

    Raises:
        HeinzelError: If an option of the command line is given, or the removal refuses.
    """
    from heinzel.modules.system._uninstall import uninstall_installation  # noqa: PLC0415 - only explicit offline removal

    if dry_run or yes:
        msg = "Put the options directly after the command: `hz system uninstall --dry-run`."
        raise HeinzelError(msg)
    return uninstall_installation()


def _exact_version(core: str | None) -> bool:
    """Whether `core` is a version written exactly as PEP 440 normalizes it, so it goes into a wheel URL unchanged."""
    from packaging.version import InvalidVersion, Version  # noqa: PLC0415 - only a Dev announcement asks

    try:
        return core is not None and str(Version(core)) == core
    except InvalidVersion:
        return False


@module.operation(private=True, read_only=False, heads={"auto-update"}, audience="everyday")
def apply_announced(  # noqa: PLR0913, PLR0917 - the services and each part of the announcement
    service: UpdateService,
    kernel: Kernel,
    core: Annotated[str | None, Field(description="The announced hz version; none to keep the running one.")] = None,
    plugins: Annotated[
        list[str], Field(description="Each announced plugin as `name==version`; every other plugin stays.")
    ] = [],  # noqa: B006 - never changed
    commit: Annotated[str | None, Field(description="The commit hz's tag named when it was announced.")] = None,
    plugin_commits: Annotated[
        list[str],
        Field(description="Each announced plugin pinned to a GitHub commit as `name@commit`, its tag's commit then."),
    ] = [],  # noqa: B006 - never changed
    plugin_cutoffs: Annotated[
        list[str],
        Field(description="Each at-once plugin on Dev as `name@time` (RFC 3339): nothing uploaded later resolves."),
    ] = [],  # noqa: B006 - never changed
    digest: Annotated[
        str | None,
        Field(description="On Dev: the sha256 of the announced hz release's wheel, from its GitHub release."),
    ] = None,
) -> AnnouncedUpdate:
    """Install exactly the announced versions for automatic updates, or put everything back.

    Only the web app's server calls it (ADR 0116): no CLI, MCP or REST head offers it. The versions were announced
    once they were old enough; uv installs exactly these or nothing, the new hz must start on throwaway folders, and
    any failure puts the tool folder back as it was.

    Raises:
        HeinzelError: If the installation can't update itself, before anything was installed.
    """
    now = datetime.now(UTC)
    settings = kernel.config.reread().settings(Settings, KERNEL_SECTION)
    if digest is not None and (
        settings.update_channel not in CANDIDATE_CHANNELS
        or not _exact_version(core)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        msg = "A build or candidate installs itself only on Dev or Beta, by its version and its wheel's digest."
        raise HeinzelError(msg)
    announcement = Announcement(
        core=core,
        plugins=dict(item.split("==", 1) for item in plugins),
        commit=commit,
        digest=digest,
        plugin_commits=dict(item.split("@", 1) for item in plugin_commits),
        exclude_newer=now - timedelta(hours=settings.auto_update_plugin_min_age_hours),
        exclude_newer_core=now - timedelta(hours=core_min_age_hours(settings)),
        # On Dev an attested first-party release may be minutes old: only such a plugin gets its own cutoff, the upload
        # time the check verified (rounded up to the second, uv's resolution); every other plugin keeps the 24 h one.
        exclude_newer_plugins=cutoffs(plugin_cutoffs, plugins) if settings.update_channel == "dev" else {},
    )
    kept = kernel.settings
    trial = ready_trial((kept.state_dir, kept.data_dir))  # before anything is installed, with all its code loaded
    return service.apply_announced(announcement, folder=kept.state_dir / "auto-update", trial=trial)


@module.operation(private=True, read_only=False, heads={"auto-update"}, audience="everyday")
def recover_announced(service: UpdateService, kernel: Kernel) -> bool:
    """Finish putting back an automatic update that stopped half way (ADR 0116); whether there was one.

    The web app's server asks once when it starts, holding the apply lock. The tool folder goes back to the copy
    and its pre-update continuity is verified before the recovery gate is removed. Not while uv of that update is
    still at work: the daemon, or this server at its next check, finishes it then.
    """
    return service.recover_announced(kernel.settings.state_dir / "auto-update")


@module.operation(private=True, read_only=False, heads={"auto-update"}, audience="everyday")
def prove_left(service: UpdateService, kernel: Kernel) -> bool | None:
    """Finish what an update left undone (ADR 0108); null when nothing is due, true when it is done.

    That is a change half way, or a proof still owed. The daemon asks from its loop, the web app's server at its
    automatic check. A change whose process ended is finished as `hz system doctor fix` does it. A proof is owed when
    `hz system update` noted that something kept writing into its files while they were compared: they are in place
    and run, only the record is new. With nothing owed, an unchanged tool on a disk that a restart of the computer
    renumbered is recorded again; the daemon asks for that at its start, a few times when nobody could tell yet.
    """
    finished = finish_left(kernel, lambda: recover_announced(service, kernel))
    proven = service.prove_left(datetime.now(UTC))
    return finished if proven is None else proven and finished is not False


@module.health
def update_health(kernel: Kernel) -> list[Check]:
    """Why the last automatic update was put back, when the new hz didn't get through its trial start (ADR 0116)."""
    return update_trial_checks(kernel.settings.state_dir, automatic=updates_itself(kernel.fresh_settings()))


@module.operation(read_only=False, audience="everyday", render=render_channel, agents="approve")
def channel(
    service: UpdateService,
    config: ConfigService,
    kernel: Kernel,
    to: Annotated[
        Literal["stable", "beta", "dev", "main"] | None,
        Field(description="The channel to move to; without it, shows the current one."),
    ] = None,
    *,
    yes: Annotated[bool, Field(description="Make the change that was described; without it, nothing changes.")] = False,
) -> ChannelReport:
    """Show the update channel, or say what switching changes and, with `--yes`, switch.

    The channels are stable (the default), beta (the next release, a day earlier) and dev (every new build that passed a
    few tests).
    Switching installs nothing until `hz system update`, and survives updates. Going back never downgrades: what is
    installed stays until the chosen channel is as new. The report also names what Beta and Dev take today, the newest
    release there that passed its tests, and what is newer than the followed channel's release but left out, and why.
    """
    selected = kernel.settings.update_channel
    dev, candidate = service.dev_today()
    beta, _ = service.channel_today("beta")
    known = {"dev": dev, "beta": beta}

    def report(channel: str, changed: bool, statement: str) -> ChannelReport:
        return ChannelReport(
            channel=channel,
            changed=changed,
            statement=statement,
            dev=dev,
            beta=beta,
            beta_is_stable=service.nothing_on_beta(),
            installed_ahead=service.waits(channel),
            left_out=service.left_out(channel) if channel == "stable" or known.get(channel) else None,
            dev_candidate=candidate,
            installed=__version__,
            installed_candidate=service.is_candidate(__version__),
        )

    if to is None:
        return report(selected, False, service.channel_summary(selected))  # noqa: FBT003
    statement = service.channel_statement(selected, to)
    if to == selected or not yes:
        return report(selected, False, statement)  # noqa: FBT003
    config.set("hz.update_channel", to)
    return report(to, True, statement)  # noqa: FBT003


__all__ = [
    "GitHubReleases",
    "ModuleInfo",
    "PluginUpdate",
    "ReleaseCheck",
    "ReleaseNotes",
    "ReleaseTime",
    "SystemInfo",
    "SystemService",
    "UpdateResult",
    "UpdateService",
    "github_releases",
    "module",
]
