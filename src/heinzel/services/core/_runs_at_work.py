"""Whether a Heinzel is at work in a folder: such a run may take an hour, and hz's own update waits for it (ADR 0224).

Each run that goes on has one small file, which its own process writes and takes away (`_job_left` of the Heinzels'
module). A run in a folder says in it until when it goes on at the latest. So long it holds an update up and no longer,
whatever became of the run. Runs that follow one another without a gap hold it up for `MOST` in all.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import time
from pathlib import Path
from typing import Final

from heinzel.services.core._private_control import private_read
from heinzel.spec._errors import HeinzelError

FOLDER: Final = "heinzel-job-runs"
"""In hz's state folder: one file for each run that goes on."""
AT_WORK: Final = "a Heinzel at work in a folder"
"""What `waiting_for` says while one is."""
MOST: Final = 3 * 3600.0
"""Seconds an update waits for such runs in all: the longest one takes little more than an hour."""


def at_work_until(state_dir: Path, now: float) -> float:
    """When the last of them is over at the latest; 0 when none is at work. A file nobody can read holds nothing up."""
    latest = 0.0
    for path in (state_dir / FOLDER).glob("*.json"):
        try:
            until = float(json.loads(private_read(path)).get("until") or 0)
        except (HeinzelError, OSError, ValueError, TypeError, AttributeError):
            continue
        latest = max(latest, until if now < until <= now + MOST else 0.0)
    return latest


class RunsAtWork:
    """Holds an update up for the runs that go on, `MOST` in all."""

    def __init__(self, state_dir: Path) -> None:
        """Look in hz's state folder."""
        self._state_dir, self._since = state_dir, 0.0

    def hold(self, now: float | None = None) -> bool:
        """Whether an update still waits for one of them."""
        now = time.time() if now is None else now
        if not at_work_until(self._state_dir, now):
            self._since = 0.0
            return False
        self._since = min(self._since or now, now)
        return now - self._since < MOST


__all__ = ["AT_WORK", "FOLDER", "MOST", "RunsAtWork", "at_work_until"]
