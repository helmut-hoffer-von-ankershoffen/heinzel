"""The resident scheduler with a fake wall clock, a fake monotonic clock and fake children (ADR 0169)."""

import json
import signal
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import CatchUp
from heinzel.modules.system.daemon import _schedule as schedule
from heinzel.modules.system.daemon._scheduler import (
    ADMIT_RETRY,
    BACKOFF_MAX,
    DRAIN_SECONDS,
    EXIT_INACTIVE,
    LOOK_FIRST,
    LOOK_MAX,
    QUARANTINE_AFTER,
    RESIDENT_INACTIVE,
    RESIDENT_THROTTLE,
    Scheduler,
)
from heinzel.modules.system.daemon._task_state import TRIAL_AFTER, Task, TaskState
from heinzel.services.core import _activity_recorder as activity
from heinzel.spec._activity import BucketKey

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BERLIN = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 10, 5, 10, 0, 30, tzinfo=BERLIN)


class Clocks:
    """A wall clock and a monotonic clock that move together, unless `sleep_machine` moves only the wall."""

    def __init__(self, now: datetime = T0) -> None:
        self.now = now
        self.mono = 1000.0

    def wall(self) -> datetime:
        return self.now

    def monotonic(self) -> float:
        return self.mono

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)
        self.mono += seconds

    def sleep_machine(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class FakeChild:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.code: int | None = None
        self.memory: float | None = 40.0
        self.cpu: float | None = 0.0
        self.waited: float | None = None
        self.said: bytes | None = None
        self.killed = False
        self.terminated = False

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True
        self.code = -9

    def rss_mb(self) -> float | None:
        return self.memory

    def known_mb(self) -> float:
        return self.memory or 0.0

    def waited_seconds(self) -> float | None:
        return self.waited

    def cpu_seconds(self) -> float | None:
        return self.cpu

    def word(self) -> bytes | None:
        return self.said


class Spawner:
    def __init__(self) -> None:
        self.started: list[tuple[str, datetime | None, FakeChild]] = []

    def __call__(self, task: str, slot: datetime | None) -> FakeChild:
        child = FakeChild(100 + len(self.started))
        self.started.append((task, slot, child))
        return child

    def ids(self) -> list[str]:
        return [task for task, _slot, _child in self.started]

    def live(self, task: str | None = None) -> list[FakeChild]:
        return [c for t, _s, c in self.started if c.code is None and (task is None or t == task)]

    def finish(self, task: str | None = None, code: int = 0) -> None:
        for child in self.live(task):
            child.code = code


@pytest.fixture
def clocks() -> Clocks:
    return Clocks()


@pytest.fixture
def spawner() -> Spawner:
    return Spawner()


@pytest.fixture
def make(clocks, spawner, tmp_path):
    def build(*tasks: Task, **options) -> Scheduler:
        options.setdefault("state_path", tmp_path / "scheduler.json")
        return Scheduler(
            tasks=tasks,
            spawner=spawner,
            clock=clocks.wall,
            monotonic=clocks.monotonic,
            zone=BERLIN,
            version="1.0",
            **options,
        )

    return build


MINUTELY = Task(id="example:minutely", trigger="cron", schedule="* * * * *")


def test_a_new_cron_task_waits_for_its_next_slot_and_never_replays_history(make, clocks, spawner):
    scheduler = make(MINUTELY)
    scheduler.step()
    assert spawner.started == []
    clocks.advance(30)
    scheduler.step()
    assert spawner.started[0][:2] == ("example:minutely", datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN))


def test_an_interval_task_runs_on_a_fixed_grid(make, clocks, spawner):
    every = Task(id="example:often", trigger="every", every=timedelta(seconds=20))
    scheduler = make(every)
    for _ in range(6):
        scheduler.step()
        spawner.finish()
        clocks.advance(10)
    slots = [slot for _task, slot, _child in spawner.started]
    assert slots == [
        datetime(2026, 10, 5, 10, 0, 40, tzinfo=BERLIN),
        datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN),
        datetime(2026, 10, 5, 10, 1, 20, tzinfo=BERLIN),
    ]
    assert all(slot is not None and slot.second % 20 == 0 for slot in slots)


def test_the_sleep_is_until_the_next_slot_and_at_most_thirty_seconds(make, clocks):
    clocks.now += timedelta(seconds=15)
    assert make(MINUTELY).step() == pytest.approx(15)
    hourly = Task(id="example:hourly", trigger="cron", schedule="0 * * * *")
    assert make(hourly).step() == 30.0


def test_a_slot_due_while_the_task_runs_is_skipped_by_default(make, clocks, spawner):
    scheduler = make(MINUTELY)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    clocks.advance(60)
    scheduler.step()
    assert spawner.ids() == ["example:minutely"]
    assert scheduler.states["example:minutely"].skipped == 1


def test_overlap_queue_runs_the_slot_after_the_running_one(make, clocks, spawner):
    queued = Task(id="example:queued", trigger="cron", schedule="* * * * *", overlap="queue")
    scheduler = make(queued)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    clocks.advance(60)
    scheduler.step()
    assert len(spawner.started) == 1
    spawner.finish()
    clocks.advance(1)
    scheduler.step()
    assert [slot.minute for _t, slot, _c in spawner.started if slot] == [1, 2]


def test_max_parallel_lets_runs_of_one_task_overlap(make, clocks, spawner):
    wide = Task(id="example:wide", trigger="cron", schedule="* * * * *", max_parallel=2)
    scheduler = make(wide)
    for _ in range(4):
        scheduler.step()
        clocks.advance(30)
    assert len(spawner.live()) == 2


@pytest.mark.parametrize(("listeners", "expected"), [(0, (0, 4)), (1, (1, 3)), (4, (4, 2)), (5, (5, 2)), (9, (6, 2))])
def test_automatic_capacity_keeps_room_for_due_jobs(make, clocks, spawner, listeners, expected):
    kept, scheduled = expected
    residents = [Task(id=f"example:listen{i}", trigger="resident") for i in range(listeners)]
    jobs = [Task(id=f"example:job{i}", trigger="cron", schedule="* * * * *") for i in range(5)]
    scheduler = make(*residents, *jobs)
    scheduler.step()
    assert len(spawner.live()) == kept
    clocks.advance(30)
    scheduler.step()
    assert len(spawner.live()) == kept + scheduled
    assert len([name for name in spawner.ids() if name.startswith("example:job")]) == scheduled
    assert scheduler.step() > 0.05, "with every slot busy the next child check sets the wait"


