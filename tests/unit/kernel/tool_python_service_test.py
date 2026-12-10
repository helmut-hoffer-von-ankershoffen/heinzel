"""Managed interpreter detection retains its historical import and shared environment."""

import pickle

import pytest

from heinzel.kernel.install import _tool_python as legacy
from heinzel.services.install import _tool_python as service

pytestmark = pytest.mark.unit


def test_detection_keeps_historical_identity() -> None:
    assert legacy.managed_root is service.managed_root
    assert service.managed_root.__module__ == "heinzel.kernel.install._tool_python"
    assert pickle.loads(pickle.dumps(service.managed_root)) is legacy.managed_root  # noqa: S301 - test-owned bytes


def test_detection_observes_environment_patched_through_legacy_module(monkeypatch, tmp_path) -> None:
    root = tmp_path / "custom" / "cpython-3.15-fixture"
    executable = root / "bin" / "python3.15"
    executable.parent.mkdir(parents=True)
    executable.touch()
    monkeypatch.setitem(legacy.os.environ, "UV_PYTHON_INSTALL_DIR", str(root.parent))
    assert legacy.managed_root(executable) == root.resolve()


def test_policy_namespace_preserves_rebinding(monkeypatch) -> None:
    assert legacy is service
    assert legacy.PythonNeed is service.PythonNeed
    monkeypatch.setattr(legacy, "PATCHES", 0)
    with pytest.raises(legacy.HeinzelError, match="no newer Python"):
        service.newer_python(">=3.15", (3, 14))


def test_cache_mutation_is_shared(tmp_path) -> None:
    record = legacy.PythonNeed(tmp_path)
    record.remember("1.2.3", "3.15", "held")
    assert service.PythonNeed(tmp_path).read() == {"release": "1.2.3", "python": "3.15", "held": "held"}
    service.PythonNeed(tmp_path).forget()
    assert record.read() is None


def test_genuine_resident_generation_keeps_cache_class(monkeypatch, tmp_path) -> None:
    import importlib.util
    import sys
    from importlib.machinery import SourceFileLoader
    from types import ModuleType

    # A resident generation: the same module as an earlier wheel of this process loaded it, with its own classes.
    name = "heinzel.services.install._tool_python"
    historical = ModuleType(name)
    SourceFileLoader(name, service.__file__).exec_module(historical)
    assert historical.PythonNeed is not service.PythonNeed
    record = historical.PythonNeed(tmp_path)
    record.remember("1.2.3", "3.15", "held")
    monkeypatch.setitem(sys.modules, name, service)  # executing the generation may have rebound the name
    monkeypatch.setitem(sys.modules, "heinzel.kernel.install._tool_python", historical)
    spec = importlib.util.spec_from_file_location(name, service.__file__)
    assert spec is not None
    assert spec.loader is not None
    candidate = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, candidate)
    spec.loader.exec_module(candidate)
    adopted = sys.modules[name]
    assert adopted is historical
    assert adopted.PythonNeed is type(record)
    assert adopted.PythonNeed(tmp_path).read() == record.read()
    adopted.PythonNeed(tmp_path).forget()
    assert record.read() is None
