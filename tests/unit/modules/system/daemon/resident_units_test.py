"""The resident unit (ADR 0169): unit bytes, opt-in install, handover and status, with a fake service manager.

Nothing here touches launchd, systemd or the real home: the service manager is `tests.fixtures.daemon_manager`, every
directory is the test's own.
"""

import json
import os
import plistlib
import time
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel import Module, __version__
from heinzel.modules.system.daemon._ownership import launchd_owned
from heinzel.modules.system.daemon._status_item import status_item
from heinzel.modules.system.daemon._units import (
    LABEL,
    launchd_plist,
    systemd_resident_timer,
    systemd_service,
)
from heinzel.testing import scaled
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.unit.modules.daemon_service_test import T0, bin_dir, make  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit

FIVE_MINUTES = timedelta(minutes=5)
EXE = Path("/u/bin/hz")
PROFILE = {"HOME": "/u", "HZ_STATE_DIR": "/u/state"}


# Unit bytes


def test_the_resident_launch_agent_keeps_the_supervisor_alive_and_drains_on_stop():
    agent = plistlib.loads(launchd_plist(EXE, 1, Path("/u/logs"), PROFILE, resident=True).encode())
    assert agent == {
        "Label": LABEL,
        "AssociatedBundleIdentifiers": ["dev.heinzel.notifier"],
        "ProgramArguments": ["/u/bin/hz", "system", "daemon", "serve"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 10,
        "ExitTimeOut": 90,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 10,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/u/logs/launchd.err.log",
        "EnvironmentVariables": {"PATH": "/u/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", **PROFILE},
        "WorkingDirectory": "/u",
    }
    assert "StartCalendarInterval" not in agent


def test_the_resident_systemd_units_restart_always_and_drain_on_stop():
    assert systemd_service(EXE, PROFILE, resident=True) == (
        "[Unit]\n"
        "Description=Heinzelmännchen background service\n"
        "Documentation=https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/"
        "0169-the-background-service-is-a-resident-scheduler.md\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "ExecStart=/u/bin/hz system daemon serve\n"
        'Environment="HOME=/u"\n'
        'Environment="HZ_STATE_DIR=/u/state"\n'
        'Environment="PATH=/u/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"\n'
        "WorkingDirectory=/u/.\n"
        "StandardOutput=null\n"
        "Nice=10\n"
        "IOSchedulingClass=idle\n"
        "Restart=always\n"
        "RestartSec=10\n"
        "KillMode=mixed\n"
        "TimeoutStopSec=90\n"
        "MemoryMax=768M\n"
    )
    timer = systemd_resident_timer()
    assert "OnStartupSec=10\n" in timer
    assert "OnCalendar=*:0/5\n" in timer
    assert "Unit=hz-daemon.service\n" in timer


# Install, opt-in


@pytest.mark.macos_specific
def test_install_resident_on_macos_writes_the_keepalive_agent_and_records_the_mode(make, bin_dir):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(runner=runner)
    result = service.install(FIVE_MINUTES, mode="resident")
    agent = plistlib.loads(service._unit_paths()[0].read_bytes())
    assert agent["ProgramArguments"][1:] == ["system", "daemon", "serve"]
    assert (result.mode, result.interval_minutes) == ("resident", 1)
    recorded = json.loads((service.state_dir / "install.json").read_text())
    assert (recorded["mode"], recorded["interval_minutes"]) == ("resident", 1)
    assert service.status().mode == "resident"
    assert service.status().loaded


def test_install_records_an_explicit_tick_choice(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir))
    assert service.install(FIVE_MINUTES, mode="tick").mode == "tick"
    assert json.loads((service.state_dir / "install.json").read_text())["mode"] == "tick"
    assert service.status().mode == "tick"


def test_a_running_supervisor_is_replaced_by_bootout_and_bootstrap(make, bin_dir):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES, mode="resident")
    runner.pid = 4242  # the supervisor runs; it drains when launchd stops it
    runner.commands.clear()
    service.restart()
    assert runner.verbs() == ["bootout gui/501/" + LABEL, f"bootstrap gui/501 {service._unit_paths()[0]}"]


def test_a_running_tick_still_blocks_install(make, bin_dir):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(runner=runner)
    service.install(FIVE_MINUTES)
    runner.pid = 4242
    with pytest.raises(Exception, match="tick is still running"):
        service.install(FIVE_MINUTES, mode="resident")


def test_install_resident_on_linux_restarts_the_service_with_its_watchdog_timer(make, bin_dir, tmp_path):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(platform="linux", runner=runner)
    service.install(FIVE_MINUTES, mode="resident")
    assert "Type=simple" in (tmp_path / "units/hz-daemon.service").read_text()
    assert (tmp_path / "units/hz-daemon.timer").read_text() == systemd_resident_timer()
    assert runner.verbs() == [
        "--user daemon-reload",
        "--user enable hz-daemon.timer",
        "--user restart hz-daemon.timer",
        "--user restart hz-daemon.service",
    ]
    runner.commands.clear()
    service.uninstall()
    assert runner.verbs() == [
        "--user disable --now hz-daemon.timer",
        "--user stop hz-daemon.service",
        "--user daemon-reload",
    ]


def test_install_refuses_an_unknown_mode(make, bin_dir):  # noqa: F811
    with pytest.raises(Exception, match="resident or tick"):
        make(runner=Runner(bin_dir)).install(FIVE_MINUTES, mode="sometimes")


