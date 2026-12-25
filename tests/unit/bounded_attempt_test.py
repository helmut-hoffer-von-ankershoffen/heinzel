"""The first browser-dependency install stops at its deadline, descendants included (bead l19jt)."""

import importlib.util
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/bounded_attempt.py"
spec = importlib.util.spec_from_file_location("bounded_attempt", SCRIPT)
assert spec
assert spec.loader
bounded = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bounded)


@pytest.fixture(autouse=True)
def _patient(monkeypatch):
    """`ps` and `pgrep` are answered in milliseconds, but not on a machine at a load of 100."""
    monkeypatch.setattr(bounded, "GRACE", process_hang())


@pytest.fixture
def reaped(tmp_path):
    """Pid files whose process is killed at teardown: no SIGTERM-ignoring loop outlives a test (bead 2u6ik)."""
    files: list[Path] = []
    yield files
    for file in files:
        try:
            os.kill(int(file.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            continue


@pytest.fixture
def deadline(monkeypatch):
    """The limit of an attempt that passes once `ready` holds a process id, however slowly the command starts."""

    def when(ready: Path) -> float:
        limit = 987.0  # told apart from every other wait of the script

        class Attempt(subprocess.Popen):
            def wait(self, timeout=None):
                if timeout != limit:
                    return super().wait(timeout)
                end = time.monotonic() + process_hang()
                while not (ready.is_file() and ready.read_text().strip()):
                    assert self.poll() is None, "the command ended before its deadline"
                    assert time.monotonic() < end, "the command never started"
                    time.sleep(scaled(0.01))
                raise subprocess.TimeoutExpired(self.args, limit)

        monkeypatch.setattr(subprocess, "Popen", Attempt)
        return limit

    return when


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_the_command_s_own_exit_status_passes_through():
    assert bounded.run(process_hang(), (sys.executable, "-c", "raise SystemExit(7)")) == 7
    assert bounded.run(process_hang(), (sys.executable, "-c", "pass")) == 0


def test_a_command_past_its_deadline_is_stopped_with_its_descendants(tmp_path, deadline):
    """A trickling apt-get runs as a grandchild (pnpm, sudo, sh): it must not outlive the attempt and keep the lock."""
    pid_file = tmp_path / "grandchild"
    command = ("sh", "-c", f'sleep 60 & echo $! > "{pid_file}"; wait')
    assert bounded.run(deadline(pid_file), command, grace=process_hang()) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def test_a_member_that_ignores_sigterm_gets_sigkill_after_the_grace(tmp_path, reaped, deadline):
    pid_file = tmp_path / "stubborn"
    reaped.append(pid_file)
    stubborn = f'trap "" TERM; echo $$ > "{pid_file}"; while :; do sleep 0.1; done'
    # A grandchild, so the attempt itself ends at SIGTERM and only the escalation can reach the stubborn member.
    command = ("sh", "-c", f"sh -c '{stubborn}' & wait")
    assert bounded.run(deadline(pid_file), command, grace=0.5, lock_wait=process_hang()) == bounded.TIMED_OUT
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
    answers = iter([False, False, False, True, True, False])  # the check, two passes, then the wait
    monkeypatch.setattr(bounded, "_dpkg_running", lambda: next(answers))
    monkeypatch.setattr(bounded, "POLL", 0.01)
    assert bounded.run(0.3, ("sleep", "30"), grace=process_hang()) == bounded.TIMED_OUT
    assert next(answers, "drained") == "drained"


def test_members_the_user_may_not_signal_are_stopped_through_sudo(monkeypatch):
    """Root's apt-get under sudo refuses the user's signal; non-interactive sudo kill reaches it."""
    calls = []

    def kill(pid, number):
        calls.append(("kill", pid, number))
        raise PermissionError

    monkeypatch.setattr(bounded.os, "kill", kill)
    monkeypatch.setattr(bounded.subprocess, "run", lambda argv, **_: calls.append(("run", argv)))
    bounded._signal_all({4321: "apt-get", 4322: "http"}, signal.SIGKILL)
    assert ("run", ["sudo", "-n", "kill", "-s", "KILL", "--", "4321", "4322"]) in calls


def test_a_member_already_gone_needs_no_sudo(monkeypatch):
    def kill(pid, number):
        raise ProcessLookupError

    monkeypatch.setattr(bounded.os, "kill", kill)
    monkeypatch.setattr(bounded.subprocess, "run", lambda *_a, **_k: pytest.fail("sudo for a finished member"))
    bounded._signal_all({4321: "apt-get"}, signal.SIGTERM)


def test_a_process_of_another_user_still_exists(monkeypatch):
    """EPERM on signal 0 means root's apt-get is there, not gone."""

    def kill(pid, number):
        raise PermissionError

    monkeypatch.setattr(bounded.os, "kill", kill)
    assert bounded._exists(4321)


def test_the_locks_are_the_four_apt_and_dpkg_ones():
    assert bounded.LOCK_FILES == (
        "/var/lib/dpkg/lock-frontend",
        "/var/lib/dpkg/lock",
        "/var/lib/apt/lists/lock",
        "/var/cache/apt/archives/lock",
    )


def test_a_member_that_ignores_sigterm_in_a_session_of_its_own_gets_sigkill(tmp_path, reaped, deadline):
    pid_file = tmp_path / "stubborn-own-session"
    reaped.append(pid_file)
    stubborn = f'trap "" TERM; echo $$ > "{pid_file}"; while :; do sleep 0.1; done'
    spawn = f"import subprocess; subprocess.Popen(['sh', '-c', {stubborn!r}], start_new_session=True).wait()"
    command = (sys.executable, "-c", spawn)
    assert bounded.run(deadline(pid_file), command, grace=0.5, lock_wait=process_hang()) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def test_a_stop_waits_for_members_that_are_still_there(monkeypatch, capsys):
    monkeypatch.setattr(bounded, "_lock_holders", dict)
    monkeypatch.setattr(bounded, "_dpkg_running", lambda: False)
    monkeypatch.setattr(bounded, "POLL", 0.01)
    assert bounded._settle({os.getpid(): "pytest"}, 0.2) == bounded.LOCKED
    assert f"(process {os.getpid()})" in capsys.readouterr().err


def test_a_dpkg_that_started_after_the_check_is_not_stopped_with_its_parent(monkeypatch):
    """apt-get holds dpkg's pty: killing it leaves a configuring dpkg half-configured (PR 1304 F2)."""
    answers = iter([False, True])
    monkeypatch.setattr(bounded, "_dpkg_running", lambda: next(answers, True))
    monkeypatch.setattr(bounded, "_unprotected", lambda members: {})  # the scan found dpkg below the members
    monkeypatch.setattr(bounded, "_settle", lambda *_a: pytest.fail("the attempt goes on"))
    assert bounded.run(0.3, ("sh", "-c", "sleep 1; exit 5"), grace=process_hang()) == 5


def test_the_parent_of_a_dpkg_is_never_signalled(tmp_path, monkeypatch):
    name = "hzdpkg" + secrets.token_hex(4)
    sleeper = shutil.which("sleep")
    assert sleeper
    (tmp_path / name).symlink_to(sleeper)
    monkeypatch.setattr(bounded, "DPKG", name)
    with subprocess.Popen(["sh", "-c", f'"{tmp_path / name}" 30; :'], start_new_session=True) as parent:
        try:
            deadline = time.monotonic() + process_hang()
            # A new process still has the shell's name until it runs the program.
            while time.monotonic() < deadline and name not in bounded._tree(parent.pid).values():
                time.sleep(scaled(0.05))
            members = bounded._tree(parent.pid)
            assert name in members.values()
            assert bounded._unprotected(members) == {}  # dpkg, and the sh above it
        finally:
            os.killpg(parent.pid, signal.SIGKILL)


@pytest.mark.parametrize("arguments", [[], ["0"], ["-5"], ["nan"], ["inf"], ["soon"], ["240", "true"]])
def test_usage_errors_exit_2_and_run_nothing(arguments):
    """The only argument is the deadline: a command never comes from the command line."""
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert result.returncode == 2
    assert "usage:" in result.stderr


def test_a_member_in_a_session_of_its_own_is_stopped_too(tmp_path, deadline):
    """sudo runs apt-get in a session of its own, out of the group's reach, and it kept the lock (bead 1ayfs)."""
    pid_file = tmp_path / "own-session"
    spawn = (
        "import subprocess, sys; "
        "p = subprocess.Popen(['sleep', '60'], start_new_session=True); "
        f"open({str(pid_file)!r}, 'w').write(str(p.pid)); p.wait()"
    )
    command = (sys.executable, "-c", spawn)
    limits = {"grace": process_hang(), "lock_wait": process_hang()}
    assert bounded.run(deadline(pid_file), command, **limits) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def _slow_looks(monkeypatch, slow):
    """The first `slow` calls of `ps` and `pgrep` run into their limit, as on a machine at a load of 40 (cl00k)."""
    real, looks = subprocess.run, []

    def look(command, **options):
        looks.append(command[0])
        if len(looks) <= slow:
            raise subprocess.TimeoutExpired(command, options["timeout"])
        return real(command, **options)

    monkeypatch.setattr(bounded.subprocess, "run", look)
    monkeypatch.setattr(bounded, "POLL", 0.01)
    return looks


def test_a_slow_look_at_the_processes_is_repeated_and_the_attempt_still_stops(tmp_path, deadline, monkeypatch):
    pid_file = tmp_path / "command"
    command = ("sh", "-c", f'echo $$ > "{pid_file}"; exec sleep 600')
    limit = deadline(pid_file)
    looks = _slow_looks(monkeypatch, bounded.LOOKS - 1)
    assert bounded.run(limit, command, grace=process_hang()) == bounded.TIMED_OUT
    assert looks[: bounded.LOOKS] == ["pgrep"] * bounded.LOOKS
    assert _gone(int(pid_file.read_text()))


def test_an_attempt_whose_processes_cannot_be_looked_at_ends_too_and_says_so(tmp_path, deadline, monkeypatch, capsys):
    """It waited for the install it was there to end, without a limit; nobody can say whether a retry gets the lock."""
    pid_file = tmp_path / "command"
    command = ("sh", "-c", f'echo $$ > "{pid_file}"; exec sleep 600')
    limit = deadline(pid_file)
    _slow_looks(monkeypatch, 1000)
    assert bounded.run(limit, command, grace=process_hang()) == bounded.LOCKED
    assert "cannot see what runs" in capsys.readouterr().err
    assert _gone(int(pid_file.read_text()))


def test_the_command_is_stopped_although_the_process_list_leaves_it_out(tmp_path, deadline, monkeypatch):
    pid_file = tmp_path / "command"
    command = ("sh", "-c", f'echo $$ > "{pid_file}"; exec sleep 600')
    limit, scan = deadline(pid_file), bounded._scan
    monkeypatch.setattr(
        bounded, "_scan", lambda: {pid: row for pid, row in scan().items() if pid != int(pid_file.read_text())}
    )
    assert bounded.run(limit, command, grace=process_hang()) == bounded.TIMED_OUT
    assert _gone(int(pid_file.read_text()))


def test_a_lock_still_held_after_the_stop_fails_and_names_the_holder(monkeypatch, capsys):
    monkeypatch.setattr(bounded, "_lock_holders", lambda: {2655: "apt-get"})
    monkeypatch.setattr(bounded, "POLL", 0.01)
    assert bounded.run(0.3, ("sleep", "30"), grace=process_hang(), lock_wait=0.2) == bounded.LOCKED
    assert "apt-get (process 2655) still holds the apt/dpkg lock" in capsys.readouterr().err


def test_a_lock_released_during_the_wait_ends_with_the_deadline_status(monkeypatch):
    answers = iter([{9: "apt-get"}, {9: "apt-get"}, {}])
    monkeypatch.setattr(bounded, "_lock_holders", lambda: next(answers, {}))
    monkeypatch.setattr(bounded, "POLL", 0.01)
    assert bounded.run(0.3, ("sleep", "30"), grace=process_hang(), lock_wait=process_hang()) == bounded.TIMED_OUT


def test_lock_holders_come_from_the_kernel_lock_table(tmp_path, monkeypatch):
    lock = tmp_path / "lock"
    lock.write_text("")
    inode = lock.stat().st_ino
    table = tmp_path / "locks"
    table.write_text(
        f"1: POSIX  ADVISORY  WRITE {os.getpid()} 08:01:{inode} 0 EOF\n"
        f"2: POSIX  ADVISORY  WRITE 1 08:01:{inode + 7} 0 EOF\n"
    )
    monkeypatch.setattr(bounded, "LOCK_FILES", (str(lock), str(tmp_path / "absent")))
    monkeypatch.setattr(bounded, "PROC_LOCKS", str(table))
    assert list(bounded._lock_holders()) == [os.getpid()]
    monkeypatch.setattr(bounded, "PROC_LOCKS", str(tmp_path / "missing"))
    assert bounded._lock_holders() == {}
