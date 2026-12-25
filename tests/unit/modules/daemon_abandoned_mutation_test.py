"""A mutation marker whose owner provably ended is archived with a receipt; every uncertain case keeps it pending."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress, Settings
from heinzel.kernel import Installation, Kernel
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon import _abandoned_mutation as abandoned
from heinzel.modules.system.daemon._abandoned_mutation import host_boot, marker_token_matches, parse_marker
from heinzel.modules.system.daemon._runtime import lock
from heinzel.testing import process_hang, scaled
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.fixtures.daemon_manager import record_tool

pytestmark = pytest.mark.unit

BOOT_BEFORE = "11111111-1111-4111-8111-111111111111"
BOOT_AFTER = "22222222-2222-4222-8222-222222222222"
TOKEN = "a" * 64


class Host:
    """The boot the service sees: its identity and wall-clock start."""

    def __init__(self) -> None:
        self.boot: str | None = BOOT_BEFORE
        self.started: int | None = 1

    def __call__(self) -> tuple[str | None, int | None]:
        return self.boot, self.started

    def reboot(self, marker: Path) -> None:
        self.boot = BOOT_AFTER
        self.started = marker.stat().st_mtime_ns + 1_000_000_000


@pytest.fixture
def host() -> Host:
    return Host()


@pytest.fixture
def service(make_kernel, settings, tmp_path, host) -> DaemonService:
    return _service(make_kernel(), settings, tmp_path, host, create=True)


def _service(kernel, settings, tmp_path, host, *, create: bool) -> DaemonService:
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    prefix = tmp_path / "tool-store/heinzel"
    installation = record_tool(prefix, binary) if create else Installation(Progress(), prefix=prefix, uv="uv")
    runner = Runner(binary)
    built = DaemonService(
        kernel,
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        runner=runner,
        platform="darwin",
        uid=lambda: 501,
        clock=lambda: datetime(2026, 11, 7, 8, 0, tzinfo=UTC),
        which=lambda name: f"/bin/{name}",
        desktop_session=lambda: "Aqua",
        birth_fence=lambda: None,
        process_birth=lambda: None,
        quiescence_installation=installation,
        quiescence_probe=runner.probe,
        linux_manager_identity=lambda: (1, 2, 3),
        continuity_fingerprint=installation.startup_fingerprint,
        host_boot_evidence=host,
    )
    runner.attach(built)
    return built


def _kill_after_active_scope_request(folder: Path, settings_file: Path) -> None:
    settings = Settings.model_validate_json(settings_file.read_bytes())
    service = _service(Kernel(settings), settings, folder, Host(), create=False)
    tool = service._quiescence_installation
    assert tool is not None
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        plan = scope.capture()
        assert plan.active
        (tool.prefix / "bin/hz").write_text("the verified installed generation")
        generation = tool.startup_fingerprint()
        tool.record_startup_state(expected=generation)
        scope.verified_complete(generation)
        assert scope.request(plan).requested
        os.kill(os.getpid(), signal.SIGKILL)


def _marker(service: DaemonService) -> Path:
    return service.state_dir / "mutation-pending.json"


def _unbooted(service: DaemonService) -> Path:
    """A marker without a boot identity, as a host that reports none leaves it; its owner here is still running."""
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getppid()})
    return _marker(service)


def _receipts(service: DaemonService) -> list[dict]:
    paths = sorted(service.state_dir.glob("abandoned-mutation-*.receipt.json"))
    return [json.loads(path.read_text()) for path in paths]


def _dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(timeout=process_hang())
    return child.pid


def test_reboot_recovers_a_marker_without_boot_identity_at_the_next_tick(service, host):
    marker = _unbooted(service)
    original = marker.read_bytes()
    assert service.tick().locked  # same boot: nothing proves the writer is gone
    assert marker.exists()
    host.reboot(marker)
    report = service.tick()
    assert not report.locked
    assert not marker.exists()
    (receipt,) = _receipts(service)
    assert receipt["evidence"] == "previous-boot"
    assert receipt["status"] == "archived"
    assert receipt["marker_form"] == "owner"
    assert receipt["recorded_boot"] is None
    assert receipt["current_boot"] == BOOT_AFTER
    archive = Path(receipt["archive"])
    assert archive.parent == service.state_dir
    assert archive.read_bytes() == original  # archived with its exact bytes, never deleted
    assert receipt["verified_generation"] == service._quiescence_installation.startup_fingerprint()


def test_update_guard_recovers_a_marker_from_an_earlier_boot_and_proceeds(service, host):
    with pytest.raises(RuntimeError), service.mutation_guard(lambda: True, lambda: "b" * 64):
        raise RuntimeError  # the update died before verifying anything: its marker stays
    recorded = parse_marker(_marker(service).read_bytes())
    assert recorded is not None
    assert (recorded.pid, recorded.boot) == (os.getpid(), BOOT_BEFORE)
    with pytest.raises(HeinzelError, match="requires recovery"), service.mutation_guard(lambda: True, lambda: "b" * 64):
        pytest.fail("the owner is this live process in this boot")
    host.boot = BOOT_AFTER
    host.started = None  # the recorded boot identity alone proves the earlier boot
    with service.mutation_guard(lambda: True, lambda: "b" * 64) as scope:
        scope.capture()
        scope.abort_unchanged()
    assert not _marker(service).exists()
    assert [receipt["evidence"] for receipt in _receipts(service)] == ["previous-boot"]


def test_restart_recovers_a_same_boot_marker_whose_process_exited(service):
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    result = service.restart()
    assert not result.restarted  # nothing installed; the point is that it no longer refuses
    assert not _marker(service).exists()
    assert [receipt["evidence"] for receipt in _receipts(service)] == ["owner-exited"]


@pytest.mark.parametrize("changed", [None, "request", "generation", "token", "token-only"])
def test_active_handover_survives_owner_killed_before_scope_commit(service, tmp_path, host, changed):
    service.install(timedelta(minutes=5), notifier=False)
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(service._kernel.settings.model_dump_json())
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import runpy, sys; from pathlib import Path; "
                "runpy.run_path(sys.argv[1])['_kill_after_active_scope_request'](Path(sys.argv[2]), Path(sys.argv[3]))"
            ),
            __file__,
            str(tmp_path),
            str(settings_file),
        ],
        check=False,
        timeout=scaled(20),
    )
    assert child.returncode == -signal.SIGKILL
    request_path = service.state_dir / "handover-request.json"
    request = service._read_state(request_path.name)
    assert "mutation_binding" in request
    marker = _marker(service)
    original_marker = marker.read_bytes()
    if changed == "request":
        service._write_state(request_path.name, request | {"request_id": "c" * 64})
    elif changed == "generation":
        tool = service._quiescence_installation
        (tool.prefix / "bin/hz").write_text("another verified generation")
        tool.record_startup_state(expected=tool.startup_fingerprint())
    elif changed in {"token", "token-only"}:
        stamp = marker.stat().st_mtime_ns
        data = json.loads(original_marker)
        replacement = data | {"token": "c" * 64} if changed == "token" else {"token": data["token"]}
        service._write_state(marker.name, replacement)
        os.utime(marker, ns=(stamp, stamp))
        if changed == "token-only":  # the form releases before 0.9.66 wrote: no longer a marker (ADR 0180)
            host.reboot(marker)
    request_bytes = request_path.read_bytes()

    receipt = service._recover_abandoned_mutation()

    assert request_path.read_bytes() == request_bytes
    if changed is not None:
        assert receipt is None
        assert marker.exists()
    else:
        assert receipt is not None
        evidence = json.loads(receipt.read_text())
        assert evidence["status"] == "archived"
        assert evidence["bound_handover_request"]["path"] == str(request_path)
        assert Path(evidence["archive"]).read_bytes() == original_marker
        assert not marker.exists()
        assert service.handover_observation(str(request["request_id"])) is None


def test_a_live_owner_in_the_same_boot_keeps_the_marker(service):
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        service._write_state("mutation-pending.json", {"token": TOKEN, "pid": child.pid, "boot": BOOT_BEFORE})
        assert service.tick().locked
        with pytest.raises(HeinzelError, match="requires recovery"):
            service.restart()
    finally:
        child.kill()
        child.wait(timeout=process_hang())
    assert _marker(service).exists()
    assert not _receipts(service)


@pytest.mark.parametrize(
    ("boot", "started"),
    [
        (None, None),  # nothing about the boot is known
        (BOOT_AFTER, 1),  # identities say earlier boot, the clock says this one: contradictory
    ],
)
def test_unknown_or_contradictory_boot_evidence_keeps_the_marker(service, host, boot, started):
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getpid(), "boot": BOOT_BEFORE})
    host.boot, host.started = boot, started
    assert service.tick().locked
    assert _marker(service).exists()


def test_a_held_lifecycle_lock_keeps_the_marker_even_after_reboot(service, host):
    marker = _unbooted(service)
    host.reboot(marker)
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        # A held lock is a change in progress, not a recovery: restart says so and changes nothing.
        with pytest.raises(HeinzelError, match="lifecycle is changing"):
            service.restart()
    assert marker.exists()


def test_an_older_handover_request_from_a_completed_handover_does_not_block(service, host):
    service._write_state("handover-request.json", {"request_id": "d" * 64})
    earlier = (service.state_dir / "handover-request.json").stat().st_mtime_ns - 1_000_000_000
    os.utime(service.state_dir / "handover-request.json", ns=(earlier, earlier))
    marker = _unbooted(service)
    host.reboot(marker)
    assert not service.tick().locked
    assert not marker.exists()


def test_a_marker_replaced_before_the_move_stays_and_no_error_escapes(service, host, monkeypatch):
    from heinzel.modules.system.daemon import _abandoned_mutation

    marker = _unbooted(service)
    host.reboot(marker)

    def changed(*_args, **_kwargs):
        msg = "The file changed immediately before the recovery move."
        raise HeinzelError(msg)

    monkeypatch.setattr(_abandoned_mutation, "rename_exclusive", changed)
    assert service.tick().locked
    assert marker.exists()
    assert [receipt["status"] for receipt in _receipts(service)] == ["archiving"]


def test_an_unverified_installation_keeps_the_marker(service, host):
    marker = _unbooted(service)
    host.reboot(marker)
    (service._quiescence_installation.prefix / "bin/hz").write_text("half-written by a dead uv")
    assert service.tick().locked
    assert marker.exists()
    assert not _receipts(service)


@pytest.mark.parametrize("gate", ["before-update", "standard-install", "handover-pending", "newer-request"])
def test_another_gate_from_the_attempt_keeps_the_marker(service, host, gate):
    marker = _unbooted(service)
    state = service.state_dir.parent
    if gate == "before-update":
        (state / "auto-update/before-update").mkdir(parents=True)
    elif gate == "standard-install":
        service._write_state("standard-install-pending.json", {"token": "c" * 64})
    elif gate == "handover-pending":
        service._write_state("handover-pending.json", {"request_id": "d" * 64})
    else:
        service._write_state("handover-request.json", {"request_id": "d" * 64})
        later = marker.stat().st_mtime_ns + 1_000_000
        os.utime(service.state_dir / "handover-request.json", ns=(later, later))
    host.reboot(marker)
    assert service.tick().locked
    assert marker.exists()


@pytest.mark.parametrize(
    "content",
    [
        b"uncertain",
        b'{"token": "' + b"a" * 64 + b'"}\n',  # not the indented form any version wrote
        (json.dumps({"token": TOKEN, "pid": 0}, indent=2) + "\n").encode(),
        (json.dumps({"token": TOKEN, "pid": 1, "boot": "not-a-uuid"}, indent=2) + "\n").encode(),
        (json.dumps({"token": TOKEN, "extra": 1}, indent=2) + "\n").encode(),
        (json.dumps({"token": TOKEN}, indent=2) + "\n").encode(),  # what releases before 0.9.66 wrote (ADR 0180)
    ],
)
def test_an_unrecognized_marker_is_never_recovered(service, host, content):
    marker = _marker(service)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_bytes(content)
    marker.chmod(0o600)
    host.reboot(marker)
    assert service.tick().locked
    assert marker.read_bytes() == content


def test_marker_forms_match_only_their_own_token():
    token_only = (json.dumps({"token": TOKEN}, indent=2) + "\n").encode()
    owner = (json.dumps({"token": TOKEN, "pid": 7, "boot": BOOT_BEFORE}, indent=2) + "\n").encode()
    assert not marker_token_matches(token_only, TOKEN)
    assert marker_token_matches(owner, TOKEN)
    assert not marker_token_matches(owner, "b" * 64)


def test_host_boot_reads_this_machine_without_a_subprocess(monkeypatch):
    def refuse(*_args, **_kwargs):
        pytest.fail("no process may start")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    identity, started = host_boot()
    if sys.platform in {"darwin", "linux"}:
        assert identity is not None
        assert uuid.UUID(identity)
        assert started is not None
        assert started < datetime.now(UTC).timestamp() * 1_000_000_000
        assert started > (datetime.now(UTC) - timedelta(days=3650)).timestamp() * 1_000_000_000


def test_linux_boot_evidence_handles_missing_or_invalid_kernel_identity(monkeypatch):
    values = {abandoned._LINUX_BOOT_ID: "invalid\n", abandoned._PROC_STAT: "cpu 1 2 3\nbtime 123\n"}
    monkeypatch.setattr(abandoned, "_read", values.__getitem__)
    assert abandoned.host_boot("linux") == (None, 123_000_000_000)
    values[abandoned._LINUX_BOOT_ID] = BOOT_BEFORE.upper() + "\n"
    values[abandoned._PROC_STAT] = "cpu 1 2 3\n"
    assert abandoned.host_boot("linux") == (BOOT_BEFORE, None)


def test_linux_boot_evidence_is_unknown_when_kernel_read_fails(monkeypatch):
    def unavailable(_path):
        raise OSError

    monkeypatch.setattr(abandoned, "_read", unavailable)
    assert abandoned.host_boot("linux") == (None, None)


def test_archiving_a_marker_logs_one_event_with_the_reason_and_receipt(service, host, caplog):
    marker = _unbooted(service)
    host.reboot(marker)
    service.tick()
    (event,) = [r for r in caplog.records if getattr(r, "event", "") == "daemon.mutation.archived"]
    (receipt,) = _receipts(service)
    assert event.reason == receipt["evidence"]
    assert event.receipt.endswith(".receipt.json")


class _FakeSysctl:
    """libSystem's sysctlbyname(3) for one host, so the Darwin path runs the same on every platform."""

    def __init__(self, values: dict[bytes, bytes | None], *, fail_read: bool = False) -> None:
        self.values, self.fail_read = values, fail_read

    def sysctlbyname(self, name, buffer, size, _new, _new_size):
        value = self.values.get(name)
        if value is None:
            return -1
        if buffer is None:
            size._obj.value = len(value)
            return 0
        if self.fail_read:
            return -1
        abandoned.ctypes.memmove(buffer, value, len(value))
        return 0


