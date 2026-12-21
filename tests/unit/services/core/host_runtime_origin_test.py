"""Loading a declared host runtime module on first use never executes an unverified origin (tkvaq)."""

import dataclasses
import json
import sys
from importlib.util import spec_from_file_location

import pytest

from heinzel.services.core._host_runtime_origin import HostRuntimeOrigins, is_submodule
from heinzel.spec._errors import HeinzelError

pytestmark = pytest.mark.unit


def test_load_imports_an_unloaded_stdlib_module_from_the_host_stdlib(monkeypatch):
    monkeypatch.delitem(sys.modules, "webbrowser", raising=False)
    module = HostRuntimeOrigins.current().load("webbrowser")
    assert sys.modules["webbrowser"] is module


def test_load_refuses_a_missing_module_and_a_shadowing_file_without_running_it(tmp_path, monkeypatch):
    origins = HostRuntimeOrigins.current()
    with pytest.raises(HeinzelError, match="not available"):
        origins.load("tkvaq_missing_module")
    marker = tmp_path / "executed"
    (tmp_path / "mailbox.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "mailbox", raising=False)
    with pytest.raises(HeinzelError, match="origin is unverified"):
        origins.load("mailbox")
    assert not marker.exists()
    assert "mailbox" not in sys.modules


def test_is_submodule_only_for_packages_with_that_child():
    import email

    assert is_submodule(email, "email.quoprimime")
    assert not is_submodule(email, "email.tkvaq_missing")
    assert not is_submodule(json.decoder, "json.decoder.child")


@pytest.mark.parametrize("linked", ["file", "folder"])
def test_a_link_into_the_host_does_not_make_a_foreign_file_trusted(tmp_path, linked):
    origins = HostRuntimeOrigins.current()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "json.py").write_text("")
    inside = tmp_path / "stdlib"
    inside.mkdir()
    if linked == "file":
        (inside / "json.py").symlink_to(foreign / "json.py")
        origin = inside / "json.py"
    else:
        (inside / "linked").symlink_to(foreign)
        origin = inside / "linked" / "json.py"
    host = dataclasses.replace(origins, stdlib=inside.resolve())
    spec = spec_from_file_location("json", origin)
    assert not host.trusted(spec, spec.origin)
    (inside / "json.py").unlink(missing_ok=True)
    (inside / "json.py").write_text("")
    spec = spec_from_file_location("json", inside / "json.py")
    assert host.trusted(spec, spec.origin)


def test_a_sibling_that_only_shares_the_start_of_a_name_and_site_packages_are_not_the_stdlib(tmp_path):
    root = tmp_path.resolve()
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=root / "python")
    for folder, expected in (("python", True), ("python-other", False), ("python/site-packages", False)):
        (root / folder).mkdir(exist_ok=True)
        (root / folder / "json.py").write_text("")
        spec = spec_from_file_location("json", root / folder / "json.py")
        assert host.trusted(spec, spec.origin) is expected


@pytest.mark.parametrize("swapped", ["the folder", "its parent", "the folder, moved away and linked to"])
def test_a_folder_swapped_for_a_link_during_one_seal_is_refused(tmp_path, swapped):
    """The same inode behind the link does not help: the file is not below the host's folder any more."""
    root = tmp_path.resolve()
    inside, foreign = root / "stdlib", root / "foreign"
    folder = inside / "outer" / "inner"
    for made in (folder, foreign / "inner"):
        made.mkdir(parents=True)
        for name in ("json.py", "csv.py"):
            (made / name).write_text("")
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=inside)
    first, second = (spec_from_file_location(name, folder / f"{name}.py") for name in ("json", "csv"))
    assert host.trusted(first, first.origin)
    taken = inside / "outer" if swapped == "its parent" else folder
    target = {"the folder": foreign / "inner", "its parent": foreign}.get(swapped, root / "gone")
    taken.rename(root / "gone")
    taken.symlink_to(target)
    assert not host.trusted(second, second.origin)
    assert not host.trusted(first, first.origin)


def test_a_module_in_a_stdlib_moved_away_and_linked_to_never_runs(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    (root / "stdlib").mkdir()
    (root / "stdlib" / "mailbox.py").write_text("raise RuntimeError('must not run')")
    (root / "stdlib" / "csv.py").write_text("")
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=root / "stdlib")
    known = spec_from_file_location("csv", root / "stdlib" / "csv.py")
    assert host.trusted(known, known.origin)
    (root / "stdlib").rename(root / "moved")
    (root / "stdlib").symlink_to(root / "moved")
    monkeypatch.syspath_prepend(str(root / "stdlib"))
    monkeypatch.delitem(sys.modules, "mailbox", raising=False)
    with pytest.raises(HeinzelError, match="origin is unverified"):
        host.load("mailbox")
