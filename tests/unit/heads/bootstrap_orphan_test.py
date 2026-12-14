"""`uvx heinzel@latest` finishes a change whose process died half way instead of asking for an uninstall.

Air, 13 Dec: a plugin change was killed after uv rewrote the tool; its marker stayed and the tool no longer matched
its verified record. The bare installer refused ("an older composition will not be reapplied") and suggested
`uv tool uninstall heinzel`, so the guided repair dead-ended. The standard install is that state's recovery.
"""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.heads import bootstrap, install
from heinzel.heads._tool_install import ToolTarget
from heinzel.kernel import DaemonInstallationLifecycle, Installation, boot
from heinzel.modules.system.daemon import _abandoned_mutation as abandoned
from heinzel.modules.system.daemon import _service as daemon_service
from tests.fixtures.daemon_manager import record_tool

pytestmark = pytest.mark.unit

BOOT_BEFORE = "11111111-1111-4111-8111-111111111111"
BOOT_AFTER = "22222222-2222-4222-8222-222222222222"


def _marker(state, *, boot=BOOT_BEFORE, pid=86803):
    daemon = state / "daemon"
    daemon.mkdir(parents=True, exist_ok=True)
    path = daemon / "mutation-pending.json"
    path.write_text(json.dumps(abandoned.mutation_record("a" * 64, pid, boot), indent=2) + "\n")
    path.chmod(0o600)  # the daemon writes its state private; recovery trusts nothing else
    return path


