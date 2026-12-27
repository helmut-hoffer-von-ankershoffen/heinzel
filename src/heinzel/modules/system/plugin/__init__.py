"""The plugin module: find, add, remove, enable, disable, list and scaffold plugins."""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._refresh_models",
    "heinzel.modules.system.plugin._setup_models",
]

import json
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import Field, JsonValue
from rich.console import RenderableType

from heinzel import Check, CurrentUser, HeinzelError, Kernel, Module, Prompter
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import DaemonInstallationLifecycle, Installation, WebHeadRefresh
from heinzel.modules.system.plugin._looks import PluginLook, look, with_looks
from heinzel.modules.system.plugin._models import (
    AvailablePlugin,
    CoreExtra,
    ExtraChange,
    PluginCandidate,
    PluginChange,
    PluginEvent,
    PluginInfo,
    PluginLayer,
    PluginOperation,
    PluginPending,
    PluginRepair,
    PluginRestore,
    PluginSearch,
    PluginSettings,
    PluginShowcase,
    PluginUnpin,
)
from heinzel.modules.system.plugin._refresh_models import PluginRefresh
from heinzel.modules.system.plugin._service import TEMPLATE, PluginService
from heinzel.modules.system.plugin._setup import SetupService
from heinzel.modules.system.plugin._setup_models import Checklist, SetupBind, SetupResult
from heinzel.services.install._compile_ahead import LISTS as COMPILE_LISTS
from heinzel.services.install._own_wheel import OwnWheel
from heinzel.spec._updater_looks import UpdaterLooks


def render_change(change: PluginChange) -> RenderableType:
    """For `add` without confirming: what would be installed and the command that confirms; otherwise what was done."""
    from heinzel.modules.system.plugin._render import render_change  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_change(change)


def render_repair(repair: PluginRepair) -> RenderableType:
    """Each required plugin a repair installed or couldn't install, then what it means."""
    from heinzel.modules.system.plugin._render import render_repair  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_repair(repair)


def render_unpin(result: PluginUnpin) -> RenderableType:
    """Show which installed version stays and the exact confirmation command for a preview."""
    from heinzel.modules.system.plugin._render import render_unpin  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_unpin(result)


def render_refresh(result: PluginRefresh) -> RenderableType:
    """What updating a plugin from its checkout did or would do, with the fix when it can't."""
    from heinzel.modules.system.plugin._render import render_refresh  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_refresh(result)


def render_list(plugins: list[PluginInfo]) -> RenderableType:
    """A table of installed plugins: version, source, whether enabled, and what each brings."""
    from heinzel.modules.system.plugin._render import render_list  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_list(plugins)


def render_look(result: PluginLook) -> RenderableType:
    """What a look for plugin releases came to: each newer version, why it waits, and when hz looks next."""
    from heinzel.modules.system.plugin._render import render_look  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_look(result)


def render_search(result: PluginSearch) -> RenderableType:
    """A table of installable plugins, then any warnings and a reminder that plugins run with your rights."""
    from heinzel.modules.system.plugin._render import render_search  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_search(result)


module = Module("plugin", "Find, add, remove, enable, disable, list and scaffold plugins.")
module.settings(PluginSettings)


def _plugin_service(kernel: Kernel, installation: Installation, settings: PluginSettings) -> PluginService:
    lifecycle = kernel.resolve(DaemonInstallationLifecycle) if kernel.provides(DaemonInstallationLifecycle) else None
    web = kernel.resolve(WebHeadRefresh) if kernel.provides(WebHeadRefresh) else None
    installation.own_wheel = OwnWheel(kernel.settings.cache_dir)
    installation.compile_lists = kernel.settings.state_dir / COMPILE_LISTS
    return PluginService(kernel, installation, settings, lifecycle=lifecycle, web=web)


module.service(PluginService, _plugin_service)

