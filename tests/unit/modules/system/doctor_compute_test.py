"""The compute breakdown of Doctor: Python, graphics and media, web content and other processes Heinzel costs."""

import ctypes
import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

from heinzel import GraphicWidget, WidgetViews
from heinzel.modules.system.doctor import _activity, _compute
from heinzel.modules.system.doctor._compute import Row
from heinzel.spec._activity import ActivityReport

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "activity_report.json"
APP = "/Applications/Heinzelmaennchen.app/Contents/MacOS/Heinzel"
SAFARI = "/Applications/Safari.app/Contents/MacOS/Safari"
XPC = "/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices"
NOW = 10_000.0


def _report() -> ActivityReport:
    return ActivityReport.model_validate(json.loads(FIXTURE.read_text()))


def _webkit(pid: int, kind: str, cpu: float, responsible: int) -> Row:
    name = f"com.apple.WebKit.{kind}"
    return Row(
        pid=pid,
        ppid=1,
        name=name,
        path=f"{XPC}/{name}.xpc/Contents/MacOS/{name}",
        cpu_seconds=cpu,
        started=NOW - 5000,
        responsible=responsible,
    )


def _table(hz_pid: int, *, gpu: float = 30.0, content: float = 60.0) -> list[Row]:
    return [
        Row(pid=hz_pid, ppid=1, name="python3.15", path="/x/bin/python", cpu_seconds=90.0, started=NOW - 5000),
        Row(pid=700, ppid=hz_pid, name="python3.15", path="/x/bin/python", cpu_seconds=12.0, started=NOW - 5000),
        Row(pid=701, ppid=hz_pid, name="git", path="/usr/bin/git", cpu_seconds=3.0, started=NOW - 5000),
        Row(pid=800, ppid=1, name="Heinzel", path=APP, cpu_seconds=6.0, started=NOW - 5000),
        _webkit(801, "GPU", gpu, 800),
        _webkit(802, "WebContent", content, 800),
        _webkit(803, "Networking", 9.0, 800),
        Row(pid=900, ppid=1, name="Safari", path=SAFARI, cpu_seconds=500.0, started=NOW - 5000),
        _webkit(901, "GPU", 400.0, 900),
        _webkit(902, "WebContent", 700.0, 900),
        Row(pid=903, ppid=1, name="python3.15", path="/other/python", cpu_seconds=50.0, started=NOW - 5000),
    ]


def _hz_pid() -> int:
    return _report().processes[0].facts.pid


def _family(breakdown: _compute.ComputeBreakdown, name: str) -> _compute.ComputeFamily:
    return next(family for family in breakdown.families if family.name == name)


def test_each_process_lands_in_its_family():
    rows = _compute.heinzel_rows(_table(_hz_pid()), {_hz_pid()})
    by_pid = {row.pid: row for row in rows}
    families = {row.pid: _compute.family_of(row, by_pid.get(row.ppid)) for row in rows}
    assert families == {
        _hz_pid(): "Python",
        700: "Python",
        701: "Tools",  # git, started by hz
        800: "Mac app",
        801: "Graphics and media",
        802: "Web content",
        803: "Web content",  # WebKit networking loads the app's pages
    }


def test_every_family_names_its_members_with_their_parent_and_other_holds_only_the_rest():
    notifier = Row(pid=810, ppid=800, name="Heinzel Notifier", path="/x/Notifier", cpu_seconds=2.0, started=NOW - 5000)
    gws = Row(pid=702, ppid=_hz_pid(), name="gws", path="/opt/bin/gws", cpu_seconds=4.0, started=NOW - 5000)
    table = [*_table(_hz_pid()), notifier, gws]
    breakdown = _compute.breakdown(_compute.History(), table, {_hz_pid(): "hz daemon"}, 300, NOW)
    named = {family.name: [(m.name, m.parent) for m in family.members] for family in breakdown.families}
    assert named["Mac app"] == [("Heinzel app", None)]
    assert named["Tools"] == [("Google Workspace CLI (gws)", "hz daemon"), ("Git (git)", "hz daemon")]
    assert ("WebKit networking", "Heinzel app") in named["Web content"]
    assert named["Python"][0] == ("hz daemon", None)
    assert named["Other"] == [("Heinzel Notifier", "Heinzel app")]
    member = _family(breakdown, "Tools").members[0]
    assert (member.process, member.pid) == ("gws", 702)
    assert member.share == pytest.approx(member.cpu_seconds / sum(f.cpu_seconds for f in breakdown.families), abs=1e-3)


def test_the_compute_legend_names_the_busiest_members_of_each_family():
    gws = Row(pid=702, ppid=_hz_pid(), name="gws", path="/opt/bin/gws", cpu_seconds=4.0, started=NOW - 5000)
    node = Row(pid=703, ppid=_hz_pid(), name="node", path="/opt/bin/node", cpu_seconds=3.5, started=NOW - 5000)
    uv = Row(pid=704, ppid=_hz_pid(), name="uv", path="/opt/bin/uv", cpu_seconds=1.0, started=NOW - 5000)
    table = [*_table(_hz_pid()), gws, node, uv]
    compute = _compute.breakdown(_compute.History(), table, {_hz_pid(): "hz web"}, 300, NOW)
    result = _activity.overview(_report(), 300, None).model_copy(update={"compute": compute})
    views = _activity.widget_for(result)
    assert isinstance(views, WidgetViews)
    view = next(view for view in views.views if view.id == "compute")
    assert isinstance(view.widget, GraphicWidget)
    assert view.widget.shares is not None
    details = {segment.label: segment.detail for segment in view.widget.shares.segments}
    assert details["Tools"] == "Google Workspace CLI (gws), Node (node), Git (git) and 1 more"
    assert details["Mac app"] == "Heinzel app"


