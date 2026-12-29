"""The daemon module: run modules' jobs in the background, supervised by launchd or systemd (ADR 0020)."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._for_agents",
    "heinzel.modules.system.daemon._heal_note",
]

import os
import sys
from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, JsonValue
from rich.console import RenderableType

from heinzel import Check, CurrentUser, HeinzelError, JobInactive, Kernel, Module
from heinzel.kernel import (
    DaemonAttestation,
    DaemonInstallationLifecycle,
    DaemonOverview,
    HostServiceManager,
    parse_duration,
)
from heinzel.modules.system.daemon._for_agents import (
    jobs_for_an_agent,
    lines_for_an_agent,
    status_for_an_agent,
    woken_by_a_trigger,
)
from heinzel.modules.system.daemon._heal_note import open_background_settings, with_note
from heinzel.modules.system.daemon._maintenance import SystemHostServiceManager
from heinzel.modules.system.daemon._models import (
    BackgroundSettings,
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
from heinzel.services.ai._who_reads import an_agent_reads
from heinzel.services.core._service_log import service_log
from heinzel.services.install import _bytecode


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
        quarantined=lambda: {job: found.text for job, found in service.quarantined().items()},
        serving=service.serving,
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
        orphaned=lambda: service.orphaned_mutation() is not None,
        working=service.work_left,
    )


module.service(DaemonOverview, DaemonOverviewService)
module.service(DaemonAttestation, _attestation)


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
def status(service: DaemonService, current: CurrentUser, kernel: Kernel) -> DaemonStatus:
    """Check-ins need a resumed daemon with 5m ticks and a matching service version.

    For five-minute check-ins, the daemon must be installed and tick every five minutes or faster. If it is absent,
    `hz system daemon install --interval 5m` installs a persistent login service; the schedule stays dormant until
    it is installed and a service-managed tick is observed. If paused, run `hz system daemon resume`. If its service
    tick version is unknown or mismatched, run `hz system daemon restart` and wait until a service-managed tick
    records the installed version; a manual tick cannot establish that proof. Use the install command to correct a
    slower cadence.
    """
    now = with_note(service.status(polled=True), service.state_dir)  # the status item polls it every few seconds
    return status_for_an_agent(now, woken_by_a_trigger(kernel)) if an_agent_reads(current) else now


# Opens a window on the machine hz runs on, for the person who clicked: the CLI and the web app, not agents.
@module.operation(name="allow-background", read_only=False, heads={"cli", "web"})
def allow_background() -> BackgroundSettings:
    """Open System Settings where you allow Heinzel in the background."""
    return open_background_settings()


# In the web app's status bar (ADR 0056): persistence changes require explicit confirmation in the app.
module.status(source="status", name="daemon", order=700)(status_item)


@module.operation(render=render_logs)
def logs(
    service: DaemonService,
    current: CurrentUser,
    kernel: Kernel,
    lines: Annotated[int, Field(description="How many of the latest lines to show.", ge=1, le=10_000)] = 50,
) -> list[LogLine]:
    """Show the latest lines of the daemon's log."""
    said = service.logs(lines)
    return lines_for_an_agent(said, woken_by_a_trigger(kernel)) if an_agent_reads(current) else said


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


# What launchd or systemd runs in resident mode (ADR 0169); a person runs it with --foreground. The CLI only: it
# supervises processes until SIGTERM.
@module.operation(read_only=False, heads={"cli"})
def serve(
    kernel: Kernel,
    service: DaemonService,
    foreground: Annotated[
        bool, Field(description="Run the background service in this terminal instead of under launchd or systemd.")
    ] = False,
) -> ServeReport:
    """Run the resident background service: start each due task as its own process until stopped."""
    # It outlives a replacement of the tool it runs from: what it compiles was in the way of uv (qqnoi).
    _bytecode.keep_bytecode_in_cache(kernel.settings.cache_dir, sys, os.environ)
    with service_log():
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
    with service_log():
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
    """Pause the daemon: no job starts and no meeting reminder comes until resumed."""
    return service.pause()


@module.operation(read_only=False, agents="approve")
def resume(service: DaemonService) -> Toggled:
    """Resume a paused daemon."""
    return service.resume()


@module.operation(render=render_jobs)
def jobs(service: DaemonService, current: CurrentUser, kernel: Kernel) -> list[JobInfo]:
    """List every job with its schedule, next slot and last run, or why it is quarantined."""
    found = service.jobs()
    return jobs_for_an_agent(found, woken_by_a_trigger(kernel)) if an_agent_reads(current) else found


# Housekeeping is an ordinary job (ADR 0020, decision 10).
@module.job(schedule="41 */3 * * *", name="pack-receipts", timeout="5m")
def pack_receipts(service: DaemonService) -> JsonValue | JobInactive:
    """Pack old job receipts into one file per job and month; none is deleted."""
    return service.pack_receipts()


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
    "Kernel",
    "LogLine",
    "Receipt",
    "TickReport",
    "Toggled",
    "Uninstalled",
    "module",
]
