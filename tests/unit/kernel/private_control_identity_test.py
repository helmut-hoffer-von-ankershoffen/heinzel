"""The owner-only control keeps its published path, identities and patch seams after moving to services (P1)."""

import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel import _private_control as published
from heinzel.services.core import _private_control as service

pytestmark = pytest.mark.unit

NAMES = (
    "LIMIT",
    "PrivateControl",
    "private_directory",
    "private_lock",
    "private_read",
    "private_socket_directory",
    "private_write",
)


def test_both_paths_are_one_module_with_the_kernel_exports():
    assert published is service
    assert sys.modules["heinzel.kernel._private_control"] is sys.modules["heinzel.services.core._private_control"]
    for name in NAMES:
        if name != "LIMIT":
            assert getattr(heinzel.kernel, name) is getattr(service, name), name
    assert service.HeinzelError is heinzel.kernel.HeinzelError


def test_the_control_class_keeps_its_published_module_and_pickle_path():
    cls = published.PrivateControl
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel._private_control", "PrivateControl")
    reference = b"cheinzel.kernel._private_control\nPrivateControl\np0\n."
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_a_patch_at_the_historical_path_reaches_the_moved_writer(monkeypatch, tmp_path: Path):
    seen: list[Path] = []
    monkeypatch.setattr(published, "private_directory", seen.append)
    monkeypatch.setattr(published, "private_read", lambda _path: "")
    service.private_write(tmp_path / "file", "text")
    assert seen == [tmp_path]
    monkeypatch.undo()
    assert service.private_directory is published.private_directory


def test_a_patched_limit_bounds_the_moved_reader(monkeypatch, tmp_path: Path):
    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    service.private_write(folder / "file", "0123456789")
    monkeypatch.setattr(published, "LIMIT", 4)
    with pytest.raises(published.HeinzelError, match="not an owned private regular file"):
        service.private_read(folder / "file")


def _execute_service_path() -> ModuleType:
    spec = importlib.util.spec_from_file_location(service.__name__, service.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[service.__name__] = fresh
    spec.loader.exec_module(fresh)
    return sys.modules[service.__name__]


def _copy(module: ModuleType) -> ModuleType:
    """A complete module at the published path, as a process of an earlier release holds it."""
    resident = ModuleType("heinzel.kernel._private_control")
    resident.__dict__.update({k: v for k, v in vars(module).items() if k not in {"__name__", "__spec__"}})
    return resident


def test_a_resident_published_module_serves_the_fresh_service_path(monkeypatch):
    # A 0.9.57 process holds every name at the kernel path; a fresh service file adopts that generation.
    resident = _copy(service)
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, service.__name__, service)
    assert _execute_service_path() is resident


def test_an_incomplete_or_initializing_resident_is_not_adopted(monkeypatch):
    partial = ModuleType("heinzel.kernel._private_control")
    partial.PrivateControl = object()
    monkeypatch.setitem(sys.modules, partial.__name__, partial)
    monkeypatch.setitem(sys.modules, service.__name__, service)
    fresh = _execute_service_path()
    assert fresh is not partial
    assert fresh.PrivateControl is not partial.PrivateControl
    initializing = _copy(service)
    initializing.__spec__ = importlib.util.spec_from_loader(initializing.__name__, loader=None)
    assert initializing.__spec__ is not None
    initializing.__spec__._initializing = True
    monkeypatch.setitem(sys.modules, initializing.__name__, initializing)
    assert _execute_service_path() is not initializing
