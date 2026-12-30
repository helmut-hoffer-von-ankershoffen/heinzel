"""hz is killed at every single change of the disk, or the disk refuses that one, on the way there and on the way back.

The installer runs for real on a throwaway home (`desktop_previous_test`). Every call that changes the disk is counted.
The one a case names does not happen; after a kill nor does any later one, as in a process that is gone. What is left
has to be an app in its place, and the next look of hz has to end with a record that names it and a way back.
"""

import errno
import os
import time
from contextlib import contextmanager, suppress

import pytest

from heinzel import HeinzelError, __version__
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous as previous
from heinzel.heads._desktop_stale import STALE_SECONDS, clear_stale_staging
from heinzel.services.core._desktop_update_settled import desktop_update_settled
from tests._desktop_app import install_electron
from tests.unit.heads.desktop_installation_test import local_installation
from tests.unit.heads.desktop_location_test import _rename
from tests.unit.heads.desktop_previous_test import OLD, downloaded, mac

pytestmark = [pytest.mark.unit, pytest.mark.real_disk_syncs]
__all__ = ["local_installation", "mac"]
CHANGES = ("mkdir", "remove", "rename", "replace", "rmdir", "unlink", "fsync")


class KilledError(BaseException):
    """No `except Exception` of hz catches the end of its process."""


class Disk:
    """Counts what changes the disk; change number `last` is refused, and with `killed` every later one too."""

    def __init__(self, monkeypatch, *, killed: bool) -> None:
        self.done, self.last, self._inside, self._killed = 0, None, False, killed
        for name in CHANGES:
            monkeypatch.setattr(os, name, self._counted(getattr(os, name)))
        opened = os.open
        created = self._counted(opened)
        monkeypatch.setattr(
            os, "open", lambda path, flags, *a, **o: (created if flags & os.O_CREAT else opened)(path, flags, *a, **o)
        )
        # The swap is one step, and by three renames also on a Mac. Once in some ten thousand times macOS 27 goes on
        # naming the folder from before its own swap, although the disk is right, and the cases here swap thousands.
        monkeypatch.setattr(desktop, "_rename", self._counted(_rename))

    def _counted(self, change):
        def counted(*args, **options):
            if self._inside or self.last is None:
                return change(*args, **options)
            self.done += 1
            if self._killed and self.done > self.last:
                raise KilledError
            if self.done == self.last + 1:
                raise OSError(errno.ENOSPC, "No space left on device")
            self._inside = True
            try:
                return change(*args, **options)
            finally:
                self._inside = False

        return counted

    def reaches(self, last, run) -> bool:
        """Run with change number `last` stopped; whether there was one."""
        self.done, self.last = 0, last
        try:
            with suppress(KilledError, OSError, HeinzelError):
                run()
        finally:
            self.last = None
        return self.done > last


def fetch(version, directory, _reporter=None, **_flavor):
    """The archive under its real name: only what an install stages is cleaned up later."""
    archive = directory / f"heinzel-desktop-swift-{version}-darwin-arm64.tar.gz"
    archive.write_text(version)
    return archive


def fresh(mac, *, theirs: bool) -> None:
    for folder in (mac.bundle.parent, mac.config, mac.home / ".Trash"):
        if folder.exists():
            desktop.shutil.rmtree(folder)
    install_electron(mac.home, mac.executable, OLD)
    (mac.home / ".Trash").mkdir()
    mac.open, mac.crashes = False, None
    if theirs:
        for name in (desktop._RECEIPT, desktop._BINDING):
            (mac.config / name).unlink()


def install(mac, *, theirs: bool):
    return desktop.install_desktop(__version__, mac.executable, update_only=not theirs)


def assert_right(mac, *, native: bool) -> None:
    """The app in its place is the one the record names, and nothing else is left but a kept app."""
    assert mac.native is native
    assert desktop.desktop_installed(mac.home) == (mac.bundle, __version__ if native else OLD)
    assert not (mac.config / desktop._JOURNAL).exists()
    folders = [mac.bundle.parent, mac.config]
    clear_stale_staging(folders, lambda _app: False, lambda: time.time() + 2 * STALE_SECONDS)
    assert len(mac.kept()) == native
    assert not list(mac.config.glob(".heinzel-*"))
    assert (previous.kept() is not None) is native
    if native:
        assert [item.name for item in mac.kept()[0].iterdir()] == ["app"]
        assert (mac.kept()[0] / "app/release").read_text() == OLD


@contextmanager
def told(mac, last):
    """Whatever fails says after which change, and what lay on the disk then."""
    try:
        yield
    except BaseException as exc:
        for folder in (mac.bundle.parent, mac.config):
            for path in sorted(folder.rglob("*")):
                info = path.lstat()
                exc.add_note(f"{path.relative_to(mac.home)} inode {info.st_ino} links {info.st_nlink} {info.st_mode:o}")
        journal = mac.config / desktop._JOURNAL
        exc.add_note(f"after change {last}: {journal.read_text() if journal.exists() else 'no journal'}")
        raise


APPS = pytest.mark.parametrize("theirs", [False, True], ids=["hz's own app", "a downloaded app"])
PARTS = pytest.mark.parametrize("part", range(4))
"""Every fourth change each: all of them take a test longer than a busy computer may need for one."""
ENDS = pytest.mark.parametrize("killed", [True, False], ids=["killed", "refused by the disk"])


@APPS
@ENDS
@PARTS
def test_the_way_to_the_native_app_always_leaves_an_app_and_the_way_back(mac, monkeypatch, theirs, killed, part):
    if theirs:
        downloaded(mac, monkeypatch)
    monkeypatch.setattr(desktop, "fetch_archive", fetch)
    disk, last = Disk(monkeypatch, killed=killed), part
    while True:
        fresh(mac, theirs=theirs)
        if not disk.reaches(last, lambda: install(mac, theirs=theirs)):
            break
        with told(mac, last):
            assert mac.bundle.is_dir(), "no app is left"
            assert install(mac, theirs=theirs) in {"updated", "current"}
            assert_right(mac, native=True)
            assert previous.put_back(__version__) == mac.bundle
            assert_right(mac, native=False)
        last += 4
    assert last > 40


@APPS
@ENDS
@PARTS
def test_the_way_back_always_leaves_an_app_and_the_broken_one_does_not_return(mac, monkeypatch, theirs, killed, part):
    if theirs:
        downloaded(mac, monkeypatch)
    monkeypatch.setattr(desktop, "fetch_archive", fetch)
    disk, last = Disk(monkeypatch, killed=killed), part
    while True:
        fresh(mac, theirs=theirs)
        with told(mac, "none"):
            install(mac, theirs=theirs)
        if not disk.reaches(last, lambda: previous.put_back(__version__)):
            break
        with told(mac, last):
            assert mac.bundle.is_dir(), "no app is left"
            settled = desktop_update_settled(mac.home, __version__) is not None
            with suppress(desktop.DesktopInstallationError):  # it did not start: the server's look leaves it at that
                state = desktop.install_desktop(__version__, mac.executable, update_only=True)
                assert state == "current" or not (killed or settled)  # else nobody could note that it did not start
            assert_right(mac, native=mac.native)
            if mac.native:
                assert previous.put_back(__version__) == mac.bundle
            assert_right(mac, native=False)
            with pytest.raises(desktop.DesktopInstallationError, match="did not start"):
                desktop.install_desktop(__version__, mac.executable, update_only=True)
        last += 4
    assert last > 40