# Changing plugins installs or switches off code that runs with your rights, so it happens where a person or their
# agent is (the CLI, MCP over stdio) or behind the web head's session token, never on the unauthenticated REST head or
# MCP over HTTP, which whatever reaches their port could call (ADR 0019, 0039, 0047).
CHANGES = frozenset({"cli", "mcp-stdio", "web"})
Distribution = Annotated[str, Field(description="Distribution name, as `hz system plugin list` shows it.")]
Restart = Annotated[
    bool | None,
    Field(
        description="The CLI only: after a confirmed install that needs it, restart hz ui so the plugin is loaded; "
        "`--no-restart` leaves it. Unset, a terminal asks. The app has a Restart now button."
    ),
]


def _from_cli(user: CurrentUser) -> bool:
    """Whether the CLI authenticated this call; the web app and agents never restart hz ui through a plugin change."""
    try:
        return user.context().authentication == "cli"
    except HeinzelError:
        return False


def _refuse_restart(user: CurrentUser) -> None:
    """Refuse `restart` from anything but the CLI, before anything is installed.

    Raises:
        HeinzelError: If the call did not come from the CLI.
    """
    if not _from_cli(user):
        msg = "--restart works only from the CLI; in the app, use Restart now."
        raise HeinzelError(msg)


def _then_restart(
    service: PluginService, prompter: Prompter, user: CurrentUser, change: PluginChange, *, restart: bool | None
) -> PluginChange:
    """After a confirmed change that needs it: restart hz ui when asked, or ask at the terminal (CLI only)."""
    if restart is False or not change.done or not change.restart_required or not _from_cli(user):
        return change
    if restart is None and not (
        prompter.interactive and prompter.confirm("Restart hz ui now to load it?", default=True)
    ):
        return change
    return change.model_copy(update={"restart": service.restart_web()})


@module.operation(name="list", render=render_list)
def list_(
    service: PluginService,
    user: CurrentUser,
    looks: UpdaterLooks,
    fresh: Annotated[
        bool,
        Field(description="Read the installed environment in a fresh interpreter, without reloading this server."),
    ] = False,
) -> list[PluginInfo]:
    """List installed plugins, enabled or not, with their source and the modules and adapters they bring.

    Each also says which newer version the updater offers on this channel, why that waits, when the running web server
    looks for releases next, and the error of its last look. `fresh` reads the installed environment in a separate
    interpreter; the default keeps this process's loaded
    inventory. Reading fresh metadata does not load new plugin code into this server or remove a required restart.

    Raises:
        HeinzelError: If the requested fresh interpreter cannot read the installed environment.
    """
    if fresh:
        try:
            user.context()
        except HeinzelError as error:
            message = "Refreshing the installed plugin inventory requires an authenticated head"
            raise HeinzelError(message) from error
    return with_looks(service.installed(fresh=fresh), looks)


@module.operation(name="look", read_only=False, heads=CHANGES, render=render_look, agents="direct")
def look_(looks: UpdaterLooks) -> PluginLook:
    """Ask the updater to look for new plugin releases now, and say what it found; this installs nothing.

    The running web server looks, as it does by itself every half hour (every minute on Dev), and at most once a
    minute. What it finds installs or waits by its own rules as always: the channel, the waiting time, pins and the
    calm moment.

    Raises:
        HeinzelError: If no running web server answers, or automatic updates are off here.
    """
    return look(looks, SYSTEM_CLOCK.sleep)


@module.operation(heads=CHANGES)
def showcase(
    service: PluginService,
    spec: Annotated[str, Field(description="The selected catalog plugin's install specification.")],
) -> PluginShowcase:
    """Preview an owning public plugin's UI and CLI screenshots without installing it.

    Raises:
        HeinzelError: If the specification or public media is unsafe.
        OSError: If public source metadata cannot be read.
        ValueError: If public metadata is malformed.
    """
    return service.showcase(spec)


