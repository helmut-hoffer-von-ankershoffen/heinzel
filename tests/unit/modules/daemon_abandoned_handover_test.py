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
        json.dumps({"token": "a" * 64}).encode(),  # a writer's token, not the indented form
        (json.dumps({"token": "A" * 64}, indent=2) + "\n").encode(),
        (json.dumps({"token": "a" * 63}, indent=2) + "\n").encode(),
        (json.dumps({"token": "a" * 64, "pid": 1}, indent=2) + "\n").encode(),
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


WRITER = {"token": "c" * 64}


def test_the_pros_writer_token_is_archived_and_the_daemon_restarts(service, runner):
    """The Pro: an install, restart or uninstall wrote `{"token"}`, stopped, and left the job unloaded."""
    token = _abandon(service, runner, WRITER)
    original = token.read_bytes()
    tool = service._quiescence_installation
    assert tool is not None
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        scope.capture()
        scope.abort_unchanged()
    assert not token.exists()
    (receipt,) = _receipts(service)
    assert (receipt["status"], receipt["token_form"], receipt["unit_files"]) == (
        "archived",
        "writer",
        "match-install-record",
    )
    assert Path(receipt["archive"]).read_bytes() == original
    assert service.restart().restarted  # what `hz system doctor fix` then does for a daemon that is not loaded


def test_a_writer_token_beside_a_loaded_daemon_is_kept(service, runner):
    token = _abandon(service, runner, WRITER)
    runner.registered = None
    _guard_refuses(service)
    assert token.exists()


@pytest.mark.parametrize("change", ["unit-bytes", "unit-missing", "interval", "mode", "executable"])
def test_a_writer_token_beside_units_install_json_does_not_describe_is_kept(service, runner, change):
    if change == "interval":
        service.install(timedelta(minutes=5), notifier=False, mode="tick")  # a resident unit has no interval
    token = _abandon(service, runner, WRITER)
    unit = service._unit_paths()[0]
    install = service.state_dir / "install.json"
    stamp = install.stat().st_mtime_ns
    if change == "unit-bytes":
        unit.write_text(unit.read_text().replace("<plist", "<plist "))  # a half-replaced definition
    elif change == "unit-missing":
        unit.unlink()
    else:
        recorded = json.loads(install.read_text())
        recorded |= {
            "interval": {"interval_minutes": 7},
            "mode": {"mode": "other"},
            "executable": {"executable": "/x/hz"},
        }[change]
        install.write_text(json.dumps(recorded, indent=2) + "\n")
    os.utime(install, ns=(stamp, stamp))
    _guard_refuses(service)
    assert token.exists()
    assert not _receipts(service)


def test_a_writer_token_with_a_newer_install_marker_is_archived_too(service, runner):
    """A refused install puts the previous install.json back after the token: its age proves nothing either way."""
    token = _abandon(service, runner, WRITER)
    later = token.stat().st_mtime_ns + 1_000_000
    os.utime(service.state_dir / "install.json", ns=(later, later))
    assert service._recover_abandoned_handover() is not None
    assert not token.exists()


def test_a_real_refused_restart_leaves_a_token_that_is_then_archived(service, runner):
    """No back-dating: the restart writes the token, its load and its recovery are refused, the job stays unloaded."""
    runner.codes["bootstrap"] = 5
    with pytest.raises(HeinzelError):
        service.restart()
    token = _token(service)
    assert json.loads(token.read_text()).keys() == {"token"}  # the writer form, retained as uncertain
    assert (service.state_dir / "install.json").stat().st_mtime_ns >= token.stat().st_mtime_ns
    assert service._daemon_not_loaded()
    _update_proceeds(service)
    assert not token.exists()
    (receipt,) = _receipts(service)
    assert (receipt["status"], receipt["token_form"]) == ("archived", "writer")
    del runner.codes["bootstrap"]
    assert service.restart().restarted  # `hz system doctor fix` then loads it the ordinary way


def _update_proceeds(service: DaemonService) -> None:
    tool = service._quiescence_installation
    assert tool is not None
    with service.mutation_guard(tool.repaired_startup_state_matches, tool.rollback_identity) as scope:
        scope.capture()
        scope.abort_unchanged()


def test_a_writer_token_with_a_handover_request_is_kept(service, runner):
    token = _abandon(service, runner, WRITER)
    service._write_state("handover-request.json", {"request_id": "d" * 64})
    _guard_refuses(service)
    assert token.exists()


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


