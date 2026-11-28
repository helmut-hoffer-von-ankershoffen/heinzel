"""The resident background service on DaemonService: `serve` supervises, `run-job` is one child's run (ADR 0169).

`serve` runs the scheduler loop. It holds `supervisor.lock` for its whole life, so one supervisor runs per profile,
and `tick.lock` while any child runs, so the quiescence checks of updates and installs (ADR 0116, 0117) still see
work in progress. Started by launchd or systemd it also completes a pending update handover the way a manager-bound
tick did, once per process. SIGTERM drains: no new runs, running children get a minute, then are killed.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._jobs",
    "heinzel.modules.system.daemon._ledger",
    "heinzel.modules.system.daemon._models",
    "heinzel.modules.system.daemon._runtime",
]

import contextlib
import hashlib
import io
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import FrameType
from typing import TYPE_CHECKING, cast

from pydantic import TypeAdapter

from heinzel import HeinzelError, JobInactive, __version__
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon._jobs import Due, Job
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.daemon._models import (
    Disposition,
    JobRun,
    Keeping,
    Restarted,
    ServeReport,
    Supervisor,
    TaskInfo,
    Wake,
)
from heinzel.modules.system.daemon._runtime import TickLog, acquire, describe, lock, release, write_private
from heinzel.modules.system.daemon._scheduler import (
    DRAIN_SECONDS,
    EXIT_INACTIVE,
    OVERDUE,
    ProcessSpawner,
    Scheduler,
    Spawner,
    Task,
)

if TYPE_CHECKING:
    from datetime import tzinfo
    from pathlib import Path

    from heinzel import Kernel
    from heinzel.modules.system.daemon._models import DaemonSettings

logger = logging.getLogger(__name__)
RESIDENT_INTERVAL_MINUTES = 1
"""The cadence a resident install records: its loop runs at least every 30 s, so jobs' `max_tick_interval` holds."""
SUPERVISOR_LOCK = "supervisor.lock"
MIGRATION = "migration.json"
RESUME_REQUESTS = "resume-requests.json"
KEEPING_LABELS = {"org:calendar-reminders": "Calendar reminders"}
"""Plain words for why the service keeps running, by resident task (e9g0); others show their id."""


