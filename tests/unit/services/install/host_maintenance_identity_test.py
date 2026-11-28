"""Host maintenance and the mutation gates keep their kernel paths, contract homes and patch seams (K2e)."""

import pickle
import sys
from pathlib import Path

import pytest

import heinzel.kernel
from heinzel.kernel.install import _host_maintenance as published_host
from heinzel.kernel.install import _installation_mutations as published_gates
from heinzel.services.install import _host_maintenance as host_service
from heinzel.services.install import _installation_mutations as ordering
from heinzel.services.install import _mutation_gates as gate_service
from heinzel.spec._services import ServiceContract

pytestmark = pytest.mark.unit

MODULE = "heinzel.kernel.install._host_maintenance"


def test_both_historical_paths_are_their_service_modules():
    assert published_host is host_service
    assert published_gates is gate_service
    assert heinzel.kernel.HostServiceManager is host_service.HostServiceManager
    assert heinzel.kernel.installation_mutation_pending is gate_service.installation_mutation_pending
    assert issubclass(host_service.HostServiceManager, ServiceContract)
    assert issubclass(host_service.HostMaintenanceIntegration, ServiceContract)


@pytest.mark.parametrize(
    "name",
    [
        "HostServiceManager",
        "HostMaintenanceIntegration",
        "HostIntegration",
        "HostIntegrationScope",
        "HostIntegrationRemoval",
        "MaintenanceLocks",
    ],
)
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(sys.modules[MODULE], name)
    assert (cls.__module__, cls.__qualname__) == (MODULE, name)
    reference = f"c{MODULE}\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_a_scope_round_trips_through_pickle(tmp_path: Path):
    scope = published_host.HostIntegrationScope(tmp_path, "heinzel-", "heinzel-")
    assert pickle.loads(pickle.dumps(scope)) == scope  # noqa: S301 - own object


def test_a_patched_gate_at_the_historical_host_path_reaches_the_mutation_paths(monkeypatch):
    gate = Path("patched-gate")
    monkeypatch.setattr(published_gates, "host_maintenance_gate", lambda _prefix: gate)
    assert gate_service.installation_mutation_paths(Path("sdk"), Path("state")) == ordering.installation_mutation_paths(
        Path("sdk"), Path("state"), gate
    )


def test_a_patched_directory_at_the_historical_path_moves_the_gate_and_lock(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(published_host, "host_maintenance_directory", lambda _prefix: tmp_path)
    assert host_service.host_maintenance_gate(Path("sdk")) == tmp_path / "pending.json"
    assert host_service.host_maintenance_lock(Path("sdk")) == tmp_path / "lifecycle.lock"
