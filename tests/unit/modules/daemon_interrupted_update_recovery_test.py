"""Observe an interrupted 0.9.54 tool without writing to it or starting its code."""

import hashlib
import json
import os

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._abandoned_mutation import Evidence
from heinzel.modules.system.daemon._interrupted_update_recovery import InterruptedUpdateRecovery
from heinzel.modules.system.daemon._runtime import lock
from tests.fixtures.daemon_manager import record_tool

pytestmark = pytest.mark.unit

BOOT = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def interruption(tmp_path, settings, make_kernel, monkeypatch):
    root = tmp_path.resolve()
    binary = root / "bin"
    binary.mkdir()
    prefix = root / "tools/heinzel"
    installation = record_tool(prefix, binary)
    package = prefix / "lib/python3.14/site-packages/heinzel-0.9.54.dist-info/METADATA"
    package.parent.mkdir(parents=True)
    package.write_text("Metadata-Version: 2.1\nName: heinzel\nVersion: 0.9.54\n")
    interpreter = root / "fixture-python"
    interpreter.write_text("This interpreter must never execute.")
    interpreter.chmod(0o700)
    (prefix / "bin/python").symlink_to(interpreter)
    monkeypatch.setattr(installation, "hz", lambda *_args: pytest.fail("installed code was started"))
    service = DaemonService(
        make_kernel(),
        settings,
        DaemonSettings(unit_dir=root / "units"),
        platform="darwin",
        uid=os.getuid,
        quiescence_installation=installation,
    )
    service._write_state("mutation-pending.json", {"token": "f" * 64, "pid": 42, "boot": BOOT})
    recovery = InterruptedUpdateRecovery(service, lambda: Evidence(BOOT, 1, exists=lambda _pid: False))
    return recovery, service, installation


def test_assessment_binds_the_exact_marker_and_versions_without_changing_disk(interruption):
    recovery, service, installation = interruption
    marker = service.state_dir / "mutation-pending.json"
    paths = (marker, installation.prefix / ".heinzel-startup-state", installation.prefix / "uv-receipt.toml")
    before = [path.read_bytes() for path in paths]
    first = recovery.plan()
    assert first == recovery.plan()
    assert first["status"] == "assessment-only"
    assert first["facts"]["marker"]["sha256"] == hashlib.sha256(before[0]).hexdigest()
    assert first["facts"]["packages"] == [{"name": "heinzel", "version": "0.9.54", "source_kind": "index"}]
    assert first["facts"]["owner_exit"] == "owner-exited"
    assert "f" * 64 not in json.dumps(first)
    assert [path.read_bytes() for path in paths] == before
    assert sorted(path.name for path in service.state_dir.iterdir()) == [marker.name]


def test_assessment_refuses_a_live_owner(interruption):
    _, service, _ = interruption
    recovery = InterruptedUpdateRecovery(service, lambda: Evidence(BOOT, 1, exists=lambda _pid: True))
    with pytest.raises(HeinzelError, match="cannot be verified"):
        recovery.plan()


def test_assessment_refuses_when_ordinary_recovery_can_verify_the_checkpoint(interruption):
    recovery, _, installation = interruption
    installation.record_startup_state(expected=installation.startup_fingerprint())
    with pytest.raises(HeinzelError, match="cannot be verified"):
        recovery.plan()


def test_assessment_refuses_another_writer_or_snapshot(interruption):
    recovery, service, _ = interruption
    with lock(service.state_dir / "lifecycle.lock") as acquired:
        assert acquired
        with pytest.raises(HeinzelError, match="cannot be verified"):
            recovery.plan()
    (service.state_dir.parent / "auto-update/before-update").mkdir(parents=True)
    with pytest.raises(HeinzelError, match="cannot be verified"):
        recovery.plan()
