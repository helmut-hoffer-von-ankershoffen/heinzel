"""What Python writes beside unchanged sources: one rule for every walk, copy and put-back of an installation."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

from heinzel.modules.system.updater._announced import ToolSnapshot, sync_tree
from heinzel.services.install import _bytecode, _uninstall_recovery
from heinzel.services.install._bytecode import (
    clear_bytecode_only,
    copy_installed,
    is_bytecode,
    undisturbed,
    without_bytecode,
)

pytestmark = pytest.mark.unit
CACHE = "__pycache__"


@pytest.mark.parametrize(
    ("folder", "name", "compiled"),
    [
        (f"lib/example/{CACHE}", "x.cpython-315.pyc", True),
        (f"lib/example/{CACHE}", "x.cpython-315.opt-1.pyc", True),
        (f"lib/example/{CACHE}", "x.cpython-315.pyc.4571828", True),
        (f"lib/example/{CACHE}", "x.pyo.17", True),
        ("lib/example", "x.pyc", False),  # Python loads it there as a module without a source, and never writes one
        ("lib/example", "x.pyo", False),
        ("", "x.pyc", False),
        ("lib/example", "x.cpython-315.pyc.4571828", False),
        (f"lib/example/{CACHE}", "x.py", False),
        (f"lib/example/{CACHE}", "x.cpython-315.pyc.txt", False),
        (f"lib/example/{CACHE}", ".pyc.17", False),
        (f"lib/{CACHE}/example", "x.pyc.17", False),
        ("", "x.py", False),
    ],
)
def test_bytecode_is_what_python_compiled_or_is_writing_into_its_cache(folder, name, compiled):
    assert is_bytecode(folder, name) is compiled
    own = folder.rsplit("/", 1)[-1] == CACHE and _uninstall_recovery.COMPILED.fullmatch(name)  # it runs alone
    assert bool(own) is compiled


def test_python_itself_writes_by_these_names(tmp_path, monkeypatch):
    """Should a later Python choose another name for the file it writes, this says so."""
    import importlib._bootstrap_external as bootstrap

    source = tmp_path / "module.py"
    source.write_text("x = 1")
    seen = []
    replace = bootstrap._os.replace
    monkeypatch.setattr(bootstrap._os, "replace", lambda old, new: (seen.append(old), replace(old, new)))
    monkeypatch.setattr("sys.dont_write_bytecode", False)
    monkeypatch.setattr("sys.pycache_prefix", None)
    spec = importlib.util.spec_from_file_location("module", source)
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
    [writing] = seen
    folder, name = str(writing).rsplit("/", 1)
    assert name.endswith(".pyc") is False
    assert is_bytecode(folder, name)


def tool(tmp_path):
    prefix = tmp_path / "tools" / "heinzel"
    package = prefix / "lib" / "example"
    (package / CACHE).mkdir(parents=True)
    (package / "x.py").write_text("x = 1")
    (package / CACHE / "x.cpython-315.pyc").write_bytes(b"inert")
    (package / CACHE / "x.cpython-315.pyc.17").write_bytes(b"half")
    return prefix, package


def test_a_copy_leaves_out_what_may_be_gone_before_it_is_read(tmp_path):
    _, package = tool(tmp_path)
    copy_installed(package, tmp_path / "copy")
    assert sorted(p.name for p in (tmp_path / "copy").rglob("*")) == [CACHE, "x.cpython-315.pyc", "x.py"]
    shutil.copytree(package, tmp_path / "bare", ignore=without_bytecode)
    assert [p.name for p in (tmp_path / "bare").rglob("*")] == ["x.py"]


@pytest.mark.parametrize("gone", ["file", "folder"])
def test_a_copy_goes_through_when_bytecode_disappears_under_it_and_fails_for_anything_else(tmp_path, monkeypatch, gone):
    _, package = tool(tmp_path)
    copy = shutil.copy2

    def disappearing(source, target, **options):
        if gone == "folder":
            shutil.rmtree(package / CACHE, ignore_errors=True)
        (package / CACHE / "x.cpython-315.pyc").unlink(missing_ok=True)
        return copy(source, target, **options)

    monkeypatch.setattr(shutil.copytree, "__defaults__", (False, None, disappearing, False, False))
    copy_installed(package, tmp_path / "copy")
    assert (tmp_path / "copy" / "x.py").read_text() == "x = 1"
    (package / "y.py").write_text("y = 1")

    def missing(source, target, **options):
        (package / "y.py").unlink(missing_ok=True)
        return copy(source, target, **options)

    monkeypatch.setattr(shutil.copytree, "__defaults__", (False, None, missing, False, False))
    with pytest.raises(shutil.Error, match=r"y\.py"):
        copy_installed(package, tmp_path / "again")


def test_syncing_a_tool_others_run_from_does_not_stumble_over_their_bytecode(tmp_path, monkeypatch):
    prefix, package = tool(tmp_path)
    import heinzel.modules.system.updater._announced as announced

    walk = announced.os.walk

    def moved_meanwhile(*args, **kwargs):
        for found in walk(*args, **kwargs):
            (package / CACHE / "x.cpython-315.pyc.17").unlink(missing_ok=True)
            yield found

    monkeypatch.setattr(announced.os, "walk", moved_meanwhile)
    sync_tree(prefix)


@pytest.mark.real_disk_syncs
@pytest.mark.parametrize("moment", ["before it is read", "before it is synced"])
@pytest.mark.parametrize("folder", [CACHE, "data"])
def test_only_a_folder_of_bytecode_may_go_while_a_tool_is_synced(tmp_path, monkeypatch, folder, moment):
    """The Air's test machine, 24 Dec: an installed update ended with an error, because a `__pycache__` went away."""
    prefix, package = tool(tmp_path)
    (package / "data").mkdir()
    import heinzel.modules.system.updater._announced as announced

    owner, name = (announced.os, "scandir") if moment == "before it is read" else (announced, "sync_directory")
    real, went = getattr(owner, name), []

    def goes_first(path=".", *rest):
        if not went and not isinstance(path, int) and Path(path) == package / folder:
            went.append(path)
            shutil.rmtree(path)
        return real(path, *rest)

    monkeypatch.setattr(owner, name, goes_first)
    if folder == CACHE:
        sync_tree(prefix)
    else:
        with pytest.raises(FileNotFoundError, match="data"):
            sync_tree(prefix)
    assert went