def _darwin(monkeypatch, library):
    monkeypatch.setattr(abandoned.ctypes, "CDLL", lambda *_args, **_kwargs: library)


def test_darwin_boot_evidence_reads_session_and_boot_time_through_sysctl(monkeypatch):
    timeval = abandoned._TIMEVAL.pack(1_700_000_000, 250_000)
    _darwin(
        monkeypatch,
        _FakeSysctl({b"kern.bootsessionuuid": BOOT_BEFORE.upper().encode() + b"\0", b"kern.boottime": timeval}),
    )
    assert abandoned.host_boot("darwin") == (BOOT_BEFORE, 1_700_000_000_250_000_000)


@pytest.mark.parametrize(
    ("values", "fail_read", "expected"),
    [
        ({}, False, (None, None)),
        ({b"kern.bootsessionuuid": b"", b"kern.boottime": b""}, False, (None, None)),
        ({b"kern.bootsessionuuid": b"not-a-boot\0", b"kern.boottime": b"\1"}, False, (None, None)),
        ({b"kern.boottime": abandoned._TIMEVAL.pack(0, 5)}, False, (None, None)),
        ({b"kern.bootsessionuuid": b"x" * 37, b"kern.boottime": abandoned._TIMEVAL.pack(9, 0)}, True, (None, None)),
        ({b"kern.bootsessionuuid": b"x" * (abandoned._LIMIT + 1)}, False, (None, None)),
    ],
)
def test_darwin_boot_evidence_is_unknown_when_sysctl_cannot_answer(monkeypatch, values, fail_read, expected):
    _darwin(monkeypatch, _FakeSysctl(values, fail_read=fail_read))
    assert abandoned.host_boot("darwin") == expected


