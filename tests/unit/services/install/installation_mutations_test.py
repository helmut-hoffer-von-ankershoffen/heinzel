"""Mutation selection and historical host override contracts."""

from pathlib import Path

import pytest

from heinzel.kernel.install import _installation_mutations as host
from heinzel.services.install._installation_mutations import installation_mutation_paths

pytestmark = pytest.mark.unit


def test_selection_preserves_unresolved_paths_and_order() -> None:
    prefix, state, gate = Path("sdk/../sdk"), Path("profile/../state"), Path("maintenance/pending")
    assert installation_mutation_paths(prefix, state, gate) == (
        gate,
        state / "auto-update/before-update",
        state / "daemon/mutation-pending.json",
        state / "daemon/standard-install-pending.json",
        prefix / ".heinzel-startup-pending",
    )


def test_host_gate_override_is_sampled_per_call(monkeypatch: pytest.MonkeyPatch) -> None:
    prefix, state = Path("sdk"), Path("state")
    for gate in (Path("first"), Path("second")):
        monkeypatch.setattr(
            host, "host_maintenance_gate", lambda selected, gate=gate: gate if selected == prefix else None
        )
        assert host.installation_mutation_paths(prefix, state)[0] == gate


@pytest.mark.parametrize("error", [None, FileNotFoundError, PermissionError, OSError])
def test_host_probe_preserves_override_and_fail_closed_errors(
    monkeypatch: pytest.MonkeyPatch, error: type[OSError] | None
) -> None:
    observed: list[Path] = []
    gate = Path("overridden")
    monkeypatch.setattr(host, "installation_mutation_paths", lambda prefix, state: (gate,))

    def probe(path: Path) -> None:
        observed.append(path)
        if error is not None:
            raise error

    monkeypatch.setattr(Path, "lstat", probe)
    assert host.installation_mutation_pending(Path("sdk"), Path("state")) is (error is not FileNotFoundError)
    assert observed == [gate]


def test_probe_stops_at_first_observed_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    observed: list[Path] = []
    paths = (Path("missing"), Path("pending"), Path("unvisited"))
    monkeypatch.setattr(host, "installation_mutation_paths", lambda prefix, state: paths)

    def probe(path: Path) -> None:
        observed.append(path)
        if path == paths[0]:
            raise FileNotFoundError

    monkeypatch.setattr(Path, "lstat", probe)
    assert host.installation_mutation_pending(Path("sdk"), Path("state"))
    assert observed == list(paths[:2])
