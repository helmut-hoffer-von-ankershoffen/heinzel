"""Work sessions: a Heinzel works in a folder you give it, inside a boundary hz sets and proves (ADR 0192).

So far there is the boundary and its proof, no session yet: `hz work check` tries on this Mac every way out that hz
knows. A preview, off until the feature `work_sessions` is switched on (ADR 0115).
"""

from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import HeinzelError, Module, Settings
from heinzel.kernel import user_config_dir
from heinzel.modules.work._proof import Boundaries, Report
from heinzel.services.core._environment import subprocess_environment
from heinzel.services.core._user_features import users_feature_enabled

FEATURE = "work_sessions"
OFF = (
    "Work sessions are a preview and switched off. Add them to your features: "
    f"`hz system config set hz.features '[\"{FEATURE}\"]'`."
)

module = Module("work", "Let a Heinzel work in a folder you give it, inside a boundary (preview).")


def _boundaries(settings: Settings) -> Boundaries:
    private = (settings.state_dir, settings.data_dir, settings.cache_dir, settings.log_dir, user_config_dir())
    return Boundaries(private, subprocess_environment())


module.service(Boundaries, _boundaries)


def _render(report: Report) -> RenderableType:
    title = "[green]✔ holds[/green]" if report.holds else "[red]✖ does not hold: no work session starts[/red]"
    table = Table(title=f"The boundary of a work session {title}", caption=report.fix or None)
    for column in ("About", "Holds", "Ways tried", "What was found"):
        table.add_column(column, overflow="fold")
    for finding in report.findings:
        mark = "[green]✔ yes[/green]" if finding.holds else "[red]✖ no[/red]"
        table.add_row(Text(finding.name), mark, str(finding.ways), Text(finding.detail))
    return table


def _exit_code(report: Report) -> int:
    return 0 if report.holds else 1


@module.operation(heads={"cli"}, render=_render, exit_code=_exit_code)
def check(boundaries: Boundaries) -> Report:
    """Try on this Mac whether a program inside hz's boundary could get out; exits with 1 if it could.

    It starts a program of hz's own, never a coding program, and aims only at files, sockets and a process that it
    makes for this and removes again.

    Raises:
        HeinzelError: If the preview is off, or the proof can't run on this system.
    """
    if not users_feature_enabled(FEATURE):
        raise HeinzelError(OFF)
    return boundaries.prove()
