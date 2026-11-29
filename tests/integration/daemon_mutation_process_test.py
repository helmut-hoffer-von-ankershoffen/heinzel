"""A daemon mutation killed in another process leaves admission denied (ADR 0020).

The mutator is a real child Python process. Its interpreter start and imports take a varying share of a loaded
machine's time, so this lives at the integration level and waits for the child's readiness byte under the level's
own timeout instead of a separate short deadline.
"""

import os
import subprocess
import sys

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon._runtime import lock
from heinzel.testing import scaled
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.unit.modules.daemon_service_test import bin_dir, make

pytestmark = [pytest.mark.integration, pytest.mark.real_system]

__all__ = ["bin_dir", "make"]  # the daemon service factory the unit tests use, as fixtures here

MUTATOR = """import os, sys, time
from pathlib import Path
from heinzel import Kernel, Settings
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
settings = Settings(state_dir=Path(sys.argv[1]), data_dir=Path(sys.argv[2]), log_dir=Path(sys.argv[3]))
service = DaemonService(Kernel(settings, []), settings, DaemonSettings(unit_dir=Path(sys.argv[4])),
                        platform="darwin", continuity_fingerprint=lambda: "a" * 64)
with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
    scope.capture()
    Path(sys.argv[5]).write_text("fake mutation completed")
    os.write(1, b"R")
    time.sleep(60)
"""


def test_killed_mutator_leaves_admission_denied_after_fake_uv(make, bin_dir, tmp_path):
    service = make(runner=Runner(bin_dir))
    service._continuity_fingerprint = lambda: "a" * 64
    fake_uv_output = tmp_path / "fake-uv-wrote"
    errors = tmp_path / "mutator.err"
    with errors.open("wb") as stderr:
        child = subprocess.Popen(
            [sys.executable, "-c", MUTATOR, str(service.state_dir.parent), str(tmp_path / "data"),
             str(tmp_path / "logs"), str(tmp_path / "units"), str(fake_uv_output)],
            stdout=subprocess.PIPE, stderr=stderr,
        )  # fmt: skip
    try:
        assert child.stdout is not None
        # Blocks until the child holds the guard and says so; a child that dies first ends the pipe (b"").
        ready = os.read(child.stdout.fileno(), 1)
        assert ready == b"R", errors.read_text(encoding="utf-8", errors="replace")
        assert fake_uv_output.read_text() == "fake mutation completed"
        with lock(service.state_dir / "lifecycle.lock") as acquired:
            assert not acquired
        with pytest.raises(HeinzelError, match="changing or requires recovery"), service.admission_guard():
            pytest.fail("an active mutation must hold the cross-process lifecycle lock")
        child.kill()
        assert child.wait(timeout=scaled(2)) < 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=scaled(2))
        if child.stdout is not None:
            child.stdout.close()
    assert fake_uv_output.read_text() == "fake mutation completed"
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
    assert (service.state_dir / "mutation-pending.json").exists()
    with pytest.raises(HeinzelError, match="requires recovery"), service.admission_guard():
        pytest.fail("uncertain mutation must deny schedule admission")
