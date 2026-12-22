"""The resident scheduler with real child processes: a crash or a hang stays in its child (ADR 0169)."""

import os
import sys
import time
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.system.daemon._scheduler import ProcessSpawner, Scheduler, Task
from heinzel.testing import scaled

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
    built = Scheduler(
        tasks=tasks,
        spawner=ProcessSpawner(command=(sys.executable, str(script)), stderr=tmp_path / "children.err.log"),
        clock=lambda: datetime.now(UTC),
        monotonic=time.monotonic,
        zone=UTC,
        version="1.0",
        kill_grace=timedelta(0),
    )
    yield built, out
    built.drain(sleep=time.sleep, seconds=0)


def test_a_crash_and_a_hang_leave_the_resident_task_running_and_a_timeout_kills_the_group(scheduler):
    scheduler, out = scheduler
    states = scheduler.states
    _until(lambda: states["example:crash"].failures >= 1 and (out / "grandchild").exists(), scheduler, 20)
    grandchild = int((out / "grandchild").read_text())
    _until(lambda: states["example:hang"].last_error is not None, scheduler, 20)
    assert states["example:crash"].last_error == "exited with 3"
    assert states["example:hang"].last_error == "killed: ran longer than 0:00:01"
    deadline = time.monotonic() + scaled(10)
    while _alive(grandchild) and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    assert not _alive(grandchild)
    resident = scheduler.running["org:resident"]
    assert len(resident) == 1
    assert resident[0].child.poll() is None
    assert (out / "resident").read_text() == "started\n"


def test_drain_asks_a_resident_child_to_stop_and_reaps_it(scheduler):
    scheduler, out = scheduler
    _until((out / "resident").exists, scheduler, 20)
    child = scheduler.running["org:resident"][0].child
    assert scheduler.drain(sleep=time.sleep, seconds=scaled(10)) == []
    assert child.poll() is not None
    assert child.rss_mb() is None
    assert scheduler.states["org:resident"].failures == 0  # SIGTERM ended it because the supervisor asked


def test_the_spawner_runs_run_job_with_the_slot(tmp_path):
    script = tmp_path / "argv.py"
    target = tmp_path / "argv.txt"
    script.write_text(f"import sys, pathlib; pathlib.Path({str(target)!r}).write_text(' '.join(sys.argv[1:]))")
    slot = datetime(2026, 10, 5, 10, 1, tzinfo=UTC)
    child = ProcessSpawner(command=(sys.executable, str(script)))("example:job", slot)
    deadline = time.monotonic() + scaled(10)
    while child.poll() is None and time.monotonic() < deadline:
        time.sleep(scaled(0.05))
    assert child.poll() == 0
    assert target.read_text() == "system daemon run-job example:job --slot 2026-10-05T10:01:00+00:00"


def test_a_look_at_a_child_lists_the_process_table_once(scheduler, monkeypatch):
    import psutil

    scheduler, out = scheduler
    _until((out / "resident").exists, scheduler, 20)
    child = scheduler.running["org:resident"][0].child
    walks = []
    children = psutil.Process.children

    def counted(self, recursive=False):
        walks.append(self.pid)
        return children(self, recursive=recursive)

    monkeypatch.setattr(psutil.Process, "children", counted)
    scheduler.step()
    assert walks.count(child.pid) == 1
    scheduler.step()
    assert walks.count(child.pid) == 2
    assert child.rss_mb() > 0
    assert child.cpu_seconds() > 0
