"""Ask the running background service to start one job now, and not at its next slot (ADR 0169).

Whoever wrote what a job waits for leaves an empty file with the job's name and wakes the service. The service takes
the file away before it starts the job, so what is written during the run brings another one. A service that is not
there finds the file when it starts. At rest this costs one look into an empty folder, at most twice a minute.
A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import signal
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, cast

FOLDER: Final = "start-now"
"""The folder with the files, in the background service's state folder."""
FRESH: Final = timedelta(minutes=2)
"""A service that wrote its heartbeat longer ago than this is not at work: it writes it every half minute."""


def ask(state_dir: Path, job: str, now: datetime) -> None:
    """Have the background service start `job` as soon as it can, also beyond its limit of runs at once."""
    folder = state_dir / "daemon"
    with contextlib.suppress(OSError):  # without the service's folder nobody would ever look
        (folder / FOLDER).mkdir(mode=0o700, exist_ok=True)
        os.close(os.open(folder / FOLDER / job, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
        if (service := at_work(state_dir, now)) is not None:
            os.kill(service, signal.SIGCHLD)  # ignored by a process that doesn't wait for it, such as an older hz


def at_work(state_dir: Path, now: datetime) -> int | None:
    """The process of the resident service, if its heartbeat says that it runs; it may be paused."""
    try:
        read: object = json.loads((state_dir / "daemon" / "heartbeat.json").read_text(encoding="utf-8"))
        heartbeat = cast("dict[str, object]", read) if isinstance(read, dict) else {}
        last = datetime.fromisoformat(str(heartbeat.get("last_tick")))
        if heartbeat.get("mode") != "resident" or "stopped_at" in heartbeat or not timedelta(0) <= now - last <= FRESH:
            return None
    except (OSError, ValueError, TypeError):
        return None
    supervisor = heartbeat.get("supervisor")
    pid = cast("dict[str, object]", supervisor).get("pid") if isinstance(supervisor, dict) else None
    return pid if type(pid) is int and pid > 1 else None


def asked(folder: Path) -> list[str]:
    """The jobs that were asked for; `folder` is the service's own state folder."""
    try:
        with os.scandir(folder / FOLDER) as entries:
            return sorted(entry.name for entry in entries if entry.is_file(follow_symlinks=False))
    except OSError:
        return []


def take(folder: Path) -> list[str]:
    """The jobs that were asked for, each only once: what is written from here on asks again."""
    jobs = asked(folder)
    for job in jobs:
        with contextlib.suppress(OSError):
            (folder / FOLDER / job).unlink()
    return jobs


__all__ = ["FOLDER", "ask", "asked", "at_work", "take"]
