"""The resident scheduler with real child processes: a crash or a hang stays in its child (ADR 0169)."""

import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.modules.system.daemon._scheduler import Scheduler
from heinzel.modules.system.daemon._task_state import Task
from heinzel.modules.system.daemon._wakeups import Wakeups
from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

CHILD = """
import os, subprocess, sys, time
task = sys.argv[4]
out = os.environ["CHILD_OUT"]
if task.endswith("crash"):
    sys.exit(3)
if task.endswith("hang"):
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
    with open(os.path.join(out, "grandchild"), "w") as f:
        f.write(str(grandchild.pid))
    time.sleep(300)
if task.endswith("resident"):
    while time.process_time() < 0.1:  # the kernel counts in ticks of 10 ms: a fast start alone may read 0.0
        pass
    with open(os.path.join(out, "resident"), "a") as f:
        f.write("started\\n")
    time.sleep(300)
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _until(condition, scheduler: Scheduler, seconds: float) -> None:
    deadline = time.monotonic() + scaled(seconds)
    while not condition():
        assert time.monotonic() < deadline, "the condition did not hold in time"
        scheduler.step()
        time.sleep(scaled(0.1))


def _lines(out: Path) -> int:
    """How often the resident child has said that it started. Its file is there a moment before the line in it is."""
    file = out / "resident"
    return file.read_text().count("started\n") if file.is_file() else 0


class _StartedClock:
    """Real time that stands still until `file` is there: a slow start of the hanging child is no part of its limit."""

    def __init__(self, file) -> None:
        self.file, self.now, self.seen = file, 0.0, time.monotonic()

    def __call__(self) -> float:
        real = time.monotonic()
        if self.file.is_file() and self.file.read_text():
            self.now += real - self.seen
        self.seen = real
        return self.now


@pytest.fixture
def scheduler(tmp_path, monkeypatch):
    script = tmp_path / "child.py"
    script.write_text(CHILD)
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setenv("CHILD_OUT", str(out))
    tasks = [
        Task(id="example:crash", trigger="every", every=timedelta(seconds=1)),
        Task(id="example:hang", trigger="every", every=timedelta(seconds=1), timeout=timedelta(seconds=1)),
        Task(id="org:resident", trigger="resident"),
    ]
    clock = _StartedClock(out / "grandchild")
    built = Scheduler(
        tasks=tasks,
        spawner=ProcessSpawner(command=(sys.executable, str(script)), stderr=tmp_path / "children.err.log"),
        clock=lambda: datetime.now(UTC),
        monotonic=clock,
        zone=UTC,
        version="1.0",
        kill_grace=timedelta(0),
    )
    yield built, out
    built.drain(sleep=time.sleep, seconds=0)


def test_a_crash_and_a_hang_leave_the_resident_task_running_and_a_timeout_kills_the_group(scheduler):
    scheduler, out = scheduler
    states = scheduler.states
    _until(lambda: states["example:crash"].failures >= 1 and (out / "grandchild").exists(), scheduler, 50)
    grandchild = int((out / "grandchild").read_text())
    _until(lambda: states["example:hang"].last_error is not None, scheduler, 50)
    assert states["example:crash"].last_error == "exited with 3"
    assert states["example:hang"].last_error == "killed: ran longer than 0:00:01"
    deadline = time.monotonic() + process_hang()
    while _alive(grandchild) and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    assert not _alive(grandchild)
    resident = scheduler.running["org:resident"]
    assert len(resident) == 1
    assert resident[0].child.poll() is None
    assert (out / "resident").read_text() == "started\n"


def test_drain_asks_a_resident_child_to_stop_and_reaps_it(scheduler):
    scheduler, out = scheduler
    _until(lambda: _lines(out) == 1, scheduler, 50)
    child = scheduler.running["org:resident"][0].child
    assert scheduler.drain(sleep=time.sleep, seconds=process_hang()) == []
    assert child.poll() is not None
    assert child.rss_mb() is None
    assert scheduler.states["org:resident"].failures == 0  # SIGTERM ended it because the supervisor asked


def test_the_spawner_runs_run_job_with_the_slot(tmp_path):
    script = tmp_path / "argv.py"
    target = tmp_path / "argv.txt"
    script.write_text(f"import sys, pathlib; pathlib.Path({str(target)!r}).write_text(' '.join(sys.argv[1:]))")
    slot = datetime(2026, 10, 5, 10, 1, tzinfo=UTC)
    child = ProcessSpawner(command=(sys.executable, str(script)))("example:job", slot)
    deadline = time.monotonic() + process_hang()
    while child.poll() is None and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    assert child.poll() == 0
    assert target.read_text() == "system daemon run-job example:job --slot 2026-10-05T10:01:00+00:00"


def test_a_look_at_a_child_lists_the_process_table_once(scheduler, monkeypatch):
    import psutil

    scheduler, out = scheduler
    _until(lambda: _lines(out) == 1, scheduler, 50)
    child = scheduler.running["org:resident"][0].child
    walks = []
    children = psutil.Process.children

    def counted(self, recursive=False):
        walks.append(self.pid)
        return children(self, recursive=recursive)

    monkeypatch.setattr(psutil.Process, "children", counted)
    [run] = scheduler.running["org:resident"]
    for looks in (1, 2):
        run.look_at = 0.0
        scheduler.step()
        assert walks.count(child.pid) == looks
    scheduler.step()
    assert walks.count(child.pid) == 2  # not due yet
    assert child.rss_mb() > 0
    assert child.cpu_seconds() > 0


def test_a_pause_ends_a_real_resident_child_and_a_resume_starts_it_again(scheduler):
    scheduler, out = scheduler
    _until(lambda: _lines(out) == 1, scheduler, 50)
    child = scheduler.running["org:resident"][0].child
    scheduler.paused = True
    _until(lambda: not scheduler.running["org:resident"], scheduler, 50)
    assert not _alive(child.pid)
    assert scheduler.states["org:resident"].failures == 0
    scheduler.paused = False
    _until(lambda: _lines(out) == 2, scheduler, 50)


def _spawn(code: str):
    return ProcessSpawner(command=(sys.executable, "-c", code))("example:job", None)


def _sleep_until_it_ends(child, seconds: float) -> float:
    started = time.monotonic()
    with Wakeups(lambda: None) as wakeups:
        wakeups.wait(seconds, lambda: child.poll() is not None)
    return time.monotonic() - started


def test_the_end_of_a_child_ends_the_sleep_at_once():
    child = _spawn("import time; time.sleep(0.5)")
    assert _sleep_until_it_ends(child, scaled(60)) < scaled(20)
    assert child.poll() == 0


def test_without_signals_the_end_of_a_child_is_still_noticed():
    child = _spawn("import time; time.sleep(0.5)")
    with ThreadPoolExecutor(1) as pool:
        assert pool.submit(_sleep_until_it_ends, child, scaled(60)).result() < scaled(20)
    assert child.poll() == 0


def test_the_end_of_an_unrelated_child_does_not_end_the_sleep():
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.2)"])
    pause, started = scaled(1.5), time.monotonic()
    with Wakeups(lambda: None) as wakeups:
        wakeups.wait(pause, lambda: False)
    assert time.monotonic() - started >= pause
    assert other.wait() == 0


def test_a_stop_signal_that_comes_just_before_the_sleep_ends_it():
    asked = []
    started = time.monotonic()
    with Wakeups(lambda: asked.append(True)) as wakeups:
        os.kill(os.getpid(), signal.SIGTERM)
        wakeups.wait(scaled(60), lambda: bool(asked))
    assert asked == [True]
    assert time.monotonic() - started < scaled(20)


def test_an_ended_child_says_what_it_and_its_own_children_used():
    burn = "import time\nwhile time.process_time() < 0.2: pass"
    child = _spawn(f"import subprocess, sys; subprocess.run([sys.executable, '-c', {burn!r}])")
    _sleep_until_it_ends(child, scaled(60))
    assert child.poll() == 0
    assert child.cpu_seconds() >= 0.2


def test_a_killed_child_is_reaped_with_its_exit_code():
    child = _spawn("import time; time.sleep(300)")
    child.kill()
    assert child.poll() == -signal.SIGKILL
    assert child.cpu_seconds() is not None


def _watched(code: str, limit: float) -> Scheduler:
    """A scheduler whose child was just looked at, so the next look is a long time away."""
    built = Scheduler(
        tasks=[Task(id="org:resident", trigger="resident")],
        spawner=lambda _task, _slot: _spawn(code),
        clock=lambda: datetime.now(UTC),
        monotonic=time.monotonic,
        zone=UTC,
        version="1.0",
        memory_limit_mb=limit,
    )
    built.step()
    return built


def test_a_real_child_that_grows_between_two_looks_is_killed_soon(tmp_path):
    go, grown = tmp_path / "go", tmp_path / "grown"
    scheduler = _watched(
        "import os, pathlib, time\n"
        f"while not os.path.exists({str(go)!r}): time.sleep(0.05)\n"
        f"kept = b'x' * 96_000_000; pathlib.Path({str(grown)!r}).touch(); time.sleep(300)",
        64,  # little memory: a Mac short of it is slow to give a process new pages
    )  # a bare interpreter holds about 8 MB on a Mac, half of the growth that brings a look (a quarter of the limit)
    [run] = scheduler.running["org:resident"]
    run.look_at = time.monotonic() + 3600  # no look is due: only the growth can bring one
    started, grown_seen, looks = time.monotonic(), [], []
    child, look = run.child, run.child.rss_mb

    def counted() -> float | None:
        looks.append(time.monotonic() - started)
        return look()

    child.rss_mb = counted

    def knew() -> str:
        at = ", ".join(f"{seconds:.1f}" for seconds in looks)
        return (
            f"last look {run.rss_mb} MB, known now {child.known_mb():.1f} MB, {len(looks)} looks at [{at}] s, "
            f"{time.monotonic() - started:.1f} s since the start"
        )

    def late() -> str:
        """What took too long. The child's own start is no part of how soon the scheduler ends it once it has grown."""
        if grown_seen:
            return "grown and not killed" if time.monotonic() - grown_seen[0] >= scaled(30) else ""
        return "the child did not grow" if time.monotonic() - started >= process_hang() else ""

    def ready() -> bool:
        if not grown_seen and grown.exists():
            grown_seen.append(time.monotonic())
        wanted = scheduler.wants_step()
        go.touch()  # only now, so that the child grows while the service sleeps
        return wanted or bool(late())

    try:
        with Wakeups(lambda: None) as wakeups:
            # The first look may see it half grown, still under the limit: as the service does, look again.
            while not scheduler.states["org:resident"].last_error:
                assert not late(), f"{late()}: {knew()}"
                wakeups.wait(process_hang(), ready, poll=True)
                scheduler.step()
        assert not late(), f"{late()}: {knew()}"
        assert "above 64" in (scheduler.states["org:resident"].last_error or ""), knew()
    finally:
        scheduler.drain(sleep=time.sleep, seconds=0)


def test_a_zombie_grandchild_does_not_switch_the_memory_limit_off(tmp_path):
    ready = tmp_path / "ready"
    code = (
        "import os, pathlib, subprocess, sys, time; child = subprocess.Popen([sys.executable, '-c', 'pass']); "
        "os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT); "
        f"pathlib.Path({str(ready)!r}).touch(); time.sleep(300)"
    )
    child = _spawn(code)
    try:
        deadline = time.monotonic() + process_hang()
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(scaled(0.05))
        assert child.rss_mb() > 1
    finally:
        child.kill()


def test_a_signal_that_another_thread_gets_ends_the_sleep():
    done = threading.Event()
    side = threading.Thread(target=done.wait)
    side.start()
    asked = []

    def send():
        time.sleep(scaled(0.3))  # the main thread sleeps by now
        signal.pthread_kill(side.ident, signal.SIGTERM)

    sender = threading.Thread(target=send)
    started = time.monotonic()
    try:
        with Wakeups(lambda: asked.append(True)) as wakeups:
            sender.start()
            wakeups.wait(scaled(60), lambda: bool(asked))
        assert asked == [True]
        assert time.monotonic() - started < scaled(20)
    finally:
        done.set()
        sender.join()
        side.join()
