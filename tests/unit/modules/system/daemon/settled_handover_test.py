"""The standard reinstall and the removal after an update: a completed handover is history, an open one blocks."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import timedelta
from types import ModuleType

import pytest

from heinzel import HeinzelError
from heinzel.kernel import ProcessOutcome
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.testing import process_hang
from tests.fixtures.daemon_manager import RecordedManager, record_tool

pytestmark = pytest.mark.unit

BOOT = "11111111-1111-4111-8111-111111111111"
FENCE = {"ticks": 100, "hz": 100, "ns_dev": 1, "ns_ino": 2}
REQUEST = "handover-request.json"
STANDARD = "standard-install-pending.json"


@pytest.fixture(params=["darwin", "linux"])
def daemon(make_kernel, settings, tmp_path, request, monkeypatch) -> DaemonService:
    """An installed daemon over a real tool folder, with a user manager that also answers the absence checks."""
    binary = tmp_path / "bin"
    binary.mkdir()
    installation = record_tool(tmp_path / "tool-store/heinzel", binary)
    runner = RecordedManager(binary)

    def probe(command):
        if "--no-pager" not in command:
            return runner.probe(command)
        if command[-1] == "--property=Version":
            return ProcessOutcome(0, "Version=257 (fixture)\n", "")
        output = (
            f"Id={command[-1]}\nLoadState=loaded\nActiveState={'active' if runner.active else 'inactive'}\n"
            f"SubState={'running' if runner.active else 'dead'}\nJob=\nMainPID=0\nControlPID=0\n"
        )
        return ProcessOutcome(0, output, "")

    service = DaemonService(
        make_kernel(),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        runner=runner,
        platform=request.param,
        uid=lambda: 501,
        which=lambda name: f"/bin/{name}",
        desktop_session=lambda: "Aqua",
        birth_fence=lambda: FENCE,
        process_birth=lambda: FENCE | {"ticks": 101},
        quiescence_installation=installation,
        quiescence_probe=probe,
        linux_manager_identity=lambda: (1, 2, 3),
        continuity_fingerprint=installation.startup_fingerprint,
        host_boot_evidence=lambda: (BOOT, 1),
    )
    runner.attach(service)
    service._boot_identity = lambda: BOOT
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    service.install(timedelta(minutes=5), notifier=False)
    return service


def _updated(service, *, answered=True):
    """What an update leaves: its handover request, and the daemon's answer unless it is still open."""
    assert service.request_handover(service.capture_handover()).requested
    if answered:
        service.tick()
        assert not service.status().version_mismatch
    return (service.state_dir / REQUEST).read_bytes()


def _stop(service):
    service._runner.registered = service._platform != "darwin"
    service._runner.active = False


def _change_tool(service, content="another version"):
    """What uv does below the guard."""
    tool = service._quiescence_installation
    (tool.prefix / "bin/hz").write_text(content)
    tool.record_startup_state(expected=tool.startup_fingerprint())


def test_a_completed_handover_admits_the_reinstall_and_the_restart_after_it(daemon):
    request = _updated(daemon)
    binary = daemon._shim(dry_run=False).parent
    _stop(daemon)
    with daemon.quiescence_guard(binary):
        assert (daemon.state_dir / STANDARD).exists()
        assert (daemon.state_dir / REQUEST).read_bytes() == request  # a failed install would keep it
        _change_tool(daemon)
    assert not (daemon.state_dir / STANDARD).exists()
    assert not (daemon.state_dir / REQUEST).exists()
    (archive,) = daemon.state_dir.glob("reinstall-*")
    assert (archive / REQUEST).read_bytes() == request
    assert daemon.restart().restarted  # the documented step after it
    assert not daemon.status().version_mismatch


def test_an_install_that_changed_nothing_keeps_the_handover_that_still_holds(daemon):
    request = _updated(daemon)
    _stop(daemon)
    with daemon.quiescence_guard(daemon._shim(dry_run=False).parent):
        pass
    assert (daemon.state_dir / REQUEST).read_bytes() == request
    assert not list(daemon.state_dir.glob("reinstall-*"))
    assert not daemon.status().version_mismatch


