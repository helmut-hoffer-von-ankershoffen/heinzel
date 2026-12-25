"""After an atomic swap macOS can go on showing the old folder under the app's name (bead 18j9a).

The real thing came about once in 50,000 swaps, and only on a busy Mac: a stand-in shows it here. One part of it is a
likely guess: the wrong name was seen to end when the old folder was removed, never yet when it was moved.
"""

import errno
import os
import shutil
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from heinzel import __version__
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous as previous
from heinzel.heads import _desktop_swap
from tests.unit.heads import desktop_kill_test as kills
from tests.unit.heads.desktop_installation_test import local_installation
from tests.unit.heads.desktop_previous_test import OLD, hz_app, mac

pytestmark = pytest.mark.unit
__all__ = ["local_installation", "mac"]


class StaleName:
    """macOS 27.2 after swap number `at` of the app: its name shows the folder from before, to everyone.

    The list of the folder above is right. Time, a sync and changes beside the app don't end it, and a swap by that name
    finds nothing. It ends when the old folder is removed, and here also when it is moved; with `lasting` not even then.
    """

    def __init__(self, monkeypatch, bundle, *, at=1, lasting=False):
        self.bundle, self.at, self.lasting = bundle, at, lasting
        self.swaps, self.shown, self.old, self.looks = 0, None, None, 0
        self._swap, self._lstat, self._move = desktop._rename, os.lstat, os.rename
        monkeypatch.setattr(desktop, "_rename", self.swap)
        monkeypatch.setattr(os, "lstat", self.lstat)
        monkeypatch.setattr(os, "rename", self.move)

    def swap(self, source, target, *, swap=False):
        if self.bundle not in {source, target} or not swap:
            return self._swap(source, target, swap=swap)
        if self.shown is not None:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(source))
        before = self._lstat(self.bundle)
        self._swap(source, target, swap=True)
        self.swaps += 1
        if self.swaps == self.at:
            self.shown, self.old = before, source if target == self.bundle else target
        return None

    def lstat(self, path, **options):
        if self.shown is None or options or os.fspath(path) != str(self.bundle):
            return self._lstat(path, **options)
        self.looks += 1
        if not self.lasting and not os.path.lexists(self.old):
            self.shown = None
        return self.shown or self._lstat(path)

    def move(self, source, target, **options):
        self._move(source, target, **options)
        if self.shown is not None and source == self.old and not self.lasting:
            self.shown = None


@pytest.mark.parametrize("command", ["install", "update"])
def test_an_update_goes_on_when_the_name_still_shows_the_old_app(mac, monkeypatch, command):
    name = StaleName(monkeypatch, mac.bundle)
    code, said = hz_app(command, "--restart")
    assert code == 0, said
    assert name.looks
    assert mac.happened == ["quit", f"open {__version__}"]
    assert (mac.record()["flavor"], mac.record()["release"]) == ("swift", __version__)
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


def test_the_way_back_goes_on_when_the_name_still_shows_the_app_that_did_not_start(mac, monkeypatch):
    name, mac.crashes = StaleName(monkeypatch, mac.bundle, at=2), 0.0
    code, said = hz_app("install", "--restart")
    assert code == 1
    assert "did not start" in said
    assert name.looks
    assert mac.happened == ["quit", f"open {__version__}", f"open {OLD}"]
    assert (mac.release, mac.record()["release"], mac.kept()) == (OLD, OLD, [])


def test_a_swap_that_did_not_happen_still_stops_and_leaves_the_old_app(mac, monkeypatch):
    swap = desktop._rename

    def nothing(source, target, *, swap_folders=swap, **options):
        if mac.bundle not in {source, target}:
            swap_folders(source, target, **options)

    monkeypatch.setattr(desktop, "_rename", nothing)
    code, _ = hz_app("install", "--restart")
    assert code == 1
    assert mac.happened == ["quit", f"open {OLD}"]
    assert (mac.release, mac.record()["release"], mac.kept()) == (OLD, OLD, [])


def test_another_folder_under_the_name_still_stops(mac, monkeypatch):
    """Both names are true and one shows a folder that nobody put there: that is no stale look."""
    swap = desktop._rename

    def replaced(source, target, **options):
        swap(source, target, **options)
        if mac.bundle in {source, target}:
            mac.bundle.rename(mac.home / "the new one")
            shutil.copytree(mac.home / "the new one", mac.bundle)

    monkeypatch.setattr(desktop, "_rename", replaced)
    code, _ = hz_app("install", "--restart")
    assert code == 1
    [folder] = mac.kept()
    assert (folder / desktop.BUNDLE_NAME / "release").read_text() == OLD  # nothing is deleted


