"""What the background service ends a run for: the memory it holds, wherever that is (ADR 0169)."""

import os
import subprocess
import sys
import time

import pytest

from heinzel.modules.system.daemon import _children, _process_use
from heinzel.modules.system.daemon._children import ProcessChild
from heinzel.modules.system.daemon._process_use import ProcessUse, process_use
from heinzel.testing import process_hang, scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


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
