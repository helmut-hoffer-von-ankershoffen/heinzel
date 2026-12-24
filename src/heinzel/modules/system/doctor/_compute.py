"""What the processes Heinzel runs cost, by kind: Python, the Mac app, graphics and media, web content, tools, other.

The hz Python processes, their children, the Heinzel Mac app and the WebKit processes that render its web view. Each
family names its members (`ComputeMember`): what the process is in words, its parent and its CPU time, so "Other"
holds only what is left over, never the app, WebKit networking or the tools hz starts. A
WebKit process is counted only when the Heinzel app is responsible for it or is its parent, never Safari's or another
app's. CPU time over a window is the difference to the oldest process table seen within that window; without one it is
each process's average since it started, and the breakdown says it is estimated.
"""

import contextlib
import ctypes
import sys
import time
from collections import deque
from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import ConfigDict, Field

from heinzel.spec._model import BaseModel

Family = Literal["Python", "Mac app", "Graphics and media", "Web content", "Tools", "Other"]
FAMILIES: tuple[Family, ...] = ("Python", "Mac app", "Graphics and media", "Web content", "Tools", "Other")
APP_MARKER = ".app/Contents/MacOS/"
APP_PREFIX = "Heinzel"
"""The Heinzel Mac app's bundle name starts with this (`Heinzelmaennchen.app`)."""
WEBKIT = {
    "com.apple.WebKit.GPU": "Graphics and media",
    "com.apple.WebKit.WebContent": "Web content",
    "com.apple.WebKit.Networking": "Web content",
}
"""The WebKit processes of the app's web view; networking loads the pages, so it counts with web content."""
KNOWN = {
    "com.apple.WebKit.GPU": "WebKit graphics",
    "com.apple.WebKit.WebContent": "WebKit web content",
    "com.apple.WebKit.Networking": "WebKit networking",
    "gws": "Google Workspace CLI (gws)",
    "node": "Node (node)",
    "git": "Git (git)",
    "uv": "uv (uv)",
    "claude": "Claude Code (claude)",
}
"""Processes named in words; any other is named as the system names it."""
MEMBERS = 12
"""Members a family lists, the busiest first; the count says how many there are."""
HISTORY = 64
"""Process tables kept: one a minute covers the hour window."""

FIELDS = ("pid", "ppid", "name", "exe", "cpu_times", "create_time")
"""What a row needs of a process, by psutil's names."""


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


class ComputeMember(BaseModel):
    """One process of a family: what it is in words, who started it, and its CPU time in the window."""

    name: str = Field(description="What it is, e.g. `Heinzel app`, `WebKit networking` or `hz daemon`.")
    process: str = Field(description="The process name as the system shows it, e.g. `com.apple.WebKit.Networking`.")
    pid: int = Field(gt=0, description="The process id.")
    parent: str | None = Field(default=None, description="Who started it or is responsible for it, in words.")
    cpu_seconds: float = Field(ge=0, description="CPU time in the window, in seconds.")
    cpu_percent: float = Field(ge=0, description="Percent of one core over the window.")
    share: float = Field(ge=0, le=1, description="Fraction of all Heinzel's CPU time in the window, 0 to 1.")


class ComputeFamily(BaseModel):
    """CPU time of one kind of process in the window."""

    name: Family = Field(description="Python, Mac app, Graphics and media, Web content, Tools or Other.")
    processes: int = Field(ge=0, description="Processes of this kind now.")
    cpu_seconds: float = Field(ge=0, description="CPU time in the window, in seconds.")
    cpu_percent: float = Field(ge=0, description="Percent of one core over the window; can exceed 100.")
    share: float = Field(ge=0, le=1, description="Fraction of all these processes' CPU time, 0 to 1.")
    members: list[ComputeMember] = Field(
        default_factory=list[ComputeMember], description="Its busiest processes, up to twelve, the busiest first."
    )


class ComputeBreakdown(BaseModel):
    """Where the CPU time of everything Heinzel runs went in one window, by kind of process."""

    window: int = Field(description="The window, in seconds.")
    families: list[ComputeFamily] = Field(default_factory=list[ComputeFamily], description="Each kind, fixed order.")
    estimated: bool = Field(default=False, description="True when some figures are averages since process start.")


