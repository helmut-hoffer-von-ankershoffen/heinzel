"""The compiling right after uv is a head start and never a condition (ADR 0116)."""

import json
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from heinzel.services.install import _compile_ahead
from heinzel.services.install._compile_ahead import compile_ahead, compiled_before
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Tool:
    """A tool folder with a library, and what its modules look like compiled."""

    def __init__(self, prefix: Path) -> None:
        self.prefix, self.library = prefix, prefix / "lib/python3.15/site-packages"
        self.lists = prefix.parent / "state/compile-ahead"
        (prefix / "bin").mkdir(parents=True)
        (prefix / "bin/python").symlink_to(sys.executable)
        self.library.mkdir(parents=True)

    def source(self, name: str, text: str = "VALUE = 1\n") -> Path:
        path = self.library / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def compiled(self) -> set[str]:
        found = self.library.rglob("__pycache__/*.pyc")
        return {str(path.parent.parent.relative_to(self.library) / path.name.split(".")[0]) for path in found}

    def replaced(self) -> None:
        """What uv leaves: every source is another file, and nothing is compiled."""
        for path in list(self.library.rglob("*.pyc")):
            path.unlink()
        for path in list(self.library.rglob("*.py")):
            text = path.read_text()
            path.unlink()
            path.write_text(text + "NEW = 2\n")


@pytest.fixture
def tool(tmp_path) -> Tool:
    tool = Tool(tmp_path / "with spaces and ü")
    for name in ("heinzel/__init__.py", "heinzel/used.py", "heinzel/unused.py", "other/dépendance.py"):
        tool.source(name)
    for name in ("heinzel/used.py", "other/dépendance.py"):
        subprocess.run([sys.executable, "-m", "py_compile", tool.library / name], check=True, timeout=scaled(60))
    assert tool.compiled() == {"heinzel/used", "other/dépendance"}
    return tool


def outcome(caplog) -> str:
    (event,) = [record for record in caplog.records if record.getMessage() == "install.modules.compiled"]
    return event.__dict__["outcome"]


def test_what_was_compiled_and_what_is_new_is_compiled_and_nothing_else(tool):
    before = compiled_before(tool.prefix, None)
    tool.replaced()
    tool.source("heinzel/new.py")
    (tool.library / "other/dépendance.py").unlink()  # not part of the new version
    compile_ahead(tool.prefix, before, tool.lists)
    assert tool.compiled() == {"heinzel/used", "heinzel/new"}
    assert not tool.lists.exists()  # the list is gone with it


def test_a_tool_that_got_another_python_is_compiled_for_that_one(tool):
    for path in tool.library.rglob("*.pyc"):
        path.rename(path.with_name(f"{path.name.split('.')[0]}.cpython-310.pyc"))
    before = compiled_before(tool.prefix, None)
    tool.replaced()
    (tool.prefix / "lib/python3.15").rename(tool.prefix / "lib/python3.99")
    tool.library = tool.prefix / "lib/python3.99/site-packages"
    compile_ahead(tool.prefix, before, tool.lists)
    assert tool.compiled() == {"heinzel/used", "other/dépendance"}
    assert all(sys.implementation.cache_tag in path.name for path in tool.library.rglob("*.pyc"))


def test_a_tool_that_never_compiled_stays_as_it_is(tool, caplog):
    for path in tool.library.rglob("*.pyc"):
        path.unlink()
    before = compiled_before(tool.prefix, None)
    tool.source("heinzel/new.py")
    compile_ahead(tool.prefix, before, tool.lists)
    assert tool.compiled() == set()


def test_a_module_that_cannot_be_compiled_holds_nothing_up(tool, caplog):
    before = compiled_before(tool.prefix, None)
    tool.replaced()
    tool.source("heinzel/new.py", "this is { a template }\n")
    with caplog.at_level(logging.INFO):
        compile_ahead(tool.prefix, before, tool.lists)
    assert tool.compiled() == {"heinzel/used", "other/dépendance"}
    assert outcome(caplog) == "ok"


def test_nothing_of_the_tool_runs_for_it(tool, tmp_path):
    before = compiled_before(tool.prefix, None)
    told = tmp_path / "ran"
    tool.source("heinzel/used.py", f"open({str(told)!r}, 'w')\n")
    for name in ("compileall.py", "sitecustomize.py", "struct.py"):  # as names Python itself looks for
        tool.source(name, f"open({str(told)!r}, 'w')\n")
    compile_ahead(tool.prefix, before, tool.lists)
    assert "heinzel/used" in tool.compiled()
    assert not told.exists()


@pytest.mark.parametrize(
    ("trouble", "said"),
    [
        (subprocess.TimeoutExpired("python", 1), "stopped"),
        (PermissionError("no"), "PermissionError"),
        (RuntimeError("can't start new thread"), "RuntimeError"),
    ],
    ids=["time", "start", "thread"],
)
def test_a_change_goes_on_whatever_happens_here(tool, monkeypatch, caplog, trouble, said):
    before = compiled_before(tool.prefix, None)

    def fails(*_args):
        raise trouble

    monkeypatch.setattr(_compile_ahead, "_run", fails)
    with caplog.at_level(logging.INFO):
        compile_ahead(tool.prefix, before, tool.lists)
    assert outcome(caplog) == said


def test_every_process_shares_one_time_limit(tool, monkeypatch):
    given: list[float] = []
    monkeypatch.setattr(_compile_ahead, "_run", lambda _python, _place, _share, seconds: given.append(seconds))
    compile_ahead(tool.prefix, compiled_before(tool.prefix, None), tool.lists)
    assert given
    assert all(0 < seconds <= _compile_ahead.SECONDS == 30 for seconds in given)