@pytest.fixture
def tool(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    return record_tool(tmp_path / "tool-store/heinzel", binary)


@pytest.fixture
def after_reboot(monkeypatch):
    monkeypatch.setattr(daemon_service, "host_boot", lambda *_args: (BOOT_AFTER, None))


def test_a_marker_from_an_earlier_boot_is_an_orphaned_change(settings, tool, after_reboot):
    _marker(settings.state_dir)
    assert bootstrap._orphaned_change(tool, settings)


def _ended_pid():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


def test_a_marker_of_this_boot_whose_owner_may_run_is_not(settings, tool, after_reboot):
    # Another live process, not this one: the rule sets the asking process aside before it looks for the owner.
    _marker(settings.state_dir, boot=BOOT_AFTER, pid=os.getppid())
    assert not bootstrap._orphaned_change(tool, settings)


def test_a_marker_of_this_boot_whose_owner_ended_is_an_orphaned_change(settings, tool, after_reboot):
    _marker(settings.state_dir, boot=BOOT_AFTER, pid=_ended_pid())
    assert bootstrap._orphaned_change(tool, settings)


def test_a_boot_identity_the_marker_time_contradicts_proves_nothing(settings, tool, monkeypatch):
    monkeypatch.setattr(daemon_service, "host_boot", lambda *_args: (BOOT_AFTER, 1))  # booted long before the marker
    _marker(settings.state_dir)
    assert not bootstrap._orphaned_change(tool, settings)


@pytest.mark.parametrize("gate", ["handover-pending.json", "standard-install-pending.json"])
def test_another_gate_beside_the_marker_keeps_the_refusal(settings, tool, after_reboot, gate):
    """Pro, 14 Dec: a failed daemon uninstall left `handover-pending.json`; that is not this recovery's to retire."""
    _marker(settings.state_dir)
    other = settings.state_dir / "daemon" / gate
    other.write_text(json.dumps({"token": "b" * 64}, indent=2) + "\n")
    other.chmod(0o600)
    assert not bootstrap._orphaned_change(tool, settings)


def test_a_marker_a_live_owner_took_after_the_check_is_refused_by_the_install_and_kept(
    settings, tool, after_reboot, tmp_path
):
    """The bare installer only reads; the standard install decides again under the lifecycle lock."""
    _marker(settings.state_dir)
    assert bootstrap._orphaned_change(tool, settings)
    path = settings.state_dir / "daemon/mutation-pending.json"
    path.unlink()
    live = _marker(settings.state_dir, boot=BOOT_AFTER, pid=os.getppid()).read_bytes()  # a new change began
    kernel = boot(settings.model_copy(update={"plugins_enabled": False}))
    kernel.bind(Installation, tool)
    entered = []
    with (
        pytest.raises(HeinzelError, match="changing or requires recovery"),
        kernel.resolve(DaemonInstallationLifecycle).quiescent(tmp_path / "bin"),
    ):
        entered.append(True)
    assert entered == []
    assert path.read_bytes() == live
    assert not list(path.parent.glob("abandoned-mutation-*"))


def test_a_rollback_copy_beside_the_marker_keeps_the_refusal(settings, tool, after_reboot):
    _marker(settings.state_dir)
    (settings.state_dir / "auto-update/before-update").mkdir(parents=True)
    assert not bootstrap._orphaned_change(tool, settings)


def test_no_marker_is_no_orphaned_change(settings, tool):
    assert not bootstrap._orphaned_change(tool, settings)


@pytest.fixture
def interrupted(monkeypatch, tmp_path):
    """`installed_app` refuses once for the orphaned change, then finds the reinstalled, verified app."""
    executable = tmp_path / "tools/heinzel/bin/hz"
    answers = [bootstrap.OrphanedChangeError(tmp_path / "tools/heinzel")]

    def installed_app():
        if answers:
            raise answers.pop(0)
        return executable

    monkeypatch.delenv("HZ_APP_PROFILE", raising=False)
    monkeypatch.setattr(bootstrap, "installed_app", installed_app)
    monkeypatch.setattr(install, "uv_executable", lambda: "/trusted/uv")
    monkeypatch.setattr(bootstrap, "resolve_target", lambda _uv: ToolTarget(tmp_path / "tools", tmp_path / "bin"))
    monkeypatch.setattr(bootstrap.Installation, "installed_core_version", lambda _self: "0.9.87", raising=False)
    monkeypatch.setattr(install, "existing_requirements", lambda _prefix: [])
    monkeypatch.setattr(install, "retained_plugin_conflicts", lambda *_args: [])
    return executable


def test_the_bare_installer_reinstalls_over_an_orphaned_change(monkeypatch, interrupted, capsys):
    calls = []
    monkeypatch.setattr(install, "latest_profile", lambda: SimpleNamespace(core_version="0.9.88"))
    monkeypatch.setattr(install, "main", lambda args, **kwargs: calls.append((args, kwargs)) or 0)
    assert bootstrap._ensure_app(interactive=False) == interrupted
    assert calls == [([], {"newer_profile": None})]
    assert "interrupted" in capsys.readouterr().err


def test_the_same_version_is_reinstalled_too(monkeypatch, interrupted):
    calls = []
    monkeypatch.setattr(install, "latest_profile", lambda: SimpleNamespace(core_version="0.9.87"))
    monkeypatch.setattr(install, "main", lambda args, **kwargs: calls.append(args) or 0)
    assert bootstrap._ensure_app(interactive=False) == interrupted
    assert calls == [[]]


def test_an_older_latest_never_downgrades(monkeypatch, interrupted):
    monkeypatch.setattr(install, "latest_profile", lambda: SimpleNamespace(core_version="0.9.86"))
    monkeypatch.setattr(install, "main", lambda *_args, **_kwargs: pytest.fail("Must not downgrade"))
    with pytest.raises(HeinzelError, match="older than the installed Core"):
        bootstrap._ensure_app(interactive=False)


def test_a_newer_or_selected_plugin_is_never_replaced_without_being_asked(monkeypatch, interrupted, tmp_path):
    """The reinstall takes every plugin of the profile at the profile's version; the update that keeps them defers."""
    latest = SimpleNamespace(core_version="0.9.88")
    seen = []

    def conflicts(profile, installation, requirements):
        seen.append((profile, installation.prefix, requirements))
        return ["heinzel-example", "heinzel-other"]

    monkeypatch.setattr(install, "latest_profile", lambda: latest)
    monkeypatch.setattr(install, "existing_requirements", lambda prefix: [f"heinzel-example==9 from {prefix.name}"])
    monkeypatch.setattr(install, "retained_plugin_conflicts", conflicts)
    monkeypatch.setattr(install, "main", lambda *_args, **_kwargs: pytest.fail("Must not replace kept plugins"))
    with pytest.raises(HeinzelError, match=r"heinzel-example, heinzel-other.*Nothing was changed.*hz-install"):
        bootstrap._ensure_app(interactive=False)
    assert seen == [(latest, tmp_path / "tools/heinzel", ["heinzel-example==9 from heinzel"])]


def test_an_explicit_profile_selector_is_not_applied_over_it(monkeypatch, interrupted):
    monkeypatch.setenv("HZ_APP_PROFILE", "https://example.com/old.json")
    monkeypatch.setattr(install, "main", lambda *_args, **_kwargs: pytest.fail("Must not apply a selected profile"))
    with pytest.raises(HeinzelError, match="without HZ_APP_PROFILE"):
        bootstrap._ensure_app(interactive=False)


def test_a_failed_reinstall_exits_with_its_status(monkeypatch, interrupted):
    monkeypatch.setattr(install, "latest_profile", lambda: SimpleNamespace(core_version="0.9.88"))
    monkeypatch.setattr(install, "main", lambda *_args, **_kwargs: 1)
    with pytest.raises(SystemExit) as result:
        bootstrap._ensure_app(interactive=False)
    assert result.value.code == 1