def test_darwin_boot_evidence_is_unknown_when_the_library_cannot_load(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise OSError

    monkeypatch.setattr(abandoned.ctypes, "CDLL", unavailable)
    assert abandoned.host_boot("darwin") == (None, None)


def test_an_unknown_platform_has_no_boot_evidence():
    assert abandoned.host_boot("win32") == (None, None)


def test_a_process_of_another_user_counts_as_existing(monkeypatch):
    def denied(_pid, _signal):
        raise PermissionError

    monkeypatch.setattr(abandoned.os, "kill", denied)
    assert abandoned.process_exists(7)


def test_a_record_drops_an_unrecognized_boot_and_markers_need_a_valid_token():
    assert abandoned.mutation_record(TOKEN, 7, "not-a-boot") == {"token": TOKEN, "pid": 7}
    assert parse_marker((json.dumps({"token": "short", "pid": 7}, indent=2) + "\n").encode()) is None


def _rebuilt_outside_hz(service: DaemonService) -> Installation:
    """A dead update's marker beside a tool `uv tool` rebuilt by hand: no checkpoint can vouch for it."""
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    tool = service._quiescence_installation
    assert tool is not None
    (tool.prefix / "bin/hz").write_text("rebuilt by hand")
    (tool.prefix / ".heinzel-startup-state").unlink()
    return tool


def _reinstall(tool: Installation) -> None:
    (tool.prefix / "bin/hz").write_text("the verified standard app")
    tool.record_startup_state(expected=tool.startup_fingerprint())


def test_a_dead_owners_marker_beside_a_rebuilt_tool_is_retired_by_the_standard_install(service, tmp_path):
    tool = _rebuilt_outside_hz(service)
    marker = _marker(service)
    original = marker.read_bytes()
    assert service.tick().locked  # nothing vouches for the tool: the fence holds
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.restart()
    assert service.replaceable_mutation()
    with service.quiescence_guard(tmp_path / "bin"):
        assert marker.read_bytes() == original  # the fence stays while the install runs
        _reinstall(tool)
    assert not marker.exists()
    (receipt,) = _receipts(service)
    assert receipt["status"] == "archived"
    assert receipt["recovered_by"] == "standard-install"
    assert receipt["evidence"] == "owner-exited"
    assert receipt["verified_generation"] == tool.startup_fingerprint()
    assert Path(receipt["archive"]).read_bytes() == original
    assert not service.replaceable_mutation()
    assert not service.restart().restarted  # no daemon installed; the point is that it no longer refuses


def test_the_standard_install_learns_what_the_dead_change_added(service, tmp_path):
    tool = _rebuilt_outside_hz(service)
    record = service.state_dir / "mutation-constraints.json"
    record.write_text(json.dumps({"token": TOKEN, "constraints": ["entry"], "options": {}}))
    with service.quiescence_guard(tmp_path / "bin") as left:
        assert left == {"constraints": ["entry"], "options": {}}
        _reinstall(tool)
    assert not record.exists()


def test_the_reinstall_retires_a_handover_request_of_the_replaced_tool(service, tmp_path):
    tool = _rebuilt_outside_hz(service)
    service._write_state("handover-request.json", {"request_id": "d" * 64})
    request = service.state_dir / "handover-request.json"
    original = request.read_bytes()
    with service.quiescence_guard(tmp_path / "bin"):
        _reinstall(tool)
    assert not request.exists()
    (receipt,) = _receipts(service)
    assert Path(receipt["retired_handover_request"]["archive"]).read_bytes() == original


def test_a_failed_reinstall_keeps_the_marker_and_can_be_run_again(service, tmp_path):
    tool = _rebuilt_outside_hz(service)

    def fail() -> None:
        with service.quiescence_guard(tmp_path / "bin"):
            raise RuntimeError

    with pytest.raises(RuntimeError):
        fail()
    assert _marker(service).exists()
    assert not (service.state_dir / "standard-install-pending.json").exists()
    with service.quiescence_guard(tmp_path / "bin"):
        _reinstall(tool)
    assert not _marker(service).exists()


@pytest.mark.parametrize("outcome", ["unrecorded", "other-marker"])
def test_an_unverified_reinstall_keeps_the_marker(service, tmp_path, outcome):
    tool = _rebuilt_outside_hz(service)

    def install() -> None:
        with service.quiescence_guard(tmp_path / "bin"):
            if outcome == "other-marker":
                _reinstall(tool)
                service._write_state("mutation-pending.json", {"token": "c" * 64, "pid": os.getpid()})

    with pytest.raises(HeinzelError, match="marker was kept"):
        install()
    assert _marker(service).exists()
    assert not _receipts(service) or _receipts(service)[0]["status"] == "archiving"


@pytest.mark.parametrize("plugin", [True, False])
@pytest.mark.parametrize("tool_is", ["there", "gone"])
def test_the_standard_install_retires_the_copy_of_a_dead_update_with_its_marker(service, tmp_path, tool_is, plugin):
    """When uv was killed while hz was out of the tool, the installer is the only way left, and it refused.

    `gone`: the person ran `uv tool uninstall heinzel` first, as the installer says of the rest of a tool.
    """
    tool = _rebuilt_outside_hz(service)
    folder = service.state_dir.parent / "auto-update"
    for name in ("before-update", "before-update.retired", "after-update", ".rollback"):
        (folder / name / "lib").mkdir(parents=True)
    if plugin:
        (folder / "plugin-change").write_text("recorded")
    if tool_is == "gone":
        shutil.rmtree(tool.prefix)
        (tmp_path / "bin/hz").unlink()
        assert service.orphaned_mutation() is not None  # what `uvx heinzel` asks first
    assert not service.replaceable_mutation()  # while hz runs, its background service settles the copy

    def fail() -> None:
        with service.quiescence_guard(tmp_path / "bin"):
            raise RuntimeError

    with pytest.raises(RuntimeError):
        fail()
    assert _marker(service).exists()
    assert (folder / "before-update").is_dir()  # an install that failed took nothing away
    with service.quiescence_guard(tmp_path / "bin"):
        record_tool(tool.prefix, tmp_path / "bin")
    assert not _marker(service).exists()
    assert not list(folder.iterdir())
    assert not service.restart().restarted  # no daemon installed; the point is that nothing refuses any more


@pytest.mark.parametrize("gate", ["live-owner", "legacy", "linked-copy", "standard-install", "handover-pending"])
def test_the_standard_install_refuses_a_marker_it_may_not_retire(service, tmp_path, gate):
    _rebuilt_outside_hz(service)
    child = None
    if gate == "live-owner":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        service._write_state("mutation-pending.json", {"token": TOKEN, "pid": child.pid, "boot": BOOT_BEFORE})
    elif gate == "legacy":
        service._write_state("mutation-pending.json", {"token": TOKEN})
    elif gate == "linked-copy":  # hz never makes one
        (service.state_dir.parent / "auto-update").mkdir(parents=True)
        (service.state_dir.parent / "auto-update/before-update").symlink_to(tmp_path)
    elif gate == "standard-install":
        service._write_state("standard-install-pending.json", {"token": "c" * 64})
    else:
        service._write_state("handover-pending.json", {"request_id": "d" * 64})
    try:
        assert not service.replaceable_mutation()
        with pytest.raises(HeinzelError, match="requires recovery"), service.quiescence_guard(tmp_path / "bin"):
            pytest.fail("service admitted")
    finally:
        if child is not None:
            child.kill()
            child.wait(timeout=process_hang())
    assert _marker(service).exists()
    assert not _receipts(service)


def test_the_standard_install_first_recovers_a_marker_the_tool_vouches_for(service, tmp_path):
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    assert not service.replaceable_mutation()
    tool = service._quiescence_installation
    with service.quiescence_guard(tmp_path / "bin"):
        assert not _marker(service).exists()
        _reinstall(tool)
    assert [receipt["evidence"] for receipt in _receipts(service)] == ["owner-exited"]


UNCERTAIN = "The daemon manager request is uncertain; inspect its actual state before retrying."


def _age(service: DaemonService, by: timedelta) -> None:
    """Make the marker `by` older than the service's clock, as hours of a live server after a failed update do."""
    stamp = round((service._clock() - by).timestamp() * 1_000_000_000)
    os.utime(_marker(service), ns=(stamp, stamp))


def _live_owner() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])


