"""A Mac that still has hz's Electron app gets the native app with its update, and its old app back if that fails.

The installer runs for real on a throwaway home. The download, the quit, `open`, the process list and the clock of the
first start are fakes; the bundles are inert files and nothing is launched.
"""

import errno
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel import __version__
from heinzel.heads import _desktop_bundle, _desktop_closing, _desktop_release, _desktop_seal
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous as previous
from heinzel.heads import _desktop_update as update
from heinzel.heads import _desktop_widget as widget
from heinzel.heads.cli import _app, _app_closing
from heinzel.kernel._desktop_app import read_bundle
from heinzel.kernel._desktop_update_failure import desktop_update_failure
from heinzel.services.core import _desktop_update_settled
from heinzel.services.core._desktop_update_settled import desktop_update_settled
from tests._desktop_app import extract_native, install_electron, make_bundle, no_native_processes
from tests.unit.heads.desktop_installation_test import local_installation

pytestmark = pytest.mark.unit
__all__ = ["local_installation"]
OLD = "0.0.1"


class Mac:
    """hz's open Electron app, and what becomes of an app that is opened: it runs on, or ends after `crashes`."""

    def __init__(self, home: Path, bundle: Path) -> None:
        self.home, self.bundle, self.config = home, bundle, home / ".config/heinzel"
        self.now, self.opened_at, self.open = 0.0, 0.0, True
        self.crashes: float | None = None
        self.happened: list[str] = []

    @property
    def release(self) -> str:
        return (self.bundle / "release").read_text()

    @property
    def native(self) -> bool:
        found = read_bundle(self.bundle)
        return found is not None and found.variant == "native"

    def running(self, _bundle: Path) -> bool:
        if self.native and self.crashes is not None and self.now - self.opened_at >= self.crashes:
            self.open = False
        return self.open

    def launch(self, _location: Path) -> None:
        self.happened.append(f"open {self.release}")
        self.open, self.opened_at = True, self.now

    def quit(self, _bundle: Path) -> bool:
        self.happened.append("quit")
        self.open = False
        return True

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def kept(self) -> list[Path]:
        return sorted(self.bundle.parent.glob(".heinzel-*"))

    def record(self) -> dict[str, object]:
        return json.loads((self.config / desktop._RECEIPT).read_text())


