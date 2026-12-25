# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Run the first browser-dependency install with a deadline that also stops what it started through sudo.

Usage: python3 -I scripts/bounded_attempt.py SECONDS   (from the repository root)

A mirror that trickles never makes APT fail (it has no minimum rate), so the first browser-dependency install of
test-browser-deps runs under this deadline and the second attempt, another mirror first, gets its turn (bead l19jt).
`timeout` is not enough: Playwright runs `sudo -- sh -c "apt-get update && apt-get install ..."`, the user cannot signal
root's apt-get, and sudo hands a signal only to the `sh` it started. In job 154077343520 root's apt-get (process 2655)
also left the process group, kept downloading and kept /var/lib/apt/lists/lock, and the retry failed on it (bead 1ayfs).
So at the deadline the helper takes the whole process tree below the command (ps, by parent and by group), sends SIGTERM
to every member and SIGKILL after GRACE to those left, through non-interactive `sudo -n kill` for the members the user
may not signal (CI runners have passwordless sudo), and returns only when all of them are gone and the apt and dpkg
locks are free (/proc/locks), within LOCK_WAIT; a lock still held then ends the attempt with 125 and names the holder.
Only the download is bounded: a dpkg that is configuring is never stopped, nor its children, nor its ancestors
(apt-get, which holds dpkg's pty). The processes are scanned again before each signal, and when a dpkg runs by then the
attempt goes on to its end (the step limit still bounds it), so the retry's `dpkg --configure -a` never meets a held
lock (PR 1292 F1, PR 1304 F2).
A look at the processes that fails is repeated. When none of LOOKS answers, the command and its group are stopped and
the attempt ends with 125: nobody can say then whether a retry gets the locks. It must end by itself in every case, for
the `with` around the command waits for it without a limit (bead cl00k).
Exit status: the install's own, 124 when the deadline passed, or 125 when a lock is still held after the stop.
The command is fixed here, never read from the arguments: it is the Makefile's
`$(WEB) exec playwright-core install --with-deps chromium webkit` (a test keeps them equal).
"""

import contextlib
import os
import pathlib
import signal
import subprocess
import sys
import time
from pathlib import Path

GRACE = (
    10.0  # per escalation step: a stop costs at most 2 * GRACE + LOCK_WAIT (a test budgets it against the step limits)
)
DPKG = "dpkg"
POLL = 0.5
LOOKS = 3  # tries of `ps` or `pgrep`, GRACE each: at a load of 40 one of them can take longer than that
TIMED_OUT = 124
LOCKED = 125
LOCK_WAIT = 30.0  # how long a stop waits for its members and the locks (the step limits are in a test's budget)
LOCK_FILES = (
    "/var/lib/dpkg/lock-frontend",
    "/var/lib/dpkg/lock",
    "/var/lib/apt/lists/lock",
    "/var/cache/apt/archives/lock",
)
PROC_LOCKS = "/proc/locks"
USAGE = 2
INSTALL = (
    *("uv", "run", "--quiet", "--script", "scripts/web_build.py"),
    *("exec", "playwright-core", "install", "--with-deps", "chromium", "webkit"),
)


class _BlindError(Exception):
    """None of LOOKS tries said which processes run."""


def _look(*command: str) -> subprocess.CompletedProcess[str]:
    """What COMMAND says about the processes of this host, asked again when it is slow or cannot start.

    Raises:
        _BlindError: None of the tries answered.
    """
    problem: Exception | None = None
    for _ in range(LOOKS):
        try:
            return subprocess.run(  # noqa: S603 - fixed arguments, `ps` or `pgrep` from PATH
                command, check=False, capture_output=True, text=True, errors="replace", timeout=GRACE
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            problem = error
            time.sleep(POLL)
    raise _BlindError(problem)


def _dpkg_running() -> bool:
    """Whether a process named DPKG runs on this host (any user, any session)."""
    return _look("pgrep", "-x", DPKG).returncode == 0


def _scan() -> dict[int, tuple[int, int, str]]:
    """Every process as {pid: (parent, group, command name)}."""
    listing = _look("ps", "-axo", "pid=,ppid=,pgid=,comm=").stdout  # procps' or BSD ps
    rows: dict[int, tuple[int, int, str]] = {}
    for line in listing.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and all(field.isdigit() for field in fields[:3]):  # noqa: PLR2004
            rows[int(fields[0])] = (int(fields[1]), int(fields[2]), Path(fields[3]).name)
    return rows


def _tree(root: int) -> dict[int, str]:
    """ROOT, the processes below it and those in its group as {pid: command name}; ROOT also when it is not listed."""
    rows = _scan()
    members = {root} | {pid for pid, (_, group, _) in rows.items() if group == root}
    while found := {pid for pid, row in rows.items() if row[0] in members} - members:
        members.update(found)
    return {pid: rows[pid][2] if pid in rows else "?" for pid in members - {os.getpid()} if pid in rows or pid == root}


def _unprotected(members: dict[int, str]) -> dict[int, str]:
    """MEMBERS without a running dpkg, its children and its ancestors (apt-get, sh, sudo): never stopped (PR 1292)."""
    rows = _scan()
    protected = {pid for pid, row in rows.items() if row[2] == DPKG}
    while found := {pid for pid, row in rows.items() if row[0] in protected} - protected:
        protected.update(found)
    for pid in [pid for pid in protected if pid in rows]:  # the ancestors of dpkg
        parent = rows[pid][0]
        while parent in rows and parent not in protected:
            protected.add(parent)
            parent = rows[parent][0]
    return {pid: name for pid, name in members.items() if pid not in protected}


def _signal_all(pids: dict[int, str], number: signal.Signals) -> None:
    """Signal each pid; the ones owned by another user (root under sudo) through non-interactive `sudo -n kill`."""
    refused = []
    for pid in pids:
        try:
            os.kill(pid, number)
        except ProcessLookupError:
            continue
        except PermissionError:
            refused.append(str(pid))
    if refused:
        subprocess.run(  # noqa: S603 - fixed arguments, pids of our own tree
            ["sudo", "-n", "kill", "-s", number.name.removeprefix("SIG"), "--", *refused],  # noqa: S607
            check=False,
            capture_output=True,
            timeout=GRACE,
        )


def _exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _lock_holders() -> dict[int, str]:
    """{pid: command name} of the processes holding one of LOCK_FILES (from /proc/locks; none where it is absent)."""
    inodes = set()
    for name in LOCK_FILES:
        try:
            inodes.add(Path(name).stat().st_ino)
        except OSError:
            continue
    try:
        with pathlib.Path(PROC_LOCKS).open(encoding="ascii") as table:
            rows = [line.split() for line in table]
    except OSError:
        return {}
    holders = {}
    for row in rows:
        inode = row[5].rsplit(":", 1)[-1] if len(row) > 5 else ""  # noqa: PLR2004
        if inode.isdigit() and int(inode) in inodes:
            pid = int(row[4]) if row[4].isdigit() else 0
            try:
                with pathlib.Path(f"/proc/{pid}/comm").open(encoding="utf-8") as comm:
                    holders[pid] = comm.read().strip()
            except OSError:
                holders[pid] = "?"
    return holders


def _settle(members: dict[int, str], wait: float) -> int:
    """Wait until MEMBERS are gone, no dpkg runs and the locks are free: 0, else LOCKED after naming the holder."""
    deadline = time.monotonic() + wait
    while True:
        left = {pid: name for pid, name in members.items() if _exists(pid)}
        holders = _lock_holders()
        busy = _dpkg_running()
        if not (left or holders or busy):
            return 0
        if time.monotonic() >= deadline:
            names = ", ".join(f"{name} (process {pid})" for pid, name in {**left, **holders}.items()) or DPKG
            print(
                f"bounded_attempt: {names} still holds the apt/dpkg lock {wait:g} s after the stop; "
                "the retry cannot take it",
                file=sys.stderr,
                flush=True,
            )
            return LOCKED
        time.sleep(POLL)


def _gone(process: subprocess.Popen[bytes], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return True
        time.sleep(0.2)
    return False


def _stop(process: subprocess.Popen[bytes], seconds: float, grace: float, lock_wait: float) -> int:
    """End the attempt PROCESS at its deadline, unless a dpkg runs: then it goes on to its end.

    Raises:
        _BlindError: The processes of this host cannot be looked at.
    """
    if _dpkg_running():
        print(
            f"bounded_attempt: dpkg runs after {seconds:g} s: the download is over, the attempt goes on",
            file=sys.stderr,
            flush=True,
        )
        return process.wait()
    print(f"bounded_attempt: no result after {seconds:g} s; stopping the attempt", file=sys.stderr, flush=True)
    members = _tree(process.pid)  # before the stop: apt-get may sit outside the group (bead 1ayfs)
    for number in (signal.SIGTERM, signal.SIGKILL):
        # Fresh before every pass: a dpkg that started since is never stopped, nor its parent apt-get.
        _signal_all(_unprotected({pid: name for pid, name in members.items() if _exists(pid)}), number)
        if _dpkg_running():
            print("bounded_attempt: dpkg runs now: the attempt goes on", file=sys.stderr, flush=True)
            return process.wait()
        end = time.monotonic() + grace
        while time.monotonic() < end:
            process.poll()  # reaps the command itself: a zombie still answers signal 0
            if not any(_exists(pid) for pid in members):
                break
            time.sleep(0.2)
    _gone(process, grace)
    return _settle(members, lock_wait) or TIMED_OUT


def run(
    seconds: float, command: tuple[str, ...] = INSTALL, *, grace: float = GRACE, lock_wait: float = LOCK_WAIT
) -> int:
    """Run COMMAND; after SECONDS stop its process tree: SIGTERM, then SIGKILL after GRACE, then wait for the locks.

    Returns:
        The command's exit status, 124 when the deadline passed, or 125 when a lock is still held after the stop.
    """
    with subprocess.Popen(command, start_new_session=True) as process:  # noqa: S603 - INSTALL or a test's fixed command
        try:
            status = process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            try:
                return _stop(process, seconds, grace, lock_wait)
            except _BlindError as blind:
                print(
                    f"bounded_attempt: cannot see what runs ({blind}); the attempt is stopped and not repeated",
                    file=sys.stderr,
                    flush=True,
                )
                with contextlib.suppress(ProcessLookupError, PermissionError):  # it has just ended
                    os.killpg(process.pid, signal.SIGKILL)  # root's apt-get and dpkg are out of its reach
                return LOCKED
    return status


def main(arguments: list[str]) -> int:
    """Parse SECONDS; a usage error exits 2.

    Returns:
        The exit status.
    """
    try:
        [seconds] = [float(argument) for argument in arguments]
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < float("inf"):
        print("usage: bounded_attempt.py SECONDS", file=sys.stderr)
        return USAGE
    return run(seconds)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
