# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Fetch the history a CI job reads, after a checkout of one commit: main's and this commit's.

`fetch-depth: 0` brings every branch and tag instead: 330 MiB in December 2026, 279 of them one branch of old coverage
reports, where main and a pull request need about 40. Five of those full fetches got no byte until their job was over,
with nothing tested; no fetch of one commit did.

So each try has a real time limit. It also holds while git connects, for which git has no setting. A try that fails or
gets no answer is repeated once, on a new connection, and the job's page says so. There is no third.

`--tags` adds all tags; `--all` brings every branch and tag, for the scan that reads them all.

CI runs it with the machine's own Python, 3.9 on a Mac, before anything is installed: the standard library only, and no
newer syntax.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

LIMITS = {"some": 60.0, "all": 120.0}
"""Seconds for one try. Of 7,852 full fetches in the week to 25 December 2026, 99 of 100 took at most 37 s."""
TRIES = 2
ENDS_WITHIN = 10.0
"""Seconds git gets to remove its locks once it is told to end."""
TRACED = 6


def git(*arguments: str) -> list[str]:
    """A git command for this folder, whoever owns it: a job in a container is another user than its checkout's."""
    return ["git", "-c", f"safe.directory={Path.cwd()}", *arguments]


def read(*arguments: str) -> str:
    """What a git command prints."""
    return subprocess.run(git(*arguments), stdout=subprocess.PIPE, check=True, text=True, timeout=30).stdout.strip()  # noqa: S603 - fixed git arguments, no shell


def end(process: subprocess.Popen[bytes]) -> None:
    """End git and what it started; it removes its lock files when asked, so the next try finds none."""
    for sign in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sign)
            process.wait(ENDS_WITHIN)
        except (ProcessLookupError, PermissionError):  # nothing is left of it; macOS says the second
            break
        except subprocess.TimeoutExpired:
            continue


def one_try(command: list[str], limit: float) -> str:
    """Fetch once: "" when it is done, else what went wrong and how far the connection came."""
    with tempfile.TemporaryDirectory() as folder:
        trace = Path(folder) / "trace"
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_TRACE_CURL": str(trace), "GIT_TRACE_CURL_NO_DATA": "1"}
        process = subprocess.Popen(command, env=env, start_new_session=True)  # noqa: S603 - as above
        try:
            code = process.wait(limit)
        except subprocess.TimeoutExpired:
            wrong = f"no end after {limit:g} s"
        else:
            if code == 0:
                return ""
            wrong = f"exit {code}"
        end(process)
        if trace.is_file():
            print("The connection's last steps:")
            for line in trace.read_text(encoding="utf-8", errors="replace").splitlines()[-TRACED:]:
                print(f"  {line[:200]}")
        return wrong


def main(arguments: list[str]) -> int:
    """Fetch, once more if need be, and say how long it took."""
    everything = "--all" in arguments
    head = read("rev-parse", "HEAD")
    refs = ["+refs/heads/*:refs/remotes/origin/*"] if everything else ["+refs/heads/main:refs/remotes/origin/main"]
    if everything or "--tags" in arguments:
        refs.append("+refs/tags/*:refs/tags/*")
    whole = ["--unshallow"] if read("rev-parse", "--is-shallow-repository") == "true" else []
    command = git("fetch", "--no-tags", "--no-recurse-submodules", "--quiet", *whole, "origin", *refs, head)
    what = "every branch and tag" if everything else "the history of main and this commit"
    for number in range(1, TRIES + 1):
        began = time.monotonic()
        wrong = one_try(command, LIMITS["all" if everything else "some"])
        if not wrong:
            print(f"Fetched {what} in {time.monotonic() - began:.1f} s, at try {number}.")
            return 0
        if number < TRIES:
            print(f"::warning title=Fetched once more::{what}: {wrong}. Once more on a new connection.")
            sys.stdout.flush()
    print(f"::error title=No history::GitHub did not give {what} in {TRIES} tries: {wrong}. Nothing was tested.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