@module.operation(read_only=False, heads=CHANGES, render=render_change, agents="approve")
def add(  # noqa: PLR0913, PLR0917 - one parameter per option of the operation
    service: PluginService,
    prompter: Prompter,
    user: CurrentUser,
    spec: Annotated[
        str,
        Field(
            description="A first-party plugin by name (`github`, `acme`), a PyPI package named heinzel-<name> "
            "(`heinzel-crm==1.2.0`), or a git repository over https "
            "(`git+https://github.com/acme-example/heinzel-crm@v1.0.0`), or a git repository on this machine: "
            "an absolute path or `~/...` (`~/Code/heinzel-crm`), or "
            "`git+file:///abs/path@v1.0.0#subdirectory=dir`; it installs the commit of the ref (else HEAD), not "
            "editable, and moving to a newer commit means adding it again (pull first: only what is committed is "
            "installed). A plain path works when the repository holds one plugin; from one that holds several, pick "
            'with `"heinzel-<name> @ git+file:///abs/path"` or '
            '`"git+file:///abs/path#subdirectory=plugins/heinzel-<name>"`. Private GitHub repositories use your gh '
            "login. If the repository's distribution name cannot be resolved, provide its actual name in a named "
            "requirement, such as `heinzel-example @ git+https://example.com/repository`. Pass `requirement` from an "
            "earlier answer to install exactly what it showed."
        ),
    ],
    confirm: Annotated[
        bool,
        Field(
            description="Install it. Without it, nothing is installed: the answer shows the source, version and "
            "publisher to confirm first, because a plugin runs with your rights."
        ),
    ] = False,
    operation_id: Annotated[
        str | None,
        Field(description="Opaque receipt returned by a preview; confirms that exact candidate only once."),
    ] = None,
    with_recommended: Annotated[
        bool,
        Field(
            description="Also install the plugins it recommends (its connectors). Off: they are only offered. Decided "
            "by the preview: a receipt installs what its preview showed."
        ),
    ] = True,
    bind: Annotated[
        bool,
        Field(
            description="After installing, set the connector bindings its playbooks recommend; a binding you set is "
            "always kept, and `hz system plugin unbind <module>` undoes them."
        ),
    ] = True,
    restart: Restart = None,
) -> PluginChange:
    """Show what a plugin would install, then add it with `--confirm`; adding it again replaces it.

    Without `confirm` it only reads PyPI or GitHub and answers what `requirement` would be installed, pinned to the
    release or commit it read; the answer includes a receipt that can confirm exactly that candidate once. Existing
    callers may still confirm by spec. Running servers (`hz ui serve`, MCP) see the plugin after a restart
    (`restart_required`); from the CLI, `restart` (or yes at the terminal) restarts hz ui right after.

    Raises:
        HeinzelError: If `restart` comes from anything but the CLI; nothing is installed then.
    """
    if restart:
        _refuse_restart(user)
    change = service.add(spec, confirm=confirm, operation_id=operation_id, with_recommended=with_recommended, bind=bind)
    if confirm or not prompter.interactive or change.candidate is None:
        return _then_restart(service, prompter, user, change, restart=restart)
    # A person at a terminal sees the preview and answers, instead of retyping the command with --confirm.
    prompter.show(render_change(change))
    candidate = change.candidate
    name = f"{candidate.distribution or spec} {candidate.version or ''}".strip()
    if prompter.confirm(f"Install {name} now?", default=False):
        done = service.add(spec, confirm=True, operation_id=change.operation_id, bind=bind)
        return _then_restart(service, prompter, user, done, restart=restart)
    return change.model_copy(update={"previewed": True})


@module.operation(read_only=False, heads=CHANGES, agents="approve")
def add_extra(
    service: PluginService,
    extra: Annotated[
        CoreExtra,
        Field(description="The optional client of hz itself: `openai` (Model API, ChatGPT plan) or `anthropic`."),
    ],
) -> ExtraChange:
    """Add an optional client of hz itself, such as OpenAI's for the ChatGPT plan; a restart loads it."""
    return service.add_extra(extra)


@module.operation(read_only=False, heads=CHANGES, render=render_repair, agents="approve")
def repair(
    service: PluginService,
    automatic: Annotated[
        bool,
        Field(
            description="As the automatic updater asks: try each missing plugin once per version of the plugin that "
            "requires it, so a failure isn't retried every half hour."
        ),
    ] = False,
) -> PluginRepair:
    """Install every plugin an installed plugin requires that is missing or too old, from the same catalog.

    A plugin declares the plugins it can't work without in `[tool.heinzel.plugin] requires-plugins`; `add` installs them
    first, and this repairs an installation that lacks them (one installed before they were declared). It never signs
    in: `hz system doctor` still names each plugin's sign-in step. Running servers load them after a restart.
    """
    return service.repair(automatic=automatic)


