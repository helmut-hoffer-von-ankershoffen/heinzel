"""The push relay's own Node tests (ADR 0176) run with the unit suite, so CI fails when the relay's contract breaks."""

import shutil
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
RELAY = Path(__file__).resolve().parents[2] / "relay" / "push"


def test_the_relay_tests_pass():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    tests = sorted(str(path.relative_to(RELAY)) for path in (RELAY / "test").glob("*.test.js"))
    assert tests, "the relay has no tests"
    done = subprocess.run(
        [node, "--test", *tests], cwd=RELAY, capture_output=True, text=True, timeout=scaled(120), check=False
    )
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
