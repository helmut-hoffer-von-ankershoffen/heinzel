"""Standard app lifecycle admission and recovery on an isolated tool."""

import json
import os
import subprocess
import sys

import pytest

from heinzel import HeinzelError, Kernel, Settings
from heinzel.heads import install
from heinzel.kernel import Installation, ProcessOutcome
from heinzel.modules.system.daemon import _installation_lifecycle
from heinzel.modules.system.daemon._models import DaemonSettings
from heinzel.modules.system.daemon._service import DaemonService
from tests.unit.heads.standard_install_lifecycle_test import _owned_candidate

pytestmark = pytest.mark.integration


@pytest.fixture
def standard(tmp_path, monkeypatch):
    target, wheel, digest, _site = _owned_candidate(tmp_path)
    prepared = tmp_path / "prepared-prefix"
    assert target.prefix.resolve().is_relative_to(tmp_path.resolve())
    shim = target.binary / "hz"
    assert shim.is_symlink()
    assert shim.readlink() == target.prefix / "bin/hz"
    shim.unlink()
    target.prefix.rename(prepared)
    settings = Settings(data_dir=tmp_path / "data", state_dir=tmp_path / "state", log_dir=tmp_path / "logs")
    (settings.data_dir / "app-artifacts").mkdir(parents=True)
    artifact = install.Artifact(name="heinzel", version="1.0", filename=wheel.name, sha256=digest, url="fixture")
    profile = install.AppProfile(format=2, core_version="1.0", sdk=1, artifacts=[artifact])
    events = []
    marker = settings.state_dir / "daemon/standard-install-pending.json"

    def probe(command):
        events.append(command[-1])
        output = {"managername": "Aqua\n", "manageruid": f"{os.getuid()}\n", "list": "PID Status Label\n"}
        return ProcessOutcome(0, output[command[-1]], "")

    class BoundKernel:
        def bind(self, kind, selected):
            assert kind is Installation
            self.selected = selected

        def provides(self, _kind):
            return True

        def resolve(self, _kind):
            self.service = DaemonService(
                Kernel(settings),
                settings,
                DaemonSettings(unit_dir=tmp_path / "units"),
                platform="darwin",
                quiescence_probe=probe,
                host_boot_evidence=lambda: ("11111111-1111-4111-8111-111111111111", None),
                continuity_fingerprint=self.selected.startup_fingerprint,
                quiescence_installation=self.selected,
                runner=lambda *_args: pytest.fail("must not call service manager"),
            )
            return _installation_lifecycle(self.service)

    bound = BoundKernel()

    def run(_command, _target, _expected, _wheels, installation, _preserved):
        assert (settings.state_dir / "daemon/standard-install-pending.json").exists()
        prepared.rename(target.prefix)
        assert not shim.exists()
        assert not shim.is_symlink()
        shim.symlink_to(target.prefix / "bin/hz")
        events.append("uv-fixture")
        return installation.startup_fingerprint()

    monkeypatch.setattr(install, "uv_executable", lambda: "fake-uv")
    monkeypatch.setattr(install, "resolve_target", lambda _uv: target)
    monkeypatch.setattr(install, "boot", lambda _settings: bound)
    monkeypatch.setattr(install, "run_tool", run)
    monkeypatch.delenv("UV_PYTHON_PREFERENCE", raising=False)
    monkeypatch.delenv("UV_NO_MANAGED_PYTHON", raising=False)

    def invoke():
        return install._managed_install(profile, [artifact], [wheel], settings, set())

    return invoke, target, bound, events, marker


@pytest.mark.parametrize("system_only", ["1", "t", "y", "T", "Y"])
def test_fresh_system_only_refusal_precedes_pending_and_allows_retry(standard, monkeypatch, system_only):
    invoke, target, bound, events, marker = standard
    monkeypatch.setenv("UV_NO_MANAGED_PYTHON", system_only)
    with pytest.raises(HeinzelError, match="Remove the system-only Python environment setting"):
        invoke()
    assert events == []
    assert not marker.exists()
    assert not target.prefix.exists()
    monkeypatch.delenv("UV_NO_MANAGED_PYTHON")
    assert invoke() == 0
    assert events.count("uv-fixture") == 1
    assert bound.selected.startup_state_matches()
    assert not marker.exists()


def test_retry_verifies_replaced_tool_once_writer_group_ended(standard, monkeypatch):
    invoke, target, bound, events, marker = standard
    change = install.run_tool

    def stop_after_uv(*args):
        change(*args)
        msg = "stopped after uv replaced the tool"
        raise InterruptedError(msg)

    with subprocess.Popen(
        [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, start_new_session=True
    ) as writer:
        with monkeypatch.context() as patch:
            patch.setattr(os, "getpgrp", lambda: writer.pid)
            patch.setattr(install, "run_tool", stop_after_uv)
            with pytest.raises(InterruptedError, match="stopped after uv"):
                invoke()
        interrupted_record = marker.read_bytes()
        with pytest.raises(HeinzelError):
            invoke()
        assert marker.read_bytes() == interrupted_record
        writer.communicate()

    # A rollback copy or a replaced bin directory still prevents admission after the writer exits.
    rollback = marker.parent.parent / "auto-update/before-update"
    rollback.mkdir(parents=True)
    with pytest.raises(HeinzelError, match="requires recovery"):
        invoke()
    assert marker.read_bytes() == interrupted_record
    rollback.rmdir()
    saved_bin = target.binary.with_name("saved-bin")
    target.binary.rename(saved_bin)
    target.binary.mkdir()
    with pytest.raises(HeinzelError, match="requires recovery"):
        invoke()
    assert marker.read_bytes() == interrupted_record
    target.binary.rmdir()
    saved_bin.rename(target.binary)

    def retry(_command, selected, _expected, _wheels, installation, _preserved):
        assert selected == target
        assert marker.read_bytes() != interrupted_record
        events.append("retry")
        return installation.startup_fingerprint()

    monkeypatch.setattr(install, "run_tool", retry)
    assert invoke() == 0
    assert events.count("retry") == 1
    assert bound.selected.startup_state_matches()
    assert not marker.exists()


def test_retry_preserves_token_only_uninstall_or_legacy_record(standard):
    invoke, target, _bound, events, marker = standard
    marker.parent.mkdir(parents=True, exist_ok=True)
    original = json.dumps({"token": "b" * 64}, indent=2) + "\n"
    marker.write_text(original)
    marker.chmod(0o600)
    with pytest.raises(HeinzelError, match="requires inspection"):
        invoke()
    assert marker.read_text() == original
    assert "uv-fixture" not in events
    assert not target.prefix.exists()
