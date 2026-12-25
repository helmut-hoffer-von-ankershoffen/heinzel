"""Every message that asks to install again names a command that fits this computer's channel and data (ADR 0114)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.heads import _tool_install, bootstrap, install
from heinzel.modules.system import _repair
from heinzel.modules.system.daemon import _lifecycle_repair, _quiescence
from heinzel.modules.system.lifecycle import _installation_check
from heinzel.services.install import _tool_links

pytestmark = pytest.mark.unit

CANDIDATE = "9.9.9rc3"
"""Newer than any hz that runs this test, so the kept data decides."""
EXACT = (
    f"uvx --from heinzel=={CANDIDATE} hz-install --profile https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download/"
    f"app-v{CANDIDATE}/standard.json"
)


def removal_route(tmp_path, _monkeypatch):
    installation = SimpleNamespace(startup_state_matches=lambda: True, installed_core_version=lambda: CANDIDATE)
    target = _tool_install.ToolTarget(tmp_path / "tools", tmp_path / "bin")
    return _tool_install._removal_route(target, "/fixture/uv", installation, "darwin")


def orphaned_change(tmp_path, monkeypatch):
    monkeypatch.delenv("HZ_APP_PROFILE", raising=False)
    monkeypatch.setattr(install, "uv_executable", lambda: "/fixture/uv")
    target = _tool_install.ToolTarget(tmp_path / "tools", tmp_path / "bin")
    monkeypatch.setattr(bootstrap, "resolve_target", lambda _uv: target)
    monkeypatch.setattr(bootstrap.Installation, "installed_core_version", lambda _self: CANDIDATE)
    monkeypatch.setattr(install, "channel_profile", lambda _settings: SimpleNamespace(core_version=CANDIDATE))
    monkeypatch.setattr(install, "existing_requirements", lambda _prefix: [])
    monkeypatch.setattr(install, "retained_plugin_conflicts", lambda *_args: ["heinzel-example"])
    with pytest.raises(HeinzelError) as refusal:
        bootstrap._finish_orphaned_change()
    return str(refusal.value)


def guided_reinstall(_tmp_path, _monkeypatch):
    return " ".join(f"`{command}`" for command in _repair.reinstall_commands("darwin", None))


def missing_record(tmp_path, _monkeypatch):
    installation = SimpleNamespace(prefix=tmp_path, is_tool=True, startup_state_matches=lambda: False)
    return _repair.Continuity(installation).finding().action


def standard_gate(tmp_path, _monkeypatch):
    class Daemon(_lifecycle_repair.LifecycleRepair):
        state_dir = tmp_path

        def lifecycle_busy(self):
            return False

        def _open_gates(self):
            return [tmp_path / "standard-install-pending.json"]

    return Daemon().gate_finding().action


def interrupted_standard(tmp_path, monkeypatch):
    monkeypatch.setattr(_quiescence, "interrupted_standard", lambda *_args: None)
    (tmp_path / _quiescence.STANDARD).write_text("{}")

    def unreadable():
        msg = "half installed"
        raise HeinzelError(msg)

    daemon = SimpleNamespace(
        state_dir=tmp_path,
        _quiescence_installation=SimpleNamespace(installed_core_version=unreadable),
        _orphan_evidence=lambda: None,
        _handover_settled=lambda: False,
    )
    owner = next(kind for kind in vars(_quiescence).values() if hasattr(kind, "_interrupted_standard"))
    with pytest.raises(HeinzelError) as refusal:
        owner._interrupted_standard(daemon, Path("/fixture/bin"))
    return str(refusal.value)


MESSAGES = [removal_route, orphaned_change, guided_reinstall, missing_record, standard_gate, interrupted_standard]


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    """Data a release candidate wrote; the returned function chooses the channel."""
    folders = {name: tmp_path / name.lower() for name in ("CONFIG_HOME", "DATA_DIR", "STATE_DIR")}
    for name, folder in folders.items():
        folder.mkdir()
        monkeypatch.setenv(f"HZ_{name}", str(folder))
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    (folders["DATA_DIR"] / "standard-app.json").write_text(json.dumps({"core_version": CANDIDATE}))
    work = tmp_path / "work"
    work.mkdir()

    def choose(channel):
        (folders["CONFIG_HOME"] / "config.toml").write_text(f'[hz]\nupdate_channel = "{channel}"\n')
        return work

    return choose


@pytest.mark.parametrize("message", MESSAGES)
@pytest.mark.parametrize("channel", ["dev", "stable"])
def test_a_message_never_sends_a_candidates_data_to_the_latest_stable(candidate, monkeypatch, message, channel):
    text = message(candidate(channel), monkeypatch)
    assert f"`{EXACT}`" in text
    assert "@latest" not in text


@pytest.mark.parametrize("channel", ["dev", "stable"])
@pytest.mark.parametrize("stop", [KeyboardInterrupt, OSError, None])
def test_a_start_that_stopped_names_the_command_that_fits_the_data(candidate, monkeypatch, capsys, stop, channel):
    """After an uninstall no tool is left, so the person's next command alone decides which app meets the data."""
    candidate(channel)
    monkeypatch.setattr(bootstrap.sys, "argv", ["heinzel", "--yes", "--no-app"])
    monkeypatch.setattr(bootstrap, "_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(bootstrap, "installed_app", lambda: None)

    def install_app(_arguments, **_kwargs):
        if stop is not None:
            raise stop
        return 0  # and still no usable app

    monkeypatch.setattr(install, "main", install_app)
    with pytest.raises(SystemExit):
        bootstrap.main()
    text = capsys.readouterr().err
    assert (EXACT if channel == "stable" else f"uvx heinzel@{CANDIDATE}") in text
    assert "@latest" not in text


def test_an_explicit_profile_over_an_orphaned_change_names_the_fitting_launcher(candidate, monkeypatch):
    candidate("dev")
    monkeypatch.setenv("HZ_APP_PROFILE", "https://example.invalid/standard.json")
    with pytest.raises(HeinzelError, match=f"`uvx heinzel@{CANDIDATE}` without HZ_APP_PROFILE"):
        bootstrap._finish_orphaned_change()


def test_a_refused_web_change_names_the_fitting_launcher(candidate):
    installation = SimpleNamespace(prefix=candidate("dev"), is_tool=False)
    text = _installation_check.unverified_part(installation, Path("/fixture/hz"), Path("/fixture/uv"))
    assert f"`uvx heinzel@{CANDIDATE}`" in text


def test_the_doctor_names_a_dead_command_and_the_line_that_mends_it(tmp_path):
    """A reinstall refuses a dead command, so the doctor must not send anyone there (review of bead qxo22)."""
    record = tmp_path / _repair.STARTUP_STATE
    record.write_text("a" * 64, encoding="utf-8")
    record.chmod(0o600)
    link, command = tmp_path / "heinzel", tmp_path / "bin" / "heinzel"
    link.symlink_to(tmp_path / "gone")

    def refuse():
        raise _tool_links.DeadCommandError(link, command)

    installation = SimpleNamespace(
        is_tool=True, prefix=tmp_path, startup_state_matches=lambda: False, startup_fingerprint=refuse
    )
    finding = _repair.Continuity(installation).finding()
    assert finding.problem.startswith(f"{link} points to {tmp_path / 'gone'}, which hz can't find")
    assert finding.person.instructions == f"In another terminal, run `ln -sfn {command} {link}`."
    assert "Homebrew" not in finding.problem
    assert "hz-install" not in finding.action
