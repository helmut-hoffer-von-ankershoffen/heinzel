"""The doctor submodule of system: every module's health checks in one report, for people, agents and CI."""

__lazy_modules__ = [
    "heinzel.modules.system",
    "heinzel.modules.system.doctor._saved_state",
]

import os
import shlex
import sys
from datetime import UTC, datetime
from pathlib import Path
from socket import gethostname
from typing import Annotated
from weakref import WeakKeyDictionary

from packaging.version import Version
from pydantic import Field
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import (
    Check,
    HealthLet,
    HeinzelError,
    Kernel,
    Module,
    Settings,
    Status,
    WidgetViews,
    __version__,
)
from heinzel._light_imports import loaded_whole
from heinzel.kernel import Installation, Prompter, ReleaseCache, SignInLet, user_config_dir
from heinzel.kernel._lifecycle_repair import LifecycleRepair
from heinzel.kernel.install._tool_python import PythonNeed, managed_root
from heinzel.kernel.install._uv_locate import find_uv
from heinzel.modules.system import _channel_file
from heinzel.modules.system.doctor import _activity, _compute
from heinzel.modules.system.doctor import _repair_walk as fixing
from heinzel.modules.system.doctor._saved_state import saved_state_checks
from heinzel.modules.system.doctor._self_heal import Healer, HealReport, next_look
from heinzel.services.core import _github_limit
from heinzel.services.core._config_problem import in_words, of_setting, tables_of
from heinzel.services.core._headline import Headline, headline
from heinzel.services.core._health_runs import HealthLook
from heinzel.services.core._lasting import Lasting
from heinzel.services.core._looks import Looks, reader
from heinzel.services.core._project_settings import environment_name, ignored_project_settings, invalid_project_settings
from heinzel.services.core._settings import unknown_update_channel
from heinzel.services.install import _chosen_wheel, _replaced_files
from heinzel.services.install._channels import label, shown_version
from heinzel.spec._activity import WINDOWS, ActivityReport
from heinzel.spec._model import BaseModel

MINIMUM_PYTHON = (3, 15)
STARTUP_STATE = ".heinzel-startup-state"
"""The record of the installed tool hz last verified (`Installation.record_startup_state`)."""
STARTUP_PENDING = ".heinzel-startup-pending"
"""The marker of an installation change that has not finished."""

module = Module("doctor", "Check that Heinzelmännchen and its modules are healthy.")


class HealthReport(BaseModel):
    """All health checks, and the overall status: DOWN beats DEGRADED beats UP."""

    status: Status = Field(description="Overall status: the worst of all checks.")
    checks: dict[str, list[Check]] = Field(description="Checks by qualified module name.")
    headline: Headline | None = Field(
        default=None, description="The most important finding in plain words and who acts on it; none if all is up."
    )


ORDER = [Status.UP, Status.DEGRADED, Status.DOWN]
_LOOKS: WeakKeyDictionary[Kernel, Looks[HealthReport]] = WeakKeyDictionary()
_LASTING: WeakKeyDictionary[Kernel, Lasting] = WeakKeyDictionary()


def _render(report: HealthReport) -> RenderableType:
    marks = {
        Status.UP: "[green]✔ up[/green]",
        Status.DEGRADED: "[yellow]▲ degraded[/yellow]",
        Status.DOWN: "[red]✖ down[/red]",
    }
    table = Table(title=f"Heinzelmännchen is {marks[report.status]}")
    for column in ("Module", "Check", "Status", "Detail", "Fix"):
        table.add_column(column, overflow="fold")
    for qualname, checks in report.checks.items():
        for check in checks:
            # Text, not markup: details and fixes quote configuration, e.g. `[capabilities] code_host = ...`.
            table.add_row(Text(qualname), Text(check.name), marks[check.status], Text(check.detail), Text(_fix(check)))
    return table


def _fix(check: Check) -> str:
    """The fix in words and, at a terminal, the command of its one action (a web head shows a button instead)."""
    command = check.action.command if check.action is not None else ""
    if not command or command in check.fix:
        return check.fix
    return f"{check.fix}: {command}" if check.fix else command


def _exit_code(report: HealthReport) -> int:
    return 1 if report.status is Status.DOWN else 0