def test_a_tool_that_cannot_be_read_is_left_to_python(tool, monkeypatch, tmp_path):
    assert compiled_before(tmp_path / "nothing", None) is None

    def refused(_path):
        raise PermissionError

    monkeypatch.setattr(os, "walk", refused)
    assert compiled_before(tool.prefix, None) is None


# hz is killed in the middle of it -------------------------------------------------------------------------------------

HZ = """
import sys, time
from pathlib import Path
from heinzel.services.install import _compile_ahead
prefix, lists, moment = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
before = _compile_ahead.compiled_before(prefix, None)
if moment == "writing":
    def stopped(*_arguments):
        print("now", flush=True)
        time.sleep(60)
    Path.replace = stopped  # the list is written, and not yet in its place
else:
    _compile_ahead.PROGRAM = sys.argv[4]
    print("now", flush=True)
_compile_ahead.compile_ahead(prefix, before, lists)
"""


BUSY = _compile_ahead.PROGRAM.replace(
    "for name in names:", "open(f'{listed}.busy', 'w').close(); time.sleep(60)\nfor name in names:"
)
"""A compiler that is at work for a minute, and says so in a file beside its list."""


def family(group: int) -> list[int]:
    found = []
    for pid in psutil.pids():
        try:
            if pid and os.getpgid(pid) == group and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                found.append(pid)
        except (ProcessLookupError, psutil.NoSuchProcess):
            continue
    return found


@pytest.mark.parametrize("moment", ["writing", "compiling"])
def test_a_killed_hz_takes_its_compilers_along_and_nothing_outside_the_tool_changes(tool, tmp_path, moment):
    """Its list came through a pipe: cut off at a folder, all of `/Users/NAME` was compiled, without an end."""
    elsewhere = tmp_path / "somebody.py"
    elsewhere.write_text("VALUE = 1\n")
    for name in ("used", "unused"):  # another Python compiled them, so this one has them to do
        (tool.library / f"heinzel/__pycache__/{name}.cpython-310.pyc").touch()
    hz = subprocess.Popen(
        [sys.executable, "-c", HZ, tool.prefix, tool.lists, moment, BUSY],
        stdout=subprocess.PIPE,
        start_new_session=True,
    )
    assert hz.stdout.readline() == b"now\n"
    end = time.monotonic() + scaled(20)
    while moment == "compiling" and not list(tool.lists.glob("*.busy")):
        assert time.monotonic() < end, "no compiler began"
        time.sleep(scaled(0.02))
    assert len(family(hz.pid)) >= (2 if moment == "compiling" else 1)
    hz.send_signal(signal.SIGKILL)
    hz.communicate(timeout=scaled(10))
    end = time.monotonic() + scaled(5)
    while family(hz.pid):
        assert time.monotonic() < end, "a compiler outlives hz"
        time.sleep(scaled(0.02))
    assert not list(tool.library.rglob(f"unused.{sys.implementation.cache_tag}.pyc"))
    assert not [path for path in tmp_path.rglob("__pycache__") if not path.is_relative_to(tool.library)]
    compile_ahead(tool.prefix, compiled_before(tool.prefix, None), tool.lists)  # and the next one clears its list away
    assert not tool.lists.exists()
    assert list(tool.library.rglob(f"unused.{sys.implementation.cache_tag}.pyc"))


def test_a_compiler_that_nobody_stops_ends_with_its_time(tool):
    tool.lists.mkdir(parents=True)
    (tool.lists / "modules.json").write_text('[["heinzel/unused.py"]]')
    own = [tool.library, tool.lists / "modules.json", "0", str(os.getpid()), "0.2"]
    command = [sys.executable, *_compile_ahead._ALONE, "-c", BUSY, *own]
    assert subprocess.run(command, check=False, timeout=scaled(20)).returncode == 1
    assert "heinzel/unused" not in tool.compiled()


def listed(tool, text: str) -> None:
    """The compiler reads the list `text`."""
    tool.lists.mkdir(parents=True, exist_ok=True)
    (tool.lists / "modules.json").write_text(text)
    share = (tool.library, tool.lists / "modules.json", 0)
    _compile_ahead._run(tool.prefix / "bin/python", None, share, scaled(20))


def test_a_list_that_is_cut_off_compiles_nothing(tool):
    tool.replaced()
    whole = json.dumps([["heinzel/used.py", "heinzel/unused.py"]])
    for end in (0, 1, len(whole) // 2, len(whole) - 2, len(whole) - 1):
        listed(tool, whole[:end])
        assert tool.compiled() == set()
    listed(tool, whole)
    assert tool.compiled() == {"heinzel/used", "heinzel/unused"}


def test_the_compiler_takes_nothing_but_sources_of_the_tool(tool, tmp_path):
    tool.replaced()
    home = tmp_path / "home"
    (home / "project").mkdir(parents=True)
    for path in (home / "theirs.py", home / "project/theirs.py", tool.prefix / "outside.py"):
        path.write_text("VALUE = 1\n")
    (tool.library / "linked.py").symlink_to(home / "theirs.py")
    (tool.library / "folder").symlink_to(home / "project")
    (tool.library / "package").mkdir()
    (tool.library / "package/inside.py").write_text("VALUE = 1\n")
    (tool.library / "package/__pycache__").symlink_to(home)
    names = [
        *("/", str(home), str(home / "theirs.py"), "..", "../../../outside.py", "", "heinzel", "heinzel/used.pyc"),
        *("linked.py", "folder", "folder/theirs.py", "package/inside.py", "heinzel/used.py"),
    ]
    listed(tool, json.dumps([names]))
    assert set(tmp_path.rglob("*.pyc")) == set(tool.library.glob("heinzel/__pycache__/used.*.pyc"))
    assert tool.compiled() == {"heinzel/used"}
