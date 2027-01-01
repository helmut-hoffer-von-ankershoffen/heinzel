"""Models of the daemon module: settings, receipts and what its operations return."""

import sys
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated, ClassVar, Literal

from pydantic import Field, JsonValue, field_validator
from pydantic_settings import NoDecode

from heinzel import CatchUp, ModuleSettings
from heinzel.spec._model import BaseModel


def unit_dir(platform: str) -> Path:
    """Where launchd (macOS) or systemd (Linux) looks for a user's units."""
    if platform == "darwin":
        return Path("~/Library/LaunchAgents").expanduser()
    return Path("~/.config/systemd/user").expanduser()


class DaemonSettings(ModuleSettings):
    """Settings of the daemon module: the `[system.daemon]` table or `HZ_SYSTEM_DAEMON__*` variables."""

    section_title: ClassVar[str | None] = "Background service"  # the heading in Settings
    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {"load_all_plugins", "load_all_plugins_for", "max_children", "mode", "unit_dir"}
    )

    unit_dir: Path = Field(
        default_factory=lambda: unit_dir(sys.platform),
        title="Service folder",
        description="Where installing the daemon writes its LaunchAgent on macOS, or its systemd user units on Linux.",
        json_schema_extra={"x-expert": True},
    )
    mode: Literal["resident", "tick"] = Field(
        default="resident",
        title="Background service",
        description="resident: one background process runs every task when it is due; tick: a timer "
        "starts a short run every few minutes. Applies when the service is installed, restarted or updated.",
        json_schema_extra={"x-expert": True},
    )
    max_children: int | None = Field(
        default=None,
        ge=1,
        le=64,
        examples=[8],
        title="Parallel tasks",
        description="Leave unset for automatic capacity. Up to four tasks run at once, rising with active listeners "
        "to six listeners and two scheduled tasks. Set a number for a fixed total. Start now can exceed either limit. "
        "Restart the background service to apply changes.",
        json_schema_extra={"x-expert": True},
    )
    load_all_plugins: bool = Field(
        default=False,
        title="Load every plugin for every task",
        description="A scheduled task starts with only its own plugin and loads the others when it asks for them, "
        "which halves its cost. Turn this on if a task fails that way.",
        json_schema_extra={"x-expert": True},
    )
    load_all_plugins_for: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(),
        title="Load every plugin for the tasks of",
        description="Only the tasks of these modules start with every plugin loaded. In the environment, separate "
        "them with commas.",
        json_schema_extra={"x-expert": True, "x-options": {"source": "modules"}},
    )

    @field_validator("load_all_plugins_for", mode="before")
    @classmethod
    def _split_names(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(name.strip() for name in value.split(",") if name.strip())
        return value

    def loads_all(self, job: str) -> bool:
        """Whether the run of `job` starts with every plugin loaded, whatever its plugin declares."""
        return self.load_all_plugins or job.partition(":")[0].partition(".")[0] in self.load_all_plugins_for


class Wake(StrEnum):
    """Why a job ran."""

    SCHEDULE = "schedule"
    MANUAL = "manual"
    RESIDENT = "resident"
    """A run of a resident job, which the resident service starts again whenever it exits (ADR 0169)."""


class Disposition(StrEnum):
    """How a run ended."""

    RENDERED = "rendered"
    SKIPPED = "skipped"
    FAILED = "failed"


class Receipt(BaseModel):
    """The record of one run of a job; hash-chained per job and never edited (ADR 0020)."""

    id: str = Field(description="SHA-256 of the receipt's canonical JSON without the id.")
    prev: str | None = Field(description="Id of the job's previous receipt; None for its first.")
    job: str = Field(description="The job, as `<module>:<job>`.")
    wake: Wake = Field(description="Why it ran: its schedule, or by hand with `tick --job`.")
    disposition: Disposition = Field(description="rendered, skipped or failed.")
    as_of: datetime = Field(description="The schedule slot the run covers; the time of a manual run.")
    idempotency_key: str = Field(description="Key of the run; a slot whose key was rendered never runs again.")
    error: str | None = Field(default=None, description="What went wrong, when failed; why, when skipped.")
    result: JsonValue = Field(default=None, description="What the job returned, as JSON, when rendered.")


class JobRun(BaseModel):
    """What one tick did, or would do, with one job."""

    job: str = Field(description="The job, as `<module>:<job>`.")
    as_of: datetime = Field(description="The schedule slot, or the time of a manual run.")
    wake: Wake = Field(description="Why it ran.")
    disposition: Disposition | None = Field(description="How it ended; None in a dry run.")
    error: str | None = Field(default=None, description="What went wrong, or why it was skipped.")
    receipt: str | None = Field(default=None, description="Id of the receipt written; None in a dry run.")
    timed_out: bool = Field(default=False, description="Whether it failed because it used up its time.")


class TickReport(BaseModel):
    """The outcome of one tick."""

    at: datetime = Field(description="When the tick started.")
    dry_run: bool = Field(description="Whether jobs were only computed, not run.")
    paused: bool = Field(description="Whether the daemon is paused, so nothing ran.")
    locked: bool = Field(description="Whether another tick held the lock, so nothing ran.")
    runs: list[JobRun] = Field(description="The jobs that were due, or asked for, and what became of them.")


class Quarantine(BaseModel):
    """Why the background service no longer runs a job, and what lets it run again."""

    since: datetime | None = Field(description="When the job was stopped; None if that wasn't recorded.")
    reason: str = Field(description="What went wrong in the run that stopped it.")
    lifted_by: str = Field(description="What lets it run again, with the command that does it now.")
    trying: bool = Field(default=False, description="Whether a trial run goes now; it runs again if that works.")
    next_trial: datetime | None = Field(default=None, description="When it is tried next; None if it never is.")
    failed_again: bool = Field(default=False, description="Whether it ran again since and that didn't work either.")

    @property
    def text(self) -> str:
        """Since when and why, and when it is tried again, in one line."""
        since = f" since {self.since:%Y-%m-%d %H:%M}" if self.since else ""
        trial = f"; next trial {self.next_trial:%Y-%m-%d %H:%M}" if self.next_trial else ""
        return f"quarantined{since}: {self.reason}{'; a trial runs now' if self.trying else trial}"


class JobInfo(BaseModel):
    """A job as `hz system daemon jobs` lists it."""

    job: str = Field(description="The job, as `<module>:<job>`; pass it to `tick --job`.")
    summary: str = Field(description="What the job does.")
    schedule: str = Field(description="Its cron expression, in local time.")
    scope: str = Field(description="Who runs it: personal.")
    timeout_seconds: float = Field(description="How long one run may take.")
    retries: int = Field(description="Retries within a tick after a failure.")
    catch_up: CatchUp = Field(description="What happens to missed slots: latest, all or skip.")
    next_run: datetime | None = Field(
        description="The next slot; None if the schedule is invalid or the job is quarantined."
    )
    last_disposition: Disposition | None = Field(description="How its last run ended; None if it never ran.")
    last_as_of: datetime | None = Field(description="The slot or time of its last run.")
    problem: str | None = Field(default=None, description="Why the job can't run, e.g. an invalid schedule.")
    quarantine: Quarantine | None = Field(
        default=None, description="Set while the background service no longer runs the job after repeated failures."
    )
    trigger: str = Field(default="cron", description="What starts it: cron, every (an interval) or resident.")
    every_seconds: float | None = Field(default=None, description="Seconds between its slots, for an interval job.")
    max_parallel: int = Field(default=1, description="How many of its runs the resident service runs at once.")
    passed: datetime | None = Field(
        default=None,
        description="The newest slot that went by without a run, because the job had said that nothing is due yet.",
    )
    tried: datetime | None = Field(
        default=None,
        description="When the background service last started it, or saw it end, even if that run left no receipt.",
    )


class Installed(BaseModel):
    """What `install` wrote, or would write, and how it was loaded."""

    platform: str = Field(description="darwin (launchd) or linux (systemd).")
    executable: Path = Field(description="The stable uv tool shim the unit runs.")
    interval_minutes: int = Field(description="Minutes between ticks.")
    files: dict[Path, str] = Field(description="Unit files and their content.")
    commands: list[list[str]] = Field(description="Commands run to load the unit; none in a dry run.")
    dry_run: bool = Field(description="Whether nothing was written or loaded.")
    hint: str | None = Field(default=None, description="What to do next, if anything.")
    mode: str = Field(default="tick", description="resident (one supervisor) or tick (a timer).")


class Restarted(BaseModel):
    """What `restart` asked the service manager to reload; a later tick reports the code that actually ran."""

    restarted: bool = Field(description="Whether the daemon was reloaded; false if it isn't installed.")
    version: str = Field(description="The hz version in the unit the service manager was asked to load.")
    interval_minutes: int | None = Field(description="Minutes between ticks, as installed; none if not installed.")
    mode: str | None = Field(default=None, description="resident or tick, as installed; none if not installed.")


class Uninstalled(BaseModel):
    """What `uninstall` removed."""

    removed: list[Path] = Field(description="Unit files removed.")
    commands: list[list[str]] = Field(description="Commands run to unload the unit.")


class Supervisor(BaseModel):
    """The resident background service's process, from its heartbeat."""

    pid: int = Field(description="Its process id.")
    since: datetime = Field(description="When it started.")
    version: str = Field(description="The hz version it runs.")
    rss_mb: float | None = Field(default=None, description="Its own resident memory, in MB.")


class TaskInfo(BaseModel):
    """One task of the resident background service, from its heartbeat."""

    id: str = Field(description="The job, as `<module>:<job>`.")
    trigger: str = Field(description="cron, every or resident.")
    next: datetime | None = Field(
        default=None, description="When it is due next, or tried next if it is quarantined; None while it runs."
    )
    running: int = Field(default=0, description="How many of its runs are going.")
    last: datetime | None = Field(default=None, description="When its last run ended.")
    failing: bool = Field(default=False, description="Whether its last run failed or it is quarantined.")
    rss_mb: float | None = Field(default=None, description="Memory of its running children, in MB.")
    quarantined: bool = Field(default=False, description="Stopped after repeated failures; `resume-job` lifts it.")
    overdue: bool = Field(default=False, description="Due for longer than two minutes without running.")
    error: str | None = Field(default=None, description="What went wrong in its last failed run.")
    since: datetime | None = Field(default=None, description="When its oldest running run started.")
    quarantined_since: datetime | None = Field(default=None, description="When it was quarantined, if it is.")
    trial: bool = Field(default=False, description="Whether a trial run of the quarantined job goes now.")
    passed: datetime | None = Field(
        default=None, description="The newest slot that went by without a run, because nothing was due."
    )


class Keeping(BaseModel):
    """Why the background service keeps running: a resident task (e9g0)."""

    label: str = Field(description="What it keeps running for, in plain words.")
    memory_mb: float | None = Field(default=None, description="Memory it uses now, in MB.")
    since: datetime | None = Field(default=None, description="Since when its current run goes.")


class ServeReport(BaseModel):
    """How a run of the resident background service ended."""

    started: datetime = Field(description="When it started.")
    stopped: datetime = Field(description="When it stopped.")
    loops: int = Field(description="How many scheduling loops it ran.")
    killed: list[str] = Field(description="Tasks whose runs were killed at the end of the drain.")


class DaemonStatus(BaseModel):
    """Whether the daemon is installed, loaded and healthy."""

    platform: str = Field(description="The platform's service manager: darwin (launchd) or linux (systemd).")
    installed: bool = Field(description="Whether the unit files exist.")
    owned: bool = Field(
        default=False,
        description="Whether exact selected-profile files, tool and loaded manager identity were verified.",
    )
    loaded: bool = Field(description="Whether launchd or systemd has the unit loaded.")
    paused: bool = Field(description="Whether `hz system daemon pause` holds every job.")
    interval_minutes: int | None = Field(description="Minutes between ticks, as installed.")
    executable: Path | None = Field(description="The shim the unit runs, as installed.")
    last_tick: datetime | None = Field(description="When the last tick ran.")
    last_tick_interval_minutes: int | None = Field(
        default=None,
        description="Interval recorded by that manager-bound tick; none if it was not recorded.",
    )
    jobs: int = Field(description="How many jobs are registered.")
    failing: list[str] = Field(description="Jobs whose last run failed, that can't run or that are quarantined.")
    alarming: list[str] = Field(
        default_factory=list[str],
        description="The failing jobs the doctor and the tray report: a quarantined job, two failed runs in a row, "
        "a failed first run, or one failure older than two of the job's periods; one failure right after a good run "
        "is not yet a problem.",
    )
    version: str | None = Field(
        default=None,
        description="The hz version observed in the last tick whose PID matched the installed service manager; none "
        "when the process manager could not verify the invocation.",
    )
    installed_version: str | None = Field(
        default=None,
        description="The hz version in the last install marker; a successful service-manager command is not proof "
        "that this code ran.",
    )
    installed_at: datetime | None = Field(
        default=None,
        description="When `install` last loaded the unit, from its marker; tells a daemon still waiting for its first "
        "tick from one that stopped ticking.",
    )
    mode: str | None = Field(
        default=None, description="How the service runs: resident (one supervisor) or tick (a timer); None if absent."
    )
    supervisor: Supervisor | None = Field(
        default=None, description="The resident supervisor, while its heartbeat is fresh."
    )
    tasks: list[TaskInfo] = Field(default_factory=list[TaskInfo], description="The resident supervisor's tasks.")
    keeping: list[Keeping] = Field(
        default_factory=list[Keeping], description="Why the service keeps running, per reason."
    )
    overdue: list[str] = Field(default_factory=list, description="Tasks due for over two minutes without running.")
    idle: str | None = Field(
        default=None,
        description="That no job has run for some minutes though some are due, and why; none while they run.",
    )
    idle_fix: str | None = Field(default=None, description="What to do about it: a command, or how long to wait.")
    stalled: bool = Field(
        default=False, description="Whether the loaded service has done nothing for too long: a restart helps."
    )
    version_mismatch: bool = Field(
        default=False,
        description="Whether the install marker or the last observed tick differs from the hz that answers, or "
        "whether the tick and install marker disagree.",
    )
    repaired_at: datetime | None = Field(
        default=None, description="When the background repair (`hz system doctor heal`) last repaired it by itself."
    )
    blocked_page: str | None = Field(
        default=None,
        description="While macOS or the organization blocks Heinzel in the background: the settings page where the "
        "person allows it.",
    )


class BackgroundSettings(BaseModel):
    """What `allow-background` opened."""

    opened: bool = Field(description="Whether System Settings was opened at the page.")
    message: str = Field(description="Where to allow Heinzel in the background.")


class Toggled(BaseModel):
    """The pause flag after `pause` or `resume`."""

    paused: bool = Field(description="Whether ticks are now paused.")


class LogLine(BaseModel):
    """One line of the daemon's JSON-lines log."""

    at: datetime = Field(description="When it was written.")
    level: str = Field(description="INFO, WARNING or ERROR.")
    message: str = Field(description="What happened.")
    tick: str | None = Field(default=None, description="The tick it belongs to.")
    job: str | None = Field(default=None, description="The job it concerns.")
    receipt: str | None = Field(default=None, description="The receipt it wrote.")