@module.operation(render=_render, exit_code=_exit_code, audience="everyday", contained=True)
def doctor(kernel: Kernel) -> HealthReport:
    """Run every module's health checks; exits with 1 if anything is down."""
    return _LOOKS.setdefault(kernel, Looks()).share(reader(kernel), lambda: _look(kernel))


def _look(kernel: Kernel) -> HealthReport:
    asked = [
        (record, let.provider)
        for record, let in kernel.lets(HealthLet)
        if not let.live  # a live one reaches the network; `hz system connector test` runs it on demand (ADR 0055)
    ]
    checks: dict[str, list[Check]] = {}
    for (record, _), found in zip(asked, HealthLook(kernel).ask(asked), strict=True):
        if isinstance(found, Exception) and _replaced_files.caused(found):
            checks[record.qualname] = [UPDATING]
        elif isinstance(found, Exception):  # a broken check is a finding, not a crash
            wrong, then = of_setting(found, tables_of(kernel)) or (in_words(found, kernel), "")
            cause = f"Heinzel couldn't check {record.qualname.rpartition('.')[2]}"
            checks[record.qualname] = [Check(name="checks", status=Status.DOWN, detail=wrong, fix=then, cause=cause)]
        else:
            checks[record.qualname] = found
    statuses = [check.status for group in checks.values() for check in group]
    worst = max(statuses, key=ORDER.index, default=Status.UP)
    return HealthReport(status=worst, checks=checks, headline=_said(kernel, checks))


UPDATING = Check(
    name="checks",
    status=Status.DEGRADED,
    detail="Heinzel was updated while it ran, so this could not be checked",
    cause="Heinzel is being updated",
    by_itself="It starts again by itself in a moment",
)
"""What stands for each check that needs a file an update has just replaced (`_replaced_files`)."""


def _said(kernel: Kernel, checks: dict[str, list[Check]]) -> Headline | None:
    """The headline of what has stood for a minute; of all of it, marked `fresh`, while nothing has."""
    wrong = [f"{o}: {check.name}" for o, group in checks.items() for check in group if check.status is not Status.UP]
    stood = _LASTING.setdefault(kernel, Lasting()).among(wrong)
    lasting = {o: [check for check in group if f"{o}: {check.name}" in stood] for o, group in checks.items()}
    sign_ins = frozenset(record.qualname for record, _ in kernel.lets(SignInLet))
    # Today can carry its guidance into a chat. Only use copy the check prepared for the person.
    if (said := headline(lasting, leaves=True, sign_ins=sign_ins)) is not None:
        return said
    first = headline(checks, leaves=True, sign_ins=sign_ins)
    return first.model_copy(update={"fresh": True}) if first is not None else None


class FixReport(BaseModel):
    """What `hz system doctor fix` found and did, check by check, and the doctor's report afterwards."""

    dry_run: bool = Field(description="Whether it only said what it would do.")
    guided: bool = Field(description="Whether a person answered at a terminal, step by step.")
    steps: list[fixing.FixStep] = Field(description="Each repairable check, in order, with what was done.")
    support: str | None = Field(
        default=None, description="When something is not fixed: a short summary to paste to support."
    )
    next_look: datetime | None = Field(
        default=None, description="When Heinzel looks again by itself; none when neither its server nor its app runs."
    )
    health: HealthReport = Field(description="The doctor's report after the repair.")


def _render_fix(report: FixReport) -> RenderableType:
    marks = {
        "healthy": "[green]✔ healthy[/green]",
        "fixed": "[green]✔ fixed[/green]",
        "planned": "[cyan]→ planned[/cyan]",
        "declined": "[yellow]▲ declined[/yellow]",
        "waiting": "[cyan]→ waiting[/cyan]",
        "needs-you": "[yellow]▲ needs you[/yellow]",
        "failed": "[red]✖ failed[/red]",
        "blocked-by": "[yellow]▲ blocked[/yellow]",
    }
    table = Table(title="Repair (dry run: nothing changed)" if report.dry_run else "Repair")
    for column in ("Check", "Outcome", "Found", "Fix", "Detail"):
        table.add_column(column, overflow="fold")
    for step in report.steps:
        table.add_row(Text(step.check), marks[step.outcome], Text(step.found), Text(step.action), Text(step.detail))
    parts: list[RenderableType] = [table]
    if report.support:
        parts.append(Text(f"Not everything is fixed. Paste this to support:\n{report.support}"))
    if report.next_look is not None and any(step.outcome not in fixing.DONE for step in report.steps):
        parts.append(Text(f"Heinzel looks again by itself at about {report.next_look.astimezone():%H:%M}."))
    parts.append(_render(report.health))
    return Group(*parts)