def _app_path(path: str) -> bool:
    if APP_MARKER not in path:
        return False
    bundle = path.split(APP_MARKER, 1)[0].rsplit("/", 1)[-1]
    return bundle.startswith(APP_PREFIX)


def _app(row: Row) -> bool:
    return _app_path(row.path)


def _python(row: Row) -> bool:
    base = row.path.rsplit("/", 1)[-1] if row.path else row.name
    return row.name.lower().startswith("python") or base.lower().startswith("python")


def family_of(row: Row, parent: Row | None = None) -> Family:
    """The kind of a process: WebKit's processes, Python, the Mac app, a tool a Python process started, or other."""
    if row.name in WEBKIT:
        return WEBKIT[row.name]  # type: ignore[return-value]
    if _python(row):
        return "Python"
    if _app(row):
        return "Mac app"
    if parent is not None and _python(parent):
        return "Tools"
    return "Other"


def member_name(row: Row, roles: Mapping[int, str]) -> str:
    """A process in words: `hz daemon` for an hz process, `Heinzel app`, `WebKit networking`, `Node (node)`."""
    if row.pid in roles:
        return roles[row.pid]
    if _app(row):
        return "Heinzel app"
    if row.name in KNOWN:
        return KNOWN[row.name]
    if _python(row):
        return f"Python ({row.name})" if row.name else "Python"
    return row.name or (row.path.rsplit("/", 1)[-1] if row.path else f"pid {row.pid}")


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


def breakdown(
    history: History, table: Iterable[Row], roots: Mapping[int, str] | set[int], window: int, now: float
) -> ComputeBreakdown:
    """The CPU time of Heinzel's processes in the window, by family, each family naming its members.

    `roots` are the hz processes, each with its role in words where known (`{4821: "hz web"}`).
    """
    roles = dict(roots) if isinstance(roots, Mapping) else {}
    rows = heinzel_rows(table, set(roots))
    by_pid = {row.pid: row for row in rows}
    base = history.baseline(now, window)
    span = (now - base[0]) if base else float(window)
    seconds: dict[Family, float] = dict.fromkeys(FAMILIES, 0.0)
    counts: dict[Family, int] = dict.fromkeys(FAMILIES, 0)
    used_by: dict[int, float] = {}
    family_by: dict[int, Family] = {}
    estimated = False
    for row in rows:
        parent = by_pid.get(row.ppid)
        family = family_of(row, parent)
        family_by[row.pid] = family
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
        used_by[row.pid] = used
    history.record(now, rows)
    total = sum(seconds.values())

    def member(row: Row) -> ComputeMember:
        owner = by_pid.get(row.ppid) or (by_pid.get(row.responsible) if row.responsible else None)
        used = used_by[row.pid]
        return ComputeMember(
            name=member_name(row, roles),
            process=row.name or f"pid {row.pid}",
            pid=row.pid,
            parent=member_name(owner, roles) if owner is not None else None,
            cpu_seconds=round(used, 3),
            cpu_percent=used / span * 100 if span > 0 else 0.0,
            share=min(1.0, used / total) if total > 0 else 0.0,
        )

    ranked = sorted(rows, key=lambda row: (-used_by[row.pid], row.pid))
    families = [
        ComputeFamily(
            name=family,
            processes=counts[family],
            cpu_seconds=round(seconds[family], 3),
            cpu_percent=seconds[family] / span * 100 if span > 0 else 0.0,
            share=min(1.0, seconds[family] / total) if total > 0 else 0.0,
            members=[member(row) for row in ranked if family_by[row.pid] == family][:MEMBERS],
        )
        for family in FAMILIES
    ]
    return ComputeBreakdown(window=window, families=families, estimated=estimated)


