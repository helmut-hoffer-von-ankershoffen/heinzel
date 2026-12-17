# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Run the first browser-dependency install with a deadline that also stops what it started through sudo.

Usage: python3 -I scripts/bounded_attempt.py SECONDS   (from the repository root)

A mirror that trickles never makes APT fail (it has no minimum rate), so the first browser-dependency install of
test-browser-deps runs under this deadline and the second attempt, another mirror first, gets its turn (bead l19jt).
`timeout` is not enough: Playwright runs `sudo -- sh -c "apt-get update && apt-get install ..."`, the user cannot signal
root's apt-get, and sudo hands a signal only to the `sh` it started, which dies and leaves apt-get downloading (tried in
ubuntu:24.04). So the command gets a process group of its own; at the deadline the whole group gets SIGTERM, through
non-interactive `sudo -n kill` for the members the user may not signal (CI runners have passwordless sudo), and SIGKILL
after GRACE. Only the download is bounded: APT starts dpkg in a session of its own (Dpkg::Use-Pty), out of the group's
reach, so a deadline that finds dpkg running lets the attempt finish (the step limit still bounds it), and a stop waits
until no dpkg is left, so the retry's `dpkg --configure -a` never meets a held lock (review of PR 1292, F1).
The group is not all of what the attempt started: `sudo` runs its command in a session of its own (use_pty), so after
the stop root's apt-get (job 154077343520, process 2655) kept downloading and kept /var/lib/apt/lists/lock, and the
retry failed on it (bead 1ayfs). So the deadline first takes the whole process tree below the command (ps), stops
every member except dpkg and its children (never a dpkg that is configuring), and returns only when all of them are
gone and the apt and dpkg locks are free (/proc/locks), within LOCK_WAIT; a lock still held then ends the attempt
with 125 and names the holder.
Exit status: the install's own, 124 when the deadline passed, or 125 when a lock is still held after the stop.
The command is fixed here, never read from the arguments: it is the Makefile's
`$(WEB) exec playwright-core install --with-deps chromium webkit` (a test keeps them equal).
"""

import os
import pathlib
import signal
import subprocess
import sys
import time
from pathlib import Path

GRACE = 10.0  # per escalation step; with each `sudo -n kill` bounded the same, a stop costs at most about 40 s
DPKG = "dpkg"
POLL = 0.5
TIMED_OUT = 124
LOCKED = 125
LOCK_WAIT = 120.0  # how long a stop waits for its members and the locks; a dpkg that is configuring needs the time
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


def _alive(group: int) -> bool:
    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # only members owned by another user (root under sudo) are left
    return True


def _stop(group: int, number: signal.Signals) -> None:
    try:
        os.killpg(group, number)
    except ProcessLookupError:
        return
    except PermissionError:
        pass
    if _alive(group):
        # sudo from PATH, as Playwright runs it; fixed arguments, and the group is our own child's.
        subprocess.run(  # noqa: S603
            ["sudo", "-n", "kill", "-s", number.name.removeprefix("SIG"), "--", f"-{group}"],  # noqa: S607
            check=False,
            capture_output=True,
            timeout=GRACE,
        )


def _dpkg_running() -> bool:
    """Whether a process named DPKG runs on this host (any user, any session)."""
    found = subprocess.run(  # noqa: S603 - fixed arguments
        ["pgrep", "-x", DPKG],  # noqa: S607 - procps' pgrep from PATH, on Linux and macOS
        check=False,
        capture_output=True,
        timeout=GRACE,
    )
    return found.returncode == 0


def _tree(root: int) -> dict[int, str]:
    """The processes below ROOT and in its group as {pid: command name}; dpkg and its children are left out."""
    listing = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,pgid=,comm="],  # noqa: S607 - procps' or BSD ps from PATH
        check=False,
        capture_output=True,
        text=True,
        timeout=GRACE,
    ).stdout
    rows: dict[int, tuple[int, int, str]] = {}
    for line in listing.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and all(field.isdigit() for field in fields[:3]):  # noqa: PLR2004
            rows[int(fields[0])] = (int(fields[1]), int(fields[2]), Path(fields[3]).name)
    members = {root} | {pid for pid, (_, group, _) in rows.items() if group == root}
    protected = {pid for pid, row in rows.items() if row[2] == DPKG}
    for tree in (members, protected):
        while found := {pid for pid, row in rows.items() if row[0] in tree} - tree:
            tree.update(found)
    return {pid: rows[pid][2] for pid in members - protected - {os.getpid()} if pid in rows}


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
        process.poll()
        if not _alive(process.pid):
            return True
        time.sleep(0.2)
    return False


def run(
    seconds: float, command: tuple[str, ...] = INSTALL, *, grace: float = GRACE, lock_wait: float = LOCK_WAIT
) -> int:
    """Run COMMAND; after SECONDS stop its whole process group: SIGTERM, then SIGKILL after GRACE.

    Returns:
        The command's exit status, or 124 when the deadline passed.
    """
    with subprocess.Popen(command, start_new_session=True) as process:  # noqa: S603 - INSTALL or a test's fixed command
        try:
            status = process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            if _dpkg_running():
                print(
                    f"bounded_attempt: dpkg runs after {seconds:g} s: the download is over, the attempt goes on",
                    file=sys.stderr,
                    flush=True,
                )
                return process.wait()
            print(f"bounded_attempt: no result after {seconds:g} s; stopping the attempt", file=sys.stderr, flush=True)
            members = _tree(process.pid)  # before the stop: sudo's own session keeps apt-get out of the group
            _stop(process.pid, signal.SIGTERM)
            _signal_all(members, signal.SIGTERM)
            if not _gone(process, grace):
                _stop(process.pid, signal.SIGKILL)
                _gone(process, grace)
            process.wait()
            end = time.monotonic() + grace
            while any(_exists(pid) for pid in members) and time.monotonic() < end:
                time.sleep(0.2)
            _signal_all({pid: name for pid, name in members.items() if _exists(pid)}, signal.SIGKILL)
            # dpkg may have started between the check and the stop; it finishes in its own session.
            return _settle(members, lock_wait) or TIMED_OUT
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
