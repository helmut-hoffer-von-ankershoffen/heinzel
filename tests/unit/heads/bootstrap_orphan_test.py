"""`uvx heinzel@latest` finishes a change whose process died half way instead of asking for an uninstall.

Air, 13 Dec: a plugin change was killed after uv rewrote the tool; its marker stayed and the tool no longer matched
its verified record. The bare installer refused ("an older composition will not be reapplied") and suggested
`uv tool uninstall heinzel`, so the guided repair dead-ended. The standard install is that state's recovery.
"""

import json
import os
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.heads import bootstrap, install
from heinzel.heads._tool_install import ToolTarget
from heinzel.modules.system.daemon import _abandoned_mutation as abandoned
from tests.fixtures.daemon_manager import record_tool

pytestmark = pytest.mark.unit

BOOT_BEFORE = "11111111-1111-4111-8111-111111111111"
BOOT_AFTER = "22222222-2222-4222-8222-222222222222"


def _marker(state, *, boot=BOOT_BEFORE, pid=86803):
    daemon = state / "daemon"
    daemon.mkdir(parents=True)
    path = daemon / "mutation-pending.json"
    path.write_text(json.dumps(abandoned.mutation_record("a" * 64, pid, boot), indent=2) + "\n")
    path.chmod(0o600)  # the daemon writes its state private; recovery trusts nothing else
    return path


@pytest.fixture
def tool(tmp_path):
    binary = tmp_path / "bin"
    binary.mkdir()
    return record_tool(tmp_path / "tool-store/heinzel", binary)


def test_a_marker_from_an_earlier_boot_is_an_orphaned_change(tmp_path, tool, monkeypatch):
    state = tmp_path / "state"
    _marker(state)
    monkeypatch.setattr(abandoned, "host_boot", lambda: (BOOT_AFTER, None))
    assert bootstrap._orphaned_change(tool, state)


def test_a_marker_of_this_boot_whose_owner_may_run_is_not(tmp_path, tool, monkeypatch):
    state = tmp_path / "state"
    _marker(state, boot=BOOT_AFTER, pid=os.getpid())  # this boot, and its process runs
    monkeypatch.setattr(abandoned, "host_boot", lambda: (BOOT_AFTER, None))
    assert not bootstrap._orphaned_change(tool, state)


def test_a_rollback_copy_beside_the_marker_keeps_the_refusal(tmp_path, tool, monkeypatch):
    state = tmp_path / "state"
    _marker(state)
    (state / "auto-update/before-update").mkdir(parents=True)
    monkeypatch.setattr(abandoned, "host_boot", lambda: (BOOT_AFTER, None))
    assert not bootstrap._orphaned_change(tool, state)


def test_no_marker_is_no_orphaned_change(tmp_path, tool):
    assert not bootstrap._orphaned_change(tool, tmp_path / "state")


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
