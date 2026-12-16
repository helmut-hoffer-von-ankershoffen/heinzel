"""The first browser-dependency install stops at its deadline, descendants included (bead l19jt)."""

import importlib.util
import os
import secrets
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/bounded_attempt.py"
spec = importlib.util.spec_from_file_location("bounded_attempt", SCRIPT)
assert spec
assert spec.loader
bounded = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bounded)


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_the_command_s_own_exit_status_passes_through():
    assert bounded.run(scaled(10), (sys.executable, "-c", "raise SystemExit(7)")) == 7
    assert bounded.run(scaled(10), (sys.executable, "-c", "pass")) == 0


def test_a_command_past_its_deadline_is_stopped_with_its_descendants(tmp_path):
    """A trickling apt-get runs as a grandchild (pnpm, sudo, sh): it must not outlive the attempt and keep the lock."""
    pid_file = tmp_path / "grandchild"
    command = ("sh", "-c", f'sleep 60 & echo $! > "{pid_file}"; wait')
    assert bounded.run(0.5, command, grace=scaled(10)) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def test_a_member_that_ignores_sigterm_gets_sigkill_after_the_grace(tmp_path):
    pid_file = tmp_path / "stubborn"
    stubborn = f'trap "" TERM; echo $$ > "{pid_file}"; while :; do sleep 0.1; done'
    # A grandchild, so the attempt itself ends at SIGTERM and only the escalation can reach the stubborn member.
    command = ("sh", "-c", f"sh -c '{stubborn}' & wait")
    assert bounded.run(0.5, command, grace=0.5) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def test_a_deadline_that_finds_dpkg_running_lets_the_attempt_finish(tmp_path, monkeypatch):
    """dpkg runs in its own session, out of the group's reach: stopping then would leave its lock held (PR 1292 F1)."""
    name = "hzdpkg" + secrets.token_hex(4)  # under the 15 characters of a Linux process name
    sleeper = shutil.which("sleep")
    assert sleeper
    fake = tmp_path / name
    fake.symlink_to(sleeper)  # the process takes the name of the path it was started by
    monkeypatch.setattr(bounded, "DPKG", name)
    with subprocess.Popen([str(fake), "30"], start_new_session=True) as dpkg:
        try:
            assert bounded.run(0.3, ("sh", "-c", "sleep 1; exit 5")) == 5
        finally:
            dpkg.kill()


def test_a_stop_waits_until_no_dpkg_is_left(monkeypatch):
    """dpkg that started just after the check finishes before the retry's dpkg --configure -a."""
    answers = iter([False, True, True, False])
    monkeypatch.setattr(bounded, "_dpkg_running", lambda: next(answers))
    monkeypatch.setattr(bounded, "POLL", 0.01)
    assert bounded.run(0.3, ("sleep", "30"), grace=scaled(5)) == bounded.TIMED_OUT
    assert next(answers, "drained") == "drained"


def test_members_the_user_may_not_signal_are_stopped_through_sudo(monkeypatch):
    """Root's apt-get under sudo refuses the user's signal; non-interactive sudo kill reaches the whole group."""
    calls = []

    def killpg(group, number):
        calls.append(("killpg", group, number))
        raise PermissionError

    monkeypatch.setattr(bounded.os, "killpg", killpg)
    monkeypatch.setattr(bounded.subprocess, "run", lambda argv, **_: calls.append(("run", argv)))
    bounded._stop(4321, signal.SIGTERM)
    assert ("run", ["sudo", "-n", "kill", "-s", "TERM", "--", "-4321"]) in calls


def test_a_group_already_gone_needs_no_sudo(monkeypatch):
    def killpg(group, number):
        raise ProcessLookupError

    monkeypatch.setattr(bounded.os, "killpg", killpg)
    monkeypatch.setattr(bounded.subprocess, "run", lambda *_a, **_k: pytest.fail("sudo for a finished group"))
    bounded._stop(4321, signal.SIGTERM)


@pytest.mark.parametrize("arguments", [[], ["0"], ["-5"], ["nan"], ["inf"], ["soon"], ["240", "true"]])
def test_usage_errors_exit_2_and_run_nothing(arguments):
    """The only argument is the deadline: a command never comes from the command line."""
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *arguments], capture_output=True, text=True, check=False, timeout=scaled(10)
    )
    assert result.returncode == 2
    assert "usage:" in result.stderr