@pytest.mark.parametrize("stopped", ["pause", "drain"])
def test_open_scheduled_slots_do_not_override_pause_or_drain(make, clocks, spawner, stopped):
    residents = [Task(id=f"example:listen{i}", trigger="resident") for i in range(5)]
    due = Task(id="example:job", trigger="cron", schedule="* * * * *")
    scheduler = make(*residents, due)
    scheduler.step()
    assert len(spawner.live()) == 5
    if stopped == "pause":
        scheduler.paused = True
    else:
        scheduler.request_drain()
    clocks.advance(30)
    scheduler.step()
    assert spawner.ids() == [task.id for task in residents]


@pytest.mark.parametrize(("cap", "scheduled"), [(1, 0), (4, 0), (6, 1), (12, 4)])
def test_an_explicit_cap_still_counts_listeners_and_scheduled_children(make, clocks, spawner, cap, scheduled):
    residents = [Task(id=f"example:listen{i}", trigger="resident") for i in range(5)]
    jobs = [Task(id=f"example:job{i}", trigger="cron", schedule="* * * * *") for i in range(4)]
    scheduler = make(*residents, *jobs, max_children=cap)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    assert len(spawner.live()) == min(5, cap) + scheduled
    assert len([name for name in spawner.ids() if name.startswith("example:job")]) == scheduled


def test_the_global_cap_holds_tasks_back_until_a_child_ends(make, clocks, spawner):
    tasks = [Task(id=f"example:t{index}", trigger="cron", schedule="* * * * *") for index in range(3)]
    scheduler = make(*tasks, max_children=2)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    assert len(spawner.live()) == 2
    spawner.finish("example:t0")
    clocks.advance(1)
    scheduler.step()
    assert sorted(spawner.ids()) == ["example:t0", "example:t1", "example:t2"]


def test_a_task_held_back_by_the_cap_becomes_overdue(make, clocks, spawner):
    tasks = [Task(id=f"example:t{index}", trigger="cron", schedule="0 11 * * *") for index in range(2)]
    scheduler = make(*tasks, max_children=1)
    scheduler.step()
    clocks.advance(3600)
    scheduler.step()
    clocks.advance(180)
    scheduler.step()
    overdue = {task.id: task.overdue for task in scheduler.snapshot()}
    assert sorted(overdue.values()) == [False, True]


def test_a_crash_backs_off_doubling_up_to_fifteen_minutes(make, clocks, spawner):
    every = Task(id="example:often", trigger="every", every=timedelta(seconds=1))
    scheduler = make(every)
    scheduler.step()
    waits = []
    for _ in range(QUARANTINE_AFTER - 1):
        clocks.advance(1)
        scheduler.step()
        spawner.finish(code=3)
        clocks.advance(0.5)
        scheduler.step()
        state = scheduler.states["example:often"]
        assert state.backoff_until is not None
        waits.append((state.backoff_until - clocks.now).total_seconds())
        clocks.advance(waits[-1])
    assert waits == [1, 2, 4, 8]
    assert scheduler.states["example:often"].last_error == "exited with 3"
    scheduler.states["example:often"].failures = 30
    clocks.advance(1)
    scheduler.step()
    spawner.finish(code=1)
    scheduler.step()
    assert scheduler.states["example:often"].backoff_until == clocks.now + BACKOFF_MAX


def test_five_crashes_in_a_row_quarantine_a_task_until_the_next_version(make, clocks, spawner, tmp_path):
    resident = Task(id="org:resident", trigger="resident")
    scheduler = make(resident)
    for _ in range(QUARANTINE_AFTER):
        scheduler.step()
        spawner.finish(code=1)
        clocks.advance(1)
        scheduler.step()
        clocks.advance(BACKOFF_MAX.total_seconds())
    assert scheduler.states["org:resident"].quarantined == "1.0"
    count = len(spawner.started)
    scheduler.step()
    assert len(spawner.started) == count
    assert scheduler.snapshot()[0].quarantined
    assert make(resident).states["org:resident"].quarantined == "1.0"
    later = Scheduler(
        tasks=[resident],
        spawner=spawner,
        clock=clocks.wall,
        monotonic=clocks.monotonic,
        zone=BERLIN,
        version="1.1",
        state_path=tmp_path / "scheduler.json",
    )
    assert later.states["org:resident"].quarantined is None


@pytest.mark.parametrize("other", ["0.6.9", "0.6.4"], ids=["update", "downgrade"])
def test_another_version_of_the_jobs_plugin_lifts_its_quarantine_and_no_other(make, clocks, spawner, other):
    def tasks(sm):
        return (
            Task(id="sm:release-notices", trigger="resident", release=f"heinzel-sm {sm}"),
            Task(id="issues:watch", trigger="resident", release="heinzel-issues 0.3.3"),
        )

    scheduler = make(*tasks("0.6.5"))
    for _ in range(QUARANTINE_AFTER):
        scheduler.step()
        for _task, _slot, child in spawner.started:
            child.code = 1
        clocks.advance(1)
        scheduler.step()
        clocks.advance(BACKOFF_MAX.total_seconds())
    assert [status.quarantined for status in scheduler.snapshot()] == [True, True]
    assert [status.quarantined for status in make(*tasks("0.6.5")).snapshot()] == [True, True]
    updated = make(*tasks(other))
    assert [status.quarantined for status in updated.snapshot()] == [False, True]
    before = len(spawner.started)
    updated.step()
    assert spawner.ids()[before:] == ["sm:release-notices"]


OFTEN = Task("slack:listen", "cron", "*/5 * * * *", timeout=timedelta(minutes=2))


class Runs:
    """Children that end by themselves: each start takes the next outcome (seconds, exit code), the last for ever."""

    def __init__(self, clocks, *outcomes):
        self.clocks, self.outcomes, self.started = clocks, list(outcomes), []

    def __call__(self, task, slot):
        seconds, code = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        child, ends = FakeChild(100 + len(self.started)), self.clocks.mono + seconds
        child.poll = lambda: child.code if child.code is not None else code if self.clocks.mono >= ends else None
        self.started.append((self.clocks.now, slot, child))
        return child


HANGS, SLOW, CRASH, WORKS = (9999, 0), (120, 124), (1, 1), (10, 0)
"""Killed by the supervisor, ended by its own time limit (EXIT_TIMED_OUT), crashed, fine."""
STOPPED = 0.8
"""The hours after which five runs of `OFTEN` that all took too long have stopped it: it waits longer after each."""


