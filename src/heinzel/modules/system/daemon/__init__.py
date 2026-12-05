"""The daemon module: run modules' jobs in the background, supervised by launchd or systemd (ADR 0020)."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field
from rich.console import RenderableType

from heinzel import Check, HeinzelError, Kernel, Module
from heinzel.kernel import (
    DaemonAttestation,
    DaemonInstallationLifecycle,
    DaemonLegacyRecovery,
    DaemonOverview,
    DaemonPackageHandoverRecovery,
    DaemonRecoverySelection,
    HostServiceManager,
    parse_duration,
)
from heinzel.kernel._daemon_recovery import DaemonInterruptedUpdateRecovery
from heinzel.modules.system.daemon._maintenance import SystemHostServiceManager
from heinzel.modules.system.daemon._models import (
    DaemonSettings,
    DaemonStatus,
    Disposition,
    Installed,
    JobInfo,
    JobRun,
    LogLine,
    Receipt,
    Restarted,
    ServeReport,
    TickReport,
    Toggled,
    Uninstalled,
)
from heinzel.modules.system.daemon._overview import DaemonOverviewService
from heinzel.modules.system.daemon._resident import exit_code as _run_exit_code
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.daemon._status_item import status_item


def render_installed(result: Installed) -> RenderableType:
    """The unit files, highlighted; with `--dry-run` that is all that happens."""
    from heinzel.modules.system.daemon._render import render_installed  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_installed(result)


def render_jobs(jobs: list[JobInfo]) -> RenderableType:
    """A table of jobs with their schedule, next slot and last run."""
    from heinzel.modules.system.daemon._render import render_jobs  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_jobs(jobs)


def render_logs(lines: list[LogLine]) -> RenderableType:
    """Log lines, one per row."""
    from heinzel.modules.system.daemon._render import render_logs  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_logs(lines)


def render_tick(report: TickReport) -> RenderableType:
    """One line per job run, or why nothing ran."""
    from heinzel.modules.system.daemon._render import render_tick  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_tick(report)


module = Module("daemon", "Run modules' jobs in the background, supervised by launchd or systemd.")
"""Jobs run unattended, with your rights, on their schedule once installed (SECURITY.md). Stop them with
`hz system daemon pause`, `hz system daemon uninstall`, or by disabling the module that brings them."""
module.settings(DaemonSettings)
module.service(DaemonService, DaemonService.for_user)
module.service(HostServiceManager, SystemHostServiceManager)


def _attestation(service: DaemonService) -> DaemonAttestation:
    """Expose only read-only daemon status through the existing permission boundary."""
    return DaemonAttestation(
        status=service.status,
        job_running=service.job_running,
        task_running=service.task_running,
        paused=lambda: service.paused and service.status().installed,
    )


def _installation_lifecycle(service: DaemonService) -> DaemonInstallationLifecycle:
    """Expose separate trusted installation handover; this is not an operation or an approval."""
    return DaemonInstallationLifecycle(
        capture=service.capture_handover,
        request=service.request_handover,
        observation=service.handover_observation,
        assess=service.assess_handover,
        admission=service.admission_guard,
        quiescent=service.quiescence_guard,
        recover_quiescent=service.recover_quiescent_install,
        mutation=service.mutation_guard,
        busy=service.lifecycle_busy,
    )


module.service(DaemonOverview, DaemonOverviewService)
module.service(DaemonAttestation, _attestation)


def _legacy_recovery(service: DaemonService, kernel: Kernel) -> DaemonLegacyRecovery:
    """Expose only the explicit candidate recovery port, never an ordinary operation."""
    from heinzel.modules.system.daemon._legacy_retirement import LegacyRetirement  # noqa: PLC0415 - explicit recovery only

    recovery = LegacyRetirement(service, kernel.resolve(DaemonRecoverySelection))
    return DaemonLegacyRecovery(recovery.plan, recovery.retire, recovery.restore_plan, recovery.restore)


module.service(DaemonLegacyRecovery, _legacy_recovery)


def _package_recovery_port(service: DaemonService, kernel: Kernel) -> DaemonPackageHandoverRecovery:
    """Expose a separate, explicit forward recovery without old-SDK execution."""
    from heinzel.modules.system.daemon._package_handover_recovery import (  # noqa: PLC0415 - explicit recovery only
        PackageHandoverRecovery,
    )

    recovery = PackageHandoverRecovery(service, kernel.resolve(DaemonRecoverySelection))
    return DaemonPackageHandoverRecovery(recovery.plan, recovery.resume)


module.service(DaemonPackageHandoverRecovery, _package_recovery_port)


def _interrupted_update_port(service: DaemonService) -> DaemonInterruptedUpdateRecovery:
    """Expose the read-only legacy repair assessment to the dedicated console."""
    from heinzel.modules.system.daemon._interrupted_update_recovery import (  # noqa: PLC0415 - explicit recovery only
        InterruptedUpdateRecovery,
    )

    return DaemonInterruptedUpdateRecovery(InterruptedUpdateRecovery(service).plan)


module.service(DaemonInterruptedUpdateRecovery, _interrupted_update_port)
module.service(DaemonInstallationLifecycle, _installation_lifecycle)

INTERVAL_PATTERN = r"^[1-9][0-9]*m$|^1h$"


def _tick_exit_code(report: TickReport) -> int:
    return 1 if any(run.disposition is Disposition.FAILED for run in report.runs) else 0


# Installing persistence that runs code at every login is a deliberate human act, not something an agent does over
# MCP or a client over REST.
@module.operation(read_only=False, render=render_installed, heads={"cli", "web"})
def install(
    service: DaemonService,
    interval: Annotated[
        str, Field(description="Minutes between ticks, dividing an hour: 1m … 30m, or 1h.", pattern=INTERVAL_PATTERN)
    ] = "5m",
    dry_run: Annotated[bool, Field(description="Only show the unit that would be written.")] = False,
    notifier: Annotated[
        bool, Field(description="Also install the native notifier; otherwise choose it separately.")
    ] = False,
    mode: Annotated[
        Literal["resident", "tick"] | None,
        Field(
            description="resident: one background process runs every task when due; tick: a timer every --interval. "
            "By default the `mode` setting, resident unless changed."
        ),
    ] = None,
) -> Installed:
    """Install and load the background service for scheduled Heinzels; the notifier is a separate choice."""
    return service.install(parse_duration(interval), dry_run=dry_run, notifier=notifier, mode=mode)


@module.operation(read_only=False, heads={"cli", "web"})
def uninstall(service: DaemonService) -> Uninstalled:
    """Unload and remove the daemon's unit; receipts and logs stay."""
    return service.uninstall()


