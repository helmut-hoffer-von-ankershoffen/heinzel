"""A running hz has all of itself in memory before its files are replaced (bead oom2g)."""

import sys
from pathlib import Path

import pytest

import heinzel
from heinzel.modules.system.updater import _announced
from heinzel.modules.system.updater._announced import ToolSnapshot
from heinzel.services.install import _replaced_files

pytestmark = pytest.mark.unit


def test_every_file_of_a_running_hz_is_a_module_to_load():
    names = set(_replaced_files.built_in_modules())
    assert {"heinzel", "heinzel.modules.system.updater._earlier_names", "heinzel.heads.cli._uninstall"} <= names
    files = len(list(Path(heinzel.__file__).parent.rglob("*.py")))
    harness = {"testing", "_testing_fakes", "conformance", "__main__"}
    assert not {name for name in names if name.split(".")[1:2] and name.split(".")[1] in harness}
    assert files - 20 < len(names) < files  # all but the harness, which needs pytest, and the program's entry


@pytest.fixture
def late(tmp_path, monkeypatch):
    """Two modules nothing has loaded, one of which can't be."""
    (tmp_path / "late_module.py").write_text("LOADED = True\n")
    (tmp_path / "late_without_its_extra.py").write_text("import a_package_nobody_installed\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(_replaced_files, "built_in_modules", lambda: ["late_without_its_extra", "late_module"])
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    yield tmp_path
    sys.modules.pop("late_module", None)


def test_what_was_not_used_yet_is_loaded_and_leaves_no_compiled_file_in_the_tool(late):
    _replaced_files.load_everything()
    assert sys.modules["late_module"].LOADED
    assert "late_without_its_extra" not in sys.modules
    assert not list(late.rglob("__pycache__"))  # the update has just inspected the tool's files
    assert sys.dont_write_bytecode is False


def test_everything_is_loaded_once(late, monkeypatch):
    _replaced_files.load_everything()
    monkeypatch.setattr(_replaced_files, "built_in_modules", lambda: pytest.fail("loaded already"))
    _replaced_files.load_everything()


def test_only_the_environment_this_process_runs_from_counts(tmp_path):
    running = Path(sys.prefix)
    assert _replaced_files.runs_from(running)
    assert _replaced_files.runs_from(running.parent / "." / running.name)
    assert not _replaced_files.runs_from(tmp_path)


@pytest.mark.parametrize(("own", "loads"), [(True, ["1.0.0"]), (False, [])])
def test_an_old_hz_that_comes_back_beneath_its_own_process_finds_it_loaded(tmp_path, monkeypatch, own, loads):
    prefix, copy = tmp_path / "tool", tmp_path / "before-update"
    for folder, version in ((prefix, "1.0.0"), (copy, "0.9.0")):
        folder.mkdir()
        (folder / "version").write_text(version)
    present: list[str] = []
    monkeypatch.setattr(_announced._replaced_files, "runs_from", lambda _prefix: own)
    monkeypatch.setattr(
        _announced._replaced_files, "load_everything", lambda: present.append((prefix / "version").read_text())
    )
    ToolSnapshot(prefix, copy, tmp_path / "after-update").recover(discard=False)
    assert present == loads  # while the files are still its own
    assert (prefix / "version").read_text() == "0.9.0"