@pytest.mark.parametrize("change", [None, "unit-bytes", "unit-missing", "mode", "executable", "interval-type"])
def test_units_match_the_record_only_byte_for_byte(service, change):
    unit = service._unit_paths()[0]
    install = service.state_dir / "install.json"
    recorded = json.loads(install.read_text())
    if change == "unit-bytes":
        unit.write_text(unit.read_text() + " ")
    elif change == "unit-missing":
        unit.unlink()
    elif change is not None:
        recorded |= {"mode": {"mode": "tick"}, "executable": {"executable": "/x/hz"}, "interval-type": {}}[change]
        if change == "interval-type":
            recorded["interval_minutes"] = "5"
        install.write_text(json.dumps(recorded, indent=2) + "\n")
    assert service._units_match_record() is (change is None)


def test_a_tick_record_without_a_known_mode_does_not_match(service):
    service.install(timedelta(minutes=5), notifier=False, mode="tick")
    assert service._units_match_record()
    install = service.state_dir / "install.json"
    recorded = json.loads(install.read_text())
    del recorded["mode"]
    install.write_text(json.dumps(recorded, indent=2) + "\n")
    assert not service._units_match_record()


@pytest.mark.parametrize("units_match", [False, True])
def test_a_writer_token_needs_units_that_match_the_record(service, runner, units_match):
    from heinzel.modules.system.daemon._abandoned_handover import recover_abandoned_handover

    token = _abandon(service, runner, WRITER)
    receipt = recover_abandoned_handover(
        service.state_dir.parent,
        service._quiescence_installation,
        lambda: True,
        lambda: units_match,
        service._clock,
    )
    assert (receipt is not None, token.exists()) == (units_match, not units_match)


def test_a_commit_token_does_not_ask_about_units(service, runner):
    from heinzel.modules.system.daemon._abandoned_handover import recover_abandoned_handover

    _abandon(service, runner)

    def asked() -> bool:
        pytest.fail("the commit form never changes unit files")

    state = service.state_dir.parent
    assert recover_abandoned_handover(state, service._quiescence_installation, lambda: True, asked, service._clock)


def _rewrite_install(service: DaemonService, content: str) -> None:
    """Change install.json's bytes but keep its older mtime, as a clock that stepped back would."""
    install = service.state_dir / "install.json"
    stamp = install.stat().st_mtime_ns
    install.write_text(content)
    os.utime(install, ns=(stamp, stamp))


def test_a_commit_that_wrote_its_marker_keeps_the_token_whatever_the_clock_says(service, runner):
    token = _abandon(service, runner)
    recorded = json.loads((service.state_dir / "install.json").read_text())
    _rewrite_install(service, json.dumps(recorded | {"handover_id": COMMIT["request_id"]}, indent=2) + "\n")
    assert (service.state_dir / "install.json").stat().st_mtime_ns < token.stat().st_mtime_ns
    _guard_refuses(service)
    assert token.exists()
    assert not _receipts(service)


def test_a_marker_of_another_handover_does_not_keep_the_token(service, runner):
    token = _abandon(service, runner)
    recorded = json.loads((service.state_dir / "install.json").read_text())
    _rewrite_install(service, json.dumps(recorded | {"handover_id": "e" * 64}, indent=2) + "\n")
    assert service._recover_abandoned_handover() is not None
    assert not token.exists()


@pytest.mark.parametrize("record", [COMMIT, WRITER])
@pytest.mark.parametrize("content", ["{not json", "[]\n"])
def test_an_unreadable_install_marker_keeps_either_token(service, runner, record, content):
    token = _abandon(service, runner, record)
    _rewrite_install(service, content)
    from heinzel.modules.system.daemon._abandoned_handover import recover_abandoned_handover

    # The manager and the units say yes: only the record's content decides.
    state, tool = service.state_dir.parent, service._quiescence_installation
    assert recover_abandoned_handover(state, tool, lambda: True, lambda: True, service._clock) is None
    assert token.exists()


@pytest.mark.parametrize(
    ("registered", "active", "not_loaded"),
    [(False, False, True), (True, False, False), (False, True, False), (True, True, False)],
)
def test_not_loaded_needs_neither_a_registration_nor_an_active_job(
    service, monkeypatch, registered, active, not_loaded
):
    from heinzel.modules.system.daemon._ownership import ManagerState

    state = ManagerState(registered=registered, active=active, enabled=False)
    monkeypatch.setattr(type(service), "owned_manager_state", lambda _self, _binary, **_kw: state)
    assert service._daemon_not_loaded() is not_loaded