def _apply_failing_uncertain(service: DaemonService) -> None:
    tool = service._quiescence_installation
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        scope.capture()
        (tool.prefix / "bin/hz").write_text("the verified installed generation")
        generation = tool.startup_fingerprint()
        tool.record_startup_state(expected=generation)
        scope.verified_complete(generation)
        raise HeinzelError(UNCERTAIN)  # the handover's manager request failed after the tool was verified


def test_an_update_that_failed_uncertain_in_a_live_server_no_longer_fences_the_next(service):
    tool = service._quiescence_installation
    with pytest.raises(HeinzelError, match="uncertain"):
        _apply_failing_uncertain(service)
    owner = parse_marker(_marker(service).read_bytes())
    assert owner is not None
    assert owner.pid == os.getpid()  # this process lives on, as the web server did
    with pytest.raises(HeinzelError, match="requires recovery"), service.mutation_guard(lambda: True, lambda: "b" * 64):
        pytest.fail("a scope that just failed may still be finishing")
    _age(service, abandoned.SCOPE_RELEASED_AFTER)
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        scope.capture()
        scope.abort_unchanged()
    assert not _marker(service).exists()
    (receipt,) = _receipts(service)
    assert (receipt["evidence"], receipt["status"]) == ("scope-released", "archived")
    assert receipt["recorded_pid"] == os.getpid()