def test_a_put_back_goes_through_when_a_process_makes_a_folder_again_for_its_bytecode(tmp_path, monkeypatch):
    prefix, package = tool(tmp_path)
    state = tmp_path / "state"
    snapshot = ToolSnapshot.take(prefix, state)
    (package / "x.py").write_text("x = 2")
    import heinzel.modules.system.updater._announced as announced

    sync = announced.sync_directory

    def compiled_meanwhile(folder):
        sync(folder)
        if folder == snapshot.aside and not (prefix / "lib").exists():
            (package / CACHE).mkdir(parents=True)
            (package / CACHE / "x.cpython-315.pyc").write_bytes(b"of the new one")

    monkeypatch.setattr(announced, "sync_directory", compiled_meanwhile)
    snapshot.restore()
    assert (package / "x.py").read_text() == "x = 1"


STUMBLED = """Resolved 3 packages in 2ms
Prepared 2 packages in 34ms
error: failed to remove directory
       `/tools/heinzel/lib/python3.15/site-packages/heinzel_clock/__pycache__`:
       Directory not empty (os error 66)"""
"""As uv 0.13.7 says it."""


@pytest.mark.parametrize(
    ("answers", "runs"),
    [
        ([STUMBLED, STUMBLED, ""], 3),
        ([STUMBLED] * 9, 4),  # then it is said
        ([STUMBLED.replace("/python3.15/site-packages/heinzel_clock/__pycache__", ""), ""], 2),  # as a daemon ran
        ([STUMBLED.replace("__pycache__", "a long\n       name"), ""], 2),
        (["error: No solution found"], 1),
        ([STUMBLED.replace("/tools/heinzel/", "/tools/another/")], 1),
        ([STUMBLED.replace("Directory not empty", "Permission denied")], 1),
        ([""], 1),
    ],
)
def test_uv_goes_on_when_a_folder_of_the_tool_was_filled_while_it_removed_it(monkeypatch, answers, runs):
    waits, left = [], list(answers)
    monkeypatch.setattr(_bytecode.time, "sleep", waits.append)

    def run():
        said = left.pop(0)
        return subprocess.CompletedProcess(["uv"], int(bool(said)), "", said)

    result = undisturbed(run, Path("/tools/heinzel"))
    assert len(answers) - len(left) == runs
    assert len(waits) == runs - 1
    assert result.stderr == answers[runs - 1]


def test_only_a_folder_of_nothing_but_bytecode_is_cleared(tmp_path):
    prefix, package = tool(tmp_path)
    assert not clear_bytecode_only(prefix)
    assert (package / "x.py").exists()
    (package / "x.py").unlink()
    link = tmp_path / "link"
    link.symlink_to(prefix)
    assert not clear_bytecode_only(link)
    assert clear_bytecode_only(prefix)
    assert not prefix.exists()
    assert not clear_bytecode_only(prefix)
