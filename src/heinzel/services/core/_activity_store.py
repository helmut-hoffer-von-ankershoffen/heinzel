"""Process facts and the owner-only activity snapshots of every long-lived hz process (ADR 0184).

Each sampling process writes `state_dir/activity/<pid>.json` every ten seconds. The reader gathers them into one
report, refreshes each living process's facts from the operating system, and drops a snapshot whose process is gone or
whose PID now belongs to a process started at another time. Only names and counts are read: never command lines,
arguments or file names.
"""

__lazy_modules__ = ["psutil"]

import contextlib
import resource
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import psutil
from pydantic import ValidationError

from heinzel.services.core._private_control import LIMIT, private_read, private_write
from heinzel.spec._activity import (
    MAX_CHILDREN,
    MAX_PROBLEMS,
    ActivityBucket,
    ActivityReport,
    ActivityWindow,
    ProcessActivity,
    ProcessFacts,
    ProcessRole,
)
from heinzel.spec._errors import HeinzelError

__all__ = [
    "FOLDER",
    "STALE_SECONDS",
    "fitted",
    "own_peak_rss_mb",
    "process_facts",
    "read_report",
    "remove_snapshot",
    "snapshot_path",
    "write_snapshot",
]

FOLDER = "activity"
STALE_SECONDS = 60.0
"""A running sampler that has not written for this long is reported as a problem."""
_BIRTH_TOLERANCE = 1.0
"""Seconds a snapshot's start may differ from the process's: create times are rounded differently per system."""
_MEGABYTE = 1024 * 1024


def snapshot_path(state_dir: Path, pid: int) -> Path:
    """Where process `pid` writes its snapshot."""
    return state_dir / FOLDER / f"{pid}.json"


def own_peak_rss_mb() -> float | None:
    """This process's peak resident memory; the system counts bytes on macOS and kilobytes on Linux."""
    try:
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except (OSError, ValueError):
        return None
    return round(peak / (_MEGABYTE if sys.platform == "darwin" else 1024), 1)


def _children(process: psutil.Process) -> tuple[int, list[str]]:
    """How many children `process` has at all levels, and the names of the busiest few."""
    try:
        children = process.children(recursive=True)
    except psutil.Error:
        return 0, []
    busy: list[tuple[float, str]] = []
    for child in children:
        with contextlib.suppress(psutil.Error):
            user, system = cast("tuple[float, float]", tuple(child.cpu_times())[:2])
            busy.append((user + system, child.name()))
    busy.sort(key=lambda item: -item[0])
    return len(children), [name for _, name in busy[:MAX_CHILDREN] if name.strip()]


def process_facts(
    role: ProcessRole,
    pid: int,
    *,
    children: bool = False,
    open_files: bool = False,
    peak_rss_mb: float | None = None,
) -> ProcessFacts:
    """What the operating system says about `pid`; children and open files only when asked, as they cost more.

    Raises:
        psutil.Error: If the process is gone or may not be read.
    """
    process = psutil.Process(pid)
    with process.oneshot():
        name = process.name() or f"pid {pid}"
        parent_pid = process.ppid() or None
        created = process.create_time()
        threads = process.num_threads()
        rss = process.memory_info().rss
        files: int | None = None
        if open_files:
            with contextlib.suppress(psutil.Error, AttributeError):
                files = process.num_fds()
    parent_name: str | None = None
    if parent_pid is not None:
        with contextlib.suppress(psutil.Error):
            parent_name = psutil.Process(parent_pid).name() or None
    count, top = _children(process) if children else (0, [])
    return ProcessFacts(
        role=role,
        name=name,
        pid=pid,
        parent_pid=parent_pid,
        parent_name=parent_name,
        started_at=datetime.fromtimestamp(created, UTC),
        uptime_seconds=round(max(0.0, time.time() - created), 1),
        threads=threads,
        children=count,
        top_children=top,
        rss_mb=round(rss / _MEGABYTE, 1),
        peak_rss_mb=peak_rss_mb,
        open_files=files,
    )