def test_a_tool_changed_outside_hz_after_its_handover_can_be_reinstalled(daemon):
    """`hz system doctor fix` names the reinstall for exactly this tool."""
    _updated(daemon)
    (daemon._quiescence_installation.prefix / "bin/hz").write_text("changed by hand")
    _stop(daemon)
    with daemon.quiescence_guard(daemon._shim(dry_run=False).parent):
        _change_tool(daemon)
    assert daemon.restart().restarted


@pytest.mark.parametrize("broken", ["open", "malformed", "observation", "other-request", "other-unit"])
def test_an_unanswered_handover_refuses_before_any_manager_query_and_names_the_step(daemon, broken):
    _updated(daemon, answered=broken != "open")
    state = daemon.state_dir
    if broken == "malformed":
        (state / REQUEST).write_text("{}")
    elif broken == "observation":
        (state / "handover-observation.json").unlink()
    elif broken.startswith("other"):
        field = "request_id" if broken == "other-request" else "old_unit_signature"
        observed = json.loads((state / "handover-observation.json").read_text())
        daemon._write_state("handover-observation.json", observed | {field: "f" * 64})
    before = (state / REQUEST).read_bytes()
    _stop(daemon)
    daemon._runner.commands.clear()
    start = f"launchctl bootstrap gui/501 {daemon._unit_paths()[0]}"
    if daemon._platform == "linux":
        start = "systemctl --user start hz-daemon.timer"
    binary = daemon._shim(dry_run=False).parent
    daemon._runner.commands.clear()
    with (
        pytest.raises(HeinzelError, match="has not confirmed the last update") as refused,
        daemon.quiescence_guard(binary),
    ):
        pytest.fail("an open handover must block the install")
    assert start in str(refused.value)
    assert not any("list" in command or "--no-pager" in command for command in daemon._runner.commands)
    assert (state / REQUEST).read_bytes() == before
    assert not (state / STANDARD).exists()


def _removed_by_0_9_98(service):
    """What the published 0.9.98 leaves once its printed recover.py finished: no tool, no daemon, only the request."""
    _stop(service)
    if service._platform == "linux":
        service._runner.registered = False
    prefix = service._quiescence_installation.prefix
    binary = service._shim(dry_run=False).parent
    shutil.rmtree(prefix)
    (binary / "hz").unlink()
    for path in (*service._unit_paths(), service.state_dir / "install.json"):
        path.unlink()
    return prefix, binary


def _fresh_tool(prefix, binary):
    record_tool(prefix, binary)
    (prefix / "bin/hz").write_text("a fresh install")


def test_a_mac_an_earlier_uninstall_left_stuck_takes_a_fresh_install(daemon):
    request = _updated(daemon)
    prefix, binary = _removed_by_0_9_98(daemon)
    with daemon.quiescence_guard(binary):
        _fresh_tool(prefix, binary)
        tool = daemon._quiescence_installation
        tool.record_startup_state(expected=tool.startup_fingerprint())
    (archive,) = daemon.state_dir.glob("reinstall-*")
    assert (archive / REQUEST).read_bytes() == request
    assert not (daemon.state_dir / REQUEST).exists()
    daemon.install(timedelta(minutes=5), notifier=False)
    assert not daemon.status().version_mismatch


def test_an_unanswered_request_without_a_daemon_names_the_command_that_clears_it(daemon):
    request = _updated(daemon, answered=False)
    prefix, binary = _removed_by_0_9_98(daemon)
    with pytest.raises(HeinzelError, match="No daemon is installed that could answer") as refused:
        daemon.quiescence_guard(binary).__enter__()
    (command,) = re.findall(r"`(mv [^`]*)`", str(refused.value))
    subprocess.run(["/bin/sh", "-c", command], check=True, timeout=process_hang())
    with daemon.quiescence_guard(binary):
        _fresh_tool(prefix, binary)
        tool = daemon._quiescence_installation
        tool.record_startup_state(expected=tool.startup_fingerprint())
    assert (daemon.state_dir / "handover-request.unanswered").read_bytes() == request


