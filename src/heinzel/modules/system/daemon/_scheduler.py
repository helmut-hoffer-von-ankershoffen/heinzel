"""The resident scheduler: which task runs when, each run a child process, with caps, backoff and quarantine (ADR 0169).

The supervisor never runs job code. It asks a spawner for a child per run and only watches it: a crash, a hang or a
memory spike stays in that child. Everything here takes its clocks and its spawner as arguments, so tests drive it
with a fake clock and fake children; `ProcessSpawner` is the real one.

Time follows two clocks. Slots are wall-clock (cron means local time), so the scheduler computes them from the wall
clock; the monotonic clock measures how long a child has run. A wall clock that moved much further than the monotonic
one means the machine slept; that is logged, and missed slots follow the task's `catch_up` like after a tick.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon",
    "heinzel.modules.system.daemon._runtime",
]

import contextlib
import json
import logging
import os
import signal
import subprocess
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import IO, TYPE_CHECKING, Literal, Protocol, cast

from heinzel import CatchUp
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._runtime import write_private
from heinzel.services.core import _activity_recorder as activity
from heinzel.spec._activity import BucketKey

if TYPE_CHECKING:
    from psutil import Process

logger = logging.getLogger(__name__)

MAX_SLEEP = 30.0
"""The loop wakes at least this often (seconds), so pause, drift and a new day are noticed."""
MAX_CHILDREN = 4
"""Default cap on children running at once (`daemon.max_children`)."""
BACKOFF_FIRST = timedelta(seconds=1)
BACKOFF_MAX = timedelta(minutes=15)
QUARANTINE_AFTER = 5
"""Failed runs in a row after which a task stops until another version of hz or its plugin, or `resume-job`."""
MEMORY_LIMIT_MB = 512.0
"""A child above this resident memory is killed and its run recorded as failed."""
DRAIN_SECONDS = 60.0
"""How long running children may finish after SIGTERM before they are killed."""
KILL_GRACE = timedelta(seconds=30)
"""A scheduled child gets its job's timeout plus this, so its own timeout can still write a receipt."""
RESIDENT_THROTTLE = timedelta(seconds=10)
"""A resident task that exited sooner than this after its start waits this long before it starts again."""
RESIDENT_INACTIVE = timedelta(minutes=5)
"""A resident task that reported it has nothing to do starts again after this."""
OVERDUE = timedelta(minutes=2)
"""A due run still waiting this long (for the cap, or a busy lock) counts as overdue."""
WAKE_DRIFT = timedelta(seconds=60)
"""Wall-clock movement beyond the monotonic clock's that counts as a wake from sleep."""
SKIP_WINDOW = timedelta(seconds=90)
"""`catch_up=skip` runs a slot only this close to it; older ones were missed."""
ADMIT_RETRY = timedelta(seconds=30)
"""While admission stays refused (a lifecycle gate) that kind of start is asked for again at most this late."""
ADMIT_RETRY_FIRST = timedelta(seconds=1)
"""The first retry after a refusal, doubled for each further one up to ADMIT_RETRY: a lock that was only busy."""
EXIT_INACTIVE = 4
"""Exit code of a run that had nothing to do (its job returned `JobInactive`)."""
STATE_VERSION = 1


class Child(Protocol):
    """One running child process, as the scheduler sees it."""

    @property
    def pid(self) -> int:
        """Its process id."""
        ...

    def poll(self) -> int | None:
        """Its exit code once it ended, else None."""
        ...

    def terminate(self) -> None:
        """Ask its process group to stop (SIGTERM)."""
        ...

    def kill(self) -> None:
        """Kill its process group (SIGKILL) and reap it."""
        ...

    def rss_mb(self) -> float | None:
        """Its resident memory with its descendants, in MB; None when unknown."""
        ...

    def cpu_seconds(self) -> float | None:
        """The CPU time it and its descendants used so far, in seconds; None when unknown."""
        ...


Spawner = Callable[[str, datetime | None], Child]
"""Start a child for a task id and its slot (None for a resident task)."""