def _fix_exit_code(report: FixReport) -> int:
    return 1 if any(step.outcome in fixing.UNFINISHED for step in report.steps) else _exit_code(report.health)


@module.operation(
    name="fix",
    read_only=False,
    heads={"cli"},
    render=_render_fix,
    exit_code=_fix_exit_code,
    audience="everyday",
    agents="approve",
)
def fix(
    kernel: Kernel,
    prompter: Prompter,
    *,
    dry_run: Annotated[bool, Field(description="Only say what is wrong and what each fix would do.")] = False,
    yes: Annotated[
        bool,
        Field(description="Don't ask: apply only the automatic fixes, which remove doubt and never change software."),
    ] = False,
) -> FixReport:
    """Repair the installation, the daemon and the web service; in a terminal it guides you step by step.

    It walks the checks in order: the daemon's lifecycle gates (left by a change that did not finish), the
    installation's continuity record, the daemon's load (a label launchd keeps disabled, a daemon not loaded), and
    the web launcher (an older one to migrate, a migration to finish). For each problem it says what is wrong and what
    the fix does, asks (Enter is yes), runs it and looks again. Where only you can act, such as allowing Heinzel in the
    background in System Settings or reinstalling a tool changed outside hz, it says what to do, opens the page and
    waits. It never touches your data, and it is safe to run again. With `--yes` it applies only the automatic fixes
    and reports the rest; without a terminal and without `--yes` it changes nothing and reports all. Only the command
    line offers it, since it may wait for you.
    """
    guided = prompter.interactive and not yes and not dry_run
    steps = (
        fixing.Walk(prompter, dry_run=dry_run, guided=guided, automatic=yes).run(kernel.resolve(LifecycleRepair))
        if kernel.provides(LifecycleRepair)
        else []
    )
    return FixReport(
        dry_run=dry_run,
        guided=guided,
        steps=steps,
        support=fixing.support_summary(steps),
        next_look=next_look(kernel.settings.state_dir / "daemon", datetime.now(UTC)),
        health=doctor(kernel),
    )


# What the web server and the Mac app run at start and every 5 minutes; the CLI only, a process of the person's own.
@module.operation(name="heal", read_only=False, heads={"cli"}, audience="expert", agents="approve")
def heal(kernel: Kernel, prompter: Prompter) -> HealReport:
    """Check the background services and repair what hz may repair by itself, rate limited.

    It looks at the daemon (registered, loaded, running the installed hz), the web service (ready, running the
    installed hz) and the lifecycle journals a finished change never leaves. When something is wrong it runs the
    automatic repairs of `hz system doctor fix --yes` and looks again; after a repair that did not work it waits
    longer each time. The web server and the Mac app run it at start and every 5 minutes, so nobody has to.
    """
    if not kernel.provides(LifecycleRepair):
        return HealReport(outcome="healthy")
    walk = fixing.Walk(prompter, dry_run=False, guided=False, automatic=True)
    return Healer(kernel.resolve(LifecycleRepair), kernel.settings.state_dir / "daemon", walk.run).run()


@module.operation(render=_activity.render, heads={"cli", "mcp", "api", "web"}, audience="expert")
def activity(
    settings: Settings,
    window: Annotated[int, Field(description="How far back to look, in seconds: 60, 300 or 3600.")] = 300,
    pid: Annotated[int | None, Field(ge=1, description="Show only the hz process with this process id.")] = None,
) -> _activity.ActivityOverview:
    """Show where the long-lived hz processes spend their CPU time, by connector, job, area and head.

    Raises:
        HeinzelError: If the window is not 60, 300 or 3600 seconds.
    """
    if window not in WINDOWS:
        msg = f"The window is one of {', '.join(map(str, WINDOWS))} seconds, not {window}"
        raise HeinzelError(msg)
    report = _activity.read_report(settings.state_dir)
    result = _activity.overview(report, next(w for w in WINDOWS if w == window), pid)
    roots = {process.facts.pid: f"hz {process.facts.role}" for process in report.processes}
    result = result.model_copy(update={"compute": _compute.current(roots, window)})
    return _activity.explained(result, _activity.clock())