def test_doctor_says_until_when_a_change_that_just_failed_holds_the_rest(service, monkeypatch):
    """The web server lives on after its update failed: for half an hour nobody can tell that apart from a change."""
    monkeypatch.setattr(abandoned, "process_started_ns", lambda pid: None)
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getppid(), "boot": BOOT_BEFORE})
    _age(service, timedelta(minutes=10))
    finding = service.gate_finding()
    until = service._clock() + abandoned.SCOPE_RELEASED_AFTER - timedelta(minutes=10)
    assert finding is not None
    assert (finding.apply, finding.automatic, finding.person) == (None, False, None)
    assert f"from {until.astimezone():%H:%M} on" in finding.goes_on
    _age(service, abandoned.SCOPE_RELEASED_AFTER)  # now the repair may archive it, so it is a repair again
    finding = service.gate_finding()
    assert finding is not None
    assert (finding.goes_on, finding.automatic) == ("", True)


def test_a_change_nothing_is_known_about_never_goes_on_by_itself(service, host):
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getppid(), "boot": BOOT_BEFORE})
    _age(service, timedelta(minutes=10))
    host.boot, host.started = None, None
    finding = service.gate_finding()
    assert finding is not None
    assert finding.goes_on == ""


def test_a_live_owner_whose_scope_ended_long_ago_is_archived_by_another_process(service, monkeypatch):
    # The service's clock is a fixed day in the past, so the child's real start says nothing about the marker.
    monkeypatch.setattr(abandoned, "process_started_ns", lambda pid: None)
    child = _live_owner()
    try:
        service._write_state("mutation-pending.json", {"token": TOKEN, "pid": child.pid, "boot": BOOT_BEFORE})
        _age(service, abandoned.SCOPE_RELEASED_AFTER - timedelta(seconds=1))
        assert service._recover_abandoned_mutation() is None  # younger than the bound: kept
        assert _marker(service).exists()
        _age(service, abandoned.SCOPE_RELEASED_AFTER + timedelta(hours=10))
        receipt = service._recover_abandoned_mutation()  # the background repair's path
        assert child.poll() is None
    finally:
        child.kill()
        child.wait(timeout=process_hang())
    assert receipt is not None
    assert json.loads(receipt.read_text())["evidence"] == "scope-released"
    assert not _marker(service).exists()


def test_a_live_owner_holding_the_lifecycle_lock_keeps_even_an_old_marker(service):
    child = _live_owner()
    try:
        service._write_state("mutation-pending.json", {"token": TOKEN, "pid": child.pid, "boot": BOOT_BEFORE})
        _age(service, timedelta(days=1))
        with lock(service.state_dir / "lifecycle.lock") as acquired:
            assert acquired  # a mutation scope holds this for its whole life
            assert service._recover_abandoned_mutation() is None
            assert service.tick().locked
    finally:
        child.kill()
        child.wait(timeout=process_hang())
    assert _marker(service).exists()
    assert not _receipts(service)


@pytest.mark.parametrize(("boot", "started"), [(None, None), (BOOT_AFTER, 1)])
def test_an_old_marker_with_unknown_or_contradictory_boot_evidence_stays(service, host, boot, started):
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getpid(), "boot": BOOT_BEFORE})
    _age(service, timedelta(days=1))
    host.boot, host.started = boot, started
    assert service.tick().locked
    assert _marker(service).exists()