@module.operation(read_only=False, heads=CHANGES, agents="approve")
def restore(
    service: PluginService,
    confirm: Annotated[
        bool, Field(description="Add them back. Without it, only show which recorded plugins are missing.")
    ] = False,
) -> PluginRestore:
    """Add back the recorded plugins the environment lacks, as after a rebuilt tool environment.

    `uv tool install --reinstall` or a new interpreter rebuilds the tool environment without the plugins added to
    it. The history (`plugins.jsonl`) still says which were added and not removed: this adds exactly those back in one
    run, an exact index pin as a floor so it follows releases again, a git plugin at its recorded commit. One whose
    local path no longer exists is reported and left out; `hz system plugin remove` forgets a plugin you don't want
    back. It never signs in. Running servers load them after a restart.
    """
    return service.restore(confirm=confirm)


@module.health
def recorded_plugins(service: PluginService) -> list[Check]:
    """Recorded plugins missing from the environment: each one the history records that isn't installed."""
    return [service.missing_check()]


@module.operation(read_only=False, heads={"cli", "web"}, render=render_unpin)
def unpin(
    service: PluginService,
    distribution: Distribution,
    confirm: Annotated[
        str | None,
        Field(description="Confirm the exact installation generation and version shown by the unpin preview."),
    ] = None,
) -> PluginUnpin:
    """Remove an exact index version pin while keeping the installed plugin.

    Without `confirm`, show the installed version and the exact confirmation command. The confirmed change removes
    only its version requirement, so future ordinary updates may move it. Git, local and constrained sources refuse.
    """
    return service.unpin(distribution, confirm=confirm)


@module.operation(read_only=False, heads=CHANGES, render=render_refresh, agents="approve")
def refresh(
    service: PluginService,
    distribution: Distribution,
    preview: Annotated[bool, Field(description="Only say whether the update would work; change nothing.")] = False,
) -> PluginRefresh:
    """Update a plugin from its local checkout or folder; automatic updates never do.

    A git checkout is fetched and fast-forwarded only when its tree is clean and its branch tracks a remote branch;
    otherwise this refuses and says why and what to do. Then the plugin is installed again from the checkout. A folder
    is installed again as it is. Restart hz afterwards to load the new code.

    Raises:
        HeinzelError: If the plugin is not installed from such a source, or the update is blocked.
    """
    return service.refresh(distribution, preview=preview)


@module.operation(heads=CHANGES)
def pending(service: PluginService) -> PluginPending:
    """List plugins changed on this machine since this server started: what a restart would load.

    Raises:
        HeinzelError: If the installed environment cannot be read.
    """
    return service.pending()


@module.operation(heads=CHANGES)
def operation(
    service: PluginService, operation_id: Annotated[str, Field(description="Receipt id from a plugin preview.")]
) -> PluginOperation:
    """Read the status and result of a plugin add without repeating it."""
    return service.operation(operation_id)


@module.operation(read_only=False, heads={"cli"}, render=render_change)  # a path on this machine, typed at it
def develop(
    service: PluginService,
    prompter: Prompter,
    user: CurrentUser,
    path: Annotated[Path, Field(description="The plugin's checkout, e.g. `.` in a repository scaffolded by `new`.")],
    restart: Restart = None,
) -> PluginChange:
    """Add the plugin in a directory on this machine, to try a plugin you are writing.

    Raises:
        HeinzelError: If `restart` comes from anything but the CLI; nothing is added then.
    """
    if restart:
        _refuse_restart(user)
    return _then_restart(service, prompter, user, service.develop(path), restart=restart)


@module.operation(read_only=False, heads=CHANGES, render=render_change, agents="approve")
def remove(service: PluginService, distribution: Distribution) -> PluginChange:
    """Remove a plugin; one that is recorded but not installed is only forgotten."""
    return service.remove(distribution)