@dataclass(frozen=True, slots=True)
class Task:
    """What the scheduler needs to know about one job."""

    id: str
    trigger: Literal["cron", "every", "resident"]
    schedule: str = ""
    every: timedelta | None = None
    max_parallel: int = 1
    overlap: Literal["skip", "queue"] = "skip"
    timeout: timedelta = timedelta(minutes=15)
    catch_up: CatchUp = CatchUp.LATEST
    release: str = ""
    """The plugin and version the job comes from, empty for hz's own: another version may carry the fix."""


@dataclass(slots=True)
class TaskState:
    """What the scheduler remembers about one task, durably in `scheduler.json`."""

    last_slot: datetime | None = None
    failures: int = 0
    backoff_until: datetime | None = None
    quarantined: str | None = None
    """The version of hz, and of the job's plugin, that quarantined it; another version of either lifts it."""
    quarantined_at: datetime | None = None
    last_start: datetime | None = None
    last_end: datetime | None = None
    last_exit: int | None = None
    last_error: str | None = None
    skipped: int = 0
    restart_at: datetime | None = None

    def lift(self) -> None:
        """End the quarantine and the backoff."""
        self.quarantined, self.quarantined_at, self.failures, self.backoff_until = None, None, 0, None

    def dump(self) -> dict[str, str | int | None]:
        """As JSON."""
        return {
            "last_slot": _iso(self.last_slot),
            "failures": self.failures,
            "backoff_until": _iso(self.backoff_until),
            "quarantined": self.quarantined,
            "quarantined_at": _iso(self.quarantined_at),
            "last_start": _iso(self.last_start),
            "last_end": _iso(self.last_end),
            "last_exit": self.last_exit,
            "last_error": self.last_error,
            "skipped": self.skipped,
            "restart_at": _iso(self.restart_at),
        }

    @classmethod
    def load(cls, data: Mapping[str, object]) -> "TaskState":
        """From JSON; what is missing or malformed falls back to its default."""
        failures, skipped, last_exit = data.get("failures"), data.get("skipped"), data.get("last_exit")
        quarantined, error = data.get("quarantined"), data.get("last_error")
        since = _parse(data.get("quarantined_at")) or _parse(data.get("last_end"))  # older files lack the time
        return cls(
            last_slot=_parse(data.get("last_slot")),
            failures=failures if type(failures) is int and failures >= 0 else 0,
            backoff_until=_parse(data.get("backoff_until")),
            quarantined=quarantined if isinstance(quarantined, str) else None,
            quarantined_at=since if isinstance(quarantined, str) else None,
            last_start=_parse(data.get("last_start")),
            last_end=_parse(data.get("last_end")),
            last_exit=last_exit if type(last_exit) is int else None,
            last_error=error if isinstance(error, str) else None,
            skipped=skipped if type(skipped) is int and skipped >= 0 else 0,
            restart_at=_parse(data.get("restart_at")),
        )


@dataclass(slots=True)
class Running:
    """A child the scheduler started and still watches."""

    child: Child
    slot: datetime | None
    started: datetime
    started_monotonic: float
    rss_mb: float | None = None
    cpu_credited: float = 0.0
    """The child tree's CPU seconds already credited to the job's activity bucket."""
    stop_asked: bool = False
    """The supervisor's shutdown sent it SIGTERM while it ran."""

    def stopped_as_asked(self, code: int) -> bool:
        """Whether this end is the one the shutdown asked for: neither a failure of the job nor proof that it works."""
        return self.stop_asked and code == -signal.SIGTERM


