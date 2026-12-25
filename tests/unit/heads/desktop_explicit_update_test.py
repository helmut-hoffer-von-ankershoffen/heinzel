"""Explicit update policy with all platform, download and lifecycle effects replaced."""

from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

from heinzel.heads import _desktop_installation as installation
from heinzel.heads import _desktop_update as update
from heinzel.heads._desktop_release import DesktopFlavor

pytestmark = pytest.mark.unit


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    installer = update
    executable = tmp_path / "hz"
    executable.write_text("fake executable")
    executable.chmod(0o700)
    record = installer._Receipt(
        release="0.9.58", flavor="swift", device=1, inode=2, birth_time=None, executable=str(executable)
    )
    bundle = tmp_path / "Applications" / "Heinzelmaennchen.app"
    owned = Mock(return_value=(bundle, record))
    monkeypatch.setattr(update, "_owned", owned)
    monkeypatch.setattr(installer, "_check_platform", Mock())
    lock = Mock(side_effect=lambda *_: nullcontext(tmp_path / "config"))
    monkeypatch.setattr(installer, "_locked_config", lock)
    release = Mock(return_value="updated")
    monkeypatch.setattr(installer, "_install_release", release)
    monkeypatch.setattr(installer, "is_open", Mock(return_value=False))
    monkeypatch.setattr(installer, "quit_app", Mock(return_value=True))
    # Looks at real macOS processes, which another system does not have (`desktop_swap_on_restart_test.py` covers it).
    monkeypatch.setattr(installer, "ended", Mock(return_value=True))
    return tmp_path, record, owned, lock, release


@pytest.mark.parametrize("reason", ["absent", "foreign", "interrupted"])
def test_refusal_precedes_lock_and_download(isolated, reason):
    home, _, owned, lock, release = isolated
    owned.side_effect = update._refuse(reason)
    with pytest.raises(update.DesktopInstallationError):
        update.update_desktop("0.9.59", home / "hz", home=home, restart=True)
    lock.assert_not_called()
    release.assert_not_called()
    update.quit_app.assert_not_called()


@pytest.mark.parametrize("version", ["0.9.58", "0.9.57"])
def test_current_or_newer_never_quits(isolated, version):
    home, _, _, _, release = isolated
    assert update.update_desktop(version, home / "hz", home=home, restart=True) == "current"
    release.assert_not_called()
    update.quit_app.assert_not_called()


@pytest.mark.parametrize("version", ["0.9.57", "0.9.58", "0.9.59"])
@pytest.mark.parametrize("flavor", [None, DesktopFlavor.NATIVE])
def test_same_version_binding_mismatch_refuses(isolated, version, flavor):
    home, _, _, _, release = isolated
    with pytest.raises(update.DesktopInstallationError, match="different Heinzel"):
        update.update_desktop(version, Path("/other/hz"), home=home, flavor=flavor)
    release.assert_not_called()


def test_ownership_change_under_lock_refuses(isolated):
    home, record, owned, _, release = isolated
    owned.side_effect = [owned.return_value, (home / "foreign", record)]
    with pytest.raises(update.DesktopInstallationError, match="changed"):
        update.update_desktop("0.9.59", home / "hz", home=home, restart=True)
    release.assert_not_called()
    update.quit_app.assert_not_called()


@pytest.mark.parametrize(("flavor", "version"), [(None, "0.9.59"), (DesktopFlavor.NATIVE, "0.9.58")])
def test_owned_restart_and_flavor_switch_reopen(isolated, flavor, version):
    home, record, owned, _, release = isolated
    if flavor is not None:  # hz's Electron app gives way to the native one even at the same version
        owned.return_value = (owned.return_value[0], record.model_copy(update={"flavor": "electron"}))
    update.is_open.return_value = True
    reopen = Mock()
    assert (
        update.update_desktop(version, home / "hz", home=home, restart=flavor is None, flavor=flavor, reopen=reopen)
        == "updated"
    )
    update.quit_app.assert_called_once()
    reopen.assert_called_once()
    release.call_args.kwargs["guard"]()


@pytest.mark.parametrize(("gone", "said"), [(False, "still open after 20 s"), (None, "is in use")])
def test_an_app_that_stays_open_is_neither_replaced_nor_reopened(isolated, gone, said):
    home, _, _, _, release = isolated
    update.is_open.return_value = True
    update.quit_app.return_value = gone
    reopen = Mock()
    with pytest.raises(update.UpdateRestartDeferredError) as refused:
        update.update_desktop("0.9.59", home / "hz", home=home, restart=True, reopen=reopen)
    assert said in refused.value.problem.happened
    release.assert_not_called()
    reopen.assert_not_called()


