"""A whole pytest started with a hook's GIT_* cannot reach the hook's repository (beads 70clb, wxt0c).

It starts a second pytest process, which takes seconds on a cold worktree: an integration test, not a unit one.
"""

import os
import subprocess
import sys
import textwrap

import pytest

from heinzel.testing import scaled
from tests.unit.hook_git_environment_test import ROOT, _assert_untouched, _decoy, _point_at

pytestmark = pytest.mark.integration


def test_a_suite_started_by_a_hook_cannot_reach_the_hooks_repository(tmp_path):
    """End to end: pytest launched with a hook's GIT_*, a test running plain git (no helper) in its fixture."""
    decoy, head, index = _decoy(tmp_path)
    probe = tmp_path / "probe_test.py"
    probe.write_text(
        textwrap.dedent(
            """
            import os, subprocess
            import pytest

            pytestmark = pytest.mark.unit

            def test_plain_git_in_a_fixture(tmp_path):
                run = lambda *args: subprocess.run(
                    ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=T", "-c", "user.email=t@example.test",
                     *args], cwd=tmp_path, check=True, capture_output=True)
                run("init", "-q")
                (tmp_path / "AGENTS.md").write_text("three\\nline\\nfile\\n")
                run("add", "AGENTS.md")
                run("commit", "-q", "-m", "probe")
                assert [key for key in os.environ if key.startswith("GIT_")] == ["GIT_TEMPLATE_DIR"]
            """
        )
    )
    environment = {**os.environ, **_point_at(decoy)}
    environment.pop("PYTEST_XDIST_WORKER", None)
    environment.pop("PYTEST_ADDOPTS", None)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tests.conftest",
            "-p",
            "no:cacheprovider",
            "-p",
            "no:hypothesispytest",  # not used here, and a fifth of what starting pytest costs
            f"--confcutdir={tmp_path}",  # else it lists every folder above the probe, the machine's temporary one too
            "-c",
            str(ROOT / "pyproject.toml"),
            "--rootdir",
            str(ROOT),
            f"--basetemp={tmp_path / 'basetemp'}",
            "-n",
            "0",
            str(probe),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=scaled(120),
        check=False,
    )

    _assert_untouched(decoy, head, index)
    assert result.returncode == 0, result.stdout + result.stderr