@module.operation(read_only=False, heads=CHANGES, render=render_change, agents="approve")
def disable(service: PluginService, distribution: Distribution) -> PluginChange:
    """Switch a plugin off without removing it, in `[hz] disabled_modules` of your user file."""
    return service.disable(distribution)


@module.operation(read_only=False, heads=CHANGES, render=render_change, agents="approve")
def enable(service: PluginService, distribution: Distribution) -> PluginChange:
    """Switch a disabled plugin on again."""
    return service.enable(distribution)


@module.operation(heads=CHANGES)  # what was installed from where is yours to see, not any local page's
def history(service: PluginService) -> list[PluginEvent]:
    """List plugin changes made on this machine, oldest first: what was installed, from where, by whom."""
    return service.history()


@module.operation(read_only=False, heads={"cli"})  # copier asks questions on the terminal
def new(  # noqa: PLR0913 - each option is independently exposed and documented by the CLI
    service: PluginService,
    destination: Annotated[Path, Field(description="Directory for the new plugin repository.")],
    *,
    data: Annotated[
        list[str] | None,
        Field(description="Answer a template question as key=value, e.g. plugin_name=crm; repeat for each."),
    ] = None,
    template: Annotated[
        str, Field(description="Copier template: a git URL, gh:owner/repo or a local path.")
    ] = TEMPLATE,
    ref: Annotated[
        str | None, Field(description="Template version; defaults to this Heinzelmännchen's release tag.")
    ] = None,
    defaults: Annotated[bool, Field(description="Use template defaults without interactive questions.")] = False,
    layout: Annotated[
        Literal["standalone", "collection"],
        Field(description="A standalone repository, or only owning files inside a plugin collection."),
    ] = "standalone",
    preset: Annotated[
        Literal["minimal", "contributions"],
        Field(description="One operation and test, or the complete UI and notification example."),
    ] = "minimal",
) -> Path:
    """Scaffold a plugin repository from the Heinzelmännchen template, asking for answers not given."""
    return service.new(destination, template, ref, data or (), defaults=defaults, layout=layout, preset=preset)


@module.operation(read_only=False, heads={"cli"})
def sdk(
    service: PluginService,
    destination: Annotated[
        Path, Field(description="New directory for the installed view SDK and TypeScript definitions.")
    ],
) -> list[Path]:
    """Export the versioned plugin view SDK from this installation, without a core checkout."""
    return service.sdk(destination)


@module.operation(render=render_search, private=True)
def search(
    service: PluginService,
    text: Annotated[
        str,
        Field(
            description="Words that name or describe the plugin, e.g. `calendar`; sent to GitHub's search. "
            "All plugins if omitted.",
            json_schema_extra={"positional": True},  # `hz system plugin search acme`; `--text acme` still works
        ),
    ] = "",
    refresh: Annotated[
        bool, Field(description="Ask GitHub again instead of using the answer kept for the last minute.")
    ] = False,
) -> PluginSearch:
    """Find plugins to install: first-party ones, and community ones by querying the GitHub API.

    Configured repositories are scanned for plugin projects; topic heinzel-plugin discovers external repositories.
    Your GitHub login also reads private catalogs; authenticated heads only. GH_TOKEN or GITHUB_TOKEN raises the
    rate limit. Catalog outages retain last successfully read metadata.
    PyPI has no keyword search, so it is not queried. Community
    plugins are not reviewed by the Heinzelmännchen maintainers, and every plugin runs with your rights.
    """
    return service.search(text, refresh=refresh)


# Setting up what a plugin's playbook recommends (ADR 0145).


def render_bind(result: SetupBind) -> RenderableType:
    """The bindings with their results."""
    from heinzel.modules.system.plugin._render import render_bind  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_bind(result)


def render_checklist(checklist: Checklist) -> RenderableType:
    """One row per connector with its next step."""
    from heinzel.modules.system.plugin._render import render_checklist  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_checklist(checklist)


def render_result(result: SetupResult) -> RenderableType:
    """The steps, then the checklist."""
    from heinzel.modules.system.plugin._render import render_result  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_result(result)


