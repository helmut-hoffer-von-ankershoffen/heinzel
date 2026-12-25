"""A Mac that still has hz's Electron app gets the native app with its update, and its old app back if that fails.

The installer runs for real on a throwaway home. The download, the quit, `open`, the process list and the clock of the
first start are fakes; the bundles are inert files and nothing is launched.
"""

import errno
import json
import shutil
import subprocess
from contextlib import contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel import __version__
from heinzel.heads import _desktop_bundle, _desktop_closing, _desktop_release, _desktop_seal, _desktop_stale
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous as previous
from heinzel.heads import _desktop_update as update
from heinzel.heads import _desktop_widget as widget
from heinzel.heads._desktop_unowned import Unowned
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
REAL_CHECK = _desktop_seal.require_release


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

    def trashed(self) -> list[str]:
        """Which apps are in the Trash, by their versions."""
        return [(app / "release").read_text() for app in (self.home / ".Trash").iterdir()]

    def record(self) -> dict[str, object]:
        return json.loads((self.config / desktop._RECEIPT).read_text())


@pytest.fixture
def mac(local_installation, monkeypatch, tmp_path):
    executable, bundle, _config = local_installation
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".Trash").mkdir()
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
    assert (mac.kept(), mac.trashed()) == ([], [OLD])  # it ran, so the old app is not needed any more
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
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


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
    assert previous.put_back(__version__) == mac.bundle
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


def test_an_old_app_that_may_not_go_back_goes_to_the_trash_and_hz_says_so(mac, monkeypatch):
    """It was changed since, or it is from before Heinzel signed its apps."""

    refused = _desktop_seal.ForeignAppError("it has no Developer ID signature.")

    def refuse(bundle):
        if read_bundle(bundle).variant == "electron":
            raise refused

    mac.crashes = 0.0
    monkeypatch.setattr(desktop, "require_download", refuse)
    code, said = hz_app("install", "--restart")
    assert (code, mac.native, mac.kept(), mac.trashed()) == (1, True, [], [OLD])
    [app] = (mac.home / ".Trash").iterdir()
    assert f"the app you had could not be put back. It is in the Trash, as {app.name}." in said
    assert desktop_update_settled(mac.home, __version__) is not None


@pytest.mark.parametrize("end", ["it takes too long", "it can't be started", "it is killed", "a file is locked"])
def test_an_old_app_macos_could_not_check_stays_kept_for_the_next_try(mac, monkeypatch, end):
    ends = {"it takes too long": subprocess.TimeoutExpired("codesign", 120), "it can't be started": OSError("codesign")}

    def codesign(*command):
        if read_bundle(Path(command[-1])).variant == "native":
            return subprocess.CompletedProcess(command, 0, "", "")
        if end in ends:
            raise ends[end]
        if end == "it is killed":
            return subprocess.CompletedProcess(command, -9, "", "")
        return subprocess.CompletedProcess(command, 1, "", f"{command[-1]}: Permission denied\n")

    monkeypatch.setattr(_desktop_seal, "require_release", REAL_CHECK)
    monkeypatch.setattr(desktop, "require_download", _desktop_seal.require_download)
    monkeypatch.setattr(_desktop_seal, "_run", codesign)
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    mac.crashes = 0.0
    code, said = hz_app("install", "--restart")
    [folder] = mac.kept()
    assert (code, mac.native, mac.trashed()) == (1, True, [])
    assert f"It is still in {folder}/app." in said
    monkeypatch.setattr(_desktop_seal, "_run", lambda *command: subprocess.CompletedProcess(command, 0, "", ""))
    assert hz_app("open")[0] == 1
    assert (mac.release, mac.open) == (OLD, True)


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
    [folder] = mac.kept()
    assert [item.name for item in folder.iterdir()] == ["app"]
    assert f"did not start on this Mac, and the app you had could not be put back. It is still in {folder}/app." in said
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
    assert mac.trashed() == mac.kept() == []
    assert open_ or "Nothing was changed." in said
    assert not (mac.config / desktop._RECEIPT).exists()


