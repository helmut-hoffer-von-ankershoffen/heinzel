"""Run the first browser-dependency install with a deadline that also stops what it started through sudo.

Usage: python3 -I scripts/bounded_attempt.py SECONDS   (from the repository root)

A mirror that trickles never makes APT fail (it has no minimum rate), so the first browser-dependency install of
test-browser-deps runs under this deadline and the second attempt, another mirror first, gets its turn (bead l19jt).
`timeout` is not enough: Playwright runs `sudo -- sh -c "apt-get update && apt-get install ..."`, the user cannot signal
root's apt-get, and sudo hands a signal only to the `sh` it started, which dies and leaves apt-get downloading (tried in
ubuntu:24.04). So the command gets a process group of its own; at the deadline the whole group gets SIGTERM, through
non-interactive `sudo -n kill` for the members the user may not signal (CI runners have passwordless sudo), and SIGKILL
after GRACE. Exit status: the install's own, or 124 when the deadline passed. The command is fixed here, never read
from the arguments: it is the Makefile's `$(WEB) exec playwright-core install --with-deps chromium webkit` (a test keeps
them equal).
"""

import os
import signal
import subprocess
import sys
import time

GRACE = 30.0
TIMED_OUT = 124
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
            timeout=30,
        )


def _gone(process: subprocess.Popen[bytes], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        process.poll()
        if not _alive(process.pid):
            return True
        time.sleep(0.2)
    return False


def run(seconds: float, command: tuple[str, ...] = INSTALL, *, grace: float = GRACE) -> int:
    """Run COMMAND; after SECONDS stop its whole process group: SIGTERM, then SIGKILL after GRACE.

    Returns:
        The command's exit status, or 124 when the deadline passed.
    """
    with subprocess.Popen(command, start_new_session=True) as process:  # noqa: S603 - INSTALL or a test's fixed command
        try:
            status = process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            print(f"bounded_attempt: no result after {seconds:g} s; stopping the attempt", file=sys.stderr, flush=True)
            _stop(process.pid, signal.SIGTERM)
            if not _gone(process, grace):
                _stop(process.pid, signal.SIGKILL)
                _gone(process, grace)
            process.wait()
            return TIMED_OUT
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
