"""What a test leaves running never finds the real folders of the hz on this computer (bead gwqes)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import OWN_DIRECTORIES, process_hang

pytestmark = pytest.mark.integration
REPO = Path(__file__).resolve().parents[2]
LEFT_RUNNING = """
import os, threading, time
from pathlib import Path
import pytest

pytestmark = pytest.mark.unit
over = threading.Event()

def late():
    over.wait(5)
    folder = Path(os.environ["HZ_STATE_DIR"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "notices.json").write_text("a notice of a test")

RUN = threading.Thread(target=late, daemon=True)

@pytest.fixture(scope="module", autouse=True)
def the_test_is_over():
    yield
    over.set()  # its own folders are gone by now, as when a run ends a moment later than its test
    RUN.join(5)

def test_starts_a_run_and_does_not_wait_for_it():
    RUN.start()
"""


def test_a_run_that_outlives_its_test_writes_nothing_into_the_real_folders_and_fails_it(tmp_path):
    """On 25 December 2026 a test's job ended after its test: its notice stood among the owner's own."""
    real = {name: tmp_path / "real" / name.lower() for name in OWN_DIRECTORIES}
    leaking = tmp_path / "left_running_test.py"
    leaking.write_text(LEFT_RUNNING)
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "tests.conftest", "-q", "-n0", str(leaking)],
        cwd=REPO,
        env=os.environ | {name: str(path) for name, path in real.items()} | {"PYTHONPATH": str(REPO)},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert [path for path in (tmp_path / "real").rglob("*") if path.is_file()] == []
    assert ran.returncode == 1, ran.stdout + ran.stderr
    assert "left something running that wrote" in ran.stdout
    assert "notices.json" in ran.stdout