def test_a_downloaded_electron_app_is_taken_over_and_goes_to_the_trash_once_the_new_one_ran(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    code, said = hz_app("install", "--restart")
    assert (code, mac.happened, mac.native) == (0, ["quit", f"open {__version__}"], True), said
    assert "the copy that was in" in said
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


def test_a_downloaded_electron_app_comes_back_too(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    mac.crashes = 0.0
    code, said = hz_app("install", "--restart")
    assert (code, mac.release, mac.open, mac.native) == (1, OLD, True, False)
    assert "the app you had is back" in said
    assert mac.record()["release"] == OLD  # hz took it over, so its next version comes by itself
    assert mac.trashed() == mac.kept() == []


def test_a_kept_app_the_trash_does_not_take_stays_kept(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    (mac.home / ".Trash").rmdir()
    assert hz_app("install", "--restart")[0] == 0
    assert mac.native
    assert len(mac.kept()) == 1
    (mac.home / ".Trash").mkdir()
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "current"
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


@pytest.mark.parametrize("takes", [True, False], ids=["the Trash takes it", "the Trash does not"])
def test_a_second_old_app_is_replaced_only_once_the_first_is_in_the_trash(mac, monkeypatch, takes):
    """The person put a copy of their own in the place of the new app, which nobody had opened yet."""
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    shutil.rmtree(mac.bundle)
    make_bundle(mac.bundle.parent, "0.0.3", "electron")
    downloaded(mac, monkeypatch)
    if not takes:
        (mac.home / ".Trash").rmdir()
    code, said = hz_app("install")
    [folder] = mac.kept()
    assert (code, mac.native) == ((0, True) if takes else (1, False)), said
    assert (folder / "app/release").read_text() == ("0.0.3" if takes else OLD)
    assert not takes or mac.trashed() == [OLD]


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

    def late(version):
        mac.crashes, mac.open, mac.opened_at = None, True, mac.now
        return real(version)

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
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


@pytest.mark.parametrize("running", [True, False])
def test_a_version_another_hz_installs_meanwhile_gets_its_own_first_start(mac, running):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    desktop.install_desktop("99.0.0", mac.executable)
    mac.open = running
    if running:
        assert previous.put_back(__version__) is None
    else:
        with pytest.raises(desktop.DesktopInstallationError, match="did not start"):
            previous.put_back(__version__)
    assert mac.release == "99.0.0"
    assert desktop_update_settled(mac.home, "99.0.0") is None
    assert len(mac.kept()) == 1


def test_two_that_saw_the_new_app_fail_both_say_that_the_old_one_is_back(mac):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    assert previous.put_back(__version__) == previous.put_back(__version__) == mac.bundle
    assert mac.release == OLD


def test_the_way_back_outlives_a_version_nobody_opened(mac, monkeypatch):
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    mac.open = False
    assert desktop.install_desktop("0.0.2", mac.executable, update_only=True) == "updated"
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    mac.crashes = 0.0
    assert hz_app("open")[0] == 1
    assert (mac.release, mac.kept(), mac.trashed()) == (OLD, [], [])


@pytest.mark.parametrize("ran", [True, False], ids=["the new app after it ran", "the old app as hz quit it"])
def test_an_app_that_quits_tells_whether_the_new_one_was_opened(mac, monkeypatch, ran):
    """Both ask for `hz app refresh` as they quit; the old one's was started before the new app was in its place."""
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    begun = mac.bundle.stat().st_ctime + (1 if ran else -1)
    monkeypatch.setattr(previous, "psutil", SimpleNamespace(Process=lambda: SimpleNamespace(create_time=lambda: begun)))
    monkeypatch.setattr(_app, "_eligible_for_refresh", lambda _kernel: False)  # it installs no update by itself
    _app._refresh_after_exit(None, mac.home)
    assert mac.trashed() == ([OLD] if ran else [])
    assert (previous.kept() is None) is ran


def test_the_new_app_stays_beside_the_old_one_until_it_ran(mac, monkeypatch):
    """`hz app install` moves hz's app to /Applications, but the old one goes back to where it was."""
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    system = mac.home / "for everyone"
    system.mkdir()
    monkeypatch.setattr(desktop, "SYSTEM_APPLICATIONS", system)
    assert hz_app("install")[0] == 0
    assert mac.native
    assert previous.put_back(__version__) == mac.bundle
    assert mac.release == OLD
    assert hz_app("install")[0] == 0
    mac.open, mac.opened_at = True, mac.now
    previous.forget()
    mac.open = False
    assert hz_app("install")[0] == 0
    assert (system / mac.bundle.name / "release").read_text() == __version__


def the_next_version_runs(mac):
    mac.crashes, mac.open = None, False
    assert desktop.install_desktop("99.0.0", mac.executable, update_only=True) == "updated"
    mac.open, mac.opened_at = True, mac.now
    assert desktop.install_desktop("99.0.0", mac.executable, update_only=True) == "current"
    assert mac.release == "99.0.0"
    assert mac.kept() == []


@pytest.mark.parametrize("variant", ["electron", "native"])
def test_a_downloaded_app_that_came_back_still_ends_in_the_trash(mac, monkeypatch, variant):
    downloaded(mac, monkeypatch)
    shutil.rmtree(mac.bundle)
    make_bundle(mac.bundle.parent, OLD, variant)
    mac.open = False
    assert hz_app("install")[0] == 0
    assert previous.put_back(__version__) == mac.bundle
    assert (mac.release, mac.record()["release"]) == (OLD, OLD)
    the_next_version_runs(mac)
    assert mac.trashed() == [OLD]


@pytest.mark.parametrize("trash", [True, False], ids=["the Trash takes it", "the Trash does not"])
def test_an_uninstall_deletes_no_app_the_person_had_and_got_back(mac, monkeypatch, trash):
    downloaded(mac, monkeypatch)
    mac.crashes = 0.0
    assert hz_app("install", "--restart")[0] == 1
    mac.open = False
    if not trash:
        (mac.home / ".Trash").rmdir()
    code, said = hz_app("uninstall")
    assert (code, mac.bundle.exists()) == (0, False)
    if trash:
        assert (mac.kept(), mac.trashed()) == ([], [OLD])
    else:
        assert f"macOS did not take it into the Trash: {mac.kept()[0]}/app" in said


def back(mac, monkeypatch, variant="electron", version=OLD):
    """The app the person had downloaded is in its place again, for hz's own did not start."""
    downloaded(mac, monkeypatch)
    shutil.rmtree(mac.bundle)
    make_bundle(mac.bundle.parent, version, variant)
    mac.open = False
    assert hz_app("install")[0] == 0
    assert previous.put_back(__version__) == mac.bundle
    assert (mac.release, mac.kept()) == (version, [])


def runs_and_quits(mac, monkeypatch):
    """It is used, the server looks meanwhile, and as it quits it asks for its update, like after every use."""
    now = SimpleNamespace(create_time=lambda: mac.bundle.stat().st_ctime + 1)
    monkeypatch.setattr(previous, "psutil", SimpleNamespace(Process=lambda: now))
    monkeypatch.setattr(_app, "_eligible_for_refresh", lambda _kernel: False)
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    mac.crashes = None
    assert hz_app("open")[0] == 0
    with suppress(desktop.DesktopInstallationError):  # hz's own version is not tried again
        desktop.install_desktop(__version__, mac.executable, update_only=True)
    previous.forget()  # another hz, which waited for its own app to start, sees this one run
    mac.open = False
    _app._refresh_after_exit(None, mac.home)


@pytest.mark.parametrize(("variant", "version"), [("electron", OLD), ("native", OLD), ("native", __version__)])
def test_an_uninstall_deletes_no_app_that_came_back_and_was_used(mac, monkeypatch, variant, version):
    back(mac, monkeypatch, variant, version)
    for _ in range(2):
        runs_and_quits(mac, monkeypatch)
    assert mac.release == version
    assert hz_app("uninstall")[0] == 0
    assert (mac.kept(), mac.trashed()) == ([], [version])
    assert not (mac.config / previous.RECORD).exists()


def test_an_app_that_came_back_and_was_used_does_so_after_the_next_version_too(mac, monkeypatch):
    back(mac, monkeypatch, "native")
    runs_and_quits(mac, monkeypatch)
    assert desktop.install_desktop("99.0.0", mac.executable, update_only=True) == "updated"
    mac.crashes = 0.0
    assert hz_app("open")[0] == 1
    assert (mac.release, mac.trashed()) == (OLD, [])


@pytest.fixture
def unreadable(monkeypatch):
    """The note of the app before can't be read while this is active."""

    @contextmanager
    def active():
        def refuse(_path):
            raise OSError(errno.EIO, "Input/output error")

        with monkeypatch.context() as now:
            now.setattr(previous, "private_read", refuse)
            yield

    return active


def a_day_later(monkeypatch):
    """Whatever an ended install left goes now."""
    monkeypatch.setattr(_desktop_stale, "STALE_SECONDS", -1)


@pytest.mark.parametrize("trash", [True, False], ids=["the Trash takes it", "the Trash does not"])
def test_a_note_that_can_not_be_read_deletes_no_app(mac, monkeypatch, unreadable, trash):
    """hz can't tell whose app it has replaced then, so none goes for good."""
    downloaded(mac, monkeypatch)
    mac.open = False
    if not trash:
        (mac.home / ".Trash").rmdir()
    with unreadable():
        code, said = hz_app("install")
        assert (code, mac.native) == (0, True)
        if trash:
            assert (mac.kept(), mac.trashed()) == ([], [OLD])
            return
        a_day_later(monkeypatch)
        where = f"{mac.kept()[0]}/app"
        for told in (said, hz_app("install")[1]):
            assert f"may be your own, for hz can't read its note about it: {where}" in told
    assert previous.put_back(__version__) == mac.bundle  # once it can be read again
    assert mac.release == OLD


@pytest.mark.parametrize("trash", [True, False], ids=["the Trash takes it", "the Trash does not"])
def test_an_uninstall_with_a_note_that_can_not_be_read_deletes_no_app(mac, monkeypatch, unreadable, trash):
    back(mac, monkeypatch, "native")
    if not trash:
        (mac.home / ".Trash").rmdir()
    with unreadable():
        code, said = hz_app("uninstall")
        assert (code, mac.bundle.exists()) == (0, False)
        if trash:
            assert (mac.kept(), mac.trashed()) == ([], [OLD])
            assert not (mac.config / previous.RECORD).exists()  # none is here that it could be about
            return
        a_day_later(monkeypatch)
        where = f"{mac.kept()[0]}/app"
        assert f"may be your own, for hz can't read its note about it: {where}" in said
        assert where in hz_app("uninstall")[1]
    (mac.config / previous.RECORD).unlink()
    assert hz_app("install")[0] == 0
    assert (Path(where) / "release").read_text() == OLD


@pytest.mark.parametrize("trash", [True, False], ids=["the Trash takes it", "the Trash does not"])
@pytest.mark.parametrize("why", ["a later hz wrote it", "others may read it"])
def test_an_app_whose_note_can_not_be_read_is_not_forgotten_for_the_next_one(mac, monkeypatch, why, trash):
    mac.open = False
    assert desktop.install_desktop(__version__, mac.executable, update_only=True) == "updated"
    [folder] = mac.kept()
    note = mac.config / previous.RECORD
    if why == "a later hz wrote it":
        note.write_text(note.read_text().replace("{", '{"new": 1, ', 1))
    else:
        note.chmod(0o644)
    shutil.rmtree(mac.bundle)
    make_bundle(mac.bundle.parent, "0.0.3", "electron")  # the person puts another one there, and hz takes it over
    downloaded(mac, monkeypatch)
    if not trash:
        (mac.home / ".Trash").rmdir()
        for _ in range(2):
            code, said = hz_app("install")
            assert (code, mac.release, mac.kept()) == (1, "0.0.3", [folder])
            assert f"could not be moved to the Trash: {folder}/app" in said
        (mac.home / ".Trash").mkdir()
    assert hz_app("install")[0] == 0
    assert (mac.native, mac.trashed()) == (True, [OLD])
    assert previous.put_back(__version__) == mac.bundle  # the note is about the second one now
    assert (mac.release, mac.kept()) == ("0.0.3", [])


def test_a_kill_and_a_note_that_can_not_be_read_delete_no_app_later(mac, monkeypatch, unreadable):
    def killed(*_arguments, **_options):
        raise SystemExit

    downloaded(mac, monkeypatch)
    mac.open = False
    assert hz_app("install")[0] == 0
    with monkeypatch.context() as now:
        now.setattr(desktop, "write_record", killed)  # the old app is on its way back, under its own name
        now.setattr(previous, "clear", killed)
        with pytest.raises(SystemExit):
            previous.put_back(__version__)
    assert [item.name for item in mac.kept()[0].iterdir()] == [mac.bundle.name]
    a_day_later(monkeypatch)
    with unreadable():
        assert hz_app("install")[0] == 0
    assert previous.put_back(__version__) == mac.bundle
    assert mac.release == OLD


def test_a_way_back_that_fails_at_its_first_move_deletes_no_app(mac, monkeypatch, unreadable):
    """And from then on the note can't be read."""
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    downloaded(mac, monkeypatch)
    mac.open, rename, broken = False, Path.rename, []
    assert hz_app("install")[0] == 0
    [folder] = mac.kept()

    def full(path, target):
        if path == folder / "app" and not broken:
            broken.append(unreadable())
            broken[0].__enter__()
            raise OSError(errno.EIO, "Input/output error")
        return rename(path, target)

    with monkeypatch.context() as now:
        now.setattr(Path, "rename", full)
        mac.crashes = 0.0
        code, said = hz_app("open")
    a_day_later(monkeypatch)
    assert (code, mac.native, mac.trashed()) == (1, True, [])
    assert f"It is still in {folder}/app." in said
    hz_app("install")
    broken[0].__exit__(None, None, None)
    assert hz_app("open")[0] == 1
    assert (mac.release, mac.open) == (OLD, True)


def test_a_downloaded_app_after_a_kill_before_the_swap_still_ends_in_the_trash(mac, monkeypatch):
    def killed(*_arguments, **_options):
        raise SystemExit

    downloaded(mac, monkeypatch)
    mac.open = False
    with monkeypatch.context() as now:
        now.setattr(desktop, "_install_candidate", killed)
        with pytest.raises(SystemExit):
            desktop.install_desktop(__version__, mac.executable)
    assert mac.release == OLD
    the_next_version_runs(mac)
    assert mac.trashed() == [OLD]


def test_a_downloaded_app_opened_in_the_middle_still_ends_in_the_trash(mac, monkeypatch):
    downloaded(mac, monkeypatch)
    mac.open, clear = False, Unowned.clear

    def opened(self):
        clear(self)
        mac.open = True  # a double-click just before the swap

    with monkeypatch.context() as now:
        now.setattr(Unowned, "clear", opened)
        assert hz_app("install")[0] == 1
    assert (mac.release, mac.open) == (OLD, True)
    the_next_version_runs(mac)
    assert mac.trashed() == [OLD]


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
    assert (mac.kept(), mac.trashed()) == ([], [OLD])
    assert not (mac.config / previous.RECORD).exists()


def test_an_uninstall_says_where_the_old_app_is_if_the_trash_does_not_take_it(mac):
    mac.open = False
    desktop.install_desktop(__version__, mac.executable, update_only=True)
    (mac.home / ".Trash").rmdir()
    code, said = hz_app("uninstall")
    [folder] = mac.kept()
    assert code == 0
    assert f"macOS did not take it into the Trash: {folder}/app" in said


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
