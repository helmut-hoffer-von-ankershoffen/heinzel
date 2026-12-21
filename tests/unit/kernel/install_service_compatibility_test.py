"""Installer extraction retains historical patchpoints and serialized error identities."""

import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.kernel.install import _installation_continuity as legacy
from heinzel.services.install import _installation_continuity as service

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("initializing", [False, True])
def test_partial_historical_import_does_not_own_service(monkeypatch, initializing):
    historical = "heinzel.kernel.install._installation_continuity"
    current = "heinzel.services.install._installation_continuity"
    partial = ModuleType(historical)
    partial.__spec__ = importlib.util.spec_from_loader(historical, loader=None)
    assert partial.__spec__ is not None
    if initializing:
        partial.__dict__.update(vars(legacy))
        partial.__spec__ = importlib.util.spec_from_loader(historical, loader=None)
        partial.__spec__._initializing = True
    monkeypatch.setitem(sys.modules, historical, partial)
    spec = importlib.util.spec_from_file_location(current, service.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, current, fresh)
    spec.loader.exec_module(fresh)
    assert sys.modules[current] is fresh
    assert fresh._seen is not legacy._seen
    assert fresh._settled is not legacy._settled


def test_a_complete_resident_generation_keeps_its_caches_classes_and_patch_points(monkeypatch):
    """A process that holds the module from the wheel it started on keeps it when the replaced file is imported."""
    historical = "heinzel.kernel.install._installation_continuity"
    current = "heinzel.services.install._installation_continuity"
    resident_spec = importlib.util.spec_from_file_location(current, service.__file__)
    assert resident_spec is not None
    assert resident_spec.loader is not None
    resident = importlib.util.module_from_spec(resident_spec)
    resident_spec.loader.exec_module(resident)  # its own globals, classes and caches: another generation
    assert resident._ChangedError is not service._ChangedError
    monkeypatch.setitem(sys.modules, historical, resident)
    held = {name: getattr(resident, name) for name in ("_stable", "_ChangedError", "_seen", "_settled")}
    key = Path("/fixture")
    resident._seen.add(key)
    resident._settled[key] = ("authority", "a", "b", 0)
    spec = importlib.util.spec_from_file_location(current, service.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, current, fresh)
    spec.loader.exec_module(fresh)
    adopted = sys.modules[current]
    assert adopted is resident
    for name, value in held.items():
        assert getattr(adopted, name) is value
    assert key in adopted._seen
    assert adopted._settled[key] == ("authority", "a", "b", 0)
    calls: list[Path] = []

    def snapshot(prefix: Path) -> str:
        calls.append(prefix)
        return "a" * 64

    monkeypatch.setattr(resident, "_snapshot", snapshot)
    monkeypatch.setattr(resident, "_ATTEMPTS", 2)
    assert adopted._stable(key, lambda: "authority", "authority") == "a" * 64
    assert calls == [key, key]


def test_continuity_paths_share_rebound_helpers_and_retry_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    assert legacy is service
    calls: list[Path] = []

    def snapshot(prefix: Path) -> str:
        calls.append(prefix)
        return "a" * 64

    monkeypatch.setattr(legacy, "_snapshot", snapshot)
    monkeypatch.setattr(legacy, "_ATTEMPTS", 2)
    assert service._stable(Path("/fixture"), lambda: "authority", "authority") == "a" * 64
    assert len(calls) == 2
    monkeypatch.setattr(legacy, "_ATTEMPTS", 1)
    with pytest.raises(service.HeinzelError, match="snapshot mismatch"):
        service._stable(Path("/fixture"), lambda: "authority", "authority")


def test_continuity_error_keeps_historical_pickle_identity() -> None:
    assert service._ChangedError is legacy._ChangedError
    assert service._ChangedError.__module__ == "heinzel.kernel.install._installation_continuity"
    error = service._ChangedError("changed")
    restored = pickle.loads(pickle.dumps(error))  # noqa: S301 - serialized by this test
    assert type(restored) is legacy._ChangedError
    assert restored.args == error.args


# The public continuity API of the oldest release that may update in place (0.9.98). Its updater keeps this service
# module resident and then imports the historical facade from the replaced tree.
_PUBLISHED_API = (
    "clear_stale_pending",
    "content_fingerprint",
    "external_python",
    "fingerprint",
    "kept_records",
    "matches",
    "put_back_records",
    "record",
    "replace_receipt",
    "tool_python",
)


def test_the_new_facade_imports_over_a_published_release_s_resident_service(monkeypatch):
    historical = "heinzel.kernel.install._installation_continuity"
    current = "heinzel.services.install._installation_continuity"
    resident = ModuleType(current)  # what 0.9.98 holds in memory: its own, older generation
    resident.__dict__.update({name: getattr(service, name) for name in _PUBLISHED_API})
    monkeypatch.setitem(sys.modules, current, resident)
    monkeypatch.setattr(sys.modules["heinzel.services.install"], "_installation_continuity", resident)
    package = sys.modules["heinzel.kernel.install"]
    monkeypatch.delattr(package, "_installation_continuity")
    path = Path(package.__file__).with_name("_installation_continuity.py")  # the facade's own file, not its alias
    spec = importlib.util.spec_from_file_location(historical, path)
    assert spec is not None
    assert spec.loader is not None
    facade = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, historical, facade)
    spec.loader.exec_module(facade)  # AttributeError here when the facade names an API the release lacks
    assert sys.modules[historical] is resident
