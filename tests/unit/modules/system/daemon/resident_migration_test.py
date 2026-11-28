"""Resident by default, and the move of a 0.9.57/0.9.58 tick install to it (ADR 0167), with a fake service manager.

The unit files, the install record and the manager live in the test's own directories; `_detach` is replaced, so no
process outlives a test and no real launchd or systemd unit is touched.
"""

import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest

from heinzel import HeinzelError, __version__
from heinzel.modules.system.daemon._runtime import TickLog
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.unit.modules.daemon_service_test import bin_dir, make  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit

FIVE_MINUTES = timedelta(minutes=5)


def _legacy(service):
    """Make the install record look like 0.9.58 wrote it: no mode, this version's committed handover."""
    path = service.state_dir / "install.json"
    record = json.loads(path.read_text())
    record.pop("mode")
    path.write_text(json.dumps(record, indent=2) + "\n")


@pytest.fixture
def legacy(make, bin_dir):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(runner=runner, mode="resident")
    service.install(FIVE_MINUTES, mode="tick")
    _legacy(service)
    detached: list[list[str]] = []
    service._detach = detached.append
    return service, runner, detached


@pytest.fixture
def log(legacy):
    opened = TickLog(legacy[0].log_path, "test", legacy[0]._clock)
    yield opened
    opened.close()


def test_install_is_resident_by_default(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="resident")
    result = service.install(FIVE_MINUTES)
    assert (result.mode, service.status().mode) == ("resident", "resident")


def test_the_tick_setting_keeps_the_tick(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="tick")
    assert service.install(FIVE_MINUTES).mode == "tick"


def test_a_scheduled_tick_of_the_new_version_starts_the_move_once(legacy, log):
    service, _runner, detached = legacy
    assert service.migration_due()
    service._request_migration(log, scheduled=True)
    service._request_migration(log, scheduled=True)
    assert len(detached) == 1
    assert detached[0][-3:] == ["migrate", "--after-pid", str(os.getpid())]
    assert json.loads((service.state_dir / "migration.json").read_text())["version"] == __version__


def test_a_manual_tick_never_starts_the_move(legacy, log):
    service, _runner, detached = legacy
    service._request_migration(log, scheduled=False)
    assert detached == []


@pytest.mark.parametrize("case", ["changed", "paused", "explicit-tick", "tick-setting", "older-marker"])
def test_the_move_waits_or_never_happens(legacy, log, case):
    service, _runner, detached = legacy
    record_path = service.state_dir / "install.json"
    if case == "changed":
        unit = service._unit_paths()[0]
        unit.write_text(unit.read_text() + "<!-- edited -->\n")
    elif case == "paused":
        service.pause()
    elif case == "explicit-tick":
        record = json.loads(record_path.read_text())
        record_path.write_text(json.dumps({**record, "mode": "tick"}, indent=2) + "\n")
    elif case == "tick-setting":
        service._daemon = service._daemon.model_copy(update={"mode": "tick"})
    else:
        record = json.loads(record_path.read_text())
        record_path.write_text(json.dumps({**record, "version": "0.0.1"}, indent=2) + "\n")
    assert not service.migration_due()
    service._request_migration(log, scheduled=True)
    assert detached == []
    if case == "changed":
        assert not service.status().owned  # status shows it; nothing replaced it


def test_migrate_waits_for_the_tick_and_installs_the_resident_unit(legacy):
    service, runner, _detached = legacy
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait()
    runner.commands.clear()
    result = service.migrate(ended.pid)
    assert (result.restarted, result.mode) == (True, "resident")
    record = json.loads((service.state_dir / "install.json").read_text())
    assert (record["mode"], record["interval_minutes"]) == ("resident", 1)
    assert "serve" in service._unit_paths()[0].read_text()
    assert any("bootstrap" in " ".join(command) for command in runner.commands)
    again = service.migrate(None)
    assert again.restarted is False


def test_migrate_gives_up_when_the_tick_does_not_end(legacy):
    service, _runner, _detached = legacy
    with pytest.raises(HeinzelError, match="did not end"):
        service.migrate(os.getpid(), wait_seconds=0, sleep=lambda _s: None)


def test_restart_moves_a_legacy_tick_install_but_keeps_an_explicit_one(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="resident")
    service.install(FIVE_MINUTES, mode="tick")
    assert service.restart().mode == "tick"
    _legacy(service)
    assert service.restart().mode == "resident"
    assert service.status().mode == "resident"


def test_the_move_on_linux_runs_as_its_own_user_unit(legacy, monkeypatch):
    service, _runner, _detached = legacy
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **_kw: started.append(argv))
    service._platform = "linux"
    del service._detach
    service._detach(["hz", "system", "daemon", "migrate"])
    argv = started[0]
    assert argv[:4] == ["/usr/bin/systemd-run", "--user", "--collect", "--quiet"]
    assert argv[-4:] == ["hz", "system", "daemon", "migrate"]
    assert any(item.startswith("--setenv=HZ_STATE_DIR=") for item in argv)
