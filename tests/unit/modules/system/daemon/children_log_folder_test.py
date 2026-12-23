"""The children's error log: its folder is made when it is missing, and a run never fails for it."""

import logging
import stat
import sys

import pytest

from heinzel.modules.system.daemon import _children
from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def _spawn(log):
    child = ProcessSpawner(command=(sys.executable, "-c", QUICK), stderr=log)("example:job", None)
    child._process.wait(timeout=scaled(30))  # reaped: no process is left behind
    return child


QUICK = "import sys; sys.exit(0)"


def test_a_missing_log_folder_is_made_private_and_made_again_when_it_is_deleted(tmp_path):
    log = tmp_path / "never" / "installed" / "children.err.log"  # base: Errno 2, the job never started
    assert _spawn(log) is not None
    assert stat.S_IMODE(log.parent.stat().st_mode) == 0o700
    log.unlink()
    log.parent.rmdir()  # deleted while the daemon runs
    assert _spawn(log) is not None
    assert log.parent.is_dir()


def test_a_log_folder_that_can_not_be_made_runs_the_job_without_it_and_says_so_once(tmp_path, caplog):
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the folder should be", encoding="utf-8")
    log = blocker / "children.err.log"
    _children._SAID.clear()
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            assert _spawn(log) is not None
    assert len([r for r in caplog.records if "log_missing" in r.getMessage() or "log_missing" in str(r.__dict__)]) == 1