def test_ownership_binds_the_mode_s_arguments():
    output = (
        f"path = /u/units/{LABEL}.plist\nprogram = /u/bin/hz\narguments = {{\n\t/u/bin/hz\n\tsystem\n\tdaemon\n"
        "\tserve\n}\nworking directory = /u\nenvironment = {\n\tHOME => /u\n}\n"
    )
    unit = Path(f"/u/units/{LABEL}.plist")
    state = launchd_owned(output, unit, EXE, {"HOME": "/u"}, (("system", "daemon", "serve"),))
    assert state.registered
    with pytest.raises(Exception, match="cannot be verified"):
        launchd_owned(output, unit, EXE, {"HOME": "/u"})


@pytest.mark.parametrize(("platform", "expected"), [("darwin", "kickstart -k"), ("linux", "restart hz-daemon.service")])
def test_an_update_handover_restarts_the_resident_supervisor(make, bin_dir, platform, expected):  # noqa: F811
    runner = Runner(bin_dir)
    service = make(platform=platform, runner=runner)
    service.install(FIVE_MINUTES, mode="resident")
    runner.commands.clear()
    assert service.request_handover(service.capture_handover()).requested
    assert sum(expected in " ".join(command) for command in runner.commands) == 1


def test_the_supervisor_completes_the_update_handover_like_a_manager_bound_tick(make, bin_dir, monkeypatch):  # noqa: F811
    module = Module("example", "Jobs for tests.")

    @module.job(resident=True)
    def keeper() -> None:
        """Keep running."""

    service = make(module, runner=Runner(bin_dir))
    service.install(FIVE_MINUTES, mode="resident")
    service._boot_identity = lambda: "fixture-boot"
    service._continuity_fingerprint = lambda: "a" * 64
    fence = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
    service._birth_fence = lambda: fence
    result = service.request_handover(service.capture_handover())
    assert result.request_id is not None
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service._process_birth = lambda: {**fence, "ticks": 101}

    class Child:
        pid = 7

        def poll(self):
            return None

        def terminate(self):
            pass

        def kill(self):
            pass

        def rss_mb(self):
            return 30.0

        def known_mb(self):
            return 1.0

        def waited_seconds(self):
            return None

        def cpu_seconds(self):
            return None

        def word(self):
            return None

    # The proof is read beside the jobs, so the rounds have to take some time.
    service.serve(
        spawner=lambda _task, _slot: Child(), sleep=lambda _s: time.sleep(scaled(0.01)), loops=100, drain_seconds=0
    )
    observed = service.handover_observation(result.request_id)
    assert observed is not None
    assert observed.version == __version__
    heartbeat = json.loads((service.state_dir / "heartbeat.json").read_text())
    assert (heartbeat["source"], heartbeat["version"], heartbeat["interval_minutes"]) == ("scheduled", __version__, 1)


# Status


def _heartbeat(service, *, age=timedelta(0), stopped=False, overdue=False):
    now = service._clock()
    data = {
        "last_tick": (now - age).isoformat(),
        "mode": "resident",
        "version": __version__,
        "supervisor": {"pid": 10, "since": (now - timedelta(hours=1)).isoformat(), "version": __version__},
        "tasks": [
            {
                "id": "org:calendar-reminders",
                "trigger": "resident",
                "running": 0 if overdue else 1,
                "rss_mb": 52.4,
                "since": (now - timedelta(minutes=3)).isoformat(),
                "overdue": overdue,
            },
            {"id": "example:hourly", "trigger": "cron", "next": now.isoformat()},
        ],
    }
    if stopped:
        data["stopped_at"] = now.isoformat()
    service.state_dir.mkdir(parents=True, exist_ok=True)
    (service.state_dir / "heartbeat.json").write_text(json.dumps(data))


def test_status_shows_the_supervisor_its_tasks_and_why_it_keeps_running(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir))
    service.install(FIVE_MINUTES, mode="resident")
    _heartbeat(service)
    status = service.status()
    assert status.supervisor is not None
    assert status.supervisor.pid == 10
    assert [task.id for task in status.tasks] == ["org:calendar-reminders", "example:hourly"]
    assert [(item.label, item.memory_mb) for item in status.keeping] == [("Calendar reminders", 52.4)]
    assert status.overdue == []
    lines = [line.text for line in status_item(status, now=T0).detail]
    assert "Keeps running for Calendar reminders · 52 MB" in lines


@pytest.mark.parametrize("case", ["stale", "stopped", "overdue"])
def test_status_reports_resident_tasks_overdue_when_nothing_runs_them(make, bin_dir, case):  # noqa: F811
    service = make(runner=Runner(bin_dir))
    service.install(FIVE_MINUTES, mode="resident")
    _heartbeat(
        service,
        age=timedelta(minutes=5) if case == "stale" else timedelta(0),
        stopped=case == "stopped",
        overdue=case == "overdue",
    )
    status = service.status()
    assert status.overdue == ["org:calendar-reminders"]
    assert status.keeping == []
    tones = {line.text: line.tone for line in status_item(status, now=T0).detail}
    assert tones["Calendar reminders overdue"] == "warn"


def test_a_tick_install_shows_no_resident_fields(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir))
    service.install(FIVE_MINUTES)
    status = service.status()
    assert (status.mode, status.supervisor, status.tasks, status.keeping) == ("tick", None, [], [])
