"""The compiling right after uv is a head start and never a condition (ADR 0116)."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.services.install import _compile_ahead
from heinzel.services.install._compile_ahead import compile_ahead, compiled_before
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Tool:
    """A tool folder with a library, and what its modules look like compiled."""

    def __init__(self, prefix: Path) -> None:
        self.prefix, self.library = prefix, prefix / "lib/python3.15/site-packages"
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
    compile_ahead(tool.prefix, before)
    assert tool.compiled() == {"heinzel/used", "heinzel/new"}


def test_a_tool_that_got_another_python_is_compiled_for_that_one(tool):
    for path in tool.library.rglob("*.pyc"):
        path.rename(path.with_name(f"{path.name.split('.')[0]}.cpython-310.pyc"))
    before = compiled_before(tool.prefix, None)
    tool.replaced()
    (tool.prefix / "lib/python3.15").rename(tool.prefix / "lib/python3.99")
    tool.library = tool.prefix / "lib/python3.99/site-packages"
    compile_ahead(tool.prefix, before)
    assert tool.compiled() == {"heinzel/used", "other/dépendance"}
    assert all(sys.implementation.cache_tag in path.name for path in tool.library.rglob("*.pyc"))


def test_a_tool_that_never_compiled_stays_as_it_is(tool, caplog):
    for path in tool.library.rglob("*.pyc"):
        path.unlink()
    before = compiled_before(tool.prefix, None)
    tool.source("heinzel/new.py")
    compile_ahead(tool.prefix, before)
    assert tool.compiled() == set()


def test_a_module_that_cannot_be_compiled_holds_nothing_up(tool, caplog):
    before = compiled_before(tool.prefix, None)
    tool.replaced()
    tool.source("heinzel/new.py", "this is { a template }\n")
    with caplog.at_level(logging.INFO):
        compile_ahead(tool.prefix, before)
    assert tool.compiled() == {"heinzel/used", "other/dépendance"}
    assert outcome(caplog) == "ok"


def test_nothing_of_the_tool_runs_for_it(tool, tmp_path):
    before = compiled_before(tool.prefix, None)
    told = tmp_path / "ran"
    tool.source("heinzel/used.py", f"open({str(told)!r}, 'w')\n")
    for name in ("compileall.py", "sitecustomize.py", "struct.py"):  # as names Python itself looks for
        tool.source(name, f"open({str(told)!r}, 'w')\n")
    compile_ahead(tool.prefix, before)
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
        compile_ahead(tool.prefix, before)
    assert outcome(caplog) == said


def test_every_process_shares_one_time_limit(tool, monkeypatch):
    given: list[float] = []
    monkeypatch.setattr(_compile_ahead, "_run", lambda _python, _place, _files, seconds: given.append(seconds))
    compile_ahead(tool.prefix, compiled_before(tool.prefix, None))
    assert given
    assert all(0 < seconds <= _compile_ahead.SECONDS == 30 for seconds in given)


def test_a_tool_that_cannot_be_read_is_left_to_python(tool, monkeypatch, tmp_path):
    assert compiled_before(tmp_path / "nothing", None) is None

    def refused(_path):
        raise PermissionError

    monkeypatch.setattr(os, "walk", refused)
    assert compiled_before(tool.prefix, None) is None
