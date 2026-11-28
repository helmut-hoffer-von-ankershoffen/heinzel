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
