"""Loading a declared host runtime module on first use never executes an unverified origin (tkvaq)."""

import dataclasses
import json
import os
import sys
from importlib.util import spec_from_file_location
from pathlib import Path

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


def test_one_seal_finds_each_real_folder_once(monkeypatch):
    origins = HostRuntimeOrigins.current()
    loaded = [module for name, module in sorted(sys.modules.items()) if name.startswith("heinzel.")]
    specs = [module.__spec__ for module in loaded if module.__spec__ and module.__spec__.has_location]
    resolved: list[str] = []
    real = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda path, **kwargs: resolved.append(str(path)) or real(path, **kwargs))
    for _ in range(3):
        assert all(origins.trusted(spec, spec.origin) for spec in specs)
    folders = {Path(spec.origin).parent for spec in specs}
    assert len(specs) > len(folders)
    assert len(resolved) == len(set(resolved)) <= len(folders)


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
    host = dataclasses.replace(origins, stdlib=os.path.realpath(inside), folders={})
    spec = spec_from_file_location("json", origin)
    assert not host.trusted(spec, spec.origin)
    (inside / "json.py").unlink(missing_ok=True)
    (inside / "json.py").write_text("")
    spec = spec_from_file_location("json", inside / "json.py")
    assert host.trusted(spec, spec.origin)


def test_a_sibling_that_only_shares_the_start_of_a_name_and_site_packages_are_not_the_stdlib(tmp_path):
    root = tmp_path.resolve()
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=str(root / "python"), folders={})
    for folder, expected in (("python", True), ("python-other", False), ("python/site-packages", False)):
        (root / folder).mkdir(exist_ok=True)
        (root / folder / "json.py").write_text("")
        spec = spec_from_file_location("json", root / folder / "json.py")
        assert host.trusted(spec, spec.origin) is expected


@pytest.mark.parametrize("swapped", ["the folder", "its parent"])
def test_a_folder_swapped_for_a_link_during_one_seal_is_refused(tmp_path, swapped):
    root = tmp_path.resolve()
    inside, foreign = root / "stdlib", root / "foreign"
    for folder in (inside / "outer" / "inner", foreign / "inner"):
        folder.mkdir(parents=True)
        for name in ("json.py", "csv.py"):
            (folder / name).write_text("")
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=str(inside), folders={})
    folder = inside / "outer" / "inner"
    first, second = (spec_from_file_location(name, folder / f"{name}.py") for name in ("json", "csv"))
    assert host.trusted(first, first.origin)
    taken, target = (folder, foreign / "inner") if swapped == "the folder" else (inside / "outer", foreign)
    taken.rename(root / "gone")
    taken.symlink_to(target)
    assert not host.trusted(second, second.origin)
    assert not host.trusted(first, first.origin)


def test_a_module_about_to_run_is_resolved_from_the_root_even_if_its_folder_only_moved(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    (root / "stdlib").mkdir()
    (root / "stdlib" / "mailbox.py").write_text("raise RuntimeError('must not run')")
    (root / "stdlib" / "csv.py").write_text("")
    host = dataclasses.replace(HostRuntimeOrigins.current(), stdlib=str(root / "stdlib"), folders={})
    known = spec_from_file_location("csv", root / "stdlib" / "csv.py")
    assert host.trusted(known, known.origin)
    (root / "stdlib").rename(root / "moved")
    (root / "stdlib").symlink_to(root / "moved")
    monkeypatch.syspath_prepend(str(root / "stdlib"))
    monkeypatch.delitem(sys.modules, "mailbox", raising=False)
    with pytest.raises(HeinzelError, match="origin is unverified"):
        host.load("mailbox")
