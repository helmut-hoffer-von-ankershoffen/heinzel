"""The doctor submodule of system: every module's health checks in one report, for people, agents and CI."""

import os
import sys
from pathlib import Path
from socket import gethostname
from typing import Annotated

from pydantic import BaseModel, Field
from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import Check, HealthLet, HeinzelError, Kernel, Module, Settings, Status, WidgetViews, __version__
from heinzel.kernel import ReleaseCache
from heinzel.kernel.install._tool_python import PythonNeed, managed_root
from heinzel.kernel.install._uv_locate import find_uv
from heinzel.modules.system.doctor import _activity, _compute
from heinzel.spec._activity import WINDOWS, ActivityReport

MINIMUM_PYTHON = (3, 15)

module = Module("doctor", "Check that Heinzelmännchen and its modules are healthy.")


class HealthReport(BaseModel):
    """All health checks, and the overall status: DOWN beats DEGRADED beats UP."""

    status: Status = Field(description="Overall status: the worst of all checks.")
    checks: dict[str, list[Check]] = Field(description="Checks by qualified module name.")


ORDER = [Status.UP, Status.DEGRADED, Status.DOWN]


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


@module.operation(render=_render, exit_code=_exit_code, audience="everyday")
def doctor(kernel: Kernel) -> HealthReport:
    """Run every module's health checks; exits with 1 if anything is down."""
    checks: dict[str, list[Check]] = {}
    for record, let in kernel.lets(HealthLet):
        if let.live:  # reaches the network; `hz system connector test` runs it on demand (ADR 0055)
            continue
        try:
            checks[record.qualname] = kernel.call(let.provider)
        except Exception as exc:  # noqa: BLE001 - a broken check is a finding, not a crash
            checks[record.qualname] = [Check(name="checks", status=Status.DOWN, detail=f"{type(exc).__name__}: {exc}")]
    statuses = [check.status for group in checks.values() for check in group]
    return HealthReport(status=max(statuses, key=ORDER.index, default=Status.UP), checks=checks)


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
    roots = {process.facts.pid for process in report.processes}
    return result.model_copy(update={"compute": _compute.current(roots, window)})


@module.widget(source="activity", name="process-activity", refresh="1m", order=610)
def process_activity(result: _activity.ActivityOverview) -> WidgetViews | None:
    """Today: the verdict with where the CPU time goes as one bar, and the process facts as a second view."""
    return _activity.widget_for(result)


@module.health
def core(kernel: Kernel, settings: Settings) -> list[Check]:
    """Heinzelmännchen's own checks: Python, uv, the installation, plugins and its directories."""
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
        )
    )
    checks.extend(
        Check(name=f"plugin {name}", status=Status.DEGRADED, detail=error, fix=f"Reinstall or remove the plugin {name}")
        for name, error in kernel.errors.items()
    )
    # A repository someone else controls must not decide what runs or where data goes (ADR 0028): settings that
    # do are ignored in a project hz.toml. Name the key, never the value.
    project = next((file.path for file in kernel.config.files if file.scope == "project"), None)
    checks.extend(
        Check(
            name=f"project setting {section}.{key}",
            status=Status.DEGRADED,
            detail=f"{project} sets it, which only the user, site or HZ_CONFIG file may; it is ignored",
            fix=f"Remove it from {project}, or set it in your user configuration: hz system config set {section}.{key}",
        )
        for section, model in kernel.settings_of()
        for key in kernel.config.project_keys(section, type(model).ignored_in_project)
    )
    checks.append(release_check(settings))
    checks.append(activity_check(settings))
    for name, directory in (("data_dir", settings.data_dir), ("cache_dir", settings.cache_dir)):
        existing = next((p for p in (directory, *directory.parents) if p.exists()), None)
        writable = existing is not None and os.access(existing, os.W_OK)
        checks.append(
            Check(name=name, status=Status.UP, detail=str(directory))
            if writable
            else Check(
                name=name, status=Status.DOWN, detail=f"{directory} is not writable", fix=f"Set HZ_{name.upper()}"
            )
        )
    return checks


def activity_check(settings: Settings) -> Check:
    """`process activity`: what the sampler of each long-lived hz process says about CPU, never a crash."""
    try:
        report: ActivityReport = _activity.read_report(settings.state_dir)
    except Exception as exc:  # noqa: BLE001 - a broken reader is a finding, not a crash
        return Check(name="process activity", status=Status.DEGRADED, detail=f"{type(exc).__name__}: {exc}")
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


def release_check(settings: Settings) -> Check:
    """Whether a newer release is known, from the release cache (ADR 0031); informational, so always up."""
    cache = ReleaseCache(settings.cache_dir)
    failed = f"; the last check failed: {cache.error}" if cache.error else ""
    if latest := cache.newer_than(__version__, settings.update_channel):
        return Check(
            name="release",
            status=Status.UP,
            detail=f"hz {latest} is available (installed {__version__}){failed}",
            fix="hz system update",
        )
    if cache.latest is not None:
        detail = f"hz {__version__} is up to date (latest release {cache.latest}){failed}"
    elif cache.error:
        detail = f"no release known yet; the last check failed: {cache.error}"
    else:
        detail = "no release known yet"
    if not settings.update_check:
        detail += "; the hourly check is off (update_check = false)"
    return Check(name="release", status=Status.UP, detail=detail, fix="" if cache.latest else "hz system release")


__all__ = ["HealthReport", "module"]
