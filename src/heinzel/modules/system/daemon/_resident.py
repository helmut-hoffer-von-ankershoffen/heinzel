"""The resident background service on DaemonService: `serve` supervises, `run-job` is one child's run (ADR 0169).

`serve` runs the scheduler loop. It holds `supervisor.lock` for its whole life, so one supervisor runs per profile,
and `tick.lock` while any child runs, so the quiescence checks of updates and installs (ADR 0116, 0117) still see
work in progress. Started by launchd or systemd it also completes a pending update handover the way a manager-bound
tick did, once per process. SIGTERM drains: no new runs, running children get a minute, then are killed.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
    "heinzel.modules.system.daemon._children",
    "heinzel.modules.system.daemon._jobs",
    "heinzel.modules.system.daemon._ledger",
    "heinzel.modules.system.daemon._models",
    "heinzel.modules.system.daemon._owed_proof",
    "heinzel.modules.system.daemon._runtime",
    "heinzel.modules.system.daemon._wakeups",
]

import contextlib
import hashlib
import io
import json
import logging
import os
import secrets
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from functools import cached_property, partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

from pydantic import TypeAdapter

from heinzel import HeinzelError, JobInactive, JobLet, NothingDue, __version__
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon import _nothing_due, _reads_packs, _run_receipts
from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.modules.system.daemon._job_list import JobList
from heinzel.modules.system.daemon._jobs import Due, Job
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.daemon._models import (
    Disposition,
    JobRun,
    Keeping,
    Quarantine,
    Restarted,
    ServeReport,
    Supervisor,
    TaskInfo,
    Wake,
)
from heinzel.modules.system.daemon._owed_proof import OwedProof
from heinzel.modules.system.daemon._runtime import TickLog, acquire, describe, held, lock, release, write_private
from heinzel.modules.system.daemon._scheduler import (
    DRAIN_SECONDS,
    EXIT_INACTIVE,
    EXIT_TIMED_OUT,
    OVERDUE,
    Scheduler,
    Spawner,
)
from heinzel.modules.system.daemon._task_state import Task
from heinzel.modules.system.daemon._wakeups import Wakeups
from heinzel.services.core import _activity_recorder as activity
from heinzel.services.core import _start_now
from heinzel.services.core._activity import sampling
from heinzel.services.core._config import config_file_stamp
from heinzel.services.core._durable_state import StateUnreadableError, load, refused_once
from heinzel.services.core._error_kind import broke
from heinzel.services.core._job_start import JobStart, job_starts, loaded_lets
from heinzel.services.core._service_mark import ServiceMark
from heinzel.services.install import _replaced_files, _start_check

if TYPE_CHECKING:
    from datetime import tzinfo

    from pydantic import JsonValue

    from heinzel import Kernel
    from heinzel.modules.system.daemon._models import DaemonSettings, JobInfo

logger = logging.getLogger(__name__)
RESIDENT_INTERVAL_MINUTES = 1
"""The cadence a resident install records: its loop runs at least every 30 s, so jobs' `max_tick_interval` holds."""
SUPERVISOR_LOCK = "supervisor.lock"
RESUME_REQUESTS = "resume-requests.json"
KEEPING_LABELS = {"org:calendar-reminders": "Calendar reminders"}
"""Plain words for why the service keeps running, by resident task (e9g0); others show their id."""
PROOF_LOOK = 1.0
"""Seconds between two looks whether the proof of a new version's start is done (`StartProof`)."""


TRIED = "It is tried at its next time, at most once an hour, and runs again when that finishes in time"
NEEDS_ANOTHER_VERSION = "It runs again with another version of hz or of its plugin"
"""What lifts a quarantine for running too long (another version does too), and any other."""


def _parse_requests(text: str) -> list[str]:
    data: object = json.loads(text)
    if not isinstance(data, list):
        msg = "not a list"
        raise ValueError(msg)  # noqa: TRY004 - read as damage by `load`
    return [item for item in cast("list[object]", data) if isinstance(item, str)]