@module.operation(read_only=False, agents="approve")
def restart(service: DaemonService) -> Restarted:
    """Restart the daemon so it runs with the installed hz."""
    return service.restart()


@module.operation
def status(service: DaemonService) -> DaemonStatus:
    """Check-ins need a resumed daemon with 5m ticks and a matching service version.

    For five-minute check-ins, the daemon must be installed and tick every five minutes or faster. If it is absent,
    `hz system daemon install --interval 5m` installs a persistent login service; the schedule stays dormant until
    it is installed and a service-managed tick is observed. If paused, run `hz system daemon resume`. If its service
    tick version is unknown or mismatched, run `hz system daemon restart` and wait until a service-managed tick
    records the installed version; a manual tick cannot establish that proof. Use the install command to correct a
    slower cadence.
    """
    return service.status()


# In the web app's status bar (ADR 0056): persistence changes require explicit confirmation in the app.
module.status(source="status", name="daemon", order=700)(status_item)


@module.operation(render=render_logs)
def logs(
    service: DaemonService,
    lines: Annotated[int, Field(description="How many of the latest lines to show.", ge=1, le=10_000)] = 50,
) -> list[LogLine]:
    """Show the latest lines of the daemon's log."""
    return service.logs(lines)


# Ticks spend money and act with your rights; REST is reachable from a browser, so the CLI (which launchd and systemd
# run) and MCP (an agent you started) get it, REST does not.
@module.operation(
    read_only=False, render=render_tick, exit_code=_tick_exit_code, heads={"cli", "mcp"}, agents="approve"
)
def tick(
    service: DaemonService,
    dry_run: Annotated[bool, Field(description="Only show which jobs are due; run nothing.")] = False,
    job: Annotated[
        str | None, Field(description="Run this job now, as `<module>:<job>` from `hz system daemon jobs`.")
    ] = None,
) -> TickReport:
    """Run the jobs that are due and write a receipt for each; exits with 1 if any job failed."""
    return service.tick(dry_run=dry_run, job=job)