def test_pending_journal_is_refused_without_recovery(monkeypatch, tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / update._JOURNAL).write_text("untrusted")
    recover = Mock()
    monkeypatch.setattr(installation, "_recover_transaction", recover)
    with pytest.raises(update.DesktopInstallationError, match="earlier"):
        update._owned(tmp_path, config)
    recover.assert_not_called()


def test_download_time_ownership_change_is_caught_by_guard(isolated):
    home, _, owned, _, release = isolated

    def changed(*args, **kwargs):
        owned.side_effect = update._refuse("The installed app changed during the update.")
        kwargs["guard"]()

    release.side_effect = changed
    with pytest.raises(update.DesktopInstallationError, match="changed"):
        update.update_desktop("0.9.59", home / "hz", home=home)


@pytest.mark.parametrize("cleanup", ["substitution", "pending", "reopen", "unchanged"])
def test_download_failure_preserves_primary(isolated, cleanup):
    home, record, owned, _, release = isolated
    update.is_open.return_value = True
    primary = RuntimeError("download failed")
    reopen = Mock(side_effect=OSError("open failed") if cleanup == "reopen" else None)

    def fail(*args, **kwargs):
        if cleanup == "substitution":
            owned.return_value = (owned.return_value[0], record.model_copy(update={"inode": 99}))
        elif cleanup == "pending":
            owned.side_effect = update._refuse("An earlier app installation needs attention.")
        raise primary

    release.side_effect = fail
    with pytest.raises(RuntimeError) as caught:
        update.update_desktop("0.9.59", home / "hz", home=home, restart=True, reopen=reopen)
    assert caught.value is primary
    assert reopen.call_count == int(cleanup in {"reopen", "unchanged"})


def test_committed_identity_required_for_reopen(isolated):
    home, record, owned, _, release = isolated
    update.is_open.return_value = True
    reopen = Mock()

    def commit(*args, **kwargs):
        candidate = record.model_copy(update={"release": "0.9.59", "inode": 3})
        kwargs["committed"](candidate)
        owned.return_value = (owned.return_value[0], candidate.model_copy(update={"inode": 4}))
        return "updated"

    release.side_effect = commit
    with pytest.raises(update.DesktopInstallationError, match="changed"):
        update.update_desktop("0.9.59", home / "hz", home=home, restart=True, reopen=reopen)
    reopen.assert_not_called()


def test_keep_quarantine_forwarded(isolated):
    home, _, _, _, release = isolated
    update.update_desktop("0.9.59", home / "hz", home=home, keep_quarantine=True)
    assert release.call_args.kwargs["keep_quarantine"] is True


@pytest.mark.parametrize(
    ("public", "private"), [("binding", "new-binding"), ("app", "new-app"), ("receipt", "new-receipt")]
)
@pytest.mark.parametrize("when", ["before", "after"])
def test_move_checks_identity_at_mutation(monkeypatch, public, private, when):
    installer = installation
    move = installer._Move(
        Path(public), Path(private), installer._MoveIdentity(public=(1, 2, None), private=(1, 3, None))
    )
    conflict = installer.DesktopInstallationError("identity changed")
    status = Mock(side_effect=[conflict] if when == "before" else [False, conflict])
    rename = Mock()
    monkeypatch.setattr(installer._Move, "status", status)
    monkeypatch.setattr(installer, "_rename", rename)
    monkeypatch.setattr(installer, "_sync_directory", Mock())
    with pytest.raises(installer.DesktopInstallationError, match="identity changed"):
        move.apply()
    assert rename.call_count == int(when == "after")


@pytest.mark.parametrize("invalid", ["missing", "directory", "not-executable"])
def test_invalid_bound_executable_never_quits(isolated, invalid):
    home, _, _, _, release = isolated
    executable = home / "hz"
    if invalid == "not-executable":
        executable.chmod(0o600)
    else:
        executable.unlink()
        if invalid == "directory":
            executable.mkdir()
    update.is_open.return_value = True
    reopen = Mock()
    with pytest.raises(update.DesktopInstallationError, match="not executable"):
        update.update_desktop("0.9.59", executable, home=home, restart=True, reopen=reopen)
    update.quit_app.assert_not_called()
    release.assert_not_called()
    reopen.assert_not_called()