module.service(SetupService)

MODULE = Annotated[str, Field(description="The module whose playbook to set up, e.g. `acme`.")]


# setup stays at the terminal like `hz setup`; the web app and MCP set up through add, bind and checklist
@module.operation(read_only=False, heads={"cli"}, render=render_result)
def setup(
    service: SetupService,
    module: MODULE,
    answer: Annotated[
        list[str] | None,
        Field(
            description="A playbook setting to accept, as `key=value` (the value as JSON, else text), e.g. "
            "`acme.region=lisbon`; repeat for each."
        ),
    ] = None,
) -> SetupResult:
    """Set up a module's playbook without questions: its connectors, its settings, then the checklist.

    A binding you set is never changed. Choosing assets and writing templates need a terminal: `hz setup <module>`.
    """
    return service.run(module, parse_answers(answer or []))


def parse_answers(answers: list[str]) -> dict[str, JsonValue]:
    """`key=value` pairs as settings: the value read as JSON when it is JSON, else as text.

    Raises:
        HeinzelError: If a pair has no `=`.
    """
    parsed: dict[str, JsonValue] = {}
    for pair in answers:
        key, sep, raw = pair.partition("=")
        if not sep or not key.strip():
            msg = f"An answer is `key=value`, not {pair!r}."
            raise HeinzelError(msg)
        try:
            parsed[key.strip()] = cast("JsonValue", json.loads(raw))
        except ValueError:
            parsed[key.strip()] = raw
    return parsed


@module.operation(heads=CHANGES, render=render_checklist)
def checklist(
    service: SetupService,
    module: Annotated[
        str | None, Field(description="The module whose playbook it is; every installed playbook's if omitted.")
    ] = None,
) -> Checklist:
    """List each connector a playbook needs, how it stands and the one next step, mostly your sign-ins."""
    return service.checklist(module)


@module.operation(read_only=False, heads=CHANGES, render=render_bind, agents="approve")
def bind(  # noqa: PLR0913, PLR0917 - one parameter per option of the operation
    service: SetupService,
    plugin: Annotated[
        list[str] | None,
        Field(
            description="Only the playbooks of this plugin distribution; repeat for each. Every plugin's if omitted."
        ),
    ] = None,
    module: Annotated[str | None, Field(description="Only this module's playbook.")] = None,
    operation_id: Annotated[
        str | None, Field(description="The plugin operation that installed it, remembered with each binding.")
    ] = None,
    once: Annotated[
        bool, Field(description="Consider each playbook once per version of its plugin, as an automatic repair does.")
    ] = False,
    decline: Annotated[
        bool, Field(description="Write nothing; remember the playbooks as considered, so a repair leaves them.")
    ] = False,
    dry_run: Annotated[bool, Field(description="Say what it would write; write nothing.")] = False,
    automatic: Annotated[
        bool,
        Field(
            description="As an install or a repair asks: only company, org, site or team plugins bind, and never a "
            "binding you undid."
        ),
    ] = False,
) -> SetupBind:
    """Write the connector bindings installed playbooks recommend; a binding you set is always kept.

    `hz system plugin add` runs it after an install. A recommendation for a connector that isn't installed is skipped,
    and layers that disagree bind nothing until you choose.
    """
    return service.bind(
        module=module,
        plugins=plugin or (),
        operation_id=operation_id,
        once=once,
        decline=decline,
        dry_run=dry_run,
        automatic=automatic,
    )


@module.operation(read_only=False, heads=CHANGES, render=render_bind, agents="approve")
def unbind(
    service: SetupService,
    by: Annotated[str, Field(description="The module whose recommended bindings to remove, e.g. `acme`.")],
) -> SetupBind:
    """Undo the connector bindings setup wrote for a module; one you changed since stays as you set it."""
    return service.unbind(by)


__all__ = [
    "AvailablePlugin",
    "PluginCandidate",
    "PluginChange",
    "PluginEvent",
    "PluginInfo",
    "PluginLayer",
    "PluginOperation",
    "PluginSearch",
    "PluginService",
    "PluginSettings",
    "module",
]