class _MacProcesses:
    """What macOS says about processes, asked with libproc and only for what tells Heinzel's processes from others.

    psutil asks for one process at a time and twice for each, and the system walks all of them for every answer: with
    1,300 processes that was most of what the web app's Today page cost, for some twenty processes of Heinzel's.
    """

    ALL, CHILDREN = 1, 6
    """`PROC_ALL_PIDS` and `PROC_PPID_ONLY` of `sys/proc_info.h`."""
    LONGEST_PATH = 4096
    SPARE = 64
    """Room for processes that start between asking how many there are and listing them."""

    def __init__(self) -> None:
        """Find the functions.

        Raises:
            OSError: If the library is missing.
            AttributeError: If this macOS has no such function.
        """
        library = ctypes.CDLL("/usr/lib/libproc.dylib")
        self._list, self._path = library.proc_listpids, library.proc_pidpath
        self._list.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_int]
        self._path.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        self._responsible = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
        self._responsible.argtypes = [ctypes.c_int]
        self._buffer = ctypes.create_string_buffer(self.LONGEST_PATH)

    def _pids(self, kind: int, of: int = 0) -> list[int]:
        size = ctypes.sizeof(ctypes.c_int)
        room = self._list(kind, of, None, 0) // size + self.SPARE
        while True:
            found = (ctypes.c_int * room)()
            count = self._list(kind, of, found, room * size) // size
            if count < room:
                return [pid for pid in found[:count] if pid > 0]
            room *= 2

    def _is_app(self, pid: int) -> bool:
        length = self._path(pid, self._buffer, self.LONGEST_PATH)
        return length > 0 and _app_path(self._buffer.raw[:length].decode(errors="replace"))

    def of_heinzel(self, roots: Iterable[int]) -> dict[int, int | None]:
        """The processes `heinzel_rows` keeps, each with the other process macOS holds responsible for it.

        Raises:
            OSError: If macOS lists no processes.
        """
        every = self._pids(self.ALL)
        if not every:
            msg = "macOS lists no processes"
            raise OSError(msg)
        responsible = {pid: owner for pid in every if (owner := self._responsible(pid)) > 0 and owner != pid}
        charged: dict[int, list[int]] = {}
        for pid, owner in responsible.items():
            charged.setdefault(owner, []).append(pid)
        listed = set(every)
        waiting = [*roots, *(pid for pid in every if self._is_app(pid))]
        ours: set[int] = set()
        while waiting:
            pid = waiting.pop()
            if pid in ours or pid not in listed:
                continue
            ours.add(pid)
            waiting += [child for child in (*self._pids(self.CHILDREN, pid), *charged.get(pid, ())) if child > 1]
        return {pid: responsible.get(pid) for pid in sorted(ours)}


def _row(info: Mapping[str, Any], responsible: int | None = None) -> Row:
    times = info.get("cpu_times")
    return Row(
        pid=info["pid"],
        ppid=info.get("ppid") or 0,
        name=info.get("name") or "",
        path=info.get("exe") or "",
        cpu_seconds=(times.user + times.system) if times else 0.0,
        started=info.get("create_time") or 0.0,
        responsible=responsible,
    )


def read_table(roots: Iterable[int]) -> list[Row]:
    """The processes now, at least all of Heinzel's; one that is gone or may not be read is left out.

    On macOS only Heinzel's processes are read in full, elsewhere every process.
    """
    import psutil  # noqa: PLC0415 - boot and the web head never import psutil (startup_imports_test)

    if sys.platform == "darwin":
        with contextlib.suppress(OSError, AttributeError):
            rows: list[Row] = []
            for pid, responsible in _MacProcesses().of_heinzel(roots).items():
                with contextlib.suppress(psutil.NoSuchProcess):
                    info = psutil.Process(pid).as_dict(FIELDS)  # pyright: ignore[reportUnknownMemberType]
                    rows.append(_row(info, responsible))
            return rows
    return [_row(process.info) for process in psutil.process_iter(FIELDS) if process.pid > 0]


_history = History()
"""The tables this process has seen: the web app's widget refresh keeps a baseline for each window."""


def current(roots: Mapping[int, str] | set[int], window: int) -> ComputeBreakdown | None:
    """The breakdown for the window from the live table; none when the table can't be read."""
    import psutil  # noqa: PLC0415 - boot and the web head never import psutil (startup_imports_test)

    try:
        table = read_table(roots)
    except psutil.Error:
        return None
    return breakdown(_history, table, roots, window, time.time())