@pytest.mark.parametrize("answered", [True, False])
def test_an_interrupted_reinstall_after_an_update_can_be_retried(daemon, answered):
    _updated(daemon)
    binary = daemon._shim(dry_run=False).parent
    _stop(daemon)

    def interrupted():
        with daemon.quiescence_guard(binary):
            _change_tool(daemon)
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        interrupted()
    daemon._host_boot_evidence = lambda: ("22222222-2222-4222-8222-222222222222", None)  # the installer is gone
    if not answered:
        (daemon.state_dir / REQUEST).write_text("{}")
        with pytest.raises(HeinzelError, match="requires recovery"), daemon.quiescence_guard(binary):
            pytest.fail("an open handover must block the retry")
        return
    with daemon.quiescence_guard(binary):
        _change_tool(daemon, "the retried version")
    assert not (daemon.state_dir / STANDARD).exists()
    assert daemon.restart().restarted


def test_system_uninstall_after_an_update_stops_the_daemon_and_archives_its_handover(daemon):
    request = _updated(daemon)
    marker = (daemon.state_dir / "install.json").read_bytes()
    binary = daemon._shim(dry_run=False).parent
    with daemon.offline_removal_guard(binary) as plan:
        daemon._write_state(STANDARD, {"token": "fixture"})
        plan.stop("fixture")
        shutil.rmtree(daemon._quiescence_installation.prefix)
        (binary / "hz").unlink()
        plan.finish()
    assert not any(file.path.exists() for file in plan.files)
    (archive,) = daemon.state_dir.glob("uninstall-*")
    assert {path.name: path.read_bytes() for path in archive.iterdir()} == {REQUEST: request, "install.json": marker}


def test_system_uninstall_without_an_update_archives_nothing(daemon):
    binary = daemon._shim(dry_run=False).parent
    with daemon.offline_removal_guard(binary) as plan:
        assert plan.archives == {}


def test_system_uninstall_refuses_an_open_handover_until_the_daemon_answered_it(daemon):
    _updated(daemon, answered=False)
    binary = daemon._shim(dry_run=False).parent
    with (
        pytest.raises(HeinzelError, match="Nothing was stopped or removed") as refused,
        daemon.offline_removal_guard(binary),
    ):
        pytest.fail("an open handover must block the removal")
    assert "Wait until `hz system daemon status` shows no version mismatch, then retry." in str(refused.value)
    assert daemon.owned_manager_state(binary).registered
    daemon.tick()  # the named step: the daemon answers
    assert not daemon.status().version_mismatch
    with daemon.offline_removal_guard(binary) as plan:
        daemon._write_state(STANDARD, {"token": "fixture"})
        plan.stop("fixture")


def test_a_gate_an_uninstall_gave_up_with_is_recovered_beside_an_answered_request(daemon):
    """0.9.98 looked once after its bootout and kept handover-pending.json, with the answered request still there."""
    if daemon._platform == "linux":
        pytest.skip("only launchd answers a stop before the job is gone")
    _updated(daemon)
    binary = daemon._shim(dry_run=False).parent
    daemon._write_state("handover-pending.json", {"token": "a" * 64})
    _stop(daemon)
    with daemon.quiescence_guard(binary):
        _change_tool(daemon)
    (receipt,) = daemon.state_dir.glob("abandoned-handover-*.receipt.json")
    assert json.loads(receipt.read_text())["handover_request"] == "answered"
    assert daemon.restart().restarted


def test_uninstall_between_the_reinstall_and_the_restart_names_the_step_that_clears_it(daemon):
    _updated(daemon)
    _stop(daemon)
    with daemon.quiescence_guard(daemon._shim(dry_run=False).parent):
        _change_tool(daemon)
    with pytest.raises(HeinzelError, match="Run `hz system daemon restart`, then uninstall again"):
        daemon.uninstall()
    assert not (daemon.state_dir / "handover-pending.json").exists()
    assert daemon.restart().restarted
    daemon.uninstall()
    assert not any(path.exists() for path in daemon._unit_paths())