@dataclass(frozen=True, slots=True)
class TaskStatus:
    """One task in the heartbeat and in `hz system daemon status`."""

    id: str
    trigger: str
    next: datetime | None
    running: int
    last: datetime | None
    failing: bool
    rss_mb: float | None
    quarantined: bool
    overdue: bool
    error: str | None
    since: datetime | None = None
    """When its oldest running run started."""
    quarantined_since: datetime | None = None

    def dump(self) -> dict[str, object]:
        """As JSON."""
        return {
            "id": self.id,
            "trigger": self.trigger,
            "next": _iso(self.next),
            "running": self.running,
            "last": _iso(self.last),
            "failing": self.failing,
            "rss_mb": self.rss_mb,
            "quarantined": self.quarantined,
            "overdue": self.overdue,
            "error": self.error,
            "since": _iso(self.since),
            "quarantined_since": _iso(self.quarantined_since),
        }


@dataclass(slots=True)
class Scheduler:
    """Decides which task runs when and watches its children; `step` is one loop, `drain` the end."""

    tasks: Sequence[Task]
    spawner: Spawner
    clock: Callable[[], datetime]
    monotonic: Callable[[], float]
    zone: tzinfo
    version: str
    state_path: Path | None = None
    max_children: int = MAX_CHILDREN
    seed: Callable[[str], datetime | None] = lambda _task: None
    """The last scheduled slot a task ran before the scheduler knew it, e.g. from the ledger of the tick."""
    admit: Callable[[], bool] = lambda: True
    """Called before the first scheduled child starts while none runs: whether it may (takes `tick.lock`)."""
    release: Callable[[], None] = lambda: None
    """Called when the last scheduled child ended (releases `tick.lock`)."""
    admit_resident: Callable[[], bool] = lambda: True
    """Whether a resident child may start now. Resident runs never hold `tick.lock`: they never end on their own,
    and automatic updates wait for `tick.lock` (ADR 0116); an update drains them instead."""
    memory_limit_mb: float = MEMORY_LIMIT_MB
    kill_grace: timedelta = KILL_GRACE
    states: dict[str, TaskState] = field(default_factory=dict[str, TaskState])
    running: dict[str, list[Running]] = field(default_factory=dict[str, list[Running]])
    queue: dict[str, deque[datetime]] = field(default_factory=dict[str, deque[datetime]])
    queued_at: dict[str, datetime] = field(default_factory=dict[str, datetime])
    paused: bool = False
    draining: bool = False
    wakes: int = 0
    _last_wall: datetime | None = None
    _last_monotonic: float | None = None
    _admitted: bool = False
    _refused_until: dict[bool, datetime] = field(default_factory=dict[bool, datetime])
    """By resident or not: while admission is refused, queued starts of that kind wait until then, not 50 ms."""
    _refusals: dict[bool, int] = field(default_factory=dict[bool, int])
    """By resident or not: refusals in a row, which lengthen the wait; an admitted start clears them."""

    def __post_init__(self) -> None:
        """Load the durable state; a quarantine from another version of hz or of the job's plugin is lifted."""
        stored: dict[str, object] = {}
        if self.state_path is not None:
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            raw = cast("dict[str, object]", data).get("tasks") if isinstance(data, dict) else None
            stored = cast("dict[str, object]", raw) if isinstance(raw, dict) else {}
        for task in self.tasks:
            item = stored.get(task.id)
            state = TaskState.load(cast("dict[str, object]", item)) if isinstance(item, dict) else TaskState()
            if state.quarantined is not None and state.quarantined != self._release_of(task):
                state.lift()
            self.states[task.id] = state
            self.running[task.id] = []
            self.queue[task.id] = deque()

    # The loop ---------------------------------------------------------------------------------------------------------

    def step(self) -> float:
        """Reap ended children, kill overdue ones, start what is due; return how long to sleep (seconds)."""
        now, mono = self.clock(), self.monotonic()
        self._notice_wake(now, mono)
        self._reap(now, mono)
        if not self.draining and not self.paused:
            for task in self.tasks:
                self._plan(task, now)
            self._start_queued(now, mono)
        self._release_if_idle()
        self.save()
        return self._sleep_for(self.clock())

    def request_drain(self) -> None:
        """Start no new runs; resident tasks are asked to stop."""
        if self.draining:
            return
        self.draining = True
        for runs in self.running.values():
            for run in runs:
                if run.slot is None and run.child.poll() is None:  # one that ended before keeps its own outcome
                    run.stop_asked = True
                    _quietly(run.child.terminate)

    def drain(self, sleep: Callable[[float], None], seconds: float = DRAIN_SECONDS) -> list[str]:
        """Let running children finish for `seconds`, then kill the rest; return the tasks that were killed."""
        self.request_drain()
        deadline = self.monotonic() + seconds
        while self._busy() and self.monotonic() < deadline:
            self._reap(self.clock(), self.monotonic())
            if self._busy():
                sleep(min(0.2, max(0.0, deadline - self.monotonic())))
        killed: list[str] = []
        now = self.clock()
        for task_id, runs in self.running.items():
            for run in list(runs):
                if run.child.poll() is None:
                    _quietly(run.child.kill)
                    killed.append(task_id)
                    self._ended(task_id, run, now, -signal.SIGKILL, "stopped: the background service shut down")
                    runs.remove(run)
        self._release_if_idle()
        self.save()
        return killed

    def resume(self, task_id: str) -> bool:
        """Lift a task's quarantine and backoff; False if no such task."""
        state = self.states.get(task_id)
        if state is None:
            return False
        state.lift()
        self.save()
        return True

    # Status -----------------------------------------------------------------------------------------------------------

    def snapshot(self) -> list[TaskStatus]:
        """Every task's state, for the heartbeat."""
        now = self.clock()
        result: list[TaskStatus] = []
        for task in self.tasks:
            state, runs = self.states[task.id], self.running[task.id]
            waiting = self.queued_at.get(task.id)
            overdue = waiting is not None and now - waiting > OVERDUE
            if task.trigger == "resident" and not runs and not state.quarantined:
                due = max(filter(None, (state.restart_at, state.backoff_until)), default=None)
                overdue = overdue or (not self.paused and (due is None or now - due > OVERDUE) and not self.draining)
            known = [run.rss_mb for run in runs if run.rss_mb is not None]
            result.append(
                TaskStatus(
                    id=task.id,
                    trigger=task.trigger,
                    next=self._next(task, now),
                    running=len(runs),
                    last=state.last_end,
                    failing=state.failures > 0 or state.quarantined is not None,
                    rss_mb=round(sum(known), 1) if known else None,
                    quarantined=state.quarantined is not None,
                    overdue=overdue,
                    error=state.last_error,
                    since=min((run.started for run in runs), default=None),
                    quarantined_since=state.quarantined_at,
                )
            )
        return result

    def save(self) -> None:
        """Write the durable state, if it has a file."""
        if self.state_path is None:
            return
        data = {"version": STATE_VERSION, "tasks": {key: state.dump() for key, state in self.states.items()}}
        write_private(self.state_path, json.dumps(data, indent=2, sort_keys=True) + "\n")

    # Planning ---------------------------------------------------------------------------------------------------------

    def _plan(self, task: Task, now: datetime) -> None:
        state = self.states[task.id]
        if state.quarantined is not None or (state.backoff_until is not None and now < state.backoff_until):
            return
        if task.trigger == "resident":
            if (
                not self.running[task.id]
                and not self.queue[task.id]
                and (state.restart_at is None or now >= state.restart_at)
            ):
                self.queue[task.id].append(now)
                self.queued_at.setdefault(task.id, now)
            return
        if state.last_slot is None:  # the cursor starts at the task's last run, or now: history is never replayed
            state.last_slot = self.seed(task.id) or now
        after = state.last_slot
        if after > now + timedelta(days=1):  # the clock went back a long way: start again from now
            log_event(
                logger, "daemon.schedule.clock_back", level=logging.WARNING, task=task.id, last_slot=after.isoformat()
            )
            after = state.last_slot = now
        if task.catch_up is CatchUp.ALL:
            slots = schedule.due_slots(task.schedule, task.every, after, now, self.zone)
        else:
            latest = schedule.latest_due(task.schedule, task.every, after, now, self.zone)
            slots = [latest] if latest is not None else []
            if latest is not None and task.catch_up is CatchUp.SKIP and now - latest > SKIP_WINDOW:
                state.last_slot, state.skipped, slots = latest, state.skipped + 1, []
                log_event(logger, "daemon.schedule.missed", task=task.id, slot=latest.isoformat(), catch_up="skip")
        for slot in slots:
            state.last_slot = slot
            busy = len(self.running[task.id]) + len(self.queue[task.id])
            if busy >= task.max_parallel and task.overlap == "skip":
                state.skipped += 1
                log_event(logger, "daemon.schedule.skipped", task=task.id, slot=slot.isoformat(), running=busy)
                continue
            self.queue[task.id].append(slot)
            self.queued_at.setdefault(task.id, now)

    def _start_queued(self, now: datetime, mono: float) -> None:
        pending = sorted(
            ((slot, task) for task in self.tasks for slot in self.queue[task.id]), key=lambda item: item[0]
        )
        for _slot, task in pending:
            if self._total() >= self.max_children:
                return
            if len(self.running[task.id]) >= task.max_parallel:
                continue
            resident = task.trigger == "resident"
            if now < self._refused_until.get(resident, now):
                continue
            if resident:
                if not self.admit_resident():
                    self._refuse(now, resident=resident)
                    continue
                self._refusals.pop(resident, None)
            elif not self._admitted:
                if not self.admit():
                    self._refuse(now, resident=resident)
                    continue
                self._refusals.pop(resident, None)
                self._admitted = True
            slot = self.queue[task.id].popleft()
            if not self.queue[task.id]:
                self.queued_at.pop(task.id, None)
            self._spawn(task, None if task.trigger == "resident" else slot, now, mono)

    def _refuse(self, now: datetime, *, resident: bool) -> None:
        """A lifecycle gate refused a start: ask again after 1, 2, 4 … ADMIT_RETRY seconds, not on the next 50 ms loop.

        Each admission takes the lifecycle lock and, while a pending marker stays, its recovery inspects the whole
        installed tool; retrying at once spun the supervisor at full CPU for as long as the gate stayed. A lock that
        was only busy for a moment costs one second.
        """
        refusals = self._refusals.get(resident, 0)
        retry = min(ADMIT_RETRY, ADMIT_RETRY_FIRST * 2 ** min(refusals, 16))
        if not refusals:
            log_event(logger, "daemon.schedule.refused", resident=resident, retry_seconds=retry.total_seconds())
        self._refusals[resident] = refusals + 1
        self._refused_until[resident] = now + retry

    def _spawn(self, task: Task, slot: datetime | None, now: datetime, mono: float) -> None:
        state = self.states[task.id]
        try:
            child = self.spawner(task.id, slot)
        except OSError as exc:
            self._failed(task.id, state, now, f"could not start: {exc}")
            return
        state.last_start = now
        self.running[task.id].append(Running(child, slot, now, mono))
        log_event(logger, "daemon.child.started", task=task.id, pid=child.pid, slot=_iso(slot) or "resident")

    # Watching ---------------------------------------------------------------------------------------------------------

    def _reap(self, now: datetime, mono: float) -> None:
        by_id = {task.id: task for task in self.tasks}
        for task_id, runs in self.running.items():
            task = by_id[task_id]
            for run in list(runs):
                error: str | None = None
                code = run.child.poll()
                if code is None:
                    run.rss_mb = run.child.rss_mb()
                    _credit_cpu(task_id, run)
                    if run.rss_mb is not None and run.rss_mb > self.memory_limit_mb:
                        _quietly(run.child.kill)
                        code, error = -signal.SIGKILL, f"killed: {run.rss_mb:.0f} MB above {self.memory_limit_mb:.0f}"
                    elif (
                        task.trigger != "resident"
                        and mono - run.started_monotonic > (task.timeout + self.kill_grace).total_seconds()
                    ):
                        _quietly(run.child.kill)
                        code, error = -signal.SIGKILL, f"killed: ran longer than {task.timeout}"
                    else:
                        continue
                elif run.stopped_as_asked(code):
                    self._stopped(task_id, now, code)
                    runs.remove(run)
                    continue
                else:
                    error = None if code in {0, EXIT_INACTIVE} else f"exited with {code}"
                self._ended(task_id, run, now, code, error)
                runs.remove(run)

    def _stopped(self, task_id: str, now: datetime, code: int) -> None:
        """A planned stop: the failures counted so far neither grow nor go, and the next supervisor starts it again."""
        state = self.states[task_id]
        state.last_end, state.last_exit = now, code
        log_event(logger, "daemon.child.stopped", task=task_id)

    def _ended(self, task_id: str, run: Running, now: datetime, code: int, error: str | None) -> None:
        state = self.states[task_id]
        state.last_end, state.last_exit = now, code
        if error is not None:
            self._failed(task_id, state, now, error)
            return
        state.failures, state.backoff_until = 0, None
        if state.quarantined is None:  # a parallel run that worked doesn't lift it, so its reason stays
            state.last_error = None
        if run.slot is None:  # a resident task: start it again, throttled
            wait = timedelta(0)
            if code == EXIT_INACTIVE:
                wait = RESIDENT_INACTIVE
            elif now - run.started < RESIDENT_THROTTLE:
                wait = RESIDENT_THROTTLE
            state.restart_at = now + wait

    def _failed(self, task_id: str, state: TaskState, now: datetime, error: str) -> None:
        state.failures += 1
        state.last_error = error
        backoff = min(BACKOFF_FIRST * 2 ** (state.failures - 1), BACKOFF_MAX)
        state.backoff_until = now + backoff
        if state.failures >= QUARANTINE_AFTER:
            state.quarantined = self._release_of(next(task for task in self.tasks if task.id == task_id))
            state.quarantined_at = state.quarantined_at or now
            log_event(
                logger,
                "daemon.task.quarantined",
                level=logging.ERROR,
                task=task_id,
                failures=state.failures,
                error=error,
            )
        else:
            log_event(
                logger,
                "daemon.task.backoff",
                level=logging.WARNING,
                task=task_id,
                error=error,
                retry_after=str(backoff),
            )

    # Helpers ----------------------------------------------------------------------------------------------------------

    def _release_of(self, task: Task) -> str:
        return f"{self.version} {task.release}".rstrip()

    def _notice_wake(self, now: datetime, mono: float) -> None:
        if self._last_wall is not None and self._last_monotonic is not None:
            drift = (now - self._last_wall) - timedelta(seconds=mono - self._last_monotonic)
            if abs(drift) > WAKE_DRIFT:
                self.wakes += 1
                self._refused_until.clear()  # a wall-clock deadline means nothing after the clock moved
                log_event(logger, "daemon.clock.wake", drift_seconds=drift.total_seconds())
        self._last_wall, self._last_monotonic = now, mono

    def _release_if_idle(self) -> None:
        if self._admitted and not any(
            runs for task in self.tasks if task.trigger != "resident" for runs in [self.running[task.id]]
        ):
            self._admitted = False
            self.release()

    def _busy(self) -> bool:
        return self._total() > 0

    def _total(self) -> int:
        return sum(len(runs) for runs in self.running.values())

    def _next(self, task: Task, now: datetime) -> datetime | None:
        state = self.states[task.id]
        if state.quarantined is not None:
            return None
        if self.queue[task.id]:
            return max(now, self._refused_until.get(task.trigger == "resident", now))
        if task.trigger == "resident":
            if self.running[task.id]:
                return None
            refused = self._refused_until.get(True)
            return max(filter(None, (state.restart_at, state.backoff_until, refused, now)))
        upcoming = schedule.next_due(task.schedule, task.every, now, self.zone)
        return max(upcoming, state.backoff_until) if state.backoff_until else upcoming

    def _sleep_for(self, now: datetime) -> float:
        if self._busy():
            return 1.0  # watch children closely: timeouts and memory
        times = [moment for task in self.tasks if (moment := self._next(task, now)) is not None]
        if not times or self.paused or self.draining:
            return MAX_SLEEP
        return max(0.05, min(MAX_SLEEP, (min(times) - now).total_seconds()))


