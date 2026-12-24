"""A pytest that a test starts works below this run's temp folder, never in the root that all runs share."""

import subprocess
import sys

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration


def test_a_pytest_started_by_a_test_never_clears_what_other_runs_left(tmp_path, tmp_path_factory):
    """In the shared root it would scan and delete the folders of runs that end at that moment."""
    probe = tmp_path / "probe_test.py"
    probe.write_text("def test_where(tmp_path):\n    print(tmp_path.resolve())\n")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-s", "--noconftest", "-p", "no:cacheprovider", "-n", "0", str(probe)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=scaled(60),
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith(str(tmp_path_factory.getbasetemp().resolve() / "nested")), result.stdout