def test_scope_released_needs_the_lock_holders_clock():
    marker = abandoned.RecoveryFile(path=Path("/nonexistent"), content=b"", identity=(0, 0))
    owner = abandoned.MutationOwner(TOKEN, os.getpid(), BOOT_BEFORE)
    later = abandoned.SCOPE_RELEASED_AFTER // timedelta(microseconds=1) * 1000
    assert abandoned.owner_ended(owner, marker, abandoned.Evidence(BOOT_BEFORE, None)) is None
    assert abandoned.owner_ended(owner, marker, abandoned.Evidence(BOOT_BEFORE, None, lifecycle_held_at_ns=later)) == (
        "scope-released"
    )
    reboot = abandoned.Evidence(BOOT_AFTER, None, lifecycle_held_at_ns=later)
    assert abandoned.owner_ended(owner, marker, reboot) == "previous-boot"


def _plugin_install_interrupted(service: DaemonService) -> Installation:
    """A plugin install died mid-change: its marker stays beside a tool that differs from its record.

    An older handover request of a finished handover lies beside it, the boot is the same and the owner is gone.
    """
    service._write_state("handover-request.json", {"request_id": "d" * 64})
    earlier = (service.state_dir / "handover-request.json").stat().st_mtime_ns - 60_000_000_000
    os.utime(service.state_dir / "handover-request.json", ns=(earlier, earlier))
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    tool = service._quiescence_installation
    assert tool is not None
    (tool.prefix / "lib").mkdir(exist_ok=True)
    (tool.prefix / "lib/plugin.py").write_text("the plugin the interrupted install left")
    assert (tool.prefix / ".heinzel-startup-state").exists()
    assert not tool.startup_state_matches()
    return tool


def _orphan_proof(service, monkeypatch, tmp_path, *, proven: bool):
    """The doctor's gates step for `service`, with a tool proof that holds (or not) against a stand-in release."""
    from heinzel.modules.system import _startup_adoption
    from heinzel.modules.system._repair import OrphanProof
    from heinzel.services.install._startup_adoption import AdoptionRefusedError, StartupTrust

    def prove(self, trust, *, expected, gate):
        assert gate() is None  # only the dead owner's marker is tolerated
        if not proven:
            msg = "lib/plugin.py is in no package's file list"
            raise AdoptionRefusedError(msg)
        return {"core": "1.2.3"}

    monkeypatch.setattr(Installation, "prove_startup_state", prove)
    monkeypatch.setattr(Installation, "installed_core_version", lambda self: "1.2.3")
    monkeypatch.setattr(Installation, "core_pin", lambda self: None)
    monkeypatch.setattr(_startup_adoption, "_lookup", lambda *args: StartupTrust(core=object()))  # type: ignore[arg-type]
    state = service.state_dir.parent
    tool = service._quiescence_installation
    return OrphanProof(
        lambda: service, lambda tolerated: _startup_adoption.adopt_locked(tool, state, tmp_path / "data", tolerated)
    )


def _walk_gates(service, orphan):
    from heinzel.kernel import ScriptedPrompter
    from heinzel.modules.system.doctor._repair_walk import Walk

    def gates():
        return orphan.finding(None) if service.replaceable_mutation() else service.gate_finding()

    return Walk(ScriptedPrompter(), dry_run=False, guided=False, automatic=True).check("daemon gates", gates)


def test_doctor_fix_proves_the_tool_beside_a_dead_owners_marker_then_archives_it(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    marker = _marker(service)
    original = marker.read_bytes()
    with pytest.raises(HeinzelError, match="requires recovery"):
        service.restart()  # the deadlock: update and restart refuse, pointing to the doctor
    assert service.replaceable_mutation()
    step = _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=True))
    assert step.outcome == "fixed", step
    assert tool.startup_state_matches()  # the proven tool is recorded again
    assert not marker.exists()
    (receipt,) = _receipts(service)
    assert receipt["status"] == "archived"
    assert receipt["evidence"] == "owner-exited"
    assert Path(receipt["archive"]).read_bytes() == original  # evidence is archived, never deleted
    assert list(service.state_dir.glob("adopted-startup-state-*.json"))
    assert not service.restart().restarted  # nothing installed; the point is that it no longer refuses


def test_doctor_fix_records_the_proof_over_the_tools_own_unfinished_marker(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    (tool.prefix / ".heinzel-startup-pending").write_text("")
    (tool.prefix / ".heinzel-startup-pending").chmod(0o600)
    step = _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=True))
    assert step.outcome == "fixed", step
    assert tool.startup_state_matches()
    assert not (tool.prefix / ".heinzel-startup-pending").exists()
    assert not _marker(service).exists()


def test_a_tool_that_is_not_proven_keeps_the_marker_and_names_the_reinstall(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    marker = _marker(service)
    original = marker.read_bytes()
    step = _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=False))
    assert step.outcome == "needs-you"
    assert "hz-install" in step.detail
    assert "lib/plugin.py" in step.found
    assert marker.read_bytes() == original
    assert not tool.startup_state_matches()
    assert not _receipts(service)


