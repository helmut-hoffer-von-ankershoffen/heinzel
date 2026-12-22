"""The resident scheduler: which task runs when, each run a child process, with caps, backoff and quarantine (ADR 0169).

The supervisor never runs job code. It asks a spawner for a child per run and only watches it: a crash, a hang or a
memory spike stays in that child. Everything here takes its clocks and its spawner as arguments, so tests drive it
with a fake clock and fake children; `ProcessSpawner` in `_children` is the real one.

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
import math
import signal
from collections import deque
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from typing import Literal, Protocol, cast

from heinzel import CatchUp
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._runtime import write_private
from heinzel.services.core import _activity_recorder as activity
from heinzel.spec._activity import BucketKey

logger = logging.getLogger(__name__)

MAX_SLEEP = 30.0
"""The loop wakes at least this often (seconds), so pause, drift and a new day are noticed."""
MAX_CHILDREN = 4
"""Default cap on children running at once (`daemon.max_children`)."""
BACKOFF_FIRST = timedelta(seconds=1)
BACKOFF_MAX = timedelta(minutes=15)
QUARANTINE_AFTER = 5
"""Failed runs in a row after which a task stops until another version of hz or its plugin, or `resume-job`."""
SHUT_DOWN = "stopped: the background service shut down"
"""The error of a run that outlasted the shutdown."""
TRIAL_AFTER = timedelta(hours=1)
"""How long after its last run a task that was quarantined only for running too long may get one trial run.

Children run at background priority, so on a busy machine a run of ten seconds can take minutes, and five in a row soon
come together. That passes; a crash or a memory limit says something about the job, so those wait for a change.
"""
MAX_DOUBLINGS = 16
"""The backoff stops growing long before this; without a cap the number of failures would overflow it."""
MEMORY_LIMIT_MB = 512.0
"""A child above this resident memory is killed and its run recorded as failed."""
LOOK_FIRST = 1.0
"""A new child is looked at this many seconds after its start, then after twice as long each time.

A look lists every process of the machine to find the child's descendants, and reads their memory and CPU time.
"""
LOOK_MAX = 15.0
"""The longest time between two looks (seconds): a new descendant is found at most this late."""
CHECK_GAP = 0.5
"""The shortest time (seconds) between two reads of the memory of the processes the last look found.