@pytest.fixture
def mac(local_installation, monkeypatch, tmp_path):
    executable, bundle, _config = local_installation
    monkeypatch.setenv("HOME", str(tmp_path))
    found = Mac(tmp_path, install_electron(tmp_path, executable, OLD))
    assert found.bundle == bundle
    no_native_processes(monkeypatch)
    # CI runs this on Linux too, where hz would speak of its Linux app.
    monkeypatch.setattr(_desktop_release, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(_app, "platform", SimpleNamespace(system=lambda: "Darwin"))
    monkeypatch.setattr(update, "_check_platform", lambda: None)
    for module, name in ((desktop, "_in_use"), (desktop, "is_open"), (update, "is_open"), (widget, "in_use")):
        monkeypatch.setattr(module, name, found.running)
    monkeypatch.setattr(widget, "can_stage", lambda _bundle: False)
    monkeypatch.setattr(_app_closing, "own_copy_open", found.running)
    monkeypatch.setattr(desktop, "quit_app", found.quit)
    monkeypatch.setattr(update, "quit_app", found.quit)
    monkeypatch.setattr(desktop, "extract_bundle", extract_native)
    anything = SimpleNamespace(fullmatch=lambda _version: True)
    monkeypatch.setattr(desktop, "VERSION", anything)
    monkeypatch.setattr(update, "VERSION", anything)
    monkeypatch.setattr(_desktop_seal, "require_release", lambda _bundle: None)
    monkeypatch.setattr(_app, "_launch", found.launch)
    monkeypatch.setattr(_app, "desktop_executable", lambda _kernel: executable)
    monkeypatch.setattr(previous, "time", SimpleNamespace(monotonic=lambda: found.now, sleep=found.sleep))
    found.executable = executable
    return found


def downloaded(mac, monkeypatch) -> None:
    """The open app is the person's own copy: genuine, but without a record of hz."""
    for name in (desktop._RECEIPT, desktop._BINDING):
        (mac.config / name).unlink()
    (mac.home / ".Trash").mkdir()
    monkeypatch.setattr(desktop, "inspect_bundle", lambda _bundle: SimpleNamespace(problem=None))


def hz_app(*arguments: str) -> tuple[int, str]:
    error = Console(stderr=True, width=200, record=True)
    group = _app.desktop_group(None, Console(width=200, record=True), error)  # type: ignore[arg-type]
    return CliRunner().invoke(group, list(arguments)).exit_code, " ".join(error.export_text().split())


@pytest.mark.parametrize(
    "command", [("install", "--restart"), ("install", "--flavor", "native"), ("update", "--restart")]
)
def test_the_electron_app_becomes_the_native_app_in_its_place_with_its_record(mac, command):
    code, said = hz_app(*command)
    assert code == 0, said
    assert mac.happened == ["quit", f"open {__version__}"]
    assert mac.native
    assert (mac.record()["flavor"], mac.record()["release"]) == ("swift", __version__)
    assert mac.record()["executable"] == str(mac.executable)
    assert mac.kept() == []  # it ran, so the old app is gone for good
    assert not (mac.config / previous.RECORD).exists()
    assert desktop_update_failure(mac.home, __version__) is None


def test_a_closed_electron_app_is_replaced_by_the_automatic_update_and_kept_until_the_new_one_ran(mac):
    mac.open = False
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    assert mac.native
    assert mac.happened == []  # nobody asked for an app to open
    [folder] = mac.kept()
    assert [item.name for item in folder.iterdir()] == ["app"]  # no `.app`: macOS must not find a second Heinzel
    assert (folder / "app/release").read_text() == OLD
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "current"
    assert mac.kept() == [folder]  # nobody has opened the new app yet
    mac.open, mac.opened_at = True, mac.now
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "current"
    assert mac.kept() == []


def test_an_open_electron_app_waits_for_the_quit_like_any_update(mac):
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "deferred"
    assert (hz_app("install")[0], mac.happened, mac.native, mac.open) == (1, [], False, True)


def never_opens(mac, monkeypatch):
    def refuse(location):
        if mac.native:
            mac.happened.append("refused")
            raise _app._RefusedError(_app.say.open_failed(location))
        mac.launch(location)

    monkeypatch.setattr(_app, "_launch", refuse)


@pytest.mark.parametrize("trouble", ["ends at once", "ends after three seconds", "macOS refuses it"])
@pytest.mark.parametrize("command", ["install", "update"])
def test_a_native_app_that_does_not_start_gives_way_to_the_electron_app(mac, monkeypatch, trouble, command):
    before = mac.record()
    if trouble == "macOS refuses it":
        never_opens(mac, monkeypatch)
        monkeypatch.setattr(desktop, "is_open", lambda _bundle: False if mac.native else mac.open)
    else:
        mac.crashes = 0.0 if trouble == "ends at once" else 3.0
    code, said = hz_app(command, "--restart")
    assert code == 1
    assert "did not start on this Mac, so the app you had is back." in said
    assert mac.happened[-1] == f"open {OLD}"
    assert (mac.release, mac.native, mac.open) == (OLD, False, True)
    after = mac.record()
    assert {key: after[key] for key in ("release", "executable")} == {
        key: before[key] for key in ("release", "executable")
    }
    assert "flavor" not in after  # the record an older hz reads
    assert desktop.desktop_installed(mac.home) == (mac.bundle, OLD)
    assert mac.kept() == []
    assert not (mac.config / desktop._JOURNAL).exists()


def test_a_home_behind_a_link_has_the_same_way_back(mac, monkeypatch, tmp_path_factory):
    link = tmp_path_factory.mktemp("users") / "home"
    link.symlink_to(mac.home)
    monkeypatch.setenv("HOME", str(link))
    mac.crashes = 0.0
    code, said = hz_app("install", "--restart")
    assert (code, mac.release, mac.open) == (1, OLD, True), said
    assert desktop_update_settled(link, __version__) is not None


def test_after_a_failed_start_only_a_person_or_the_next_version_tries_again(mac, monkeypatch):
    mac.crashes = 0.0
    assert hz_app("install", "--restart")[0] == 1
    failure = desktop_update_failure(mac.home, __version__)
    assert failure is not None
    assert (failure.touched, failure.restarts) == (True, 1)
    assert "did not start" in failure.reason
    mac.open = False
    with pytest.raises(desktop.DesktopInstallationError, match="did not start on this Mac"):
        desktop.install_desktop(__version__, mac.executable, update_only=True)  # the web server, the app's own quit
    assert not mac.native
    assert hz_app("install", "--restart")[0] == 0  # closed, so it only installs
    assert mac.native
    mac.open, mac.opened_at = True, mac.now
    assert previous.started(mac.bundle) is False
    assert previous.put_back() == mac.bundle
    settled = desktop_update_settled(mac.home, __version__)
    assert settled is not None
    assert "did not start" in settled.reason
    mac.crashes, mac.open = None, False
    assert desktop.install_desktop("99.0.0", mac.executable, update_only=True) == "updated"
    assert mac.native


def test_opening_the_new_app_for_the_first_time_brings_the_old_one_back_too(mac, monkeypatch):
    mac.open = False
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    mac.crashes = 1.0
    code, said = hz_app("open")
    assert (code, mac.happened) == (1, [f"open {__version__}", f"open {OLD}"])
    assert "the app you had is back" in said
    assert hz_app("open")[0] == 0


def test_an_old_app_that_was_changed_does_not_go_back(mac, monkeypatch):
    mac.crashes = 0.0
    monkeypatch.setattr(_app, "_first_start", lambda *_args: None)
    assert hz_app("install", "--restart")[0] == 0
    monkeypatch.undo()
    refused = desktop.DesktopInstallationError("changed", desktop.say.not_our_app("it was changed."))

    def refuse(_bundle):
        raise refused

    monkeypatch.setattr(desktop, "require_download", refuse)
    monkeypatch.setattr(desktop, "_check_platform", lambda: None)
    monkeypatch.setattr(desktop, "SYSTEM_APPLICATIONS", mac.home / "no-system-Applications")
    monkeypatch.setattr(desktop, "_in_use", lambda _bundle: False)
    monkeypatch.setattr(widget, "in_use", lambda _bundle: False)
    with pytest.raises(desktop.DesktopInstallationError, match="changed"):
        previous.put_back(mac.home)
    assert mac.native
    assert len(mac.kept()) == 1  # it stays kept: nothing was lost by the try


def test_an_app_macos_has_not_registered_yet_gives_way_too(mac, monkeypatch):
    mac.crashes = 0.0
    monkeypatch.setattr(widget, "register", lambda bundle: read_bundle(bundle).variant == "electron")
    code, said = hz_app("install", "--restart")
    assert (code, mac.release, mac.happened[-1]) == (1, OLD, f"open {OLD}"), said
    assert not (mac.config / desktop._JOURNAL).exists()


@pytest.mark.parametrize("late", [False, True])
def test_the_old_app_comes_back_while_the_widget_of_the_new_one_still_runs(mac, monkeypatch, late):
    """macOS keeps a widget running after its app ended: it is asked to end, and what it still uses stays."""
    mac.crashes, asked, running = 0.0, [], {"widget": False, "late": False}

    def end(bundle):
        assert read_bundle(bundle).variant == "native"
        asked.append(bundle)
        running["widget"], running["late"] = False, late
        return True

    def launch(location):
        running["widget"] = running["widget"] or mac.native
        mac.launch(location)

    monkeypatch.setattr(_app, "_launch", launch)
    monkeypatch.setattr(widget, "in_use", lambda bundle: running["widget"] or mac.running(bundle))
    monkeypatch.setattr(widget, "quiesce", end)
    monkeypatch.setattr(widget, "retired_in_use", lambda *_: running["late"])
    code, said = hz_app("install", "--restart")
    assert (code, mac.release, mac.native, asked) == (1, OLD, False, [mac.bundle]), said
    assert "the app you had is back" in said
    assert mac.record()["release"] == OLD
    if late:
        [folder] = mac.kept()
        assert read_bundle(folder / desktop.BUNDLE_NAME).variant == "native"
        assert not previous.kept()
        running["late"] = False
        mac.open = False
        assert desktop.uninstall_desktop() == mac.bundle  # any later command of the installer
    assert mac.kept() == []
    assert not (mac.config / desktop._JOURNAL).exists()


def test_a_widget_that_does_not_end_leaves_the_old_app_kept_for_the_next_try(mac, monkeypatch):
    mac.crashes, running = 0.0, [True]
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    monkeypatch.setattr(widget, "in_use", lambda bundle: (mac.native and running[0]) or mac.running(bundle))
    monkeypatch.setattr(widget, "quiesce", lambda _bundle: not running[0])
    code, said = hz_app("install", "--restart")
    assert (code, mac.native) == (1, True)
    assert "did not start on this Mac, and the app you had could not be put back" in said
    [folder] = mac.kept()
    assert [item.name for item in folder.iterdir()] == ["app"]
    running[0] = False
    code, said = hz_app("open")
    assert (code, mac.release, mac.open) == (1, OLD, True), said
    assert "the app you had is back" in said
    assert mac.kept() == []


@pytest.mark.parametrize("arguments", [("install",), ("install", "--restart")])
@pytest.mark.parametrize("open_", [True, False])
def test_an_old_macos_keeps_the_electron_app_the_person_downloaded(mac, monkeypatch, arguments, open_):
    downloaded(mac, monkeypatch)
    mac.open = open_
    too_old(monkeypatch)
    code, said = hz_app(*arguments)
    assert (code, mac.release, mac.open, mac.happened) == (1, OLD, open_, []), said
    assert list((mac.home / ".Trash").iterdir()) == mac.kept() == []
    assert open_ or "Nothing was changed." in said
    assert not (mac.config / desktop._RECEIPT).exists()


def test_a_downloaded_electron_app_is_taken_over_and_goes_to_the_trash_once_the_new_one_ran(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    code, said = hz_app("install", "--restart")
    assert (code, mac.happened, mac.native) == (0, ["quit", f"open {__version__}"], True), said
    assert "the copy that was in" in said
    [trashed] = (mac.home / ".Trash").iterdir()
    assert (trashed / "release").read_text() == OLD
    assert mac.kept() == []


def test_a_downloaded_electron_app_comes_back_too(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    mac.crashes = 0.0
    code, said = hz_app("install", "--restart")
    assert (code, mac.release, mac.open, mac.native) == (1, OLD, True, False)
    assert "the app you had is back" in said
    assert mac.record()["release"] == OLD  # hz took it over, so its next version comes by itself
    assert list((mac.home / ".Trash").iterdir()) == mac.kept() == []


def test_a_kept_app_the_trash_does_not_take_stays_kept(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    (mac.home / ".Trash").rmdir()
    assert hz_app("install", "--restart")[0] == 0
    assert mac.native
    assert len(mac.kept()) == 1
    (mac.home / ".Trash").mkdir()
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "current"
    assert mac.kept() == []
    assert len(list((mac.home / ".Trash").iterdir())) == 1


def test_a_kill_before_the_replacement_keeps_the_way_back(mac, monkeypatch):
    def killed(*_arguments, **_options):
        raise SystemExit

    mac.open = False
    with monkeypatch.context() as now:
        now.setattr(previous, "set_aside", killed)
        with pytest.raises(SystemExit):
            desktop.install_desktop(__version__, mac.executable, update_only=True)
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    assert mac.native
    assert previous.kept()


def test_an_app_that_comes_up_late_is_not_said_to_have_failed(mac, monkeypatch):
    real = previous.put_back

    def late(home=None):
        mac.crashes, mac.open, mac.opened_at = None, True, mac.now
        return real(home)

    mac.crashes = 0.0
    monkeypatch.setattr(previous, "put_back", late)
    code, said = hz_app("install", "--restart")
    assert (code, mac.native, mac.kept()) == (0, True, []), said
    assert "did not start" not in said
    assert desktop_update_settled(mac.home, __version__) is None
    assert desktop_update_failure(mac.home, __version__) is None


@pytest.mark.parametrize("place", ["the note before", "what is settled", "any copy"])
def test_a_full_disk_leaves_an_app_that_runs(mac, monkeypatch, place):
    def full(*_arguments, **_options):
        raise OSError(errno.ENOSPC, "No space left on device")

    if place == "any copy":
        for name in ("copytree", "copy2", "copyfile"):
            monkeypatch.setattr(shutil, name, full)
    else:
        writer = previous if place == "the note before" else _desktop_update_settled
        monkeypatch.setattr(writer, "private_write", full)
    mac.crashes = 0.0
    code, said = hz_app("install", "--restart")
    assert (code, mac.native, mac.open, mac.kept()) == (1, False, True, [])
    if place == "the note before":
        assert mac.happened == []  # nothing was replaced, so nobody's app was quit
    else:
        assert "the app you had is back" in said


def test_an_uninstall_takes_the_kept_app_when_the_new_one_is_gone(mac):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    shutil.rmtree(mac.bundle)  # the person moved it to the Trash
    desktop.uninstall_desktop()
    assert mac.kept() == []


@pytest.mark.parametrize("running", [True, False])
def test_another_hz_that_installs_the_next_version_meanwhile_ends_the_way_back(mac, running):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    desktop.install_desktop("99.0.0", mac.executable)
    assert mac.kept() == []  # it was kept for the version before
    mac.open = running
    if running:
        assert previous.put_back() is None
    else:
        with pytest.raises(desktop.DesktopInstallationError, match="did not start"):
            previous.put_back()
    assert mac.release == "99.0.0"
    assert desktop_update_settled(mac.home, "99.0.0") is None


def test_a_note_for_another_version_puts_nothing_back(mac):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    note = mac.config / previous.RECORD
    note.write_text(note.read_text().replace(f'"trial":"{__version__}"', '"trial":"98.0.0"'))
    with pytest.raises(desktop.DesktopInstallationError):
        previous.put_back()
    assert mac.native
    assert len(mac.kept()) == 1


def test_an_applications_folder_nobody_may_write_to_is_named_in_plain_words(mac):
    mac.bundle.parent.chmod(0o555)
    try:
        code, said = hz_app("install")
    finally:
        mac.bundle.parent.chmod(0o755)
    assert (code, mac.release) == (1, OLD)
    assert "Errno" not in said
    assert f"hz will not install into {mac.bundle.parent}" in said


def test_an_update_of_the_native_app_is_not_watched_and_keeps_nothing(mac):
    assert hz_app("install", "--restart")[0] == 0
    mac.crashes, before = 0.0, mac.now
    mac.open = False
    assert desktop.install_desktop("99.0.0", mac.executable) == "updated"
    assert mac.kept() == []
    assert not previous.kept()
    assert mac.now == before


def test_an_uninstall_removes_the_kept_app_too(mac):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    assert len(mac.kept()) == 1
    assert desktop.uninstall_desktop() == mac.bundle
    assert mac.kept() == []
    assert not (mac.config / previous.RECORD).exists()


def too_old(monkeypatch):
    monkeypatch.setattr(
        desktop, "extract_bundle", lambda a, s: make_bundle(s, a.read_text(), LSMinimumSystemVersion="15.0")
    )
    monkeypatch.setattr(_desktop_bundle.platform, "mac_ver", lambda: ("14.7.1", ("", "", ""), "arm64"))


def test_a_mac_whose_macos_is_too_old_keeps_its_electron_app_open(mac, monkeypatch):
    too_old(monkeypatch)
    code, said = hz_app("install", "--restart")
    assert (code, mac.happened, mac.open, mac.release) == (1, [], True, OLD)
    assert "needs macOS 15.0 or newer, this Mac runs 14.7.1. Nothing was changed." in said
    failure = desktop_update_failure(mac.home, __version__)
    assert failure is not None
    assert not failure.touched


def test_an_app_this_macos_cannot_run_never_counts_as_ready(mac, monkeypatch, tmp_path):
    too_old(monkeypatch)
    accepted = []
    monkeypatch.setattr(_desktop_closing._desktop_kept, "accept", lambda *facts: accepted.append(facts))
    folder = tmp_path / "ahead"
    folder.mkdir()
    with pytest.raises(desktop.DesktopInstallationError, match=r"needs macOS 15\.0"):
        _desktop_closing.verified_archive(__version__, folder, desktop.SILENT)
    assert accepted == []


@pytest.mark.parametrize(
    ("wanted", "here", "found"),
    [
        ("15.0", "14.7.1", ("15.0", "14.7.1")),
        ("15.0", "15.0", None),
        ("15.0", "15", None),
        ("15.0", "27.2.1", None),
        ("15.0", "", None),
        ("soon", "14.0", None),
        (None, "14.0", None),
    ],
)
def test_the_oldest_macos_an_app_runs_on_is_compared_by_number(monkeypatch, tmp_path, wanted, here, found):
    bundle = make_bundle(tmp_path, "1.0.0", **({} if wanted is None else {"LSMinimumSystemVersion": wanted}))
    monkeypatch.setattr(_desktop_bundle.platform, "mac_ver", lambda: (here, ("", "", ""), "arm64"))
    assert _desktop_bundle.newer_macos(bundle) == found


@pytest.mark.parametrize("command", ["install", "update"])
def test_the_electron_app_is_refused_on_a_mac_in_one_sentence(mac, monkeypatch, command):
    monkeypatch.setattr(_desktop_release.sys, "platform", "darwin")
    code, said = hz_app(command, "--flavor", "electron")
    assert (code, mac.happened, mac.release) == (1, [], OLD)
    assert said == "Heinzel no longer makes an Electron app for the Mac: use the native app, --flavor native."