def _credit_cpu(task_id: str, run: Running) -> None:
    """Credit what the child's process tree used since the last look to the job's bucket `job <module>:<job>`.

    Descendants that ended between two looks take their CPU time with them; only growth is credited, never a drop.
    """
    total = run.child.cpu_seconds()
    if total is None or total <= run.cpu_credited:
        return
    activity.credit(BucketKey("job", task_id), total - run.cpu_credited)
    run.cpu_credited = total


class ProcessChild:
    """A real child in its own process group."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        """Watch `process`."""
        self._process = process
        self._tree: list[Process] | None = None

    @property
    def pid(self) -> int:
        """Its process id, which is also its process group id."""
        return self._process.pid

    def poll(self) -> int | None:
        """Its exit code once it ended."""
        return self._process.poll()

    def terminate(self) -> None:
        """SIGTERM to its process group."""
        _signal_group(self._process.pid, signal.SIGTERM)

    def kill(self) -> None:
        """SIGKILL to its process group, then reap it."""
        _signal_group(self._process.pid, signal.SIGKILL)
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            log_event(logger, "daemon.child.unkillable", level=logging.WARNING, pid=self._process.pid)

    def cpu_seconds(self) -> float | None:
        """User and system CPU time of the child and its descendants, in seconds."""
        import psutil  # noqa: PLC0415 - only the resident service measures children

        try:
            total = 0.0
            for process in self._look(again=False):
                with contextlib.suppress(psutil.Error):  # one that ended meanwhile counts nothing
                    times = cast("tuple[float, ...]", process.cpu_times())  # user and system are the first two
                    total += times[0] + times[1]
        except psutil.Error:
            return None
        return total

    def rss_mb(self) -> float | None:
        """Resident memory of the child and its descendants."""
        import psutil  # noqa: PLC0415 - only the resident service measures children

        try:
            return sum(process.memory_info().rss for process in self._look(again=True)) / 1_000_000
        except psutil.Error:
            return None

    def _look(self, *, again: bool) -> "list[Process]":
        """The child and its descendants; the CPU time takes the ones its memory was just read from.

        Finding descendants lists every process of the machine, once a second while a child runs.
        """
        import psutil  # noqa: PLC0415 - only the resident service measures children

        found, self._tree = self._tree, None
        if again or found is None:
            parent = psutil.Process(self._process.pid)
            found = [parent, *parent.children(recursive=True)]
        if again:
            self._tree = found
        return found


@dataclass(frozen=True, slots=True)
class ProcessSpawner:
    """Starts `<command> system daemon run-job ID [--slot ISO]`, each in its own session and process group."""

    command: Sequence[str]
    """How to run hz: the shim, or `python -m heinzel`."""
    environment: Mapping[str, str] | None = None
    stderr: Path | None = None

    def __call__(self, task_id: str, slot: datetime | None) -> Child:
        """Start the child for one run.

        Raises:
            OSError: If it can't be started.
        """
        argv = [*self.command, "system", "daemon", "run-job", task_id, *(["--slot", slot.isoformat()] if slot else [])]
        if self.stderr is None:
            return self._start(argv, subprocess.DEVNULL)
        with self.stderr.open("ab") as errors:
            return self._start(argv, errors)

    def _start(self, argv: list[str], errors: int | IO[bytes]) -> Child:
        process = subprocess.Popen(  # noqa: S603 - the fixed hz command and a registered job id, no shell
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            env=dict(self.environment) if self.environment is not None else None,
            start_new_session=True,
            close_fds=True,
        )
        return ProcessChild(process)


def _signal_group(pid: int, sig: signal.Signals) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


def _quietly(action: Callable[[], None]) -> None:
    try:
        action()
    except OSError:
        log_event(logger, "daemon.child.signal_failed", level=logging.WARNING, exc_info=True)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def _parse(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
