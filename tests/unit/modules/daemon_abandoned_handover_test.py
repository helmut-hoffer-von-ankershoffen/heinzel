"""A handover commit token whose daemon is provably gone is archived with a receipt; any doubt keeps it pending."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._abandoned_handover import parse_commit_token
from heinzel.modules.system.daemon._runtime import lock
from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.fixtures.daemon_manager import record_tool

pytestmark = pytest.mark.unit

COMMIT = {
    "request_id": "d" * 64,
    "old_unit_signature": "a" * 64,
    "new_unit_signature": "b" * 64,
    "version": "0.9.80",
}


@pytest.fixture
def runner(tmp_path) -> Runner:
    binary = tmp_path / "bin"
    binary.mkdir(exist_ok=True)
    return Runner(binary)


@pytest.fixture
def service(make_kernel, settings, tmp_path, runner) -> DaemonService:
    installation = record_tool(tmp_path / "tool-store/heinzel", runner.bin_dir)
    built = DaemonService(
        make_kernel(),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        runner=runner,
        platform="darwin",
        uid=lambda: 501,
        clock=lambda: datetime(2026, 12, 14, 8, 27, tzinfo=UTC),
        which=lambda name: f"/bin/{name}",
        desktop_session=lambda: "Aqua",
        birth_fence=lambda: None,
        process_birth=lambda: None,
        quiescence_installation=installation,
        quiescence_probe=runner.probe,
        linux_manager_identity=lambda: (1, 2, 3),
        continuity_fingerprint=installation.startup_fingerprint,
        host_boot_evidence=lambda: (None, None),
    )
    runner.attach(built)
    built.install(timedelta(minutes=5), notifier=False)
    return built


def _token(service: DaemonService) -> Path:
    return service.state_dir / "handover-pending.json"


def _abandon(service: DaemonService, runner: Runner, record: dict | None = None) -> Path:
    """What the Pro holds: a first tick wrote the commit token, a check failed, the daemon was never loaded again."""
    request = service.state_dir / "handover-request.json"
    if request.exists():
        request.unlink()
    service._write_state("handover-pending.json", record or COMMIT)
    install = service.state_dir / "install.json"
    earlier = _token(service).stat().st_mtime_ns - 1_000_000_000
    os.utime(install, ns=(earlier, earlier))
    runner.registered, runner.active = False, False  # `launchctl list` shows only the web job
    return _token(service)


def _receipts(service: DaemonService) -> list[dict]:
    paths = sorted(service.state_dir.glob("abandoned-handover-*.receipt.json"))
    return [json.loads(path.read_text()) for path in paths]


def _guard_refuses(service: DaemonService) -> None:
    tool = service._quiescence_installation
    assert tool is not None
    with (
        pytest.raises(HeinzelError, match="requires recovery"),
        service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity),
    ):
        pytest.fail("the token must fence the update")


def test_the_automatic_update_archives_an_abandoned_token_and_proceeds(service, runner):
    token = _abandon(service, runner)
    original = token.read_bytes()
    tool = service._quiescence_installation
    assert tool is not None
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        scope.capture()
        scope.abort_unchanged()
    assert not token.exists()
    (receipt,) = _receipts(service)
    assert receipt["status"] == "archived"
    assert receipt["action"] == "archive-abandoned-handover"
    assert receipt["evidence"] == "daemon-not-loaded"
    assert receipt["token_form"] == "commit"
    archive = Path(receipt["archive"])
    assert archive.parent == service.state_dir
    assert archive.read_bytes() == original  # archived with its exact bytes, never deleted
    assert not service._handover_pending()


def test_restart_and_the_doctor_archive_it_too(service, runner):
    _abandon(service, runner)
    assert service.restart().restarted
    assert [receipt["status"] for receipt in _receipts(service)] == ["archived"]
    _abandon(service, runner, COMMIT | {"request_id": "e" * 64})
    finding = service.gate_finding()
    assert finding is not None
    assert finding.apply is not None
    assert finding.apply() == "archived handover-pending.json with its receipt"
    assert len(_receipts(service)) == 2


def test_a_loaded_daemon_keeps_its_token(service, runner):
    token = _abandon(service, runner)
    runner.registered = None  # launchd has the job: the unit files are there, so print answers it
    _guard_refuses(service)
    assert token.exists()
    assert not _receipts(service)


def test_a_manager_that_cannot_be_inspected_keeps_the_token(service, runner):
    token = _abandon(service, runner)
    runner.codes["print"] = 5
    runner.codes["list"] = 1  # neither answer proves the job is absent
    _guard_refuses(service)
    assert token.exists()
    assert not _receipts(service)


def test_a_handover_request_keeps_the_token(service, runner):
    token = _abandon(service, runner)
    service._write_state("handover-request.json", {"request_id": "d" * 64})
    _guard_refuses(service)
    assert token.exists()


def test_an_install_marker_written_after_the_token_keeps_it(service, runner):
    token = _abandon(service, runner)
    later = token.stat().st_mtime_ns + 1_000_000
    os.utime(service.state_dir / "install.json", ns=(later, later))  # the commit wrote it: the outcome is unknown
    _guard_refuses(service)
    assert token.exists()


def test_an_install_marker_of_the_same_moment_keeps_it(service, runner):
    token = _abandon(service, runner)
    same = token.stat().st_mtime_ns
    os.utime(service.state_dir / "install.json", ns=(same, same))
    _guard_refuses(service)
    assert token.exists()


def test_a_missing_install_marker_keeps_it(service, runner):
    token = _abandon(service, runner)
    (service.state_dir / "install.json").unlink()
    _guard_refuses(service)
    assert token.exists()


@pytest.mark.parametrize("gate", ["standard-install", "before-update", "after-update"])
def test_another_gate_keeps_the_token(service, runner, gate):
    token = _abandon(service, runner)
    state = service.state_dir.parent
    if gate == "standard-install":
        service._write_state("standard-install-pending.json", {"token": "c" * 64})
    else:
        (state / f"auto-update/{gate}").mkdir(parents=True)
    _guard_refuses(service)
    assert token.exists()
    assert not _receipts(service)


def test_a_held_lifecycle_lock_keeps_the_token(service, runner):
    token = _abandon(service, runner)
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        assert service._recover_abandoned_handover() is None
    assert token.exists()


def test_a_held_tick_lock_keeps_the_token(service, runner):
    token = _abandon(service, runner)
    with lock(service.state_dir / "tick.lock") as acquired:
        assert acquired
        assert service._recover_abandoned_handover() is None
    assert token.exists()


def test_a_token_replaced_before_the_move_stays_and_no_error_escapes(service, runner, monkeypatch):
    from heinzel.modules.system.daemon import _abandoned_handover

    token = _abandon(service, runner)

    def changed(*_args, **_kwargs):
        msg = "The file changed immediately before the recovery move."
        raise HeinzelError(msg)

    monkeypatch.setattr(_abandoned_handover, "rename_exclusive", changed)
    assert service._recover_abandoned_handover() is None
    assert token.exists()
    assert [receipt["status"] for receipt in _receipts(service)] == ["archiving"]


def test_a_request_that_appears_after_the_receipt_keeps_the_token(service, runner, monkeypatch):
    from heinzel.modules.system.daemon import _abandoned_handover

    token = _abandon(service, runner)
    written = _abandoned_handover._write_receipt

    def receipt_then_request(*args, **kwargs):
        written(*args, **kwargs)
        service._write_state("handover-request.json", {"request_id": "f" * 64})

    monkeypatch.setattr(_abandoned_handover, "_write_receipt", receipt_then_request)
    assert service._recover_abandoned_handover() is None
    assert token.exists()


@pytest.mark.parametrize(
    "content",
    [
        (json.dumps({"token": "a" * 64}, indent=2) + "\n").encode(),  # an install's or removal's token
        json.dumps(COMMIT).encode(),  # not the indented form
        (json.dumps(COMMIT | {"extra": "x"}, indent=2) + "\n").encode(),
        (json.dumps(COMMIT | {"request_id": "not-hex"}, indent=2) + "\n").encode(),
        (json.dumps(COMMIT | {"version": 1}, indent=2) + "\n").encode(),
        (json.dumps({key: value for key, value in COMMIT.items() if key != "version"}, indent=2) + "\n").encode(),
        b"uncertain",
    ],
)
def test_an_unrecognized_token_is_never_archived(service, runner, content):
    token = _abandon(service, runner)
    token.write_bytes(content)
    later = token.stat().st_mtime_ns + 1_000_000_000
    os.utime(token, ns=(later, later))
    _guard_refuses(service)
    assert token.read_bytes() == content


def test_the_commit_form_is_exactly_what_a_tick_writes():
    assert parse_commit_token((json.dumps(COMMIT, indent=2) + "\n").encode()) == COMMIT
    assert parse_commit_token((json.dumps(COMMIT | {"version": ""}, indent=2) + "\n").encode()) is None
    assert parse_commit_token((json.dumps(COMMIT | {"version": "v" * 513}, indent=2) + "\n").encode()) is None
    assert parse_commit_token((json.dumps([COMMIT], indent=2) + "\n").encode()) is None


@pytest.mark.parametrize("doubt", ["request", "gate", "newer-install"])
def test_the_manager_is_asked_only_once_the_files_prove_the_token_never_committed(service, runner, doubt):
    token = _abandon(service, runner)
    if doubt == "request":
        service._write_state("handover-request.json", {"request_id": "d" * 64})
    elif doubt == "gate":
        service._write_state("standard-install-pending.json", {"token": "c" * 64})
    else:
        later = token.stat().st_mtime_ns + 1_000_000
        os.utime(service.state_dir / "install.json", ns=(later, later))
    runner.commands.clear()
    assert service._recover_abandoned_handover() is None
    assert not [command for command in runner.commands if "launchctl" in command[0]]
    assert token.exists()
