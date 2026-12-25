"""The daemon's steps of `hz system doctor fix`, each alone: gates (only a proven recovery runs), then load."""

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Prompter
from heinzel.kernel._lifecycle_repair import LifecycleRepair as LifecycleRepairs
from heinzel.modules.system.daemon._lifecycle_repair import LifecycleRepair
from heinzel.modules.system.daemon._ownership import ManagerState
from heinzel.modules.system.daemon._units import LABEL
from heinzel.modules.system.doctor._repair_walk import Walk

pytestmark = pytest.mark.unit

SERVICE = f"gui/501/{LABEL}"


class Daemon(LifecycleRepair):
    """The mixin over a recorded daemon: its files, its manager's answers and what was run."""

    def __init__(self, tmp_path: Path, *, platform="darwin", disabled=False, loaded=True, recovers=True):
        self.state_dir = tmp_path / "daemon"
        self.state_dir.mkdir()
        (self.state_dir / "install.json").write_text("{}")
        self.unit = tmp_path / f"{LABEL}.plist"
        self.unit.write_text("plist")
        self._platform, self._uid = platform, lambda: 501
        self._clock = lambda: datetime.now(UTC)
        self.host = tmp_path / "host-gate"
        self._quiescence_installation = SimpleNamespace(prefix=tmp_path / "tool")
        self.disabled, self.is_loaded, self.recovers = disabled, loaded, recovers
        self.busy, self.paused_now = False, False
        self.ran: list[str] = []
        self.states: dict[str, dict[str, str | int]] = {}

    def _read_state(self, name: str) -> dict[str, str | int]:
        return self.states.get(name, {})

    @property
    def paused(self) -> bool:
        return self.paused_now

    def lifecycle_busy(self) -> bool:
        return self.busy

    def _unit_paths(self) -> list[Path]:
        return [self.unit]

    def _shim(self, *, dry_run: bool) -> Path:
        return Path("/fixture/bin/hz")

    def owned_manager_command(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.ran.append(" ".join(command[1:]))
        if command[1] == "print-disabled":
            state = "disabled" if self.disabled else "enabled"
            return subprocess.CompletedProcess(command, 0, f'\t"{LABEL}" => {state}\n', "")
        if command[1] == "enable":
            self.disabled = False
        return subprocess.CompletedProcess(command, 0, "", "")

    def owned_manager_state(self, binary: Path) -> ManagerState:
        return ManagerState(registered=self.is_loaded, active=self.is_loaded, enabled=True, pid=None)

    def restart(self):
        self.ran.append("restart")
        self.is_loaded = True
        return SimpleNamespace(restarted=True, version="0.9.75")

    def _recover_abandoned_mutation(self) -> Path | None:
        if not self.recovers:
            return None
        (self.state_dir / "mutation-pending.json").unlink()
        return self.state_dir.parent / "archived"

    def _retire_after_proof(self) -> Path | None:
        return None  # no proof ran here: covered in daemon_abandoned_mutation_test

    def _recover_abandoned_handover(self) -> Path | None:
        if not self.recovers:
            return None
        (self.state_dir / "handover-pending.json").unlink()
        return self.state_dir.parent / "archived-handover"


@pytest.fixture(autouse=True)
def host_gate(monkeypatch):
    from heinzel.modules.system.daemon import _lifecycle_repair

    monkeypatch.setattr(_lifecycle_repair, "__version__", "0.9.75")  # a final release, whose advice is the latest
    monkeypatch.setattr(_lifecycle_repair, "host_maintenance_gate", lambda prefix: prefix.parent / "host-gate")


def test_a_healthy_daemon_has_no_finding(tmp_path):
    daemon = Daemon(tmp_path)
    assert (daemon.gate_finding(), daemon.load_finding()) == (None, None)


def test_an_abandoned_mutation_is_recovered_through_the_proven_path(tmp_path):
    daemon = Daemon(tmp_path)
    (daemon.state_dir / "mutation-pending.json").write_text("{}")
    finding = daemon.gate_finding()
    assert finding is not None
    assert finding.automatic
    assert finding.apply is not None
    assert finding.apply() == "archived mutation-pending.json with its receipt"
    assert daemon.gate_finding() is None


def test_a_mutation_whose_owner_may_still_run_is_kept(tmp_path):
    daemon = Daemon(tmp_path, recovers=False)
    (daemon.state_dir / "mutation-pending.json").write_text("{}")
    finding = daemon.gate_finding()
    assert finding is not None
    assert finding.apply is not None
    with pytest.raises(HeinzelError, match=r"mutation-pending\.json was kept"):
        finding.apply()
    assert (daemon.state_dir / "mutation-pending.json").exists()


def test_an_abandoned_handover_is_recovered_through_the_proven_path(tmp_path):
    daemon = Daemon(tmp_path)
    (daemon.state_dir / "handover-pending.json").write_text("{}")
    finding = daemon.gate_finding()
    assert finding is not None
    assert finding.automatic
    assert finding.apply is not None
    assert finding.apply() == "archived handover-pending.json with its receipt"
    assert daemon.gate_finding() is None


def test_a_handover_whose_daemon_may_still_run_is_kept_and_names_its_next_step(tmp_path):
    daemon = Daemon(tmp_path, recovers=False)
    (daemon.state_dir / "handover-pending.json").write_text("{}")
    finding = daemon.gate_finding()
    assert finding is not None
    assert finding.apply is not None
    with pytest.raises(HeinzelError, match=r"handover-pending\.json was kept.*hz system daemon status"):
        finding.apply()
    assert (daemon.state_dir / "handover-pending.json").exists()


@pytest.mark.parametrize(
    ("gate", "next_step"),
    [
        ("standard-install-pending.json", "uvx --from heinzel@latest hz-install"),
        ("host-gate", "hz system update"),
    ],
)
def test_other_gates_are_never_removed_and_name_their_next_step(tmp_path, gate, next_step):
    daemon = Daemon(tmp_path)
    path = daemon.host if gate == "host-gate" else daemon.state_dir / gate
    path.write_text("{}")
    finding = daemon.gate_finding()
    assert finding is not None
    assert (finding.apply, finding.person) == (None, None)
    assert next_step in finding.action
    assert path.exists()


def test_a_web_transition_keeps_its_own_gates_for_the_web_step(tmp_path):
    daemon = Daemon(tmp_path)
    (daemon.state_dir / "standard-install-pending.json").write_text("{}")
    daemon.host.write_text("{}")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui/launcher-transition.json").write_text("{}")
    assert daemon.gate_finding() is None


def test_a_held_lifecycle_lock_is_waited_for(tmp_path, monkeypatch):
    from heinzel.modules.system.daemon import _lifecycle_repair

    daemon = Daemon(tmp_path)
    daemon.busy = True
    finding = daemon.gate_finding()
    assert finding is not None
    assert finding.apply is not None
    monkeypatch.setattr(_lifecycle_repair.time, "sleep", lambda _s: setattr(daemon, "busy", False))
    assert finding.apply() == "the lifecycle lock was let go"


def test_an_update_that_takes_the_lock_again_is_no_repair_that_failed(tmp_path, monkeypatch):
    """Seen on 25 December: "the fix did not hold: the lifecycle lock was let go", while the update went on."""
    from heinzel.modules.system.daemon import _lifecycle_repair

    daemon = Daemon(tmp_path)
    held = iter([True, True, False, True])  # a look, the wait, let go, and the next step of the same update
    monkeypatch.setattr(daemon, "lifecycle_busy", lambda: next(held))
    monkeypatch.setattr(_lifecycle_repair.time, "sleep", lambda _s: None)
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepairs(checks=(("daemon gates", daemon.gate_finding),))
    )
    assert step.outcome == "waiting"
    assert step.detail == "Nothing is broken: Heinzel is at work and goes on by itself. Look again in a few minutes."


