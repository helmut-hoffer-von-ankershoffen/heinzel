"""Starts the process of its own in which a Heinzel works in a folder (`_folder_worker`, ADR 0224).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_left"]

import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Final

from heinzel.modules.heinzel._job_left import RunFile

MODULE: Final = "heinzel.modules.heinzel._folder_worker"
LOG: Final = "heinzel-folder.err.log"
"""In hz's state folder."""
LOG_MAX: Final = 256 * 1024
"""Size of the error log above which the next run starts it afresh."""


def launch(state_dir: Path, session: str, run_id: str, until: datetime) -> subprocess.Popen[bytes]:
    """Start the process of one run; it outlives the caller, who has written the run's start down.

    Raises:
        OSError: If it can't be started.
    """
    folder = state_dir.resolve()
    log = folder / LOG
    afresh = os.O_TRUNC if log.exists() and log.stat().st_size > LOG_MAX else 0
    errors = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | afresh, 0o600)
    try:
        process = subprocess.Popen(  # noqa: S603 - this interpreter and a fixed module, arguments are ids, no shell
            [sys.executable, "-P", "-m", MODULE, session, run_id],
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        os.close(errors)
    # Now, and not only by the process itself: one that dies while it starts is noticed all the same.
    RunFile(state_dir, session, run_id, pid=process.pid, until=until).write()
    # A server goes on beside it and must take its end away, or the process would seem to be there for ever.
    threading.Thread(target=process.wait, name="hz-folder-worker-end", daemon=True).start()
    return process


__all__ = ["LOG", "MODULE", "launch"]