def test_uninstall_beside_a_request_about_another_tool_names_the_repair(daemon):
    _updated(daemon)
    (daemon._quiescence_installation.prefix / "bin/hz").write_text("changed by hand")
    with pytest.raises(HeinzelError, match="Run `hz system doctor fix`"):
        daemon.uninstall()


def test_a_kill_while_the_handover_is_archived_can_be_recovered(daemon, monkeypatch):
    request = _updated(daemon)
    binary = daemon._shim(dry_run=False).parent
    _stop(daemon)

    def killed(*_args, **_kwargs):
        raise KeyboardInterrupt

    def install():
        with daemon.quiescence_guard(binary):
            _change_tool(daemon)

    with monkeypatch.context() as patch:
        patch.setattr("heinzel.modules.system.daemon._uninstall_history.rename_exclusive", killed)
        with pytest.raises(KeyboardInterrupt):
            install()
    assert (daemon.state_dir / STANDARD).exists()
    assert (daemon.state_dir / REQUEST).read_bytes() == request
    daemon._host_boot_evidence = lambda: ("22222222-2222-4222-8222-222222222222", None)  # the installer is gone
    daemon.recover_quiescent_install(binary)
    assert not (daemon.state_dir / STANDARD).exists()
    assert not (daemon.state_dir / REQUEST).exists()
    assert daemon.restart().restarted


def test_the_advice_for_a_paused_daemon_starts_with_the_resume_and_works(daemon):
    _updated(daemon, answered=False)
    binary = daemon._shim(dry_run=False).parent
    assert "resume" not in daemon._unsettled_advice()
    daemon.pause()
    with pytest.raises(HeinzelError, match="Run `hz system daemon resume`"), daemon.offline_removal_guard(binary):
        pytest.fail("an open handover must block the removal")
    daemon.tick()
    assert not daemon._handover_settled()  # a paused daemon never answers
    daemon.resume()
    daemon.tick()
    with daemon.offline_removal_guard(binary):
        pass


SIBLINGS_0_9_98 = {
    "_handover_request": (
        "DaemonHandoverObservation HANDOVER_ROW_FIELDS HandoverRequests MAX_BOOT_IDENTITY MAX_HANDOVER_CONTRIBUTIONS "
        "MAX_HANDOVER_FILE_BYTES MAX_HANDOVER_TEXT MAX_OBSERVATION_BYTES STALE_TICKS TypeAdapter heartbeat_covers"
    ),
    "_recovery_files": "HeinzelError LIMIT RecoveryFile path_absent recovery_file rename_exclusive",
}
"""What the published 0.9.98 has in memory of the modules a file loaded after an update could ask (its own names)."""


def test_a_running_0_9_98_can_load_the_answer_check_after_its_files_were_replaced(daemon, monkeypatch):
    """The old process keeps its modules; a new file beside them must not ask for a name they never had."""
    _updated(daemon)
    package = "heinzel.modules.system.daemon"
    for name, names in SIBLINGS_0_9_98.items():
        current = importlib.import_module(f"{package}.{name}")
        resident = ModuleType(current.__name__)
        for item in names.split():
            setattr(resident, item, getattr(current, item))
        monkeypatch.setitem(sys.modules, current.__name__, resident)
        monkeypatch.setattr(sys.modules[package], name, resident)
    fresh = {}
    for name in ("_handover_answer", "_abandoned_handover"):
        replaced = importlib.import_module(f"{package}.{name}")
        spec = importlib.util.spec_from_file_location(replaced.__name__, replaced.__file__)
        fresh[name] = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, replaced.__name__, fresh[name])
        monkeypatch.setattr(sys.modules[package], name, fresh[name])
        spec.loader.exec_module(fresh[name])
    assert fresh["_abandoned_handover"]._request_settled(daemon.state_dir)
    (daemon.state_dir / "handover-observation.json").unlink()
    assert not fresh["_abandoned_handover"]._request_settled(daemon.state_dir)