def test_a_process_that_never_lets_go_of_the_lock_is_a_failure(tmp_path, monkeypatch):
    """It may hang, and then nothing goes on by itself: the person gets the text for support."""
    from heinzel.modules.system.daemon import _lifecycle_repair

    daemon, now = Daemon(tmp_path), [0.0]
    monkeypatch.setattr(daemon, "lifecycle_busy", lambda: True)
    monkeypatch.setattr(_lifecycle_repair.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(_lifecycle_repair.time, "sleep", lambda seconds: now.append(now.pop() + seconds))
    [step] = Walk(Prompter(), dry_run=False, guided=False, automatic=True).run(
        LifecycleRepairs(checks=(("daemon gates", daemon.gate_finding),))
    )
    assert step.outcome == "failed"
    assert "still held after 3 minutes" in step.detail


def test_a_disabled_label_is_enabled(tmp_path):
    daemon = Daemon(tmp_path, disabled=True, loaded=False)
    finding = daemon.load_finding()
    assert finding is not None
    assert finding.action == f"Enable it again: launchctl enable {SERVICE}"
    assert finding.apply is not None
    assert finding.apply() == f"enabled {SERVICE}"
    assert f"enable {SERVICE}" in daemon.ran


def test_a_daemon_not_loaded_is_restarted(tmp_path):
    daemon = Daemon(tmp_path, loaded=False)
    finding = daemon.load_finding()
    assert finding is not None
    assert finding.apply is not None
    assert finding.apply() == "restarted the daemon on hz 0.9.75"
    assert daemon.load_finding() is None


def test_a_paused_daemon_is_loaded_and_an_absent_one_left_alone(tmp_path):
    daemon = Daemon(tmp_path, loaded=False)
    daemon.paused_now = True
    finding = daemon.load_finding()
    assert finding is not None
    assert finding.automatic
    (daemon.state_dir / "install.json").unlink()
    assert daemon.load_finding() is None
