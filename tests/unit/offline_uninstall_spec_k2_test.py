"""Offline removal and its recovery keep paths, identities, patch seams and the standalone copy after K2c."""

import ast
import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel.install import _tool_uninstall as published_tool
from heinzel.kernel.install import _uninstall_recovery as published_recovery
from heinzel.services.install import _tool_uninstall as tool_service
from heinzel.services.install import _uninstall_recovery as recovery_service
from tests.unit.kernel.installation_continuity_test import tool
from tests.unit.offline_uninstall_recovery_test import journal
from tests.unit.offline_uninstall_test import removable

__all__ = ["journal", "removable", "tool"]
pytestmark = pytest.mark.unit

SERVICES = Path(recovery_service.__file__).parent


def test_both_paths_are_one_module_with_the_kernel_exports():
    assert published_tool is tool_service
    assert published_recovery is recovery_service
    assert heinzel.kernel.OwnedIntegrationFile is tool_service.OwnedFile
    assert heinzel.kernel.capture_owned_integration_file is tool_service.owned_file
    assert heinzel.kernel.verify_integration_directory is tool_service.physical_directory
    assert heinzel.kernel.remove_owned_integration_file is tool_service.remove_owned_file
    assert tool_service.HeinzelError is heinzel.kernel.HeinzelError


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("heinzel.kernel.install._tool_uninstall", "OwnedFile"),
        ("heinzel.kernel.install._uninstall_recovery", "_Manifest"),
    ],
)
def test_moved_classes_keep_their_published_module_and_pickle_path(module, name):
    cls = getattr(sys.modules[module], name)
    assert (cls.__module__, cls.__qualname__) == (module, name)
    reference = f"c{module}\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_the_recovery_script_stays_standalone_with_one_authority_slot():
    source = (SERVICES / "_uninstall_recovery.py").read_text()
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "heinzel" not in imported
    assert all(name in sys.stdlib_module_names for name in imported), imported
    assert source.count('EXPECTED_AUTHORITY = ""') == 1


def test_the_journal_copies_the_service_script_with_its_authority(journal):
    record, _, _ = journal
    assert Path(published_recovery.__file__) == SERVICES / "_uninstall_recovery.py"
    copied = (record.directory / "recover.py").read_bytes()
    digest = published_recovery.authority_digest(record.value)
    expected = (
        (SERVICES / "_uninstall_recovery.py")
        .read_text()
        .replace('EXPECTED_AUTHORITY = ""', f'EXPECTED_AUTHORITY = "{digest}"', 1)
    )
    assert copied == expected.encode()


def test_a_patch_at_the_historical_tool_path_reaches_the_owned_capture(monkeypatch, tmp_path: Path):
    seen: list[Path] = []
    monkeypatch.setattr(published_tool, "physical_directory", seen.append)
    target = tmp_path / "file"
    target.write_text("x")
    assert tool_service.owned_file(target).content == b"x"
    assert seen == [tmp_path]
    monkeypatch.undo()
    assert tool_service.physical_directory is published_tool.physical_directory


def test_a_patch_at_the_historical_recovery_path_reaches_the_reader(monkeypatch, tmp_path: Path):
    seen: list[tuple[Path, bool]] = []

    def physical(path: Path, *, private: bool = True) -> None:
        seen.append((path, private))

    monkeypatch.setattr(published_recovery, "physical", physical)
    target = tmp_path / "record"
    target.write_text("{}")
    assert recovery_service.read(target) == b"{}"
    assert seen == [(tmp_path, True)]


def _execute_tool_service() -> ModuleType:
    spec = importlib.util.spec_from_file_location(tool_service.__name__, tool_service.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[tool_service.__name__] = fresh
    spec.loader.exec_module(fresh)
    return sys.modules[tool_service.__name__]


def test_a_resident_tool_module_serves_the_fresh_service_path(monkeypatch):
    resident = ModuleType("heinzel.kernel.install._tool_uninstall")
    resident.__dict__.update({k: v for k, v in vars(tool_service).items() if k not in {"__name__", "__spec__"}})
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, tool_service.__name__, tool_service)
    assert _execute_tool_service() is resident
    partial = ModuleType("heinzel.kernel.install._tool_uninstall")
    partial.OwnedFile = object()
    monkeypatch.setitem(sys.modules, partial.__name__, partial)
    assert _execute_tool_service().OwnedFile is not partial.OwnedFile
