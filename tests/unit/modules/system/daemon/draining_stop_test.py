"""launchd answers a bootout at once while the daemon still drains: every stop waits for the job to be gone."""

import subprocess
from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon import _manager_commands
from heinzel.modules.system.daemon._units import LABEL, STOP_SECONDS
from tests.fixtures.daemon_manager import RecordedManager
from tests.unit.modules.daemon_service_test import bin_dir, make  # noqa: F401 - the service fixtures

pytestmark = pytest.mark.unit

JOB = f"gui/501/{LABEL}"


class Draining(RecordedManager):
    """launchd whose job stays listed for `lingers` more looks after its bootout, which exits with `answer`."""

    def __init__(self, bin_dir, *, lingers: int, answer: int) -> None:  # noqa: F811 - the folder, not the fixture
        super().__init__(bin_dir)
        self.lingers, self.answer, self.stopping = lingers, answer, False

    def __call__(self, command):
        if command[1] == "bootout":
            self.commands.append(list(command))
            self.stopping = True
            return subprocess.CompletedProcess(
                command, self.answer, "", "Boot-out failed: 36: Operation now in progress"
            )
        if command[1] == "print" and self.stopping:
            self.lingers -= 1
            if self.lingers < 0:
                self.registered = self.stopping = False
        return super().__call__(command)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """The wait's own clock, so a drain of a minute takes no time here."""
    now = [0.0]
    real = _manager_commands.booted_out

    def quick(run, service):
        return real(run, service, clock=lambda: now[0], sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))

    monkeypatch.setattr(_manager_commands, "booted_out", quick)
    monkeypatch.setattr("heinzel.modules.system.daemon._removal.booted_out", quick, raising=False)
    return now


@pytest.fixture
def daemon(make, bin_dir):  # noqa: F811 - the imported fixtures
    def build(**drain):
        service = make(runner=Draining(bin_dir, **drain), mode="resident")
        service.install(timedelta(minutes=5))
        return service

    return build


@pytest.mark.parametrize("answer", [0, 36])
def test_uninstall_waits_for_the_daemon_to_drain(daemon, clock, answer):
    service = daemon(lingers=300, answer=answer)
    service.uninstall()
    assert 30 < clock[0] < STOP_SECONDS
    assert not any(path.exists() for path in service._unit_paths())
    assert not (service.state_dir / "handover-pending.json").exists()
    assert [verb for verb in service._runner.verbs() if "bootout" in verb] == [f"bootout {JOB}"]


def test_a_daemon_that_never_goes_is_waited_for_within_bounds_and_keeps_its_files(daemon, clock):
    service = daemon(lingers=10**9, answer=0)
    with pytest.raises(HeinzelError, match="not confirmed stopped"):
        service.uninstall()
    assert STOP_SECONDS < clock[0] < STOP_SECONDS + 10
    assert all(path.exists() for path in service._unit_paths())
    assert (service.state_dir / "handover-pending.json").exists()


def test_a_refused_bootout_is_not_waited_for(daemon, clock):
    service = daemon(lingers=10**9, answer=5)
    with pytest.raises(HeinzelError, match="not confirmed stopped"):
        service.uninstall()
    assert clock[0] == 0


@pytest.mark.parametrize("answer", [0, 36])
def test_system_uninstall_waits_for_the_daemon_to_drain(daemon, bin_dir, answer):  # noqa: F811
    service = daemon(lingers=50, answer=answer)
    with service.offline_removal_guard(bin_dir) as plan:
        service._write_state("standard-install-pending.json", {"token": "fixture"})
        plan.stop("fixture")
    assert not service.owned_manager_state(bin_dir).registered


@pytest.mark.parametrize("answer", [0, 36])
def test_restart_replaces_a_daemon_that_drains_longer_than_ten_seconds(daemon, clock, answer):
    """The bootstrap of a label that is still listed fails; launchd takes it once the job is gone."""
    service = daemon(lingers=200, answer=answer)
    launchd = service._runner
    run = type(launchd).__call__

    def bootstrap_refuses_while_listed(command):
        if command[1] == "bootstrap" and launchd.stopping:
            return subprocess.CompletedProcess(command, 5, "", "Bootstrap failed: 5: Input/output error")
        return run(launchd, command)

    probe = service._quiescence_probe

    def probed(command):
        if command[1] != "bootstrap":
            return probe(command)
        result = bootstrap_refuses_while_listed(command)
        return _manager_commands.ProcessOutcome(result.returncode, result.stdout, result.stderr)

    service._quiescence_probe = probed
    assert service.restart().restarted
    assert clock[0] > 10


def test_an_install_that_fails_puts_the_previous_definition_back_after_the_drain(daemon, monkeypatch):
    service = daemon(lingers=0, answer=0)
    before = service._capture_install_files()
    launchd = service._runner

    def fails(*_args):
        launchd.lingers = 20
        msg = "the new definition did not load"
        raise HeinzelError(msg)

    monkeypatch.setattr(service, "_load_and_verify", fails)
    with pytest.raises(HeinzelError, match="were verified restored"):
        service.install(timedelta(minutes=10))
    assert service._capture_install_files() == before