class ResidentService:
    """`serve`, `run-job` and `resume-job` of DaemonService; their state lives on the service."""

    if TYPE_CHECKING:
        _clock: Callable[[], datetime]
        _kernel: Kernel
        _zone: tzinfo
        _daemon: DaemonSettings
        state_dir: Path
        receipts_dir: Path
        log_path: Path

        @property
        def paused(self) -> bool: ...
        def _jobs(self) -> list[Job]: ...
        def _current_id(self, job: str, jobs: list[Job]) -> str: ...
        def _handle(self, ledger: Ledger, job: Job, due: Due, log: TickLog) -> JobRun: ...
        def _service_manager_pid(self) -> int | None: ...
        def _clear_after_recovery_locked(self) -> bool: ...
        def _begin_handover_observation(self) -> tuple[str, str, dict[str, int]] | None: ...
        def _settle_handover_locked(self, observed: tuple[str, str, dict[str, int]] | None, now: datetime) -> None: ...
        def _handover_pending(self) -> bool: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def _mode(self) -> str: ...
        def _wanted_mode(self) -> str: ...
        def _handover_marker_valid(self, recorded: dict[str, str | int]) -> bool: ...
        def _shim(self, *, dry_run: bool) -> Path: ...
        def owned_unit_state(self, binary: Path, *, allow_absent: bool = False) -> bool: ...
        def restart(self) -> Restarted: ...

        _platform: str

    # One child's run --------------------------------------------------------------------------------------------------

    def run_job(self, job: str, slot: datetime | None = None) -> JobRun:
        """Run one job once, as the resident service's child does, and write its receipt.

        A scheduled run (`slot` given) writes a receipt under the job's own lock, so parallel runs of one job keep
        one chain. A resident job runs until it returns and writes none.

        Raises:
            HeinzelError: If `job` names no registered job, or a resident job is given a slot.
        """
        jobs = self._jobs()
        job = self._current_id(job, jobs)
        found = next((item for item in jobs if item.id == job), None)
        if found is None:
            msg = f"No job {job!r}; `hz system daemon jobs` lists them."
            raise HeinzelError(msg)
        now = self._clock()
        if found.let.resident:
            if slot is not None:
                msg = f"{job} is resident: it has no slots."
                raise HeinzelError(msg)
            return self._run_resident(found, now)
        if slot is None:
            msg = f"{job} runs at slots; pass --slot, or run it now with `hz system daemon tick --job {job}`."
            raise HeinzelError(msg)

        log = TickLog(self.log_path, f"{now:%Y%m%dT%H%M%S}-{os.getpid()}", self._clock)
        name = hashlib.sha256(job.encode()).hexdigest()[:24]
        handle = acquire(self.state_dir / "job-locks" / f"{name}.lock", wait=True)
        try:
            return self._handle(Ledger(self.receipts_dir), found, Due(slot, Wake.SCHEDULE), log)
        finally:
            if handle is not None:
                release(handle)
            log.close()

    def _run_resident(self, job: Job, now: datetime) -> JobRun:
        try:
            value = self._kernel.call(job.let.func)
        except Exception as exc:  # noqa: BLE001 - a resident job's failure is recorded and logged, never raised
            error = describe(exc)
            log_event(logger, "daemon.resident.failed", level=logging.ERROR, exc_info=True, job=job.id)
            return JobRun(job=job.id, as_of=now, wake=Wake.RESIDENT, disposition=Disposition.FAILED, error=error)
        if isinstance(value, JobInactive):
            return JobRun(
                job=job.id, as_of=now, wake=Wake.RESIDENT, disposition=Disposition.SKIPPED, error=value.reason
            )
        return JobRun(job=job.id, as_of=now, wake=Wake.RESIDENT, disposition=Disposition.RENDERED)

    def resume_job(self, job: str) -> list[str]:
        """Ask the resident service to lift a job's quarantine and backoff; return the pending requests.

        Raises:
            HeinzelError: If `job` names no registered job.
        """
        jobs = self._jobs()
        job = self._current_id(job, jobs)
        if not any(item.id == job for item in jobs):
            msg = f"No job {job!r}; `hz system daemon jobs` lists them."
            raise HeinzelError(msg)
        with lock(self.state_dir / "resume.lock"):
            pending = sorted({*self._resume_requests(), job})
            write_private(self.state_dir / RESUME_REQUESTS, json.dumps(pending) + "\n")
        return pending

    def _resume_requests(self) -> list[str]:
        try:
            data = json.loads((self.state_dir / RESUME_REQUESTS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [item for item in cast("list[object]", data) if isinstance(item, str)] if isinstance(data, list) else []

    def _consume_resume_requests(self, scheduler: Scheduler) -> None:
        if not (self.state_dir / RESUME_REQUESTS).exists():
            return
        with lock(self.state_dir / "resume.lock") as acquired:
            if not acquired:
                return
            for job in self._resume_requests():
                scheduler.resume(job)
            (self.state_dir / RESUME_REQUESTS).unlink(missing_ok=True)

    # Migration from the tick (ADR 0169) ------------------------------------------------------------------------------

    def task_running(self, task: str) -> bool:
        """Whether a live resident supervisor runs `task` now, from its heartbeat."""
        view = resident_view(self._read_state("heartbeat.json"), self._clock())
        return view.supervisor is not None and any(item.id == task and item.running for item in view.tasks)

    def migration_due(self) -> bool:
        """Whether this tick install should move to the resident service, once per version.

        Only a 0.9.58-or-older install (no recorded mode) with the resident setting, whose unit and record are
        exactly what this version renders for its profile, after this version's update handover completed. A changed
        unit is never replaced; status shows it as not owned.
        """
        marker = self._read_state("install.json")
        if (
            self._daemon.mode != "resident"
            or "mode" in marker
            or marker.get("version") != __version__
            or self.paused
            or self._handover_pending()
            or not self._handover_marker_valid(marker)
            or self._read_state(MIGRATION).get("version") == __version__
        ):
            return False
        try:
            return self.owned_unit_state(self._shim(dry_run=False).parent)
        except (OSError, HeinzelError):
            return False

    def _request_migration(self, log: TickLog, *, scheduled: bool) -> None:
        """From a scheduled manager-bound tick: start the detached migration that waits for this tick to end."""
        try:
            if not scheduled or not self.migration_due():
                return
            write_private(
                self.state_dir / MIGRATION,
                json.dumps({"version": __version__, "requested_at": self._clock().isoformat()}) + "\n",
            )
            argv = [sys.executable, "-m", "heinzel", "system", "daemon", "migrate", "--after-pid", str(os.getpid())]
            self._detach(argv)
            log.write(logging.INFO, "moving to the resident background service after this tick")
        except Exception as exc:  # noqa: BLE001 - a migration never fails a tick; the next version tries again
            log.write(logging.WARNING, f"could not start the move to the resident service: {describe(exc)}")

    def _detach(self, argv: list[str]) -> None:
        """Start `argv` so that it outlives this tick: its own session on macOS, a transient user unit on Linux.

        launchd kills only the job's process group when the tick ends; systemd kills its whole cgroup, so there the
        migration runs as its own unit with the tick's profile.
        """
        if self._platform == "linux":
            keep = {key: value for key, value in os.environ.items() if key.startswith("HZ_") or key in {"HOME", "PATH"}}
            argv = [
                "/usr/bin/systemd-run",
                "--user",
                "--collect",
                "--quiet",
                f"--unit=hz-daemon-migrate-{os.getpid()}",
                *(f"--setenv={key}={value}" for key, value in sorted(keep.items())),
                *argv,
            ]
        subprocess.Popen(  # noqa: S603 - this interpreter's hz with fixed arguments, no shell
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )

    def migrate(
        self, after_pid: int | None = None, *, wait_seconds: float = 600, sleep: Callable[[float], None] = time.sleep
    ) -> Restarted:
        """Wait for `after_pid` to end, then restart into the wanted mode through the verified install.

        Raises:
            HeinzelError: If the process does not end in time, or the install refuses.
        """
        deadline = time.monotonic() + wait_seconds
        while after_pid is not None and _alive(after_pid):
            if time.monotonic() > deadline:
                msg = f"Process {after_pid} did not end; the background service was not moved."
                raise HeinzelError(msg)
            sleep(1)
        if self._mode() == self._wanted_mode():
            return Restarted(restarted=False, version=__version__, interval_minutes=None, mode=self._mode())
        return self.restart()

    # The supervisor ---------------------------------------------------------------------------------------------------

    def tasks(self) -> list[Task]:
        """Every job as a scheduler task; a cron job with an invalid schedule is left out (`jobs` says why)."""
        from heinzel.modules.system.daemon import _schedule as schedule  # noqa: PLC0415 - small, avoids a cycle

        result: list[Task] = []
        for job in self._jobs():
            let = job.let
            if let.trigger == "cron" and schedule.problem(let.schedule):
                continue
            result.append(
                Task(
                    id=job.id,
                    trigger=let.trigger,
                    schedule=let.schedule,
                    every=let.every,
                    max_parallel=let.max_parallel,
                    overlap=let.overlap,
                    timeout=let.timeout,
                    catch_up=let.catch_up,
                )
            )
        return result

    def serve(  # noqa: PLR0913 - the seams tests replace, all by keyword
        self,
        *,
        foreground: bool = False,
        spawner: Spawner | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] | None = None,
        loops: int | None = None,
        drain_seconds: float = DRAIN_SECONDS,
    ) -> ServeReport:
        """Run the resident scheduler until SIGTERM (or `loops`), then drain.

        Raises:
            HeinzelError: If another supervisor runs for this profile, or a person starts it without `--foreground`.
        """
        started = self._clock()
        mine = acquire(self.state_dir / SUPERVISOR_LOCK)
        if mine is None:
            msg = "The background service already runs for this profile; `hz system daemon status` shows it."
            raise HeinzelError(msg)
        try:
            manager_bound = self._service_manager_pid() == os.getpid()
            if not foreground and not manager_bound:
                msg = (
                    "`hz system daemon serve` is what launchd or systemd starts. "
                    "To run the background service in this terminal, add --foreground."
                )
                raise HeinzelError(msg)
            return self._supervise(started, manager_bound, spawner, monotonic, sleep, loops, drain_seconds)
        finally:
            release(mine)

    def _supervise(  # noqa: PLR0913, PLR0917 - serve's resolved arguments
        self,
        started: datetime,
        manager_bound: bool,
        spawner: Spawner | None,
        monotonic: Callable[[], float],
        sleep: Callable[[float], None] | None,
        loops: int | None,
        drain_seconds: float,
    ) -> ServeReport:
        stop = threading.Event()
        held: list[io.TextIOWrapper] = []

        def free() -> None:
            while held:
                release(held.pop())

        scheduler = self._new_scheduler(spawner or self._spawner(), monotonic, held, free)
        wait = sleep or stop.wait

        def drain() -> None:
            scheduler.request_drain()
            stop.set()

        restore = _on_signals(drain)
        attested = not manager_bound
        count = 0
        try:
            while not stop.is_set() and (loops is None or count < loops):
                attested = attested or self._attest_start()
                delay = self._loop_once(scheduler, started, manager_bound=manager_bound)
                count += 1
                if loops is None or count < loops:
                    wait(delay)
        finally:
            killed = scheduler.drain(sleep=time.sleep if sleep is None else sleep, seconds=drain_seconds)
            free()
            restore()
            self._write_heartbeat(scheduler, started, manager_bound=manager_bound, stopped=True)
        return ServeReport(started=started, stopped=self._clock(), loops=count, killed=killed)

    def _new_scheduler(
        self,
        spawner: Spawner,
        monotonic: Callable[[], float],
        held: list[io.TextIOWrapper],
        free: Callable[[], None],
    ) -> Scheduler:
        """The scheduler over every task; children start only while `tick.lock` can be held (kept in `held`)."""
        ledger = Ledger(self.receipts_dir)

        def seed(task: str) -> datetime | None:
            try:
                last = ledger.last(task, Wake.SCHEDULE)
            except HeinzelError:
                return None
            return last.as_of if last is not None else None

        def admit() -> bool:
            with lock(self.state_dir / "lifecycle.lock") as lifecycle:
                if not lifecycle or self._handover_pending():
                    return False
                handle = acquire(self.state_dir / "tick.lock")
                if handle is None:
                    return False
                held.append(handle)
                return True

        def admit_resident() -> bool:
            with lock(self.state_dir / "lifecycle.lock") as lifecycle:
                return lifecycle and not self._handover_pending()

        return Scheduler(
            admit_resident=admit_resident,
            tasks=self.tasks(),
            spawner=spawner,
            clock=self._clock,
            monotonic=monotonic,
            zone=self._zone,
            version=__version__,
            state_path=self.state_dir / "scheduler.json",
            max_children=self._daemon.max_children,
            seed=seed,
            admit=admit,
            release=free,
        )

    def _loop_once(self, scheduler: Scheduler, started: datetime, *, manager_bound: bool) -> float:
        scheduler.paused = self.paused
        self._consume_resume_requests(scheduler)
        delay = scheduler.step()
        self._write_heartbeat(scheduler, started, manager_bound=manager_bound)
        return delay

    def _spawner(self) -> Spawner:
        """Children run this interpreter's hz, the same code as the supervisor, with its environment."""
        return ProcessSpawner(
            command=(sys.executable, "-m", "heinzel"), stderr=self.log_path.parent / "children.err.log"
        )

    def _attest_start(self) -> bool:
        """Complete a pending handover as a manager-bound tick did; False while a lifecycle writer is busy."""
        now = self._clock()
        with lock(self.state_dir / "lifecycle.lock") as lifecycle:
            if not lifecycle or not self._clear_after_recovery_locked():
                return False
            with lock(self.state_dir / "tick.lock") as tick:
                if not tick:
                    return False
                self._settle_handover_locked(self._begin_handover_observation(), now)
        return True

    def _write_heartbeat(
        self, scheduler: Scheduler, started: datetime, *, manager_bound: bool, stopped: bool = False
    ) -> None:
        now = self._clock()
        tasks = [task.dump() for task in scheduler.snapshot()]
        heartbeat: dict[str, object] = {
            "last_tick": now.isoformat(),
            "completed_at": now.isoformat(),
            "source": "scheduled" if manager_bound else "manual",
            "outcome": "failed" if any(task["failing"] for task in tasks) else "completed",
            "mode": "resident",
            "supervisor": {"pid": os.getpid(), "since": started.isoformat(), "version": __version__, "rss_mb": _rss()},
            "tasks": tasks,
            "wakes": scheduler.wakes,
        }
        if stopped:
            heartbeat["stopped_at"] = now.isoformat()
        if manager_bound:
            heartbeat["version"] = __version__
            interval = self._read_state("install.json").get("interval_minutes")
            if type(interval) is int and interval > 0:
                heartbeat["interval_minutes"] = interval
        write_private(self.state_dir / "heartbeat.json", json.dumps(heartbeat, indent=2) + "\n")


@dataclass(frozen=True, slots=True)
class ResidentView:
    """What the resident supervisor's heartbeat says, for `status`."""

    supervisor: Supervisor | None = None
    tasks: list[TaskInfo] = field(default_factory=lambda: cast("list[TaskInfo]", []))
    keeping: list[Keeping] = field(default_factory=lambda: cast("list[Keeping]", []))
    overdue: list[str] = field(default_factory=list[str])


def resident_view(heartbeat: Mapping[str, object], now: datetime) -> ResidentView:
    """Read the supervisor, its tasks, why it keeps running and what is overdue from a resident heartbeat.

    A heartbeat older than two minutes, or one the supervisor wrote as it stopped, shows no supervisor; its resident
    tasks then count as overdue, since nothing runs them.
    """
    if heartbeat.get("mode") != "resident":
        return ResidentView()
    try:
        tasks = TypeAdapter(list[TaskInfo]).validate_python(heartbeat.get("tasks", []))
        last = datetime.fromisoformat(str(heartbeat.get("last_tick")))
        supervisor = TypeAdapter(Supervisor).validate_python(heartbeat.get("supervisor"))
    except (ValueError, TypeError):
        return ResidentView()
    alive = "stopped_at" not in heartbeat and timedelta(0) <= now - last <= OVERDUE
    keeping = [
        Keeping(label=KEEPING_LABELS.get(task.id, task.id), memory_mb=task.rss_mb, since=task.since)
        for task in tasks
        if alive and task.trigger == "resident" and task.running
    ]
    overdue = [task.id for task in tasks if task.overdue or (not alive and task.trigger == "resident")]
    return ResidentView(supervisor if alive else None, tasks, keeping, overdue)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _rss() -> float | None:
    import psutil  # noqa: PLC0415 - only the supervisor measures itself

    try:
        return round(psutil.Process().memory_info().rss / 1_000_000, 1)
    except psutil.Error:
        return None


def _on_signals(drain: Callable[[], None]) -> Callable[[], None]:
    """SIGTERM and SIGINT drain the supervisor; returns what puts the old handlers back. Main thread only."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None

    def handler(_signum: int, _frame: FrameType | None) -> None:
        drain()

    previous = {sig: signal.signal(sig, handler) for sig in (signal.SIGTERM, signal.SIGINT)}

    def restore() -> None:
        for sig, old in previous.items():
            with contextlib.suppress(ValueError, TypeError):
                signal.signal(sig, old)

    return restore


def exit_code(run: JobRun) -> int:
    """A child's exit code: 1 failed, EXIT_INACTIVE for a resident job with nothing to do, else 0."""
    if run.disposition is Disposition.FAILED:
        return 1
    return EXIT_INACTIVE if run.wake is Wake.RESIDENT and run.disposition is Disposition.SKIPPED else 0
