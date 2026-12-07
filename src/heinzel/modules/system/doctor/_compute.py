"""What the processes Heinzel runs cost, by kind: Python, graphics and media, web content and other.

The hz Python processes, their children, the Heinzel Mac app and the WebKit processes that render its web view. A
WebKit process is counted only when the Heinzel app is responsible for it or is its parent, never Safari's or another
app's. CPU time over a window is the difference to the oldest process table seen within that window; without one it is
each process's average since it started, and the breakdown says it is estimated.
"""

import contextlib
import ctypes
import sys
import time
from collections import deque
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Family = Literal["Python", "Graphics and media", "Web content", "Other"]
FAMILIES: tuple[Family, ...] = ("Python", "Graphics and media", "Web content", "Other")
APP_MARKER = ".app/Contents/MacOS/"
APP_PREFIX = "Heinzel"
"""The Heinzel Mac app's bundle name starts with this (`Heinzelmaennchen.app`)."""
WEBKIT = {
    "com.apple.WebKit.GPU": "Graphics and media",
    "com.apple.WebKit.WebContent": "Web content",
}
HISTORY = 64
"""Process tables kept: one a minute covers the hour window."""


class Row(BaseModel):
    """One process of the table: ids, name, path and its CPU time so far; never arguments."""

    model_config = ConfigDict(frozen=True)

    pid: int
    ppid: int
    name: str
    path: str = ""
    cpu_seconds: float = 0.0
    started: float = 0.0
    responsible: int | None = None


class ComputeFamily(BaseModel):
    """CPU time of one kind of process in the window."""

    name: Family = Field(description="Python, Graphics and media, Web content or Other.")
    processes: int = Field(ge=0, description="Processes of this kind now.")
    cpu_seconds: float = Field(ge=0, description="CPU time in the window, in seconds.")
    cpu_percent: float = Field(ge=0, description="Percent of one core over the window; can exceed 100.")
    share: float = Field(ge=0, le=1, description="Fraction of all these processes' CPU time, 0 to 1.")


class ComputeBreakdown(BaseModel):
    """Where the CPU time of everything Heinzel runs went in one window, by kind of process."""

    window: int = Field(description="The window, in seconds.")
    families: list[ComputeFamily] = Field(default_factory=list[ComputeFamily], description="Each kind, fixed order.")
    estimated: bool = Field(default=False, description="True when some figures are averages since process start.")


def _app(row: Row) -> bool:
    if APP_MARKER not in row.path:
        return False
    bundle = row.path.split(APP_MARKER, 1)[0].rsplit("/", 1)[-1]
    return bundle.startswith(APP_PREFIX)


def family_of(row: Row) -> Family:
    """The kind of a process by its name: WebKit's GPU and web content processes, Python, or other."""
    if row.name in WEBKIT:
        return WEBKIT[row.name]  # type: ignore[return-value]
    base = row.path.rsplit("/", 1)[-1] if row.path else row.name
    if row.name.lower().startswith("python") or base.lower().startswith("python"):
        return "Python"
    return "Other"


def heinzel_rows(table: Iterable[Row], roots: set[int]) -> list[Row]:
    """The hz processes `roots`, the Heinzel app, their descendants, and processes either is responsible for."""
    rows = list(table)
    ours = set(roots) | {row.pid for row in rows if _app(row)}
    ours &= {row.pid for row in rows}
    changed = True
    while changed:
        changed = False
        for row in rows:
            if row.pid in ours or row.pid <= 1:
                continue
            if row.ppid in ours or (row.responsible is not None and row.responsible in ours):
                ours.add(row.pid)
                changed = True
    return [row for row in rows if row.pid in ours]


class History:
    """Recent process tables, as (time, CPU seconds by process), to take window differences from."""

    def __init__(self) -> None:
        self.tables: deque[tuple[float, dict[tuple[int, float], float]]] = deque(maxlen=HISTORY)

    def record(self, now: float, rows: Iterable[Row]) -> None:
        """Keep this table, at most one a minute apart, so the hour window keeps a baseline."""
        if self.tables and now - self.tables[-1][0] < 60:  # noqa: PLR2004 - one a minute
            return
        self.tables.append((now, {(row.pid, row.started): row.cpu_seconds for row in rows}))

    def baseline(self, now: float, window: int) -> tuple[float, dict[tuple[int, float], float]] | None:
        """The oldest table within the window, if one is at least a few seconds old."""
        for seen, table in self.tables:
            if now - window - 1 <= seen <= now - 5:
                return seen, table
        return None


def breakdown(history: History, table: Iterable[Row], roots: set[int], window: int, now: float) -> ComputeBreakdown:
    """The CPU time of Heinzel's processes in the window, by family."""
    rows = heinzel_rows(table, roots)
    base = history.baseline(now, window)
    span = (now - base[0]) if base else float(window)
    seconds: dict[Family, float] = dict.fromkeys(FAMILIES, 0.0)
    counts: dict[Family, int] = dict.fromkeys(FAMILIES, 0)
    estimated = False
    for row in rows:
        family = family_of(row)
        counts[family] += 1
        previous = base[1].get((row.pid, row.started)) if base else None
        if previous is not None:
            used = max(0.0, row.cpu_seconds - previous)
        elif row.started >= now - span:
            used = row.cpu_seconds
        else:
            lifetime = max(1.0, now - row.started)
            used = row.cpu_seconds / lifetime * span
            estimated = True
        seconds[family] += used
    history.record(now, rows)
    total = sum(seconds.values())
    families = [
        ComputeFamily(
            name=family,
            processes=counts[family],
            cpu_seconds=round(seconds[family], 3),
            cpu_percent=seconds[family] / span * 100 if span > 0 else 0.0,
            share=min(1.0, seconds[family] / total) if total > 0 else 0.0,
        )
        for family in FAMILIES
    ]
    return ComputeBreakdown(window=window, families=families, estimated=estimated)


def _responsible() -> object | None:
    if sys.platform == "darwin":
        with contextlib.suppress(OSError, AttributeError):
            function = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
            function.restype, function.argtypes = ctypes.c_int, [ctypes.c_int]
            return function
    return None


def read_table() -> list[Row]:
    """The process table now; a process that is gone or may not be read is left out."""
    import psutil  # noqa: PLC0415 - boot and the web head never import psutil (startup_imports_test)

    responsible = _responsible()
    rows: list[Row] = []
    for process in psutil.process_iter(["pid", "ppid", "name", "exe", "cpu_times", "create_time"]):
        info = process.info
        times = info.get("cpu_times")
        pid = info.get("pid") or 0
        if pid <= 0:
            continue
        owner = None
        if responsible is not None:
            with contextlib.suppress(Exception):
                owner = int(responsible(pid))  # type: ignore[operator]
        rows.append(
            Row(
                pid=pid,
                ppid=info.get("ppid") or 0,
                name=info.get("name") or "",
                path=info.get("exe") or "",
                cpu_seconds=(times.user + times.system) if times else 0.0,
                started=info.get("create_time") or 0.0,
                responsible=owner if owner and owner != pid else None,
            )
        )
    return rows


_history = History()
"""The tables this process has seen: the web app's widget refresh keeps a baseline for each window."""


def current(roots: set[int], window: int) -> ComputeBreakdown | None:
    """The breakdown for the window from the live table; none when the table can't be read."""
    import psutil  # noqa: PLC0415 - boot and the web head never import psutil (startup_imports_test)

    try:
        table = read_table()
    except psutil.Error:
        return None
    return breakdown(_history, table, roots, window, time.time())