def test_a_name_that_stays_wrong_stops_and_the_next_try_after_it_installs(mac, monkeypatch):
    name = StaleName(monkeypatch, mac.bundle, lasting=True)
    assert hz_app("install", "--restart")[0] == 1
    [folder] = mac.kept()
    assert (folder / desktop.BUNDLE_NAME / "release").read_text() == OLD  # nothing is lost
    mac.open = False
    code, said = hz_app("install", "--restart")
    assert (code, mac.kept()) == (1, [folder])
    assert "stopped halfway" in said
    name.shown = None
    code, said = hz_app("install", "--restart")
    assert code == 0, said
    kills.assert_right(mac, native=True)


@kills.ENDS
@kills.PARTS
def test_an_end_at_any_change_beside_a_stale_name_leaves_an_app_and_the_next_try_installs(
    mac, monkeypatch, killed, part
):
    """macOS remembers the wrong folder beyond the end of hz; so does the stand-in until the next try mends it."""
    monkeypatch.setattr(desktop, "fetch_archive", kills.fetch)
    disk, last = kills.Disk(monkeypatch, killed=killed), part
    name = StaleName(monkeypatch, mac.bundle)
    while True:
        name.swaps, name.shown, name.looks = 0, None, 0
        kills.fresh(mac, theirs=False)
        if not disk.reaches(last, lambda: kills.install(mac, theirs=False)):
            break
        with kills.told(mac, last):
            assert mac.bundle.is_dir(), "no app is left"
            assert kills.install(mac, theirs=False) in {"updated", "current"}
            kills.assert_right(mac, native=True)
        last += 4
    assert name.looks
    assert last > 40


def test_an_end_between_the_two_moves_that_mend_the_name_is_put_right_by_the_next_try(mac, monkeypatch):
    StaleName(monkeypatch, mac.bundle)
    move, ended = os.rename, []

    def ends(source, target, **options):
        if ended or os.fspath(source).endswith(".aside"):
            ended.append(source)
            raise kills.KilledError
        move(source, target, **options)

    mac.open = False
    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", ends)
        with pytest.raises(kills.KilledError):
            desktop.install_desktop(__version__, mac.executable, update_only=True)
    assert ended
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    kills.assert_right(mac, native=True)


def test_a_hidden_name_that_is_itself_wrong_moves_nothing(tmp_path, monkeypatch):
    app = tmp_path / "Heinzelmaennchen.app"
    app.mkdir()
    monkeypatch.setattr(os, "rename", lambda *_args: pytest.fail("that would move another folder"))
    entry = SimpleNamespace(name=app.name, inode=lambda: app.lstat().st_ino + 1)
    monkeypatch.setattr(os, "scandir", lambda _folder: nullcontext([entry]))
    assert not _desktop_swap.name_anew(app)


def test_only_a_stale_name_moves_an_app_aside(mac, monkeypatch):
    moved, move = [], os.rename

    def noted(source, target, **options):
        moved.append(os.fspath(target))
        move(source, target, **options)

    monkeypatch.setattr(os, "rename", noted)
    mac.open = False
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    assert previous.put_back(__version__) == mac.bundle
    assert desktop.uninstall_desktop(home=mac.home)
    assert desktop.install_desktop(__version__, mac.executable) == "installed"
    assert moved
    assert not [path for path in moved if path.endswith(".aside")]


def test_another_folder_at_the_hidden_name_is_not_moved(mac, monkeypatch):
    public, private = mac.home / "a/x.app", mac.home / "a/in/x.app"
    for app in (public, private):
        app.mkdir(parents=True, mode=0o755)
    move = desktop._Move(public, private, desktop._move_identity(public, private))
    desktop._rename(private, public, swap=True)
    private.rename(mac.home / "a/away")
    private.mkdir(mode=0o755)
    monkeypatch.setattr(os, "rename", lambda *_args, **_options: pytest.fail("that is not hz's folder"))
    with pytest.raises(desktop.DesktopInstallationError):
        move.status()