# Started by a manager-bound tick of a new version (ADR 0169): waits for that tick to end, then installs the resident
# unit through the ordinary verified install. The CLI only.
@module.operation(read_only=False, heads={"cli"})
def migrate(
    service: DaemonService,
    after_pid: Annotated[int | None, Field(description="Wait until this process ended first.", ge=1)] = None,
) -> Restarted:
    """Move an unchanged tick install to the resident background service."""
    return service.migrate(after_pid)


# What launchd or systemd runs in resident mode (ADR 0169); a person runs it with --foreground. The CLI only: it
# supervises processes until SIGTERM.
@module.operation(read_only=False, heads={"cli"})
def serve(
    service: DaemonService,
    foreground: Annotated[
        bool, Field(description="Run the background service in this terminal instead of under launchd or systemd.")
    ] = False,
) -> ServeReport:
    """Run the resident background service: start each due task as its own process until stopped."""
    return service.serve(foreground=foreground)


# One run of one job, as the resident service's child (ADR 0169). The CLI only, like the tick.
@module.operation(name="run-job", read_only=False, exit_code=_run_exit_code, heads={"cli"})
def run_job(
    service: DaemonService,
    job: Annotated[str, Field(description="The job, as `<module>:<job>` from `hz system daemon jobs`.")],
    slot: Annotated[
        str | None, Field(description="The schedule slot this run covers, as ISO 8601; none for a resident job.")
    ] = None,
) -> JobRun:
    """Run one job once and write its receipt; what the background service starts for each run.

    Raises:
        HeinzelError: If the slot is not an ISO 8601 time with an offset.
    """
    try:
        moment = datetime.fromisoformat(slot) if slot else None
    except ValueError as exc:
        msg = f"The slot {slot!r} is not an ISO 8601 time."
        raise HeinzelError(msg) from exc
    if moment is not None and moment.tzinfo is None:
        msg = f"The slot {slot!r} needs a time zone offset."
        raise HeinzelError(msg)
    return service.run_job(job, moment)


@module.operation(name="resume-job", read_only=False, agents="approve")
def resume_job(
    service: DaemonService,
    job: Annotated[str, Field(description="The job, as `<module>:<job>` from `hz system daemon jobs`.")],
) -> list[str]:
    """Let a job the background service stopped after repeated failures run again."""
    return service.resume_job(job)


@module.operation(read_only=False, agents="approve")
def pause(service: DaemonService) -> Toggled:
    """Pause the daemon: ticks run no job until resumed."""
    return service.pause()


@module.operation(read_only=False, agents="approve")
def resume(service: DaemonService) -> Toggled:
    """Resume a paused daemon."""
    return service.resume()


@module.operation(render=render_jobs)
def jobs(service: DaemonService) -> list[JobInfo]:
    """List every job with its schedule, next slot and last run."""
    return service.jobs()


@module.health
def health(service: DaemonService) -> list[Check]:
    """Whether the daemon is loaded, ticking and not paused, and which jobs fail."""
    return service.health()


__all__ = [
    "DaemonService",
    "DaemonSettings",
    "DaemonStatus",
    "Installed",
    "JobInfo",
    "LogLine",
    "Receipt",
    "TickReport",
    "Toggled",
    "Uninstalled",
    "module",
]