@pytest.fixture
def play(clocks, tmp_path):
    """A scheduler over one task whose runs end as told, and a way to let hours pass."""

    def build(*outcomes, task=OFTEN, saved=False):
        runs = Runs(clocks, *outcomes)
        scheduler = Scheduler(
            tasks=[task],
            spawner=runs,
            clock=clocks.wall,
            monotonic=clocks.monotonic,
            zone=BERLIN,
            version="1.0",
            state_path=tmp_path / "scheduler.json" if saved else None,
        )

        def hours(count):
            end = clocks.mono + count * 3600
            while clocks.mono < end:
                clocks.advance(max(0.05, min(scheduler.step(), end - clocks.mono)))
            return scheduler.snapshot()[0]

        return SimpleNamespace(scheduler=scheduler, runs=runs, hours=hours, state=scheduler.states[task.id])

    return build


@pytest.mark.parametrize("slow", [HANGS, SLOW], ids=["killed", "ended-itself"])
def test_a_job_that_a_busy_machine_stopped_runs_again_once_a_trial_finishes_in_time(play, slow):
    """However the time limit ended the runs; the child's own limit is 30 s shorter, so that is the usual way."""
    game = play(*[slow] * 6, WORKS)
    status = game.hours(STOPPED)
    assert (status.quarantined, len(game.runs.started)) == (True, 5)
    stopped = game.state.last_end
    game.hours(2.2)
    first, second = game.runs.started[5][0], game.runs.started[6][0]
    assert timedelta(hours=1) <= first - stopped < timedelta(hours=1, minutes=5)
    assert first + timedelta(hours=1) < second < first + timedelta(hours=1, minutes=8)  # still slow, then it worked
    status = game.hours(1)
    assert (status.quarantined, status.failing, status.error) == (False, False, None)
    assert len(game.runs.started) > 7 + 10  # back on its schedule of every five minutes


def test_three_days_of_hanging_trials_never_end_the_scheduler(play):
    game = play(HANGS)
    status = game.hours(72)  # without its cap the backoff overflowed after 45
    assert status.quarantined
    assert 60 < len(game.runs.started) <= 77  # one an hour
    assert game.state.failures == QUARANTINE_AFTER
    game.state.lift()  # and a job that fails for ever outside a quarantine has a backoff that stays finite
    game.state.failures = 5000
    game.scheduler._failed(OFTEN.id, game.state, game.scheduler.clock(), "exited with 1")
    assert game.state.backoff_until - game.scheduler.clock() == BACKOFF_MAX


@pytest.mark.parametrize(
    "outcomes",
    [[CRASH] * 4 + [HANGS], [CRASH] * 4 + [SLOW], [SLOW, SLOW, CRASH, SLOW, SLOW], [CRASH] * 5],
    ids=["then-killed", "then-timed-out", "one-crash", "crashes"],
)
def test_one_crash_in_the_row_that_stopped_a_job_means_no_trial(play, outcomes):
    game = play(*outcomes, WORKS)
    game.hours(1)
    assert game.state.quarantined
    status = game.hours(12)
    assert (len(game.runs.started), status.quarantined, status.next) == (5, True, None)


def test_a_run_too_large_ends_the_trials(play):
    game = play(HANGS)
    game.hours(STOPPED)
    while len(game.runs.started) == 5:
        game.hours(1 / 60)
    game.runs.started[-1][2].memory = 900.0
    status = game.hours(12)
    assert (len(game.runs.started), status.quarantined, status.next) == (6, True, None)
    assert "MB above" in status.error


def test_an_older_parallel_run_neither_starts_trials_nor_lifts_the_quarantine(play):
    """Five crashes stop the job; a run from before then reaches its limit, or works."""
    task = replace(OFTEN, schedule="* * * * *", max_parallel=2, timeout=timedelta(minutes=30))
    for older in (HANGS, (1500, 0)):
        game = play(older, CRASH, task=task)
        status = game.hours(8)
        assert (status.quarantined, status.error, status.next) == (True, "exited with 1", None)
        assert len(game.runs.started) == 6


def test_slots_that_waited_are_dropped_by_a_quarantine(play):
    task = replace(OFTEN, schedule="* * * * *", overlap="queue", catch_up=CatchUp.ALL, timeout=timedelta(minutes=9))
    game = play(*[(200, 1)] * 5, WORKS, task=task)  # each crash takes over three minutes: slots pile up
    status = game.hours(5)
    assert (status.quarantined, len(game.runs.started), status.overdue) == (True, 5, False)


@pytest.mark.parametrize("slow", [HANGS, SLOW])
def test_a_trial_is_one_run_also_for_a_job_that_makes_up_for_every_slot(play, slow):
    game = play(slow, task=replace(OFTEN, overlap="queue", catch_up=CatchUp.ALL))
    game.hours(1)
    before = len(game.runs.started)
    game.hours(6)
    trials = game.runs.started[before:]
    assert 5 <= len(trials) <= 6
    assert all(start - slot < timedelta(minutes=5) for start, slot, _child in trials)  # its newest slot


def test_a_trial_and_the_time_of_the_next_one_are_told(play):
    game = play(HANGS)
    status = game.hours(STOPPED)
    assert status.quarantined
    assert (status.trial, status.next) == (False, game.state.last_end + TRIAL_AFTER)
    rare = play(HANGS, task=replace(OFTEN, id="example:rare", schedule="0 */3 * * *"))
    status = rare.hours(18)  # five runs, from 12:00 to midnight, and a failed trial at 03:00
    assert (status.quarantined, len(rare.runs.started)) == (True, 6)
    assert (status.next.hour, status.next.minute) == (6, 0)  # a rare job is tried at its next time, not hourly
    game = play(HANGS)
    while not (status := game.hours(1 / 60)).trial:
        pass
    assert (status.quarantined, status.running, status.next) == (True, 1, None)


def test_a_clock_that_was_ahead_holds_no_trial_back(play, clocks):
    game = play(*[HANGS] * 5, WORKS)
    game.hours(STOPPED)
    game.state.last_end = clocks.now + timedelta(days=30)
    assert game.hours(0.2).quarantined is False


def test_a_trial_that_waits_for_admission_does_not_spin(play):
    game = play(HANGS)
    game.hours(STOPPED)
    game.scheduler.admit = lambda: False
    game.hours(1.1)
    assert game.scheduler.queue[OFTEN.id]
    assert game.scheduler.step() >= 1


def test_the_reason_for_a_quarantine_survives_a_restart_and_a_shutdown_during_a_trial(play, clocks):
    game = play(HANGS, saved=True)
    while not game.hours(1 / 60).trial:
        pass
    assert game.scheduler.drain(clocks.advance, seconds=1) == [OFTEN.id]
    again = play(WORKS, saved=True)
    status = again.hours(0.5)
    assert (status.quarantined, status.error, again.runs.started) == (True, "killed: ran longer than 0:02:00", [])
    assert again.hours(1).quarantined is False