def test_a_live_owner_blocks_the_proof_and_keeps_the_marker(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        service._write_state("mutation-pending.json", {"token": TOKEN, "pid": child.pid, "boot": BOOT_BEFORE})
        original = _marker(service).read_bytes()
        assert not service.replaceable_mutation()
        orphan = _orphan_proof(service, monkeypatch, tmp_path, proven=True)
        with pytest.raises(HeinzelError, match="nothing proves its owner ended"):
            service.recover_mutation_by_proof(lambda tolerated: pytest.fail("the tool is never proven"))
        step = _walk_gates(service, orphan)
    finally:
        child.kill()
        child.wait(timeout=process_hang())
    assert step.outcome == "failed"
    assert _marker(service).read_bytes() == original
    assert not tool.startup_state_matches()
    assert not _receipts(service)


def test_a_held_lifecycle_lock_keeps_the_marker_from_the_proof(service):
    _plugin_install_interrupted(service)
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        with pytest.raises(HeinzelError, match="holds the daemon's lifecycle"):
            service.recover_mutation_by_proof(lambda tolerated: pytest.fail("never proven under a held lock"))
    assert _marker(service).exists()


def test_a_reused_owner_pid_is_an_ended_owner_and_an_older_process_is_not():
    owner = abandoned.MutationOwner(TOKEN, 4242, BOOT_BEFORE)
    marker = SimpleNamespace(modified_ns=10_000_000_000)
    later = marker.modified_ns + abandoned.PID_REUSE_MARGIN_NS

    def evidence(started):
        return abandoned.Evidence(BOOT_BEFORE, 1, exists=lambda pid: True, started_ns=lambda pid: started)

    assert abandoned.owner_ended(owner, marker, evidence(later)) == "owner-pid-reused"
    assert abandoned.owner_ended(owner, marker, evidence(later - 1)) is None  # a clock set back may explain it: kept
    assert abandoned.owner_ended(owner, marker, evidence(marker.modified_ns + 1_000_000_000)) is None  # a second later
    assert abandoned.owner_ended(owner, marker, evidence(9_000_000_000)) is None  # may be the writer: kept
    assert abandoned.owner_ended(owner, marker, evidence(None)) is None  # unknown start: kept


def test_the_start_of_a_process_is_read_and_a_missing_one_is_unknown():
    assert abs(abandoned.process_started_ns(os.getpid()) - time.time_ns()) < 86_400 * 10**9 * 365
    assert abandoned.process_started_ns(_dead_pid()) is None


def _newer_request(service: DaemonService, request: dict) -> Path:
    """A handover request written after the marker (the Mini's was older), as the ended change's scope writes it."""
    path = service.state_dir / "handover-request.json"
    service._write_state("handover-request.json", request)
    later = _marker(service).stat().st_mtime_ns + 5_000_000_000
    os.utime(path, ns=(later, later))
    return path


def test_the_ended_changes_own_newer_request_is_archived_with_the_marker(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    request = _newer_request(service, {"request_id": "e" * 64, "boot": BOOT_BEFORE, "mutation_binding": "f" * 64})
    original = request.read_bytes()
    step = _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=True))
    assert step.outcome == "fixed", step
    assert tool.startup_state_matches()
    assert not _marker(service).exists()
    assert not request.exists()
    (receipt,) = _receipts(service)
    assert receipt["recovered_by"] == "doctor-proof"
    assert receipt["status"] == "archived"
    assert Path(receipt["retired_handover_request"]["archive"]).read_bytes() == original


def test_a_newer_request_of_unknown_origin_records_nothing_and_keeps_the_reinstall(service, monkeypatch, tmp_path):
    tool = _plugin_install_interrupted(service)
    _newer_request(service, {"request_id": "e" * 64, "boot": BOOT_BEFORE})  # not bound to any change
    orphan = _orphan_proof(service, monkeypatch, tmp_path, proven=True)
    monkeypatch.setattr(Installation, "prove_startup_state", lambda *args, **kwargs: pytest.fail("never proven"))
    step = _walk_gates(service, orphan)
    assert step.outcome == "needs-you"
    assert "hz-install" in step.detail
    assert "not the request the ended change wrote" in step.found
    assert not tool.startup_state_matches()  # nothing was recorded
    assert _marker(service).exists()
    assert not _receipts(service)


def test_a_proof_whose_archive_did_not_follow_is_finished_by_the_next_repair(service, tmp_path):
    tool = _plugin_install_interrupted(service)
    request = _newer_request(service, {"request_id": "e" * 64, "boot": BOOT_BEFORE, "mutation_binding": "f" * 64})
    tool.record_startup_state(expected=tool.startup_fingerprint())  # the proof recorded it, then the process died
    assert not service.replaceable_mutation()
    finding = service.gate_finding()
    assert finding is not None
    assert finding.apply is not None
    assert finding.apply() == "archived mutation-pending.json with its receipt"
    assert not _marker(service).exists()
    assert not request.exists()
    assert service.gate_finding() is None


def test_another_gate_still_refuses_a_proof_that_tolerates_the_marker(service, monkeypatch, tmp_path):
    from heinzel.modules.system import _startup_adoption

    tool = _plugin_install_interrupted(service)
    _orphan_proof(service, monkeypatch, tmp_path, proven=True)
    monkeypatch.setattr(Installation, "prove_startup_state", lambda *args, **kwargs: pytest.fail("never proven"))
    service._write_state("standard-install-pending.json", {"token": TOKEN})
    tolerated = frozenset({_marker(service), tool.prefix / ".heinzel-startup-pending"})
    result = _startup_adoption.adopt(tool, service.state_dir.parent, tmp_path / "data", tolerated=tolerated)
    assert not result.adopted
    assert "standard-install-pending.json" in result.reason
    assert not tool.startup_state_matches()


def test_a_proof_while_another_change_holds_the_tool_records_nothing(service, monkeypatch, tmp_path):
    from heinzel.kernel import MaintenanceLocks
    from heinzel.modules.system import _startup_adoption

    tool = _plugin_install_interrupted(service)
    _orphan_proof(service, monkeypatch, tmp_path, proven=True)
    state = service.state_dir.parent
    with MaintenanceLocks((state / "ui/lifecycle.lock",)):
        result = _startup_adoption.adopt_locked(tool, state, tmp_path / "data", frozenset({_marker(service)}))
    assert not result.adopted
    assert "another installation change holds the tool" in result.reason
    assert not tool.startup_state_matches()


def _completed_request(service, monkeypatch):
    service.install(timedelta(minutes=5), notifier=False)
    request = {
        "request_id": "d" * 64,
        "unit_signature": service._handover_signature(),
        "boot": BOOT_BEFORE,
        "birth_ticks": 1,
        "birth_hz": 0,
        "birth_ns_dev": 0,
        "birth_ns_ino": 0,
    }
    service._write_state("handover-request.json", request)
    monkeypatch.setattr(service, "_service_manager_pid", os.getpid)
    fingerprint = service._continuity_fingerprint()
    service._commit_handover_marker(request, request["request_id"], fingerprint, [], service._clock())
    recorded = service._read_state("install.json")
    service._write_state("heartbeat.json", {"last_tick": service._clock().isoformat(), "version": recorded["version"]})
    assert service._handover_marker_valid(recorded)
    return service.state_dir / "handover-request.json", fingerprint