class ResidentService:
    """`serve`, `run-job` and `resume-job` of DaemonService; their state lives on the service."""

    _starting_alone: Sequence[str] = ()
    _proof: "StartProof | None" = None
    """What this version's start still owes; the other question, whether a newer hz starts, is `_new_hz`'s."""
    _owed: OwedProof | None = None
    _finishing: bool = False
    """Whether the jobs wait for a change that ended half way (`_owed`)."""
    _mark: ServiceMark | None = None
    """What this service hands its children, so that they know who started them."""
    _list: JobList | None = None
    _outdated = False
    """Whether such a change ended with another hz than this process started from."""

    if TYPE_CHECKING:
        _clock: Callable[[], datetime]
        _kernel: Kernel
        _zone: tzinfo
        _daemon: DaemonSettings
        state_dir: Path
        receipts_dir: Path
        log_path: Path
        compile_error: str | None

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
        def change_left(self) -> bool: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def _mode(self) -> str: ...
        def _unit_paths(self) -> list[Path]: ...
        def _wanted_mode(self) -> str: ...
        def _handover_marker_valid(self, recorded: dict[str, str | int], *, polled: bool = False) -> bool: ...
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
        listening, started = _nothing_due.told_to(), _run_receipts.service_start()
        said: list[NothingDue] = []
        receipts = _run_receipts.RunReceipts(self.receipts_dir, self.state_dir / _run_receipts.FILE, started)
        run = self._run_job(job, slot, receipts, said.append)
        if listening is not None and said and run.disposition is not Disposition.FAILED:
            _nothing_due.tell(listening, run.job, said[-1], self._clock())
        return run

    def _checked_ledger(self) -> Ledger:
        """All receipts for the doctor; a job it finds broken doesn't run from now on (`_run_receipts`)."""
        ledger = Ledger(self.receipts_dir)
        _run_receipts.RunReceipts(self.receipts_dir, self.state_dir / _run_receipts.FILE).found_broken(ledger.broken())
        return ledger

    def pack_receipts(self) -> "JsonValue | JobInactive":
        """Pack some of the old receipts (`_packing`): never while the background service starts or an older hz is left.

        Raises:
            HeinzelError: If the disk refuses; every receipt is still there.
        """
        from heinzel.modules.system.daemon import _packing  # noqa: PLC0415 - one job among many needs it

        now, heartbeat = self._clock(), self._read_state("heartbeat.json")
        service = resident_view(heartbeat, now).supervisor
        # Its lock says exactly whether one is there: a sign of life can be late, or from before the clock went back.
        running = service is not None or held(self.state_dir / SUPERVISOR_LOCK)
        if running and (
            "stopped_at" in heartbeat or _reads_packs.version_in(heartbeat) is None
        ):  # nothing of its own yet
            return JobInactive(reason="The background service hasn't said yet which hz it runs.")
        if service is not None and timedelta(0) <= now - service.since < _packing.AFTER_START:
            return JobInactive(reason="The background service has just started.")
        if why := _packing.older_hz(self.receipts_dir, self.state_dir, heartbeat, now, running=running):
            return JobInactive(reason=why)
        receipts = _run_receipts.RunReceipts(self.receipts_dir, self.state_dir / _run_receipts.FILE)
        if packed := _packing.pack_some(receipts, now):
            return {"packed": packed}
        return JobInactive(reason="Few receipts are old enough to be packed.")

    def _run_job(
        self,
        job: str,
        slot: datetime | None,
        receipts: Ledger,
        nothing_due: Callable[[NothingDue], None],
    ) -> JobRun:
        found = self._declared(job)
        if found is None:
            jobs = self._jobs()
            job = self._current_id(job, jobs)
            found = next((item for item in jobs if item.id == job), None)
        if found is None:
            msg = f"No job {job!r}; `hz system daemon jobs` lists them."
            raise HeinzelError(msg)
        now, found = self._clock(), replace(found, nothing_due=nothing_due)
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
            return self._handle(receipts, found, Due(slot, Wake.SCHEDULE), log)
        finally:
            if handle is not None:
                release(handle)
            log.close()

    def _declared(self, job: str) -> Job | None:
        """The job a loaded module declares under exactly this id, which no other plugin can change; None to ask all."""
        lets = loaded_lets(self._kernel, JobLet)
        let = next((let for record, let in lets if f"{record.qualname}:{let.name}" == job), None)
        return Job(id=job, let=let) if let is not None and self._kernel.available(let.func) else None

    def _run_resident(self, job: Job, now: datetime) -> JobRun:
        try:
            value = job.run(self._kernel.call)
        except Exception as exc:  # noqa: BLE001 - a resident job's failure is recorded and logged, never raised
            error = describe(exc)
            log_event(logger, "daemon.resident.failed", level=logging.ERROR, job=job.id, error=broke(exc))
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
        return self._nudged(pending)

    def _resume_requests(self) -> list[str]:
        """The jobs waiting to be resumed; a file that can't be read refuses (`StateUnreadableError`), never "none"."""
        return load(self.state_dir / RESUME_REQUESTS, "The list of jobs to resume", _parse_requests, list)

    def _consume_resume_requests(self, scheduler: Scheduler) -> None:
        if not (self.state_dir / RESUME_REQUESTS).exists():
            return
        with lock(self.state_dir / "resume.lock") as acquired:
            if not acquired:
                return
            try:
                pending = self._resume_requests()
            except StateUnreadableError as refused:  # keep the file; the next loop looks again, said once
                refused_once(refused, self.state_dir / RESUME_REQUESTS)
                return
            for job in pending:
                scheduler.resume(job)
            (self.state_dir / RESUME_REQUESTS).unlink(missing_ok=True)

    def _take_asked(self, scheduler: Scheduler) -> None:
        """Hand over the jobs that somebody asked for; during a pause they wait for its end."""
        if not scheduler.paused:
            known = {task.id for task in scheduler.tasks if task.trigger != "resident"}
            scheduler.wanted.update(known.intersection(_start_now.take(self.state_dir)))

    def task_running(self, task: str) -> bool:
        """Whether a live resident supervisor runs `task` now, from its heartbeat."""
        view = resident_view(self._read_state("heartbeat.json"), self._clock())
        return view.supervisor is not None and any(item.id == task and item.running for item in view.tasks)

    def serving(self) -> bool:
        """Whether a live supervisor starts jobs now, from its heartbeat: installed at login, or run in a terminal."""
        return (
            not self.paused and resident_view(self._read_state("heartbeat.json"), self._clock()).supervisor is not None
        )

    def quarantined(self, heartbeat: Mapping[str, object] | None = None) -> dict[str, Quarantine]:
        """The jobs the resident service no longer runs after repeated failures, from its heartbeat.

        The receipts can't tell: a run that was killed writes none. Without an installed or running service nothing
        is quarantined, as in `status`, which passes the `heartbeat` it read.
        """
        view = resident_view(self._read_state("heartbeat.json") if heartbeat is None else heartbeat, self._clock())
        stopped = [task for task in view.tasks if task.quarantined]
        if not stopped or (view.supervisor is None and not all(path.exists() for path in self._unit_paths())):
            return {}
        return {
            task.id: Quarantine(
                since=since.astimezone(self._zone) if (since := task.quarantined_since or task.last) else None,
                reason=task.error or "it failed repeatedly",
                lifted_by=f"{f'{TRIED}. {NEEDS_ANOTHER_VERSION}' if task.trial or task.next else NEEDS_ANOTHER_VERSION}"
                f", or now with `hz system daemon resume-job {task.id}`",
                trying=task.trial,
                next_trial=task.next.astimezone(self._zone) if task.next else None,
                failed_again=bool(task.last and task.quarantined_since and task.last > task.quarantined_since),
            )
            for task in stopped
        }

    def with_passed(self, jobs: "list[JobInfo]", heartbeat: Mapping[str, object] | None = None) -> "list[JobInfo]":
        """`jobs` with what only the service's heartbeat knows of each.

        That is the newest slot that went by because nothing was due, and when the service last started it at all.
        """
        view = resident_view(self._read_state("heartbeat.json") if heartbeat is None else heartbeat, self._clock())
        known: dict[str, dict[str, datetime]] = {}
        for task in view.tasks:
            tried = max((at for at in (task.last, task.since) if at is not None), default=None)
            seen = {"passed": task.passed, "tried": tried}
            known[task.id] = {name: at.astimezone(self._zone) for name, at in seen.items() if at is not None}
        return [job.model_copy(update=known[job.job]) if known.get(job.job) else job for job in jobs]

    # The supervisor ---------------------------------------------------------------------------------------------------

    def tasks(self) -> list[Task]:
        """Every job as a scheduler task; a cron job with an invalid schedule is left out (`jobs` says why)."""
        from heinzel.modules.system.daemon import _schedule as schedule  # noqa: PLC0415 - small, avoids a cycle

        result: list[Task] = []
        plugins = {
            record.qualname: f"{record.origin.distribution} {record.origin.version}"
            for record in self._kernel.modules
            if not record.origin.builtin
        }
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
                    release=plugins.get(job.id.rpartition(":")[0], ""),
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
            self._mark = ServiceMark(self.state_dir)
            # The supervisor is long-lived: it shows where its CPU time goes, unless that is switched off (ADR 0184).
            with sampling("daemon", self.state_dir.parent, enabled=self._kernel.settings.activity_sampling):
                return self._supervise(started, manager_bound, spawner, monotonic, sleep, loops, drain_seconds)
        finally:
            if self._mark is not None:
                self._mark.close()
            release(mine)

    def _look_who_was_here(self) -> None:
        """Before the own sign of life takes the place of the last one: was it an hz that reads no packs?"""
        _reads_packs.on_start(self.state_dir, self._read_state("heartbeat.json"))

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
        self._look_who_was_here()
        stop = threading.Event()
        held: list[io.TextIOWrapper] = []

        def free() -> None:
            while held:
                release(held.pop())

        self._list = JobList(self.state_dir, self._clock())
        scheduler = self._new_scheduler(spawner or self._spawner(), monotonic, held, free)

        def drain() -> None:
            scheduler.request_drain()
            stop.set()

        self._proof = StartProof(self, held) if manager_bound else None
        self._owed = OwedProof(self._kernel, self.state_dir.parent, self._clock, self.change_left, starts=manager_bound)
        count = 0
        with Wakeups(drain) as wakeups:
            try:
                while not stop.is_set() and (loops is None or count < loops):
                    delay = self._loop_once(scheduler, started, manager_bound=manager_bound)
                    count += 1
                    if loops is not None and count >= loops:
                        break
                    if sleep is not None:
                        sleep(delay)
                    else:
                        self._wait(wakeups, scheduler, delay, stop)
            finally:
                killed = scheduler.drain(sleep=time.sleep if sleep is None else sleep, seconds=drain_seconds)
                free()
                self._owed.finish()
                self._write_heartbeat(scheduler, started, manager_bound=manager_bound, stopped=True)
        return ServeReport(started=started, stopped=self._clock(), loops=count, killed=killed)

    def _wait(self, wakeups: Wakeups, scheduler: Scheduler, delay: float, stop: threading.Event) -> None:
        """Sleep until the next loop is due or somebody asks for something."""
        left = self._asked(scheduler)  # the loop could not take it now, e.g. behind a lock: again in a second

        def ready() -> bool:
            return stop.is_set() or scheduler.wants_step() or (not left and self._asked(scheduler))

        wakeups.wait(min(delay, 1.0) if left else delay, ready, poll=scheduler.watching())

    def _asked(self, scheduler: Scheduler) -> bool:
        """Whether a pause, a resume, a `resume-job` or a job somebody asked for waits for the next loop."""
        if (paused := self.paused) != scheduler.paused or (self.state_dir / RESUME_REQUESTS).exists():
            return True
        return not paused and bool(_start_now.asked(self.state_dir))

    def _nudged[T](self, answer: T) -> T:
        """Wake the running supervisor, so what was just asked for holds at once; returns `answer`.

        SIGCHLD is ignored by default, so a supervisor of an older version, or a process that has its id now, stays
        as it is.
        """
        supervisor = resident_view(self._read_state("heartbeat.json"), self._clock()).supervisor
        if supervisor is not None and supervisor.pid > 1:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(supervisor.pid, signal.SIGCHLD)
        return answer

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
            max_children=self._daemon.max_children if "max_children" in self._daemon.model_fields_set else None,
            seed=seed,
            admit=admit,
            release=free,
            common=self._common,
            roots=self._own_folders(),
        )

    def _common(self) -> object:
        """The state of what every job may read: the settings files and which plugins are installed."""
        receipt = Path(sys.prefix) / "uv-receipt.toml"
        try:
            installed = receipt.stat()
        except OSError:
            return config_file_stamp(self._kernel.config), None
        return config_file_stamp(self._kernel.config), (installed.st_ino, installed.st_mtime_ns, installed.st_size)

    def _own_folders(self) -> tuple[Path, ...]:
        """Where a file lies that a job may name (`_nothing_due`)."""
        settings = self._kernel.settings
        return tuple(dict.fromkeys(folder.absolute() for folder in (settings.state_dir, settings.data_dir)))

    @property
    def alone(self) -> list[str]:
        """The jobs the resident service starts with only their own plugin loaded, from its heartbeat."""
        jobs = cast("dict[str, object]", self._read_state("heartbeat.json")).get("alone")
        return [job for job in cast("list[object]", jobs) if isinstance(job, str)] if isinstance(jobs, list) else []

    def _loop_once(self, scheduler: Scheduler, started: datetime, *, manager_bound: bool) -> float:
        """One look at the jobs; the seconds until the next.

        A part that needs files an update replaced fails by itself: the jobs go on, and whether the new hz starts is
        asked beside them.

        Raises:
            RestartingError: Once it does: launchd or systemd then starts it. Until then this process stays.
        """
        scheduler.paused = self.paused
        parts = (
            partial(self._take_up_jobs, scheduler),
            partial(self._consume_resume_requests, scheduler),
            partial(self._take_asked, scheduler),
            partial(self._step, scheduler),
            partial(self._write_heartbeat, scheduler, started, manager_bound=manager_bound),
            partial(self._beside, scheduler),  # never before the first job
        )
        waits: list[float] = []
        lacking: _replaced_files.RestartingError | None = None
        for part in parts:
            try:
                with _replaced_files.answering():
                    if (wait := part()) is not None:
                        waits.append(wait)
            except _replaced_files.RestartingError as exc:
                lacking = exc
        if lacking is None:
            return min(waits)
        start = self._new_hz.ask()
        if start is not None and start.version is not None:
            raise lacking
        again = _start_check.SOON if start is None else _start_check.LATER
        return min([*waits, again.total_seconds()])

    def _take_up_jobs(self, scheduler: Scheduler) -> None:
        """Take up the jobs that were approved, changed or taken away meanwhile."""

        def read() -> list[Task] | None:
            tasks = self.tasks()
            return tasks if self.compile_error is None else None

        if self._list is not None:
            self._list.look(scheduler, read, self._clock())

    def _beside(self, scheduler: Scheduler) -> float | None:
        """Look at what an update left and at the proof of this version's start; the seconds until the next look.

        Raises:
            RestartingError: If the end of a change that was left put another hz in place, such as the old one.
        """
        left = self._owed is not None and self._owed.left
        waited, self._finishing = self._finishing, self._owed is not None and self._owed.look()
        if left and self._owed is not None and not self._owed.left:
            self._outdated = _replaced_files.replaced()
        if self._finishing:  # a change that ended half way: the jobs wait for it, and the proof as well
            return PROOF_LOOK
        if waited:
            scheduler.admit_again()
            return 0.0
        if self._outdated:  # the jobs start from the files, so they run the other hz already
            raise _replaced_files.RestartingError
        if self._proof is None:
            return None
        if not self._proof.settled():
            return PROOF_LOOK
        self._proof = None
        return 0.0  # it held jobs back: look at them at once

    @staticmethod
    def _step(scheduler: Scheduler) -> float:
        with activity.head("scheduler"):
            return scheduler.step()

    @cached_property
    def _new_hz(self) -> _start_check.Beside:
        return _start_check.Beside()

    def _spawner(self) -> Spawner:
        """Children run this interpreter's hz, the same code as the supervisor, with its environment."""
        starts: Mapping[str, JobStart] = {}
        try:
            starts = {} if self._daemon.load_all_plugins else job_starts(self._kernel)
        except Exception as exc:  # noqa: BLE001 - only a saving: unreadable plugin metadata means full starts
            log_event(logger, "daemon.starts.unknown", level=logging.WARNING, problem=broke(exc))
        starts = {job: start for job, start in starts.items() if not self._daemon.loads_all(job)}
        self._starting_alone = sorted(starts)
        return ProcessSpawner(
            command=(sys.executable, "-m", "heinzel"),
            stderr=self.log_path.parent / "children.err.log",
            starts=starts,
            service_start=secrets.token_hex(8),
            mark=self._mark,
        )

    def observe_start(self) -> tuple[str, str, dict[str, int]] | None:
        """Read what a pending handover wants to know: the whole tool, twice. Takes no lock, so jobs run meanwhile."""
        return self._begin_handover_observation()

    def attest_start(self, observed: tuple[str, str, dict[str, int]] | None, *, ticking: bool) -> bool:
        """Complete a pending handover as a manager-bound tick did; False while a lifecycle writer is busy.

        `ticking`: this process holds the tick lock already, for the jobs it runs.
        """
        now = self._clock()
        with lock(self.state_dir / "lifecycle.lock") as lifecycle:
            if not lifecycle or not self._clear_after_recovery_locked():
                return False
            with contextlib.nullcontext(enter_result=True) if ticking else lock(self.state_dir / "tick.lock") as tick:
                if not tick:
                    return False
                self._settle_handover_locked(observed, now)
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
            "alone": self._starting_alone,
        }
        if stopped:
            heartbeat["stopped_at"] = now.isoformat()
        if manager_bound:
            heartbeat["version"] = __version__
            interval = self._read_state("install.json").get("interval_minutes")
            if type(interval) is int and interval > 0:
                heartbeat["interval_minutes"] = interval
        write_private(self.state_dir / "heartbeat.json", json.dumps(heartbeat, indent=2) + "\n")