def test_timeouts_counted_by_an_older_hz_do_not_stop_a_job_without_trials(play, tmp_path):
    """0.9.99rc31 wrote how often a job failed in a row, but not that all of it were timeouts."""
    state = {"last_slot": "2026-10-05T10:00:00+02:00", "failures": 4, "backoff_until": None, "quarantined": None}
    state |= {"quarantined_at": None, "last_start": "2026-10-05T09:55:00+02:00", "last_exit": -9, "skipped": 29}
    state |= {"last_end": "2026-10-05T09:57:30+02:00", "last_error": "killed: ran longer than 0:02:00"}
    written = {"version": 1, "tasks": {OFTEN.id: state | {"restart_at": None}}}
    (tmp_path / "scheduler.json").write_text(json.dumps(written))
    game = play(*[HANGS] * 5, WORKS, saved=True)
    status = game.hours(0.2)
    assert (status.quarantined, game.state.skipped) == (False, 29)  # one more timeout is the first that counts
    status = game.hours(0.6)
    assert status.quarantined
    assert status.next is not None
    assert game.hours(1.1).quarantined is False


def test_an_error_in_one_jobs_bookkeeping_stays_with_that_job(make, clocks, spawner, monkeypatch):
    broken, fine = Task("a:broken", "cron", "* * * * *"), Task("b:fine", "cron", "* * * * *")
    scheduler = make(broken, fine)
    scheduler.step()
    clocks.advance(60)
    scheduler.step()
    ended = Scheduler._ended

    def fail(self, task_id, *args, **more):
        if task_id == broken.id:
            message = "days=1000000000"
            raise OverflowError(message)
        ended(self, task_id, *args, **more)

    monkeypatch.setattr(Scheduler, "_ended", fail)
    for _ in range(10):
        spawner.finish()
        scheduler.step()
        clocks.advance(60)
    assert spawner.ids().count(fine.id) >= 9
    assert spawner.ids().count(broken.id) == 1  # it waits a quarter of an hour
    assert scheduler.drain(clocks.advance, seconds=1) is not None
    monkeypatch.setattr(schedule, "latest_due", lambda *_: 1 / 0)
    monkeypatch.setattr(schedule, "next_due", lambda *_: 1 / 0)
    assert make(broken, fine).step() > 0
    assert len(scheduler.snapshot()) == 2