The sleep asks once a second (`wants_step`). Such a read lists nothing, so it is nearly free.
"""
GROWTH = 0.25
"""A child that grew by this part of the memory limit since the last look is looked at again at once."""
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
EXIT_TIMED_OUT = 124
"""Exit code of a run whose job used up its time: the child ends itself then, before the supervisor has to kill it."""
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

    def known_mb(self) -> float:
        """The resident memory of it and the descendants the last `rss_mb` found, in MB, without looking for others."""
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
    timeouts: int = 0
    """How many of the `failures` in a row were runs that used up their time."""
    trials: bool = False
    """Whether the quarantined task may be tried again: every failure that stopped it was a timeout, and so was every
    failed trial since."""
    last_start: datetime | None = None
    last_end: datetime | None = None
    last_exit: int | None = None
    last_error: str | None = None
    skipped: int = 0
    restart_at: datetime | None = None

    def trial_from(self, now: datetime) -> datetime | None:
        """The earliest time of the next trial, at least `now`; None when the quarantine allows none."""
        if self.quarantined is None or not self.trials:
            return None
        if self.last_end is None or self.last_end > now:  # a clock that was ahead must not hold it for days
            return now
        return max(now, self.last_end + TRIAL_AFTER)

    def lift(self) -> None:
        """End the quarantine and the backoff."""
        self.quarantined, self.quarantined_at, self.failures, self.backoff_until = None, None, 0, None
        self.timeouts, self.trials = 0, False

    def dump(self) -> dict[str, str | int | bool | None]:
        """As JSON."""
        return {
            "last_slot": _iso(self.last_slot),
            "failures": self.failures,
            "backoff_until": _iso(self.backoff_until),
            "quarantined": self.quarantined,
            "quarantined_at": _iso(self.quarantined_at),
            "timeouts": self.timeouts,
            "trials": self.trials,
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
        timeouts = data.get("timeouts")
        if timeouts is None:  # an older hz did not tell timeouts from crashes: its count says nothing about trials
            failures = 0
        quarantined, error = data.get("quarantined"), data.get("last_error")
        since = _parse(data.get("quarantined_at")) or _parse(data.get("last_end"))  # older files lack the time
        return cls(
            last_slot=_parse(data.get("last_slot")),
            failures=failures if type(failures) is int and failures >= 0 else 0,
            backoff_until=_parse(data.get("backoff_until")),
            quarantined=quarantined if isinstance(quarantined, str) else None,
            quarantined_at=since if isinstance(quarantined, str) else None,
            timeouts=timeouts if type(timeouts) is int and timeouts >= 0 else 0,
            trials=data.get("trials") is True,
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
    look_at: float = 0.0
    """When, on the monotonic clock, its memory and CPU time are read next."""
    look_every: float = LOOK_FIRST
    check_at: float = 0.0
    """When, on the monotonic clock, the memory of its known processes may be read again."""
    cpu_credited: float = 0.0
    """The child tree's CPU seconds already credited to the job's activity bucket."""
    trial: bool = False
    """The one run with which a quarantined task may show that it finishes in time again."""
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
    trial: bool = False
    """Whether its trial run goes now; `next` is when the next one may start."""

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
            "trial": self.trial,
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
        now, mono = self.clock(), self.monotonic()  # what falls due during the step is due at once after it
        self._notice_wake(now, mono)
        self._reap(now, mono)
        if not self.draining and not self.paused:
            for task in self.tasks:
                with self._contained(task.id, now):
                    self._plan(task, now)
            self._start_queued(now, mono)
        self._release_if_idle()
        self.save()
        return self._sleep_for(now)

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
            self.wants_step()  # brings the look at a child that grew forward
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
                    runs.remove(run)
                    with self._contained(task_id, now):
                        self._ended(task_id, run, now, -signal.SIGKILL, SHUT_DOWN)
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

    def watching(self) -> bool:
        """Whether a child runs, so that `wants_step` has to be asked every second."""
        return self._busy()

    def wants_step(self) -> bool:
        """Whether to end the sleep early: a child ended, or grew so much that the next `step` has to look at it."""
        mono = self.monotonic()
        return any(
            run.child.poll() is not None or self._grew(run, mono) for runs in self.running.values() for run in runs
        )

    def _grew(self, run: Running, mono: float) -> bool:
        if mono < run.check_at:
            return False
        run.check_at = mono + CHECK_GAP
        known = run.child.known_mb()
        if known <= self.memory_limit_mb and known - (run.rss_mb or 0.0) <= self.memory_limit_mb * GROWTH:
            return False
        run.look_at = mono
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
                    trial=any(run.trial for run in runs),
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
        trial = state.quarantined is not None
        if self._held(task, state, now):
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
        if task.catch_up is CatchUp.ALL and not trial:  # a trial is one run: the newest slot, past all the missed ones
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

    def _held(self, task: Task, state: TaskState, now: datetime) -> bool:
        """Whether a quarantine without a trial due, or the backoff, keeps the task from starting."""
        if state.quarantined is not None:
            due = state.trial_from(now)
            if self.running[task.id] or self.queue[task.id] or due is None or due > now:
                return True
        return state.backoff_until is not None and now < state.backoff_until

    def _start_queued(self, now: datetime, mono: float) -> None:
        pending = sorted(
            ((slot, task) for task in self.tasks for slot in self.queue[task.id]), key=lambda item: item[0]
        )
        for _slot, task in pending:
            if self._total() >= self.max_children:
                return
            if len(self.running[task.id]) >= task.max_parallel or not self.queue[task.id]:  # emptied by a quarantine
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
            with self._contained(task.id, now):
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
            self._failed(task.id, state, now, f"could not start: {exc}", trial=state.quarantined is not None)
            return
        state.last_start = now
        self.running[task.id].append(  # what a quarantined task starts is its trial: `_quarantine` emptied its queue
            Running(child, slot, now, mono, look_at=mono + LOOK_FIRST, trial=state.quarantined is not None)
        )
        log_event(logger, "daemon.child.started", task=task.id, pid=child.pid, slot=_iso(slot) or "resident")

    # Watching ---------------------------------------------------------------------------------------------------------

    def _reap(self, now: datetime, mono: float) -> None:
        by_id = {task.id: task for task in self.tasks}
        for task_id, runs in self.running.items():
            task = by_id[task_id]
            for run in list(runs):
                error: str | None = None
                timed_out = False
                code = run.child.poll()
                if code is None:
                    looked = False
                    with self._contained(task_id, now):
                        looked = _look(task_id, run, mono)
                    if looked and run.rss_mb is not None and run.rss_mb > self.memory_limit_mb:
                        _quietly(run.child.kill)
                        code, error = -signal.SIGKILL, f"killed: {run.rss_mb:.0f} MB above {self.memory_limit_mb:.0f}"
                    elif mono >= self._deadline(task, run):
                        _quietly(run.child.kill)
                        code, error, timed_out = -signal.SIGKILL, f"killed: ran longer than {task.timeout}", True
                    else:
                        continue
                elif run.stopped_as_asked(code):
                    _credit_cpu(task_id, run)
                    self._stopped(task_id, now, code)
                    runs.remove(run)
                    continue
                elif code == EXIT_TIMED_OUT:
                    error, timed_out = f"timed out: ran longer than {task.timeout}", True
                else:
                    error = None if code in {0, EXIT_INACTIVE} else f"exited with {code}"
                runs.remove(run)  # first: whatever its bookkeeping does, it ended
                with self._contained(task_id, now):
                    self._ended(task_id, run, now, code, error, timed_out=timed_out)

    def _stopped(self, task_id: str, now: datetime, code: int) -> None:
        """A planned stop: the failures counted so far neither grow nor go, and the next supervisor starts it again."""
        state = self.states[task_id]
        state.last_end, state.last_exit = now, code
        log_event(logger, "daemon.child.stopped", task=task_id)

    def _ended(  # noqa: PLR0913 - one ended run and how it ended
        self, task_id: str, run: Running, now: datetime, code: int, error: str | None, *, timed_out: bool = False
    ) -> None:
        _credit_cpu(task_id, run)
        state = self.states[task_id]
        state.last_end, state.last_exit = now, code
        if error is not None:
            self._failed(task_id, state, now, error, timed_out=timed_out, trial=run.trial)
            return
        if state.quarantined is not None:
            if not run.trial:  # a parallel run that worked doesn't lift it, so its reason stays
                return
            log_event(logger, "daemon.task.released", task=task_id)
        state.lift()
        state.last_error = None
        if run.slot is None:  # a resident task: start it again, throttled
            wait = timedelta(0)
            if code == EXIT_INACTIVE:
                wait = RESIDENT_INACTIVE
            elif now - run.started < RESIDENT_THROTTLE:
                wait = RESIDENT_THROTTLE
            state.restart_at = now + wait

    def _failed(  # noqa: PLR0913 - one failed run and how it failed
        self, task_id: str, state: TaskState, now: datetime, error: str, *, timed_out: bool = False, trial: bool = False
    ) -> None:
        if state.quarantined is not None:
            if trial and error != SHUT_DOWN:  # one that was cut off, or an older parallel run, says nothing new
                state.last_error, state.trials = error, timed_out
                log_event(logger, "daemon.task.trial_failed", level=logging.WARNING, task=task_id, error=error)
            return
        state.failures += 1
        state.timeouts += timed_out
        state.last_error = error
        backoff = min(BACKOFF_FIRST * 2 ** min(state.failures - 1, MAX_DOUBLINGS), BACKOFF_MAX)
        state.backoff_until = now + backoff
        if state.failures >= QUARANTINE_AFTER:
            state.quarantined = self._release_of(next(task for task in self.tasks if task.id == task_id))
            state.quarantined_at = now
            state.trials = state.timeouts >= state.failures
            state.skipped += len(self.queue[task_id])  # slots that waited are no trials
            self.queue[task_id].clear()
            self.queued_at.pop(task_id, None)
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

    @contextlib.contextmanager
    def _contained(self, task_id: str, now: datetime) -> Generator[None]:
        """Keep an error in one task's bookkeeping to that task: it waits BACKOFF_MAX, and the others go on."""
        try:
            yield
        except Exception:
            logger.exception("daemon.task.bookkeeping failed for %s", task_id)
            self.states[task_id].backoff_until = now + BACKOFF_MAX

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
        try:
            return self._due_next(task, now)
        except Exception:
            logger.exception("the next run of %s can't be told", task.id)
            return now + BACKOFF_MAX

    def _due_next(self, task: Task, now: datetime) -> datetime | None:
        state = self.states[task.id]
        if state.quarantined is not None and not self.queue[task.id]:
            return self._next_trial(task, state, now)
        if self.queue[task.id]:
            return max(now, self._refused_until.get(task.trigger == "resident", now))
        if task.trigger == "resident":
            if self.running[task.id]:
                return None
            refused = self._refused_until.get(True)
            return max(filter(None, (state.restart_at, state.backoff_until, refused, now)))
        upcoming = schedule.next_due(task.schedule, task.every, now, self.zone)
        return max(upcoming, state.backoff_until) if state.backoff_until else upcoming

    def _next_trial(self, task: Task, state: TaskState, now: datetime) -> datetime | None:
        """When a quarantined task is tried next: at its next slot, at most once an hour; None if never or right now."""
        earliest = state.trial_from(now)
        if earliest is None or self.running[task.id]:
            return None
        after = state.last_slot or now
        if task.catch_up is CatchUp.SKIP:  # a slot that passed by then is not made up for
            after = max(after, earliest - SKIP_WINDOW)
        slot = schedule.next_due(task.schedule, task.every, min(after, earliest), self.zone)
        return max(slot, earliest)

    def _deadline(self, task: Task, run: Running) -> float:
        """When, on the monotonic clock, a run has used up its time; a resident one never does."""
        if task.trigger == "resident":
            return math.inf
        return run.started_monotonic + (task.timeout + self.kill_grace).total_seconds()

    def _sleep_for(self, now: datetime) -> float:
        """Until the next look at a child, time limit or start after `now`, the time the step planned with."""
        clock, mono, waits = self.clock(), self.monotonic(), [MAX_SLEEP]
        for task in self.tasks:
            runs = self.running[task.id]
            waits += [min(run.look_at, self._deadline(task, run)) - mono for run in runs]
            if self.paused or self.draining:
                continue
            if self.queue[task.id] and (self._total() >= self.max_children or len(runs) >= task.max_parallel):
                continue  # only the end of a child lets it start
            if (moment := self._next(task, now)) is not None:
                waits.append((moment - clock).total_seconds())
        return max(0.05, min(waits))


def _look(task_id: str, run: Running, mono: float) -> bool:
    """Read the child's memory and CPU time if a look is due; whether it was."""
    if mono < run.look_at:
        return False
    run.rss_mb = run.child.rss_mb()
    _credit_cpu(task_id, run)
    run.look_every = LOOK_FIRST if run.rss_mb is None else min(run.look_every * 2, LOOK_MAX)
    run.look_at, run.check_at = mono + run.look_every, mono + CHECK_GAP
    return True


def _credit_cpu(task_id: str, run: Running) -> None:
    """Credit what the child's process tree used since the last look to the job's bucket `job <module>:<job>`.

    A last time after the child ended, when the system knows what it used. Descendants that ended between two looks
    without the child waiting for them take their CPU time with them; only growth is credited, never a drop.
    """
    total = run.child.cpu_seconds()
    if total is None or total <= run.cpu_credited:
        return
    activity.credit(BucketKey("job", task_id), total - run.cpu_credited)
    run.cpu_credited = total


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