@module.widget(source="activity", name="process-activity", refresh="1m", order=610, detail=_activity.DETAIL)
def process_activity(result: _activity.ActivityOverview) -> WidgetViews | None:
    """Today, only while hz is at work or sampling had to stop: the verdict, where the CPU time goes, the facts."""
    return _activity.widget_for(result)


@module.health
def core(kernel: Kernel) -> list[Check]:
    """Heinzelmännchen's own checks: Python, uv, the installation, plugins and its directories.

    The `[hz]` settings as the files say now (`Kernel.fresh_settings`): a long-running head's doctor sees a value
    `hz system config set` wrote after it started.
    """
    settings = kernel.fresh_settings()
    receipt = Path(sys.prefix) / "uv-receipt.toml"
    checks = [
        Check(name="hostname", status=Status.UP, detail=gethostname()),
        python_check(settings, tool=receipt.is_file())
        if sys.version_info >= MINIMUM_PYTHON
        else Check(
            name="python",
            status=Status.DOWN,
            detail=f"{sys.version.split()[0]} is too old",
            fix="Use uv-managed Python 3.15: uv tool install --python 3.15 --reinstall heinzel",
            cause="The Python that runs Heinzel is too old",
        ),
    ]
    uv = find_uv()
    checks.append(
        Check(name="uv", status=Status.UP, detail=uv)
        if uv
        else Check(
            name="uv",
            status=Status.DEGRADED,
            detail="uv is not on PATH or in its standard install directories; plugins and updates can't be managed",
            fix="Install uv: https://docs.astral.sh/uv/",
            cause="Heinzel can't install updates or plugins: uv is missing",
        )
    )
    checks.append(
        Check(name="installation", status=Status.UP, detail=f"uv tool environment {sys.prefix}")
        if receipt.is_file()
        else Check(
            name="installation",
            status=Status.DEGRADED,
            detail=f"not a uv tool environment ({sys.prefix}); `hz system update` is unavailable",
            fix="Install with `uv tool install git+https://github.com/helmut-hoffer-von-ankershoffen/heinzel`",
            cause="Heinzel can't update itself: it was installed another way",
        )
    )
    checks.extend(
        Check(
            name=f"plugin {name}",
            status=Status.DEGRADED,
            detail=error,
            fix=f"Update, reinstall or remove the plugin {name}",
            cause=f"The plugin {name} doesn't work",
        )
        for name, error in kernel.errors.items()
    )
    # Not part of the kernel surface heads and plugin fixtures share: a kernel without it reads no plugin sources.
    discovery = getattr(kernel, "source_discovery", None)
    sources: dict[str, str] = {} if discovery is None else discovery.unreadable
    checks.extend(
        Check(
            name=f"plugin source {name}",
            status=Status.DEGRADED,
            detail=f"{problem}, so its connected reads are off",
            fix=f"Make it readable for your user, or reinstall the plugin {name}; then restart hz",
            cause=f"A part of the plugin {name} can't be read and is off",
            remedy=f"Install the plugin {name} again",
        )
        for name, problem in sources.items()
        if name not in kernel.errors
    )
    # A repository someone else controls must not decide what runs or where data goes (ADR 0028): a project hz.toml
    # sets only what is declared as allowed. Name the key it sets anyway, never the value.
    project = next((file.path for file in kernel.config.files if file.scope == "project"), None)
    checks.extend(
        Check(
            name=f"project setting {key}",
            status=Status.DEGRADED,
            detail=f"{project} sets it, which a project can't; it is ignored",
            fix=f"Take it out of {project}. If you want it, set it for yourself: hz system config set {key} VALUE; for "
            f"this project alone, set {environment_name(key)} in its environment",
            cause="Heinzel ignores a setting a project may not set",
        )
        for key in ignored_project_settings(kernel)
    )
    checks.extend(
        Check(
            name=f"project setting {key}",
            status=Status.DEGRADED,
            detail=f"{project} sets it to a value that isn't valid; it is ignored. {why}",
            fix=f"Correct or delete it in {project}",
            cause="A setting of a project isn't valid, so Heinzel ignores it",
        )
        for key, why in invalid_project_settings(kernel).items()
    )
    checks.extend(continuity_checks(kernel))
    checks.extend(channel_checks(kernel))
    checks.extend(unread_note_checks(kernel))
    checks.append(release_check(settings))
    if (until := _github_limit.waits_until()) is not None:  # not a fault: hz waits, and says until when
        checks.append(Check(name="github limit", status=Status.UP, detail=_github_limit.sentence(until)))
    if whole := loaded_whole():  # not a fault: the first answer after a start takes a second longer
        checks.append(Check(name="ai packages", status=Status.UP, detail="; ".join(whole)))
    checks.append(activity_check(settings))
    checks.extend(saved_state_checks([settings.state_dir, settings.data_dir, user_config_dir()]))
    folders = (("data_dir", settings.data_dir, "your data"), ("cache_dir", settings.cache_dir, "temporary files"))
    for name, directory, what in folders:
        existing = next((p for p in (directory, *directory.parents) if p.exists()), None)
        writable = existing is not None and os.access(existing, os.W_OK)
        checks.append(
            Check(name=name, status=Status.UP, detail=str(directory))
            if writable
            else Check(
                name=name,
                status=Status.DOWN,
                detail=f"{directory} is not writable",
                fix=f"Set HZ_{name.upper()}",
                cause=f"Heinzel may not write to its own folder for {what}",
            )
        )
    return checks