def _merge_tail(window: ActivityWindow) -> ActivityWindow:
    """`window` with its two smallest buckets as one `other`, to make a snapshot smaller."""
    keep, tail = window.buckets[:-2], window.buckets[-2:]
    other = ActivityBucket(
        kind="other",
        name="other",
        cpu_percent=round(sum(bucket.cpu_percent for bucket in tail), 2),
        share=min(1.0, round(sum(bucket.share for bucket in tail), 4)),
    )
    return window.model_copy(update={"buckets": [*keep, other]})


def fitted(activity: ProcessActivity) -> str:
    """The snapshot as compact JSON within the private file limit, merging the smallest buckets until it fits."""
    text = activity.model_dump_json()
    while len(text.encode()) > LIMIT:
        widest = max(activity.windows, key=lambda window: len(window.buckets), default=None)
        if widest is None or len(widest.buckets) < 2:  # noqa: PLR2004 - two buckets merge into one
            break
        windows = [_merge_tail(window) if window is widest else window for window in activity.windows]
        activity = activity.model_copy(update={"windows": windows})
        text = activity.model_dump_json()
    return text


def write_snapshot(state_dir: Path, activity: ProcessActivity) -> None:
    """Replace this process's owner-only snapshot.

    Raises:
        HeinzelError: If the folder or an existing file is not private.
        OSError: If it can't be written.
    """
    private_write(snapshot_path(state_dir, activity.facts.pid), fitted(activity))


def remove_snapshot(state_dir: Path, pid: int) -> None:
    """Remove `pid`'s snapshot, when the process stops or is gone."""
    with contextlib.suppress(OSError):
        snapshot_path(state_dir, pid).unlink(missing_ok=True)


def _alive(activity: ProcessActivity) -> bool:
    """Whether the snapshot's process still runs: the same PID, started at the same time."""
    try:
        created = psutil.Process(activity.facts.pid).create_time()
    except psutil.Error:
        return False
    return abs(created - activity.facts.started_at.timestamp()) <= _BIRTH_TOLERANCE


def _refreshed(activity: ProcessActivity, *, open_files: bool) -> ProcessActivity:
    """The snapshot with facts read now; the peak memory is the process's own word, as only it can read it."""
    facts = activity.facts
    with contextlib.suppress(psutil.Error, ValidationError):
        facts = process_facts(
            facts.role, facts.pid, children=True, open_files=open_files, peak_rss_mb=facts.peak_rss_mb
        )
    return activity.model_copy(update={"facts": facts})


def read_report(
    state_dir: Path,
    *,
    open_files: bool = False,
    live: ProcessActivity | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ActivityReport:
    """Every living hz process's activity; `live` stands in for this process's own, possibly older, snapshot."""
    folder = state_dir / FOLDER
    found: dict[int, ProcessActivity] = {}
    problems: list[str] = []
    paths = sorted(folder.glob("*.json")) if folder.is_dir() else []
    for path in paths:
        if not path.stem.isdigit():
            continue
        pid = int(path.stem)
        try:
            activity = ProcessActivity.model_validate_json(private_read(path))
        except (HeinzelError, OSError, UnicodeDecodeError, ValidationError):
            problems.append(f"The activity of process {pid} could not be read.")
            continue
        if activity.facts.pid != pid or not _alive(activity):
            remove_snapshot(state_dir, pid)
            continue
        found[pid] = activity
    if live is not None:
        found[live.facts.pid] = live
    processes: list[ProcessActivity] = []
    for pid in sorted(found):
        activity = _refreshed(found[pid], open_files=open_files)
        age = (now() - activity.sampled_at).total_seconds()
        if activity.sampler.state in {"running", "slowed"} and age > STALE_SECONDS:
            problems.append(f"Process {pid} last wrote its activity {int(age)} seconds ago.")
        processes.append(activity)
    return ActivityReport(processes=processes, problems=problems[:MAX_PROBLEMS])
