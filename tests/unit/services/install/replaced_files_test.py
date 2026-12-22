"""A running hz has all of itself in memory before its files are replaced (bead oom2g)."""

import sys
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import heinzel
from heinzel import HeinzelError, Module
from heinzel.heads._files_replaced import answer_replaced_files
from heinzel.heads.api import build
from heinzel.kernel import OperationLet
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


# A process whose files another one replaced ---------------------------------------------------------------------------

LATE = "a name the files of the new version have"


@pytest.fixture
def swapped(monkeypatch):
    """Another process has just put another hz beneath this one, which has not loaded everything."""
    monkeypatch.setattr(_replaced_files, "_started_with", (0, 0, 0, 0))
    monkeypatch.setattr(_replaced_files, "_loaded", False)
    monkeypatch.setattr(_replaced_files, "_noticed", threading.Event())


@pytest.mark.parametrize("error", [ImportError, ModuleNotFoundError, AttributeError, TypeError])
def test_old_code_that_meets_new_files_says_that_hz_restarts(swapped, error):
    with pytest.raises(HeinzelError, match="was updated and is restarting") as raised, _replaced_files.answering():
        raise error(LATE)
    assert isinstance(raised.value.__cause__, error)  # the log and a traceback keep the reason
    assert _replaced_files.noticed()


@pytest.mark.parametrize("state", ["the files it started with", "all of hz in memory", "an error of another kind"])
def test_every_other_error_stays_what_it_is(swapped, monkeypatch, state):
    if state == "the files it started with":
        monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files._files())
    monkeypatch.setattr(_replaced_files, "_loaded", state == "all of hz in memory")
    error = ValueError if state == "an error of another kind" else ImportError
    with pytest.raises(error), _replaced_files.answering():
        raise error(LATE)
    assert not _replaced_files.noticed()


def test_another_a_missing_and_the_same_hz_are_told_apart(tmp_path, monkeypatch):
    package = tmp_path / "heinzel"
    package.mkdir()
    (package / "__init__.py").write_text("")
    monkeypatch.setattr(_replaced_files, "PACKAGE", package)
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files._files())
    assert not _replaced_files.replaced()
    package.rename(tmp_path / "old")
    assert _replaced_files.replaced()  # uv is at it
    package.mkdir()
    (package / "__init__.py").write_text("")
    (tmp_path / "heinzel-99.0.dist-info").mkdir()
    assert _replaced_files.replaced()
    # `hz system plugin add` installs the tool again with the hz it has: nothing is missing, and no restart follows.
    (tmp_path / f"heinzel-{heinzel.__version__}.dist-info").mkdir()
    assert not _replaced_files.replaced()


def test_an_operation_that_needs_a_missing_file_answers_on_every_head(swapped, make_kernel):
    module = Module("probe", "A test module.")

    @module.operation
    def first_use() -> str:
        """Use a part of hz for the first time."""
        from heinzel.modules import _gone

        return str(_gone)

    kernel = make_kernel(probe=module)
    operation = next(let for _, let in kernel.lets(OperationLet) if let.name == "first-use")
    with pytest.raises(HeinzelError, match="is restarting"):
        kernel.invoke(operation)
    answer = TestClient(build(kernel), base_url="http://127.0.0.1").get("/probe/first-use")
    assert answer.status_code == 503
    assert answer.json() == {"error": _replaced_files.RESTARTING}


def test_a_route_of_the_web_app_answers_too_and_other_import_errors_stay_bugs(swapped, monkeypatch):
    app = FastAPI()
    answer_replaced_files(app)

    @app.get("/")
    def page() -> str:
        raise ImportError(LATE)

    client = TestClient(app, raise_server_exceptions=False)
    assert (client.get("/").status_code, client.get("/").json()) == (503, {"error": _replaced_files.RESTARTING})
    monkeypatch.setattr(_replaced_files, "_started_with", _replaced_files._files())
    assert client.get("/").status_code == 500