class StartProof:
    """The proof of a new version's start, on a thread beside the jobs (ADR 0169).

    It reads the whole tool, which took 14 seconds on a busy Mac. No job waits for that: what runs them is the code
    that would be proven, and it runs already. Only the last step, writing down what was seen, takes the locks.
    """

    def __init__(self, service: "ResidentService", held: Sequence[object]) -> None:
        """For `service`, whose jobs hold the tick lock while `held` is not empty."""
        self._service, self._held = service, held
        self._observed: tuple[str, str, dict[str, int]] | None = None
        self._thread: threading.Thread | None = None

    def _observe(self) -> None:
        with contextlib.suppress(Exception):  # nothing observed: settled as such, as a tick did
            self._observed = self._service.observe_start()

    def settled(self) -> bool:
        """Whether it is done; the first call starts it, and so comes after the first round of jobs."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._observe, name="hz-start-proof", daemon=True)
            self._thread.start()
            return False
        return not self._thread.is_alive() and self._service.attest_start(self._observed, ticking=bool(self._held))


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


def _rss() -> float | None:
    import psutil  # noqa: PLC0415 - only the supervisor measures itself

    try:
        return round(psutil.Process().memory_info().rss / 1_000_000, 1)
    except psutil.Error:
        return None


def exit_code(run: JobRun) -> int:
    """A child's exit code: 1 failed or EXIT_TIMED_OUT, EXIT_INACTIVE for a resident job with nothing to do, else 0."""
    if run.disposition is Disposition.FAILED:
        return EXIT_TIMED_OUT if run.timed_out else 1
    return EXIT_INACTIVE if run.wake is Wake.RESIDENT and run.disposition is Disposition.SKIPPED else 0