def continuity_checks(kernel: Kernel) -> list[Check]:
    """`installation continuity`, only when the tool differs from a state hz recorded, or a change left its marker.

    A tool hz never recorded (installed by `uv tool install`, or a fresh test install) is not a finding here: nothing
    it verified changed. The standard installer records the state.
    """
    try:
        installation = kernel.resolve(Installation)
        prefix = installation.prefix
        recorded = any(os.path.lexists(prefix / name) for name in (STARTUP_STATE, STARTUP_PENDING))
        if not installation.is_tool or not recorded or installation.startup_state_matches():
            return []
    except (HeinzelError, OSError):
        return []
    return [
        Check(
            name="installation continuity",
            status=Status.DEGRADED,
            detail=f"the installed tool in {installation.prefix} differs from the state hz last verified, or a change "
            "left its unfinished marker; changes to the daemon and the web service are refused",
            fix="Run `hz system doctor fix`",
            cause="Heinzel's files changed, or an update didn't finish",
        )
    ]


def activity_check(settings: Settings) -> Check:
    """`process activity`: what the sampler of each long-lived hz process says about CPU, never a crash."""
    try:
        report: ActivityReport = _activity.read_report(settings.state_dir)
    except Exception as exc:  # noqa: BLE001 - a broken reader is a finding, not a crash
        detail, cause = f"{type(exc).__name__}: {exc}", "Heinzel can't tell how busy it keeps this computer"
        return Check(name="process activity", status=Status.DEGRADED, detail=detail, cause=cause)
    return _activity.check_for(report)


def python_check(settings: Settings, *, tool: bool) -> Check:
    """The running Python, whether uv manages it, and what the last update found about a release needing a newer one.

    Read from the record `hz system update` and automatic updates keep (`PythonNeed`); nothing is asked or run.
    """
    version = sys.version.split()[0]
    root = managed_root(Path(sys.executable)) if tool else None
    detail = f"{version}, uv-managed ({root.name})" if root is not None else version
    need = PythonNeed(settings.cache_dir).read() if tool else None
    if need is None:
        return Check(name="python", status=Status.UP, detail=detail)
    release, python, held = need["release"], need["python"] or "", need["held"]
    if held is not None:
        return Check(
            name="python",
            status=Status.DEGRADED,
            detail=f"{detail}; hz {release} needs a newer Python, so its update is held: {held}",
            fix=f"uv python install {python}, then: hz system update" if python else "hz system update",
            cause="The next update waits, because it needs a newer Python",
        )
    if _below(sys.version_info[:2], python):
        detail += f"; hz {release} needs Python {python}: the next update installs it onto a uv-managed Python {python}"
    return Check(name="python", status=Status.UP, detail=detail)