def test_webkit_of_safari_and_foreign_python_are_not_heinzels():
    pids = {row.pid for row in _compute.heinzel_rows(_table(_hz_pid()), {_hz_pid()})}
    assert not pids & {900, 901, 902, 903}


def test_a_webkit_child_counts_by_its_parent_without_a_responsible_pid():
    child = _webkit(804, "WebContent", 1.0, 0).model_copy(update={"ppid": 800, "responsible": None})
    pids = {row.pid for row in _compute.heinzel_rows([*_table(_hz_pid()), child], {_hz_pid()})}
    assert 804 in pids


def test_the_window_counts_cpu_time_since_the_baseline():
    history = _compute.History()
    history.record(NOW - 300, _table(_hz_pid()))
    later = _table(_hz_pid(), gpu=45.0, content=90.0)
    breakdown = _compute.breakdown(history, later, {_hz_pid()}, 300, NOW)
    gpu, web = _family(breakdown, "Graphics and media"), _family(breakdown, "Web content")
    assert (gpu.cpu_seconds, web.cpu_seconds) == (15.0, 30.0)
    assert gpu.cpu_percent == pytest.approx(5.0)
    assert gpu.share + web.share == pytest.approx(1.0)
    assert not breakdown.estimated
    assert [family.name for family in breakdown.families] == [
        "Python",
        "Mac app",
        "Graphics and media",
        "Web content",
        "Tools",
        "Other",
    ]


def test_without_a_baseline_the_average_since_start_is_estimated():
    breakdown = _compute.breakdown(_compute.History(), _table(_hz_pid()), {_hz_pid()}, 300, NOW)
    assert breakdown.estimated
    python = _family(breakdown, "Python")
    assert python.processes == 2
    assert python.cpu_seconds == pytest.approx(102.0 / 5000 * 300)


def test_a_process_started_inside_the_window_counts_from_its_start():
    history = _compute.History()
    history.record(NOW - 300, _table(_hz_pid()))
    fresh = _webkit(805, "WebContent", 4.0, 800).model_copy(update={"started": NOW - 10})
    breakdown = _compute.breakdown(history, [*_table(_hz_pid()), fresh], {_hz_pid()}, 300, NOW)
    assert _family(breakdown, "Web content").cpu_seconds == pytest.approx(4.0)


def test_the_overview_renders_and_the_widget_shows_the_families():
    report = _report()
    result = _activity.overview(report, 300, None)
    compute = _compute.breakdown(_compute.History(), _table(_hz_pid()), {_hz_pid()}, 300, NOW)
    result = result.model_copy(update={"compute": compute})
    views = _activity.widget_for(result)
    assert isinstance(views, WidgetViews)
    view = next(view for view in views.views if view.id == "compute")
    assert isinstance(view.widget, GraphicWidget)
    assert view.widget.shares is not None
    assert {segment.label for segment in view.widget.shares.segments} >= {"Python", "Web content"}
    from rich.console import Console

    console = Console(record=True, width=120)
    console.print(_activity.render(result))
    text = console.export_text()
    assert "Graphics and media" in text
    assert "Web content" in text


def _everything() -> list[Row]:
    """Every process as psutil sees it, with who is responsible for it: what the table is a part of."""
    rows = [_compute._row(process.info) for process in psutil.process_iter(_compute.FIELDS)]
    if sys.platform != "darwin":
        return rows
    owner_of = ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid
    return [row.model_copy(update={"responsible": owner_of(row.pid)}) for row in rows if row.pid > 0]


@pytest.fixture
def family():
    """This process with a child that has a child of its own; each says when it runs."""
    code = "import subprocess, sys; p = subprocess.Popen(['/bin/cat'], stdin=0); print(p.pid, flush=True); p.wait()"
    child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    grandchild = int(child.stdout.readline())
    yield {os.getpid(), child.pid, grandchild}
    child.stdin.close()  # ends the grandchild, and with it the child
    child.stdout.close()
    child.wait()


def test_the_live_table_holds_every_process_of_a_family_as_psutil_describes_it(family):
    found = {row.pid: row for row in _compute.heinzel_rows(_compute.read_table({os.getpid()}), {os.getpid()})}
    assert family <= set(found)
    expected = {row.pid: row for row in _compute.heinzel_rows(_everything(), {os.getpid()})}
    for pid in family:
        kept = ("ppid", "name", "path", "started")
        assert [getattr(found[pid], name) for name in kept] == [getattr(expected[pid], name) for name in kept]


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has a cheaper list than psutil's")
def test_only_heinzels_processes_are_read_in_full(monkeypatch, family):
    read = []
    row = _compute._row
    monkeypatch.setattr(_compute, "_row", lambda info, owner: read.append(info["pid"]) or row(info, owner))
    monkeypatch.setattr(psutil, "process_iter", lambda *_args: pytest.fail("every process was read"))
    _compute.read_table({os.getpid()})
    assert family <= set(read)
    assert len(read) == len(set(read)) < len(psutil.pids())


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has a cheaper list than psutil's")
def test_every_process_is_read_when_the_system_library_does_not_answer(monkeypatch, family):
    def missing() -> None:
        raise AttributeError

    monkeypatch.setattr(_compute, "_MacProcesses", missing)
    assert family <= {row.pid for row in _compute.read_table({os.getpid()})}
