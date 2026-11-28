"""Offline uninstall ownership preserves published and resident contracts."""

import pickle
import runpy
import sys
from pathlib import Path
from types import ModuleType
from typing import get_type_hints

import pytest

from heinzel.kernel import _services
from heinzel.kernel.install import _offline_uninstall as facade
from heinzel.spec import _offline_uninstall as leaf
from heinzel.spec import _services as services

pytestmark = pytest.mark.unit


def test_offline_uninstall_k2_preserves_published_identity_and_annotations():
    assert services.ServiceContract is _services.ServiceContract
    assert leaf.OfflineUninstall.__bases__ == (services.ServiceContract,)
    assert get_type_hints(leaf.OfflineUninstall.uninstall)["return"] is leaf.UninstallResult
    for name in ("OfflineUninstall", "UninstallResult"):
        contract = getattr(leaf, name)
        assert contract is getattr(facade, name)
        assert contract.__module__ == facade.__name__
        assert pickle.loads(pickle.dumps(contract)) is contract  # noqa: S301 - our own class
    with pytest.raises(NotImplementedError):
        leaf.OfflineUninstall().uninstall()


@pytest.mark.parametrize("partial", [False, True])
def test_offline_uninstall_k2_reuses_resident_result_before_annotations(monkeypatch, partial):
    resident = ModuleType(facade.__name__)
    resident.UninstallResult = facade.UninstallResult
    if not partial:
        resident.OfflineUninstall = facade.OfflineUninstall
    monkeypatch.setitem(sys.modules, facade.__name__, resident)
    fresh = runpy.run_path(str(Path(leaf.__file__)))
    assert fresh["UninstallResult"] is facade.UninstallResult
    assert get_type_hints(fresh["OfflineUninstall"].uninstall)["return"] is facade.UninstallResult
    if not partial:
        assert fresh["OfflineUninstall"] is facade.OfflineUninstall


def test_offline_uninstall_k2_constructs_without_resident_facades(monkeypatch):
    monkeypatch.delitem(sys.modules, facade.__name__)
    monkeypatch.delitem(sys.modules, _services.__name__)
    fresh_base = runpy.run_path(str(Path(services.__file__)))
    assert fresh_base["ServiceContract"].__module__ == _services.__name__
    fresh = runpy.run_path(str(Path(leaf.__file__)))
    result = fresh["UninstallResult"](daemon_removed=False, web_removed=True)
    assert result.model_dump() == leaf.UninstallResult(daemon_removed=False, web_removed=True).model_dump()
    assert get_type_hints(fresh["OfflineUninstall"].uninstall)["return"] is type(result)
    assert facade.__name__ not in sys.modules
    assert _services.__name__ not in sys.modules


def test_service_contract_k2_reuses_resident_base(monkeypatch):
    resident = ModuleType(_services.__name__)
    resident.ServiceContract = _services.ServiceContract
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    fresh = runpy.run_path(str(Path(services.__file__)))
    assert fresh["ServiceContract"] is _services.ServiceContract
