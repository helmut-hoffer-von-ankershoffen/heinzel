"""What ends a run of the background service, and when it starts again: its time without the processor, its memory
wherever it is, and no new start at once after a run that was ended (ADR 0169)."""

import os
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.system.daemon import _children, _process_use, _runtime
from heinzel.modules.system.daemon._children import ProcessChild
from heinzel.modules.system.daemon._process_use import WAIT_MAX, ProcessUse, Waiting, process_use
from heinzel.modules.system.daemon._runtime import within
from heinzel.modules.system.daemon._scheduler import BACKOFF_MAX, EXIT_TIMED_OUT, Scheduler
from heinzel.modules.system.daemon._task_state import Task
from heinzel.testing import process_hang, scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

T0 = datetime(2026, 10, 5, 10, 0, 30, tzinfo=UTC)
LIMIT = 150
"""The two minutes of `EVERY_FIVE` and the half a minute in which it could end itself."""
EVERY_FIVE = Task("slack:listen", "cron", "*/5 * * * *", timeout=timedelta(minutes=2))


class Machine:
    """Its clocks, and children that wait for a processor for a share of the time and may end by themselves."""

    def __init__(self) -> None:
        self.mono, self.children = 1000.0, []
        self.share: float | None = 0.0
        self.ends: int | None = None
        self.memory = 40.0

    def wall(self) -> datetime:
        return T0 + timedelta(seconds=self.mono - 1000)

    def start(self, _task: str, slot: datetime | None) -> "Child":
        self.children.append(Child(self, slot))
        return self.children[-1]


class Child:
    def __init__(self, machine: Machine, slot: datetime | None) -> None:
        self.machine, self.slot, self.began, self.ended = machine, slot, machine.mono, None
        self.pid, self.code = 100, None
        self.waited = 0.0
        self.asked = machine.mono

    def poll(self) -> int | None:
        if self.code is None and self.machine.ends is not None:
            self.kill(self.machine.ends)
        return self.code

    def terminate(self) -> None: ...

    def kill(self, code: int = -9) -> None:
        self.code, self.ended = code, self.machine.mono

    def rss_mb(self) -> float | None:
        return self.machine.memory

    def known_mb(self) -> float:
        return self.machine.memory

    def cpu_seconds(self) -> float | None:
        return None

    def waited_seconds(self) -> float | None:
        if self.machine.share is None:
            return None
        self.waited += (self.machine.mono - self.asked) * self.machine.share
        self.asked = self.machine.mono
        return self.waited

    def word(self) -> bytes | None:
        return None


@pytest.fixture
def machine() -> Machine:
    return Machine()


@pytest.fixture
def play(machine):
    """Let the background service run `task` until `done`; its first child."""

    def go(done, task: Task = EVERY_FIVE, **more) -> Child:
        scheduler = Scheduler(
            tasks=[task], spawner=machine.start, clock=machine.wall, monotonic=lambda: machine.mono, zone=UTC,
            version="1.0", **more,
        )  # fmt: skip
        while not done():
            machine.mono += max(0.05, scheduler.step())
        return machine.children[0]

    return go


def ended(machine: Machine):
    return lambda: bool(machine.children) and machine.children[0].code is not None


# The time limit


@pytest.mark.parametrize("share", [0.0, None], ids=["hangs", "the-system-does-not-say"])
def test_a_run_that_hangs_without_using_the_processor_ends_at_its_limit(machine, play, share):
    """A dead connection or a lock: it isn't ready to run, so it doesn't wait for a processor either."""
    machine.share = share
    child = play(ended(machine))
    assert (child.code, child.ended - child.began) == (-9, pytest.approx(LIMIT, abs=0.1))


def test_a_run_that_gets_no_processor_has_not_used_up_its_time(machine, play):
    machine.share = 0.9  # as at a load of 90: ready to run, and hardly ever its turn
    child = play(ended(machine))
    assert child.ended - child.began == pytest.approx(LIMIT / 0.1, rel=0.02)


def test_a_run_that_starts_to_hang_after_it_waited_still_ends(machine, play):
    machine.share = 1.0

    def busy_then_dead() -> bool:
        if machine.children and machine.mono - machine.children[0].began > 600:
            machine.share = 0.0
        return ended(machine)()

    child = play(busy_then_dead)
    assert 600 + LIMIT - 30 <= child.ended - child.began <= 600 + LIMIT + 30


def test_after_an_hour_of_waiting_a_run_ends_whatever_it_does(machine, play):
    machine.share = 1.0
    child = play(ended(machine))
    assert child.ended - child.began == pytest.approx(LIMIT + WAIT_MAX, abs=0.1)


def test_threads_that_wait_at_once_count_no_more_than_the_time_that_passed(machine, play):
    waiting = Waiting(100.0)
    waiting.look(80.0, 110.0)  # eight threads
    waiting.look(80.0, 200.0)
    waiting.look(None, 210.0)
    waiting.look(30.0, 220.0)  # a process of the tree ended and took its time with it
    waiting.look(35.0, 230.0)
    assert waiting.seconds == 15.0
    machine.share = 8.0
    child = play(ended(machine))
    assert child.ended - child.began <= LIMIT + WAIT_MAX + 0.1


def test_a_job_that_limits_itself_does_not_count_its_waiting_either(monkeypatch):
    """The run ends itself before the background service has to: it has to know the same."""
    monkeypatch.setattr(_runtime, "LOOK_EVERY", 0.01)
    began, waited, release = time.monotonic(), scaled(0.4), threading.Event()
    monkeypatch.setattr(
        _runtime, "process_use", lambda pid: ProcessUse(0, min(time.monotonic() - began, waited) if pid else None)
    )
    try:
        outcome = within(release.wait, 0.05)
        assert outcome.abandoned is not None
        assert time.monotonic() - began >= waited
        monkeypatch.setattr(_runtime, "process_use", lambda _pid: None)
        began = time.monotonic()
        assert within(release.wait, 0.05).abandoned is not None
    finally:
        release.set()


