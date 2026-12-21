"""What an interrupted app install left behind goes with the next one; everything not provably its own stays."""

import json
import os
import time

import pytest

from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_stale as stale

pytestmark = pytest.mark.unit

LATER = stale.STALE_SECONDS + 60


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An isolated home and system Applications folder, looked at a day after everything in them was written."""
    system = tmp_path / "system-Applications"
    folder = tmp_path / "home"
    for path in (system, folder / "Applications", folder / ".config/heinzel"):
        path.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(desktop, "SYSTEM_APPLICATIONS", system)
    monkeypatch.setattr(desktop, "system_applications_usable", lambda *_: True)
    monkeypatch.setattr(desktop, "_check_platform", lambda: None)
    monkeypatch.setattr(desktop, "_in_use", lambda _app: False)
    monkeypatch.setattr(desktop.widget, "in_use", lambda _app: False)
    clear = stale.clear_stale_staging
    monkeypatch.setattr(
        desktop, "clear_stale_staging", lambda *args: clear(*args, now=lambda: time.time() + LATER), raising=False
    )
    return folder


def _staged(parent, name="m7_34qhm", files=()):
    folder = parent / f".heinzel-desktop-{name}"
    folder.mkdir(mode=0o700)
    for file in files:
        (folder / file).write_text("staged")
    return folder


def test_the_folders_found_on_a_mac_go_with_the_next_app_command(home):
    """The two of 10 December: one with the first download only, one still empty."""
    config = home / ".config/heinzel"
    left = [
        _staged(desktop.SYSTEM_APPLICATIONS, files=["desktop-swift-artifact-manifest.json"]),
        _staged(config, "2qexcp86"),
        _staged(home / "Applications", "abcdefgh", files=["provenance.sigstore.json", "artifact-manifest.json"]),
    ]
    (config / "profile.json").write_text("{}")
    assert desktop.doctor_desktop(home=home) == (None, [])
    assert not any(path.exists() for path in left)
    assert (config / "profile.json").exists()


def test_a_killed_install_with_an_unpacked_app_is_cleared(home):
    folder = _staged(home / "Applications", files=["heinzel-desktop-swift-0.9.99rc1-darwin-arm64.tar.gz"])
    (folder / "expanded" / desktop.BUNDLE_NAME).mkdir(parents=True)
    (folder / desktop.BUNDLE_NAME / "Contents").mkdir(parents=True)
    assert desktop._recover_before_use(home, home / ".config/heinzel")
    assert not folder.exists()


def test_a_folder_of_an_install_that_may_still_run_stays(home):
    folder = _staged(desktop.SYSTEM_APPLICATIONS, files=["artifact-manifest.json"])
    assert stale.clear_stale_staging([folder.parent], lambda _app: False) == []
    assert folder.exists()
    past = time.time() - LATER
    os.utime(folder, (past, past))  # a set time proves nothing: the change time is still today's
    assert stale.clear_stale_staging([folder.parent], lambda _app: False) == []


@pytest.mark.parametrize("why", ["unknown file", "name", "open to others", "a file", "a link", "a running app"])
def test_what_is_not_provably_an_ended_installs_stays(home, monkeypatch, why):
    parent = home / "Applications"
    folder = _staged(parent, "Not-Ours" if why == "name" else "m7_34qhm")
    if why == "unknown file":
        (folder / "notes.txt").write_text("mine")
    elif why == "open to others":
        folder.chmod(0o755)
    elif why == "a file":
        folder.rmdir()
        folder.write_text("mine")
    elif why == "a link":
        folder.rmdir()
        folder.symlink_to(home / ".config")
    elif why == "a running app":
        (folder / desktop.BUNDLE_NAME).mkdir()
        monkeypatch.setattr(desktop, "_in_use", lambda app: app == folder / desktop.BUNDLE_NAME)
    assert desktop._recover_before_use(home, home / ".config/heinzel")
    assert os.path.lexists(folder)
    assert (home / ".config/heinzel").is_dir()


def test_a_folder_a_journal_may_need_stays(home, monkeypatch):
    config = home / ".config/heinzel"
    folder = _staged(home / "Applications")
    (config / desktop.INSTALLATION_JOURNAL).write_text(json.dumps({"staging": folder.name}))
    monkeypatch.setattr(desktop, "_any_in_use", lambda _home: True)
    assert not desktop._recover_before_use(home, config)
    assert folder.exists()


def test_a_folder_that_cannot_be_removed_never_stops_an_install(home, monkeypatch):
    folder = _staged(home / "Applications")

    def refused(_path):
        raise PermissionError

    monkeypatch.setattr(stale.shutil, "rmtree", refused)
    assert desktop._recover_before_use(home, home / ".config/heinzel")
    assert folder.exists()


def test_every_name_the_installer_stages_is_known():
    """A new download name that is missing here would leave its folders behind again."""
    from heinzel.heads import _desktop_release as release

    names = [release.MANIFEST_NAME, release.CORE_MANIFEST_NAME, release.PROOF_NAME, desktop._RECEIPT, desktop._BINDING]
    names += ["desktop-swift-artifact-manifest.json", "heinzel-desktop-1.2.3-darwin-arm64.tar.gz", "expanded"]
    assert all(stale._STAGED.fullmatch(name) for name in (*names, desktop.BUNDLE_NAME))
    assert not stale._STAGED.fullmatch("artifact-manifest.json.bak")