def _below(running: tuple[int, ...], python: str) -> bool:
    try:
        wanted = tuple(int(part) for part in python.split("."))
    except ValueError:
        return False
    return running < wanted


def unread_note_checks(kernel: Kernel) -> list[Check]:
    """`chosen release` and `signed release list`, only while hz can't tell what its own note of one of them says."""
    settings, checks = kernel.settings, list[Check]()
    try:
        pin = kernel.resolve(Installation).core_pin()
        unsure = _chosen_wheel.unsure(settings.state_dir, pin)
    except (HeinzelError, OSError):
        pin = unsure = None
    if unsure is not None:
        closed = (
            f"Run `hz system doctor` again; if this stays, make {settings.state_dir / _chosen_wheel.NOTE} yours again"
        )
        keep = f"hz system update --source {shlex.quote(pin.ref or '')}" if pin is not None else ""
        fix = closed if unsure == _chosen_wheel.UNREAD else f"hz system update; or, to keep this release: {keep}"
        cause = "Heinzel can't tell which release you chose"
        checks.append(Check(name="chosen release", status=Status.DEGRADED, detail=unsure, fix=fix, cause=cause))
    if (problem := _channel_file.ChannelFile(_channel_file.REPOSITORY, settings.cache_dir).problem) is not None:
        damaged = problem == "damaged"
        detail = (
            "hz can't read which signed release list it used last, so it uses none: an older one could pass for new. "
            "Beta and Dev get no update until you start again from today's list"
        )
        checks.append(
            Check(
                name="signed release list",
                status=Status.DEGRADED,
                detail=detail if damaged else problem,
                fix="hz system update" if damaged else "Try again; then make the named file yours again",
                cause="Updates on Beta and Dev wait: Heinzel can't read their list",
            )
        )
    return checks


def channel_checks(kernel: Kernel) -> list[Check]:
    """`update channel`, only when the stored one is unknown to this hz, which then follows Stable."""
    try:
        origin = unknown_update_channel(kernel.config.reread())
    except (HeinzelError, OSError, ValueError):  # a half-written file: the booted settings count
        return []
    if origin is None:
        return []
    return [
        Check(
            name="update channel",
            status=Status.DEGRADED,
            detail=f"{origin} names an update channel hz {__version__} does not know, so updates follow Stable",
            fix="Choose a channel: hz system config set hz.update_channel stable"
            if origin == "hz.update_channel"
            else f"Change {origin} on this computer",
            cause="Heinzel doesn't know your update channel and follows Stable",
            remedy="Choose a channel under Settings, Updates" if origin == "hz.update_channel" else None,
        )
    ]


def release_check(settings: Settings) -> Check:
    """Whether a newer release is known, from the release cache (ADR 0031); informational, so always up."""
    cache = ReleaseCache(settings.cache_dir)
    failed = f"; the last check failed: {cache.error}" if cache.error else ""
    if latest := cache.newer_than(__version__, settings.update_channel):
        return Check(
            name="release",
            status=Status.UP,
            detail=shown_version(f"hz {latest} is available (installed {__version__}){failed}"),
            fix="hz system update",
        )
    latest, on = cache.latest, settings.update_channel
    if latest is not None and cache.channel == on != "stable" and Version(__version__) > Version(latest):
        tested = f"hz {__version__} is newer than the newest release on {label(on)} that passed its tests, {latest}"
        detail = shown_version(f"{tested}{failed}")
    elif latest is not None:
        detail = shown_version(f"hz {__version__} is up to date (latest release {latest}){failed}")
    elif cache.error:
        detail = f"no release known yet; the last check failed: {cache.error}"
    else:
        detail = "no release known yet"
    if not settings.update_check:
        detail += "; the hourly check is off (update_check = false)"
    return Check(name="release", status=Status.UP, detail=detail, fix="" if latest else "hz system release")


__all__ = ["HealthReport", "module"]