# The next start


@pytest.mark.parametrize(
    ("ends", "waits"),
    [(None, [120, 240, 480, 900]), (EXIT_TIMED_OUT, [120, 240, 480, 900]), (3, [1, 2, 4, 8])],
    ids=["killed", "ended-itself", "crashed"],
)
def test_a_run_that_was_ended_is_not_started_again_at_once(machine, ends, waits):
    machine.ends = ends
    task = Task("example:often", "every", every=timedelta(seconds=1), timeout=timedelta(minutes=2))
    scheduler = Scheduler(
        tasks=[task], spawner=machine.start, clock=machine.wall, monotonic=lambda: machine.mono, zone=UTC, version="1.0"
    )
    while len(machine.children) < 5:
        machine.mono += max(0.05, scheduler.step())
    gaps = [after.began - before.ended for before, after in zip(machine.children, machine.children[1:], strict=False)]
    assert gaps == pytest.approx(waits, abs=1.1)


def test_a_run_ended_for_its_memory_waits_a_minute_also_a_resident_one(machine, play):
    machine.memory = 900.0
    play(lambda: len(machine.children) == 3, Task("org:resident", "resident"))
    first, second, third = machine.children
    assert 60 <= second.began - first.ended <= 61
    assert 120 <= third.began - second.ended <= 121


def test_no_wait_is_longer_than_a_quarter_of_an_hour(machine, play):
    machine.share = 0.0
    slow = Task("example:slow", "every", every=timedelta(seconds=1), timeout=timedelta(hours=2))
    play(lambda: len(machine.children) == 2, slow)
    first, second = machine.children
    assert second.began - first.ended == pytest.approx(BACKOFF_MAX.total_seconds(), abs=1.1)


# What the system says


def test_what_left_ram_still_counts(monkeypatch):
    """A Mac short of memory compresses what an idle process holds within seconds: 400 MB read as 12."""
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"], start_new_session=True)
    child = ProcessChild(process)
    try:
        assert child.rss_mb() < 300
        monkeypatch.setattr(_children, "process_use", lambda _pid: ProcessUse(400_000_000, 0.0))
        assert child.known_mb() == 400
        monkeypatch.setattr(_children, "process_use", lambda _pid: None)
        assert 0 < child.known_mb() < 300  # a system with no better way
    finally:
        child.kill()


def test_a_child_and_its_own_children_wait_together_and_an_ended_one_keeps_its_share(monkeypatch):
    waits = {1: 5.0, 2: 3.0}
    monkeypatch.setattr(_children, "process_use", lambda pid: ProcessUse(0, waits[pid]) if pid in waits else None)
    child = ProcessChild.__new__(ProcessChild)
    child._process, child._waits, child._waited = _Pid(1), {}, None
    child._known = [_Pid(1), _Pid(2)]
    assert child.waited_seconds() == 8
    waits[1], waits[2] = 6.0, 3.5
    assert child.waited_seconds() == 9.5
    del waits[2]
    waits[1] = 7.0
    assert child.waited_seconds() == 10.5
    waits.clear()
    child._waited = None
    assert child.waited_seconds() is None


class _Pid:
    def __init__(self, pid: int) -> None:
        self.pid = pid


def test_the_system_counts_memory_and_waiting_of_a_real_process():
    here = process_use(os.getpid())
    assert here is not None
    assert here.memory > 10_000_000
    assert here.waited is not None
    assert here.waited >= 0
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait(process_hang())
    assert process_use(process.pid) is None


def test_a_process_that_only_sleeps_waits_for_no_processor():
    """What tells a hang from a starved run: were sleeping counted too, nothing that hangs would ever end in time."""
    code = "import time; print(1, flush=True); time.sleep(300)"
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert process.stdout is not None
        assert process.stdout.readline()
        time.sleep(scaled(0.2))
        before = process_use(process.pid)
        time.sleep(scaled(1))
        after = process_use(process.pid)
        assert before is not None
        assert after is not None
        assert before.waited is not None
        assert after.waited is not None
        assert after.waited - before.waited < 0.5
    finally:
        process.kill()
        process.communicate()


def test_computing_is_no_waiting():
    code = "import time\nwhile time.process_time() < 0.6: pass\nprint(1, flush=True); time.sleep(300)"
    began = time.monotonic()
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
    try:
        assert process.stdout is not None
        assert process.stdout.readline()
        use, passed = process_use(process.pid), time.monotonic() - began
        assert use is not None
        assert use.waited is not None
        assert use.waited + 0.6 <= passed + 0.1  # its one thread can't do both at once
    finally:
        process.kill()
        process.communicate()


def test_linux_adds_what_is_swapped_and_what_every_thread_waited(tmp_path):
    (tmp_path / "status").write_text("Name:\tjob\nVmPeak:\t 900 kB\nVmRSS:\t   12 kB\nVmSwap:\t  400 kB\n")
    for thread, said in (("7", "5000000 1500000000 3\n"), ("8", "0 500000000 1\n")):
        (tmp_path / "task" / thread).mkdir(parents=True)
        (tmp_path / "task" / thread / "schedstat").write_text(said)
    assert _process_use._linux_use(tmp_path) == ProcessUse(memory=412 * 1024, waited=2.0)
    for thread in ("7", "8"):
        (tmp_path / "task" / thread / "schedstat").unlink()  # a kernel that doesn't keep it
    assert _process_use._linux_use(tmp_path).waited is None