def test_doctor_archives_completed_request_of_old_tool_and_restart_succeeds(service, monkeypatch, tmp_path):
    request, generation = _completed_request(service, monkeypatch)
    original = request.read_bytes()
    tool = service._quiescence_installation
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    (tool.prefix / "bin/hz").write_text("the interrupted update left a new tool")
    assert not tool.startup_state_matches()
    step = _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=True))
    assert step.outcome == "fixed", step
    assert tool.startup_state_matches()
    assert service.restart().restarted
    (receipt,) = _receipts(service)
    retired = receipt["retired_handover_request"]
    assert retired["fingerprint"] == generation != receipt["verified_generation"]
    assert Path(retired["archive"]).read_bytes() == original
    assert not request.exists()


@pytest.mark.parametrize("changed", ["same-tool", "unit", "heartbeat", "observation", "wrong-id", "unverified"])
def test_uncertain_or_current_completed_request_stays(service, monkeypatch, tmp_path, changed):
    request, _ = _completed_request(service, monkeypatch)
    tool = service._quiescence_installation
    if changed == "unit":
        service._unit_paths()[0].write_text("other unit")
    elif changed == "heartbeat":
        service._write_state("heartbeat.json", {})
    elif changed == "observation":
        (service.state_dir / "handover-observation.json").chmod(0o644)
    elif changed == "wrong-id":
        service._write_state(request.name, service._read_state(request.name) | {"request_id": "e" * 64})
    original = request.read_bytes()
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    if changed != "same-tool":
        (tool.prefix / "bin/hz").write_text("the interrupted update left a new tool")
    _walk_gates(service, _orphan_proof(service, monkeypatch, tmp_path, proven=changed != "unverified"))
    assert request.read_bytes() == original
    assert _marker(service).exists() is (changed == "unverified")


def test_completed_handover_is_rechecked_after_writing_the_recovery_receipt(service, monkeypatch):
    request, _ = _completed_request(service, monkeypatch)
    original = request.read_bytes()
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    tool = service._quiescence_installation
    (tool.prefix / "bin/hz").write_text("a recorded replacement tool")
    tool.record_startup_state(expected=tool.startup_fingerprint())
    write = abandoned._write_receipt

    def change(receipt, facts, status):
        write(receipt, facts, status)
        service._write_state("heartbeat.json", {})

    monkeypatch.setattr(abandoned, "_write_receipt", change)
    assert service._recover_abandoned_mutation() is None
    assert _marker(service).exists()
    assert request.read_bytes() == original
    assert _receipts(service)[0]["status"] == "archiving"


@pytest.mark.parametrize("archive_state", ["intact", "changed", "missing"])
def test_retry_after_moving_completed_request_preserves_its_evidence(service, monkeypatch, archive_state):
    request, generation = _completed_request(service, monkeypatch)
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    tool = service._quiescence_installation
    (tool.prefix / "bin/hz").write_text("a recorded replacement tool")
    tool.record_startup_state(expected=tool.startup_fingerprint())
    rename = abandoned.rename_exclusive

    def interrupt(source, destination, *, expected_source):
        if source == _marker(service):
            msg = "Interrupted after moving the completed request"
            raise OSError(msg)
        rename(source, destination, expected_source=expected_source)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(abandoned, "rename_exclusive", interrupt)
        assert service._recover_abandoned_mutation() is None
    assert _marker(service).exists()
    assert not request.exists()
    [receipt] = _receipts(service)
    retired = receipt["retired_handover_request"]
    assert retired["fingerprint"] == generation
    archive = Path(retired["archive"])
    if archive_state == "changed":
        archive.write_bytes(b"other request")
    elif archive_state == "missing":
        archive.unlink()
    if archive_state != "intact":
        assert service._recover_abandoned_mutation() is None
        assert _marker(service).exists()
        assert _receipts(service) == [receipt]
    else:
        assert service._recover_abandoned_mutation() is not None
        assert not _marker(service).exists()
        assert _receipts(service) == [receipt | {"status": "archived"}]


# The daemon and the web server finish it by themselves ----------------------------------------------------------------


def test_only_a_change_that_provably_runs_no_more_is_left(service, monkeypatch):
    monkeypatch.setattr(abandoned, "process_started_ns", lambda pid: None)
    assert not service.change_left()  # no change at all
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": _dead_pid(), "boot": BOOT_BEFORE})
    assert service.change_left()
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        assert not service.change_left()  # somebody is at it
    service._write_state("mutation-pending.json", {"token": TOKEN, "pid": os.getppid(), "boot": BOOT_BEFORE})
    _age(service, abandoned.SCOPE_RELEASED_AFTER - timedelta(seconds=1))
    assert not service.change_left()  # its process lives
    _age(service, abandoned.SCOPE_RELEASED_AFTER)
    assert service.change_left()  # and holds nothing any more, as after a failed update in a running web server
    _marker(service).write_text("{}")
    assert not service.change_left()  # not ours


@pytest.mark.parametrize("proven", [True, False])
def test_what_the_doctor_would_do_is_done_without_being_asked(service, monkeypatch, tmp_path, proven):
    from heinzel.kernel._lifecycle_repair import LifecycleRepair
    from heinzel.modules.system import _repair

    calls = []
    orphan = _orphan_proof(service, monkeypatch, tmp_path, proven=proven)

    def gates():
        return orphan.finding(None) if service.replaceable_mutation() else service.gate_finding()

    def never():
        pytest.fail("no service is restarted from here")

    looks = {_repair.GATES: gates, _repair.CONTINUITY: lambda: None, _repair.DAEMON: never, _repair.WEB: never}
    checks = tuple(looks.items())
    repair = LifecycleRepair(checks, left=service.change_left)
    monkeypatch.setattr(_repair, "lifecycle_repair", lambda _kernel: repair)
    assert _repair.finish_left(None, lambda: calls.append("put back")) is None  # nothing is left
    assert calls == []
    tool = _plugin_install_interrupted(service)
    assert _repair.finish_left(None, lambda: calls.append("put back")) is proven
    assert calls == ["put back"]  # a copy goes first: what is proven is what then lies there
    assert _marker(service).exists() is not proven
    assert tool.startup_state_matches() is proven