def test_resume_lifts_a_quarantine(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.states["org:resident"].quarantined = "1.0"
    assert scheduler.resume("org:resident")
    assert not scheduler.resume("org:nothing")
    scheduler.step()
    assert spawner.ids() == ["org:resident"]


def test_a_resident_task_is_started_again_when_it_exits_throttled(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.step()
    assert spawner.started[0][1] is None
    clocks.advance(2)
    spawner.finish()
    scheduler.step()
    assert len(spawner.started) == 1
    clocks.advance(RESIDENT_THROTTLE.total_seconds())
    scheduler.step()
    assert len(spawner.started) == 2
    clocks.advance(60)
    spawner.finish()
    scheduler.step()
    assert len(spawner.started) == 3


def test_a_resident_task_with_nothing_to_do_waits_five_minutes(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.step()
    clocks.advance(60)
    spawner.finish(code=EXIT_INACTIVE)
    scheduler.step()
    clocks.advance(RESIDENT_INACTIVE.total_seconds() - 1)
    scheduler.step()
    assert len(spawner.started) == 1
    clocks.advance(1)
    scheduler.step()
    assert len(spawner.started) == 2
    assert not scheduler.snapshot()[0].failing


def test_a_hung_child_is_killed_after_its_timeout_and_the_others_go_on(make, clocks, spawner):
    slow = Task(id="example:slow", trigger="cron", schedule="* * * * *", timeout=timedelta(seconds=10))
    resident = Task(id="org:resident", trigger="resident")
    scheduler = make(slow, resident)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    clocks.advance(41)
    scheduler.step()
    hung = spawner.started[1][2]
    assert hung.killed
    assert scheduler.states["example:slow"].last_error == "killed: ran longer than 0:00:10"
    assert spawner.live("org:resident")


def test_a_child_over_the_memory_limit_is_killed_and_recorded(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"), memory_limit_mb=100)
    scheduler.step()
    spawner.started[0][2].memory = 600
    clocks.advance(1)
    scheduler.step()
    assert spawner.started[0][2].killed
    assert scheduler.states["org:resident"].last_error == "killed: 600 MB above 100"


class Credits:
    """A recorder that keeps what the scheduler credits."""

    def __init__(self) -> None:
        self.credits: list[tuple[BucketKey, float]] = []

    def credit(self, bucket: BucketKey, cpu_seconds: float) -> None:
        self.credits.append((bucket, cpu_seconds))


def test_the_cpu_of_a_child_is_credited_to_its_job_bucket_as_growth_only(make, clocks, spawner):
    seen = Credits()
    previous = activity.install(seen)  # type: ignore[arg-type]
    try:
        scheduler = make(Task(id="org:resident", trigger="resident"))
        scheduler.step()
        child = spawner.started[0][2]
        child.cpu = 2.0
        clocks.advance(1)
        scheduler.step()
        child.cpu = 1.5  # a descendant ended: the total dropped, nothing is credited
        clocks.advance(1)
        scheduler.step()
        child.cpu = 3.0
        clocks.advance(1)
        scheduler.step()
        child.cpu = None  # unknown
        clocks.advance(1)
        scheduler.step()
    finally:
        activity.install(previous)
    assert seen.credits == [(BucketKey("job", "org:resident"), 2.0), (BucketKey("job", "org:resident"), 1.0)]


def test_drain_starts_nothing_new_and_kills_what_outlasts_it(make, clocks, spawner):
    every = Task(id="example:often", trigger="every", every=timedelta(seconds=1))
    resident = Task(id="org:resident", trigger="resident")
    scheduler = make(every, resident)
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    killed = scheduler.drain(sleep=clocks.advance, seconds=5)
    by_task = {task: child for task, _slot, child in spawner.started}
    assert by_task["org:resident"].terminated  # the resident one is asked to stop
    assert not by_task["example:often"].terminated
    assert sorted(killed) == ["example:often", "org:resident"]
    count = len(spawner.started)
    clocks.advance(5)
    scheduler.step()
    assert len(spawner.started) == count


def _drain_with(make, clocks, spawner, code):
    """One supervisor life: the resident job starts, the service stops, and the job ends with `code` (None: hangs)."""
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.step()

    def sleep(seconds):
        clocks.advance(max(seconds, 0.1))
        if code is not None:
            spawner.finish("org:resident", code)

    scheduler.drain(sleep=sleep, seconds=60)
    clocks.advance(3600)  # past any backoff
    return scheduler.states["org:resident"]


def test_planned_restarts_never_count_as_failures_of_a_resident_job(make, clocks, spawner):
    for _ in range(QUARANTINE_AFTER + 2):
        state = _drain_with(make, clocks, spawner, -signal.SIGTERM)
        assert (state.failures, state.quarantined, state.last_error) == (0, None, None)
    assert state.last_exit == -signal.SIGTERM
    assert len(spawner.started) == QUARANTINE_AFTER + 2  # each new supervisor started it again


@pytest.mark.parametrize("code", [3, -signal.SIGSEGV, None])
def test_a_resident_job_that_crashes_or_hangs_during_the_shutdown_still_counts(make, clocks, spawner, code):
    for count in range(1, QUARANTINE_AFTER + 1):
        assert _drain_with(make, clocks, spawner, code).failures == count
    assert _drain_with(make, clocks, spawner, code).quarantined == "1.0"


def test_a_planned_stop_leaves_earlier_crashes_counted(make, clocks, spawner):
    assert _drain_with(make, clocks, spawner, 3).failures == 1
    assert _drain_with(make, clocks, spawner, -signal.SIGTERM).failures == 1
    assert _drain_with(make, clocks, spawner, 3).failures == 2


def test_a_job_someone_else_ended_before_the_shutdown_asked_counts(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.step()
    spawner.finish("org:resident", -signal.SIGTERM)
    scheduler.drain(sleep=clocks.advance, seconds=5)
    assert scheduler.states["org:resident"].last_error == "exited with -15"


def test_drain_ends_early_when_the_children_finish(make, clocks, spawner):
    scheduler = make(Task(id="org:resident", trigger="resident"))
    scheduler.step()

    def sleep(seconds):
        clocks.advance(seconds)
        spawner.finish()

    assert scheduler.drain(sleep=sleep, seconds=60) == []
    assert clocks.mono < 1001


def test_scheduled_children_start_only_while_admitted_and_release_when_idle(make, clocks, spawner):
    calls = []
    admitted = [False]

    def admit():
        calls.append("admit")
        return admitted[0]

    every = Task(id="example:often", trigger="every", every=timedelta(seconds=1))
    scheduler = make(every, admit=admit, release=lambda: calls.append("free"))
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    assert spawner.started == []
    assert calls == ["admit"]  # a refusal is not asked again at once
    admitted[0] = True
    clocks.advance(ADMIT_RETRY.total_seconds())
    scheduler.step()
    scheduler.step()
    spawner.finish()
    scheduler.step()
    assert calls == ["admit", "admit", "free"]


def test_no_further_child_starts_beside_running_ones_once_an_installation_waits(make, clocks, spawner):
    """The Pro, 25 Dec: an installation began between two starts, and the later job found half of the files."""
    calls = []
    gate = [True]
    slow = Task(id="example:slow", trigger="every", every=timedelta(seconds=1))
    late = Task(id="example:late", trigger="every", every=timedelta(seconds=2))
    scheduler = make(
        slow,
        late,
        admit=lambda: calls.append("admit") or True,
        admit_resident=lambda: gate[0],
        release=lambda: calls.append("free"),
    )
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    assert spawner.ids() == ["example:slow"]
    gate[0] = False
    clocks.advance(1)
    scheduler.step()
    assert spawner.ids() == ["example:slow"]
    spawner.finish()
    scheduler.step()
    assert calls == ["admit", "free"]  # the installation that waits gets the lock


def test_resident_children_never_hold_the_tick_lock(make, clocks, spawner):
    calls = []
    allowed = [False]
    scheduler = make(
        Task(id="org:resident", trigger="resident"),
        admit=lambda: calls.append("admit") or True,
        admit_resident=lambda: allowed[0],
    )
    scheduler.step()
    assert spawner.started == []
    allowed[0] = True
    clocks.advance(ADMIT_RETRY.total_seconds())
    scheduler.step()
    assert spawner.ids() == ["org:resident"]
    assert calls == []


RESIDENT = Task(id="org:resident", trigger="resident")


def test_a_paused_scheduler_starts_nothing(make, spawner):
    scheduler = make(RESIDENT)
    scheduler.paused = True
    scheduler.step()
    assert spawner.started == []


def test_a_pause_ends_the_resident_job_and_lets_any_other_run_finish(make, clocks, spawner):
    """A resident job, such as the meeting reminders, never ends on its own: it went on through a pause."""
    scheduler = make(RESIDENT, MINUTELY)
    scheduler.step()
    clocks.advance(60)
    scheduler.step()
    [resident], [other] = spawner.live("org:resident"), spawner.live(MINUTELY.id)
    scheduler.paused = True
    scheduler.step()
    assert (resident.terminated, other.terminated) == (True, False)

    resident.terminated = False
    scheduler.step()
    assert not resident.terminated  # asked once

    spawner.finish("org:resident", -signal.SIGTERM)
    spawner.finish(MINUTELY.id)
    count = len(spawner.started)
    for _ in range(20):
        clocks.advance(60)
        scheduler.step()
    assert len(spawner.started) == count
    assert [(status.running, status.overdue, status.failing) for status in scheduler.snapshot()] == [
        (0, False, False)
    ] * 2


def test_after_a_pause_each_job_starts_once(make, clocks, spawner):
    scheduler = make(RESIDENT, MINUTELY)
    scheduler.step()
    scheduler.paused = True
    scheduler.step()
    spawner.finish("org:resident", -signal.SIGTERM)
    clocks.advance(3600)
    scheduler.step()
    before = len(spawner.started)
    scheduler.paused = False
    scheduler.step()
    assert sorted(spawner.ids()[before:]) == sorted([RESIDENT.id, MINUTELY.id])  # not one for each missed minute


def test_a_resident_job_that_ignores_the_pause_is_killed(make, clocks, spawner):
    scheduler = make(RESIDENT)
    scheduler.step()
    [child] = spawner.live()
    scheduler.paused = True
    assert scheduler.step() <= DRAIN_SECONDS
    clocks.advance(DRAIN_SECONDS - 1)
    scheduler.step()
    assert not child.killed
    clocks.advance(1)
    scheduler.step()
    assert child.killed
    state = scheduler.states[RESIDENT.id]
    assert (state.failures, state.last_exit, scheduler.running[RESIDENT.id]) == (0, -signal.SIGKILL, [])


def test_a_resume_waits_for_the_end_of_the_run_the_pause_stopped(make, clocks, spawner):
    scheduler = make(RESIDENT)
    scheduler.step()
    scheduler.paused = True
    scheduler.step()
    scheduler.paused = False
    clocks.advance(1)
    scheduler.step()
    assert len(spawner.started) == 1  # never two of it at once
    spawner.finish(code=-signal.SIGTERM)
    scheduler.step()
    assert len(spawner.live()) == 1


def test_pauses_never_count_as_failures_of_a_resident_job(make, clocks, spawner):
    scheduler = make(RESIDENT)
    for _ in range(QUARANTINE_AFTER + 2):
        scheduler.paused = False
        scheduler.step()
        assert len(spawner.live()) == 1
        scheduler.paused = True
        scheduler.step()
        spawner.finish(code=-signal.SIGTERM)
        scheduler.step()
    state = scheduler.states[RESIDENT.id]
    assert (state.failures, state.quarantined, state.backoff_until) == (0, None, None)


def test_a_resident_job_that_crashes_as_the_pause_ends_it_still_counts(make, spawner):
    scheduler = make(RESIDENT)
    scheduler.step()
    scheduler.paused = True
    scheduler.step()
    spawner.finish(code=3)
    scheduler.step()
    assert scheduler.states[RESIDENT.id].last_error == "exited with 3"


def test_what_waits_for_the_resume_is_not_overdue(make, clocks, spawner):
    scheduler = make(RESIDENT, MINUTELY, max_children=1)
    scheduler.step()
    clocks.advance(60)
    scheduler.step()  # the minutely job waits for the one place there is
    scheduler.paused = True
    for _ in range(10):
        clocks.advance(60)
        scheduler.step()
        assert [status.overdue for status in scheduler.snapshot()] == [False, False]


def test_a_wake_from_sleep_is_noticed_and_catch_up_latest_runs_once(make, clocks, spawner):
    scheduler = make(MINUTELY)
    scheduler.step()
    clocks.sleep_machine(3600)
    scheduler.step()
    assert scheduler.wakes == 1
    assert len(spawner.started) == 1
    assert spawner.started[0][1] == datetime(2026, 10, 5, 11, 0, tzinfo=BERLIN)


def test_catch_up_all_replays_every_missed_slot_in_order(make, clocks, spawner):
    every = Task(id="example:all", trigger="cron", schedule="*/10 * * * *", catch_up=CatchUp.ALL, overlap="queue")
    scheduler = make(every)
    scheduler.step()
    clocks.sleep_machine(1800)
    for _ in range(4):
        scheduler.step()
        spawner.finish()
    assert [slot.minute for _t, slot, _c in spawner.started if slot] == [10, 20, 30]


def test_catch_up_skip_drops_a_slot_missed_during_sleep(make, clocks, spawner):
    on_time = Task(id="example:on-time", trigger="cron", schedule="*/10 * * * *", catch_up=CatchUp.SKIP)
    scheduler = make(on_time)
    scheduler.step()
    clocks.sleep_machine(15 * 60)
    scheduler.step()
    assert spawner.started == []
    assert scheduler.states["example:on-time"].skipped == 1


def test_the_seed_continues_from_the_ledger_after_the_tick(make, clocks, spawner):
    scheduler = make(MINUTELY, seed=lambda _task: datetime(2026, 10, 5, 9, 58, tzinfo=BERLIN))
    scheduler.step()
    assert spawner.started[0][1] == datetime(2026, 10, 5, 10, 0, tzinfo=BERLIN)


@pytest.mark.parametrize(
    ("start", "expected"),
    [
        # Spring forward: 02:30 does not exist on 2026-03-29 and runs at 03:30.
        (datetime(2026, 3, 29, 1, 59, tzinfo=BERLIN), [datetime(2026, 3, 29, 3, 30, tzinfo=BERLIN)]),
        # Fall back: 02:30 happens twice on 2026-10-25 and runs once.
        (datetime(2026, 10, 25, 1, 59, tzinfo=BERLIN), [datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)]),
    ],
)
def test_daylight_saving_time_runs_a_wall_clock_slot_once(make, clocks, spawner, start, expected):
    clocks.now = start
    scheduler = make(Task(id="example:night", trigger="cron", schedule="30 2 * * *"))
    scheduler.step()
    for _ in range(4 * 6):
        clocks.advance(600)
        scheduler.step()
        spawner.finish()
    assert [slot for _t, slot, _c in spawner.started] == expected


def test_a_slot_waiting_for_admission_survives_a_restart(make, clocks, spawner):
    """An update can stop the old supervisor after planning but before it could launch a rare job."""
    rare = Task(id="example:rare", trigger="cron", schedule="1 */2 * * *")
    old = make(rare, admit=lambda: False)
    old.step()
    clocks.advance(60)
    old.step()
    assert not spawner.started
    old.drain(clocks.advance)
    clocks.advance(180)
    new = make(rare)
    new.step()
    assert spawner.ids() == [rare.id]
    assert spawner.started[0][1] == T0.replace(minute=1, second=0)
    spawner.finish()
    new.step()
    make(rare).step()
    assert spawner.ids() == [rare.id]


@pytest.mark.parametrize(
    ("policy", "minutes"), [(CatchUp.LATEST, [4]), (CatchUp.ALL, [1, 2, 3, 4]), (CatchUp.SKIP, [])]
)
def test_restart_applies_catch_up_to_waiting_slots(make, clocks, spawner, policy, minutes):
    task = replace(MINUTELY, schedule="1-4 * * * *", catch_up=policy, overlap="queue")
    old = make(task, admit=lambda: False)
    old.step()
    for _ in range(4):
        clocks.advance(60)
        old.step()
    assert not spawner.started
    clocks.advance(180)
    new = make(task)
    for _ in range(5):
        new.step()
        spawner.finish()
    assert [slot.minute for _, slot, _ in spawner.started] == minutes


def test_the_state_survives_a_restart(make, clocks, spawner, tmp_path):
    scheduler = make(MINUTELY)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    spawner.finish(code=2)
    scheduler.step()
    stored = json.loads((tmp_path / "scheduler.json").read_text())["tasks"]["example:minutely"]
    assert stored["failures"] == 1
    assert stored["last_slot"] == datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN).isoformat()
    again = make(MINUTELY)
    assert again.states["example:minutely"].failures == 1
    assert again.states["example:minutely"].last_slot == datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN)


def test_a_damaged_state_file_starts_afresh(make, tmp_path):
    (tmp_path / "scheduler.json").write_text("not json")
    assert make(MINUTELY).states["example:minutely"].failures == 0
    (tmp_path / "scheduler.json").write_text(json.dumps({"tasks": {"example:minutely": {"failures": "x"}}}))
    assert make(MINUTELY).states["example:minutely"].failures == 0


def test_a_spawn_that_fails_counts_as_a_failed_run(make, clocks):
    def broken(_task, _slot):
        msg = "no such file"
        raise OSError(msg)

    scheduler = Scheduler(
        tasks=[Task(id="org:resident", trigger="resident")],
        spawner=broken,
        clock=clocks.wall,
        monotonic=clocks.monotonic,
        zone=BERLIN,
        version="1.0",
    )
    scheduler.step()
    assert scheduler.states["org:resident"].last_error == "could not start: no such file"


def test_the_snapshot_reports_running_memory_and_next(make, clocks, spawner):
    scheduler = make(MINUTELY, Task(id="org:resident", trigger="resident"))
    scheduler.step()
    clocks.advance(LOOK_FIRST)
    scheduler.step()
    minutely, resident = scheduler.snapshot()
    assert (resident.running, resident.rss_mb, resident.next) == (1, 40.0, None)
    assert minutely.next == datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN)
    assert minutely.dump()["next"] == "2026-10-05T10:01:00+02:00"


def test_a_clock_set_far_back_restarts_the_cursor_from_now(make, clocks, spawner):
    scheduler = make(MINUTELY)
    scheduler.states["example:minutely"].last_slot = datetime(2027, 1, 1, tzinfo=UTC)
    scheduler.step()
    clocks.advance(30)
    scheduler.step()
    assert spawner.started[0][1] == datetime(2026, 10, 5, 10, 1, tzinfo=BERLIN)


@pytest.mark.parametrize("trigger", ["resident", "every"])
def test_a_refused_admission_sleeps_instead_of_spinning(make, clocks, spawner, trigger):
    """A gate that stays (Air, 13 Dec: an orphaned mutation marker) once spun the supervisor at 50 ms loops."""
    asked = []

    def refuse():
        asked.append(clocks.now)
        return False

    task = Task(id="org:job", trigger=trigger, every=timedelta(seconds=1) if trigger == "every" else None)
    scheduler = make(task, admit=refuse, admit_resident=refuse)
    clocks.advance(1)
    delays = []
    for _ in range(20):
        delays.append(scheduler.step())
        clocks.advance(delays[-1])
    assert spawner.started == []
    assert min(delays) >= 1.0
    assert sum(delays) >= ADMIT_RETRY.total_seconds() * 2
    gaps = [later - earlier for earlier, later in pairwise(asked)]
    assert gaps[:5] == [timedelta(seconds=seconds) for seconds in (1, 2, 4, 8, 16)]  # a busy lock costs a second
    assert len(gaps) > 5
    assert all(gap == ADMIT_RETRY for gap in gaps[5:])  # a gate that stays is asked twice a minute


def test_a_refused_resident_start_does_not_hold_scheduled_ones(make, clocks, spawner):
    scheduler = make(
        Task(id="org:resident", trigger="resident"),
        Task(id="example:often", trigger="every", every=timedelta(seconds=1)),
        admit_resident=lambda: False,
    )
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    assert spawner.ids() == ["example:often"]


def test_an_admitted_start_makes_the_next_refusal_short_again(make, clocks, spawner):
    answers = [False, False, False, True]
    asked = []

    def admit_resident():
        asked.append(clocks.now)
        return bool(answers) and answers.pop(0)

    scheduler = make(Task(id="org:resident", trigger="resident"), admit_resident=admit_resident)
    for _ in range(200):
        clocks.advance(scheduler.step())
        spawner.finish()  # the resident ends at once, so its restart asks again
        if len(asked) == 6:
            break
    assert len(spawner.started) == 1
    gaps = [later - earlier for earlier, later in pairwise(asked)]
    assert gaps[:3] == [timedelta(seconds=seconds) for seconds in (1, 2, 4)]
    assert gaps[4] == timedelta(seconds=1)  # the refusal after an admitted start waits one second again, not eight


def test_a_clock_set_back_does_not_hold_refused_starts(make, clocks, spawner):
    """The retry time is a wall-clock time: set back by an hour it would hold every start for that hour."""
    allowed = [False]
    scheduler = make(Task(id="org:resident", trigger="resident"), admit_resident=lambda: allowed[0])
    scheduler.step()
    assert spawner.started == []
    allowed[0] = True
    clocks.sleep_machine(-3600)
    clocks.advance(1)
    scheduler.step()
    assert spawner.ids() == ["org:resident"]


def test_a_quarantine_keeps_its_time_and_reason_until_it_is_lifted(make, clocks, spawner):
    task = Task(id="example:often", trigger="every", every=timedelta(seconds=1), max_parallel=2)
    scheduler = make(task)
    state = scheduler.states[task.id]
    state.failures = QUARANTINE_AFTER - 1
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    clocks.advance(1)
    scheduler.step()
    failing, working = (child for _task, _slot, child in spawner.started)
    failing.code = 1
    scheduler.step()
    since = clocks.now
    clocks.advance(60)
    working.code = 0  # a parallel run that still worked
    scheduler.step()
    [status] = scheduler.snapshot()
    assert (status.quarantined, status.quarantined_since, status.error) == (True, since, "exited with 1")
    [stored] = make(task).snapshot()
    assert stored.quarantined_since == since
    scheduler.resume(task.id)
    assert scheduler.snapshot()[0].quarantined_since is None


def test_a_quarantine_from_before_its_time_was_kept_counts_from_the_last_run():
    ended = "2026-12-17T10:00:00+01:00"
    assert TaskState.load({"quarantined": "1.0", "last_end": ended}).quarantined_at == datetime.fromisoformat(ended)
    assert TaskState.load({"last_end": ended}).quarantined_at is None


RESIDENT = Task(id="org:resident", trigger="resident")


def _run(scheduler, clocks, seconds: float) -> list[float]:
    """Drive the loop as the supervisor does: sleep as long as each step says, but ask `wants_step` every second."""
    delays, end = [], clocks.mono + seconds
    while clocks.mono < end:
        delays.append(_sleep(scheduler, clocks, min(scheduler.step(), end - clocks.mono)))
    scheduler.step()
    return delays


def _sleep(scheduler, clocks, seconds: float) -> float:
    started = clocks.mono
    while not scheduler.wants_step() and (left := started + seconds - clocks.mono) > 0:
        clocks.advance(min(left, 1.0))
    return clocks.mono - started


def test_watching_a_permanent_child_takes_few_looks(make, clocks, spawner):
    scheduler = make(RESIDENT)
    looks = []
    scheduler.step()
    child = spawner.started[0][2]
    child.rss_mb = lambda: looks.append(clocks.mono) or 40.0
    delays = _run(scheduler, clocks, 3600)
    assert len(looks) <= 3600 / LOOK_MAX + 5
    assert len(delays) <= 3600 / LOOK_MAX + 5
    assert max(later - earlier for earlier, later in pairwise(looks)) == LOOK_MAX


@pytest.mark.parametrize("after", [0, 1.5, 8, 100, 1000.5])
def test_a_child_that_grows_at_any_time_is_killed_within_two_seconds(make, clocks, spawner, after):
    scheduler = make(RESIDENT, memory_limit_mb=100)
    _run(scheduler, clocks, after)
    child = spawner.started[0][2]
    child.memory = 600
    grew = clocks.mono
    while not child.killed:
        assert clocks.mono - grew <= 2
        _sleep(scheduler, clocks, scheduler.step())
    assert "600 MB above 100" in scheduler.states["org:resident"].last_error


def test_a_time_limit_is_exact_between_two_looks(make, clocks, spawner):
    task = Task(id="example:hang", trigger="every", every=timedelta(hours=1), timeout=timedelta(seconds=70))
    scheduler = make(task, kill_grace=timedelta(seconds=3))
    scheduler.step()
    while not spawner.started:
        clocks.advance(scheduler.step())
    child, [run] = spawner.started[0][2], scheduler.running[task.id]
    delay = scheduler.step()
    while not child.killed:
        clocks.advance(delay)
        delay = scheduler.step()
    assert clocks.mono - run.started_monotonic == pytest.approx(73, abs=0.06)


def test_a_slot_starts_on_time_while_another_child_runs(make, clocks, spawner):
    scheduler = make(RESIDENT, MINUTELY)
    scheduler.step()
    _run(scheduler, clocks, 30)
    assert spawner.ids() == ["org:resident", "example:minutely"]


def test_the_machine_sleeping_neither_ages_a_child_nor_hides_what_is_due(make, clocks, spawner):
    job = Task(id="example:job", trigger="cron", schedule="* * * * *", overlap="queue")
    scheduler = make(RESIDENT, job, memory_limit_mb=100)
    _run(scheduler, clocks, 40)
    resident, first = (child for _task, _slot, child in spawner.started)
    clocks.sleep_machine(8 * 3600)
    delay = scheduler.step()
    assert scheduler.wakes == 1
    assert not first.killed  # its limit counts the time the machine was awake
    assert delay <= LOOK_MAX
    first.code = 0
    scheduler.step()
    assert spawner.ids() == ["org:resident", "example:job", "example:job"]  # one run for all missed slots
    resident.memory = 600
    _run(scheduler, clocks, LOOK_MAX)
    assert resident.killed


def test_a_full_house_waits_for_a_child_to_end_without_spinning(make, clocks, spawner):
    tasks = [Task(id=f"example:job{i}", trigger="every", every=timedelta(seconds=10)) for i in range(6)]
    scheduler = make(*tasks, max_children=4)
    scheduler.step()
    clocks.advance(10)
    delays = _run(scheduler, clocks, 120)
    assert len(spawner.live()) == 4
    assert len(delays) <= 2 * 120 / LOOK_MAX + 14  # the looks, and the slots of the four that run
    assert not scheduler.wants_step()
    spawner.finish("example:job0")
    assert scheduler.wants_step()
    scheduler.step()
    assert len(spawner.live()) == 4
    assert "example:job4" in spawner.ids()


def test_the_cpu_of_a_child_that_ended_before_the_first_look_is_credited(make, clocks, spawner):
    scheduler = make(RESIDENT)
    scheduler.step()
    child = spawner.started[0][2]
    child.cpu, child.code = 2.5, 0
    run = scheduler.running["org:resident"][0]
    clocks.advance(LOOK_FIRST / 2)
    scheduler.step()
    assert run.cpu_credited == 2.5


def test_a_look_that_finds_less_than_the_check_never_spins(make, clocks, spawner):
    """The check may count a process that took an ended one's id; only a look decides, and once a second at most."""
    scheduler = make(RESIDENT, memory_limit_mb=100)
    scheduler.step()
    child = spawner.started[0][2]
    child.known_mb = lambda: 600.0
    delays = _run(scheduler, clocks, 60)
    assert not child.killed
    assert len(delays) <= 61


def test_a_child_whose_memory_could_not_be_read_is_looked_at_again_in_a_second(make, clocks, spawner):
    scheduler = make(RESIDENT, memory_limit_mb=100)
    _run(scheduler, clocks, 100)
    child = spawner.started[0][2]
    child.memory = None
    _run(scheduler, clocks, LOOK_MAX)
    child.known_mb = lambda: 0.0  # only a look sees it
    child.memory = 600
    _run(scheduler, clocks, 2 * LOOK_FIRST)
    assert child.killed


@pytest.mark.parametrize("busy", [True, False])
def test_a_slot_that_falls_due_during_a_step_starts_at_once(make, clocks, spawner, monkeypatch, busy):
    scheduler = make(*([RESIDENT] if busy else []), MINUTELY)
    clocks.advance(29.995)
    # The step takes from 10:00:59.995 to 10:01:00.005.
    monkeypatch.setattr(Scheduler, "save", lambda _self: clocks.advance(0.01))
    clocks.advance(scheduler.step())
    scheduler.step()
    assert "example:minutely" in spawner.ids()
    assert clocks.now < datetime(2026, 10, 5, 10, 1, 1, tzinfo=BERLIN)


def test_a_child_that_grows_while_the_service_drains_is_killed_for_its_memory(make, clocks, spawner):
    job = Task(id="example:job", trigger="every", every=timedelta(hours=1), timeout=timedelta(hours=1))
    scheduler = make(job, memory_limit_mb=100)
    scheduler.step()
    while not spawner.started:
        clocks.advance(scheduler.step())
    _run(scheduler, clocks, 100)  # the looks are far apart by now
    child = spawner.started[0][2]
    child.memory = 600
    stopping = clocks.mono
    assert scheduler.drain(sleep=clocks.advance, seconds=60) == []
    assert child.killed
    assert clocks.mono - stopping <= 2
    assert "600 MB above 100" in scheduler.states[job.id].last_error


@pytest.mark.parametrize("ahead", [timedelta(minutes=14), timedelta(days=1), timedelta(days=366)])
@pytest.mark.parametrize("code", [0, 1], ids=["ended", "failed"])
def test_a_worker_that_ended_while_the_clock_was_ahead_starts_again_at_once(clocks, make, spawner, ahead, code):
    """The calendar reminders' worker ends every few minutes: it must not wait until the wrong time comes."""
    task = Task(id="org:calendar-reminders", trigger="resident")
    make(task).step()
    scheduler = make(task)
    clocks.sleep_machine(ahead.total_seconds())
    scheduler.step()
    spawner.finish(code=code)
    clocks.advance(1)
    scheduler.step()  # ended now: the next start is planned by the wrong clock
    if spawner.live():
        spawner.finish(code=1)
        scheduler.step()
    assert not spawner.live()
    clocks.sleep_machine(-ahead.total_seconds())
    make(task).step()
    assert spawner.live(task.id)
