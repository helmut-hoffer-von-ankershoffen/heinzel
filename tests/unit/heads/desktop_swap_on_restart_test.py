"""The app's own update on 22 December, 10:10 (bead bc8p1): quit, not replaced, and the old app opened again.

The installer runs for real on a throwaway home; only the download, the quit, the process list, `open` and its two calls
into macOS's library are fakes.
"""

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel import Status, __version__
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous, _desktop_seal
from heinzel.heads import _desktop_widget as widget
from heinzel.heads.cli import _app, _app_closing
from heinzel.kernel._desktop_app import read_bundle
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from tests._desktop_app import no_mac_library
from tests.unit.heads.desktop_installation_test import local_installation

pytestmark = pytest.mark.unit
FAILED = Path(".config/heinzel/desktop-update-failed.json")
__all__ = ["local_installation"]


class Mac:
    """The open app: once it quits, `ps` no longer names it, but its processes take three more looks to end."""

    def __init__(self) -> None:
        self.open, self.ending, self.happened = True, 0, []
        self.foreign = False

    def signature(self, _bundle: Path) -> None:
        """These bundles are no real apps; what real ones need is tested in `desktop_seal_test`."""
        if self.foreign:
            reason = "it is not signed by this project."
            raise _desktop_seal.ForeignAppError(reason)

    def quit(self, _bundle: Path) -> bool:
        self.happened.append("quit")
        self.open, self.ending = False, 3
        return True

    def in_use(self, _bundle: Path) -> bool:
        if self.open:
            return True
        self.ending = max(0, self.ending - 1)
        return self.ending > 0


@pytest.fixture
def mac(local_installation, monkeypatch, tmp_path):
    executable, bundle, _config = local_installation
    monkeypatch.setenv("HOME", str(tmp_path))
    no_mac_library(monkeypatch)  # on a Mac too: many of these tests name the platform "Darwin" on Linux
    desktop.install_desktop("0.0.1", executable, home=tmp_path)
    found, fetch = Mac(), desktop.fetch_archive

    def fetched(*args, **kwargs):
        found.happened.append("download")
        return fetch(*args, **kwargs)

    def opened(location):
        found.happened.append(f"open {(location / 'release').read_text()}")
        found.open = True

    monkeypatch.setattr(desktop, "fetch_archive", fetched)
    monkeypatch.setattr(desktop, "_in_use", found.in_use)
    monkeypatch.setattr(widget, "in_use", found.in_use)
    monkeypatch.setattr(widget, "can_stage", lambda _bundle: False)
    monkeypatch.setattr(desktop, "is_open", lambda _bundle: found.open)
    monkeypatch.setattr(_app_closing, "own_copy_open", lambda _bundle: found.open)
    monkeypatch.setattr(desktop, "quit_app", found.quit)
    monkeypatch.setattr(desktop, "VERSION", SimpleNamespace(fullmatch=lambda _version: True))
    monkeypatch.setattr(_app, "_launch", opened)
    monkeypatch.setattr(_desktop_seal, "require_release", found.signature)
    monkeypatch.setattr(_app, "desktop_executable", lambda _kernel: executable)
    monkeypatch.setattr(_app.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(_desktop_previous, "STEADY_SECONDS", 0.0)
    found.bundle = bundle
    return found


def update():
    error = Console(stderr=True, width=200, record=True)
    group = _app.desktop_group(None, Console(width=200, record=True), error)  # type: ignore[arg-type]
    return CliRunner().invoke(group, ["install", "--restart"]).exit_code, error


def test_the_new_app_is_in_place_before_the_app_opens_again(mac, tmp_path):
    code, error = update()
    assert code == 0, error.export_text()
    assert mac.happened == ["download", "quit", f"open {__version__}"]
    assert not (tmp_path / FAILED).exists()


def test_an_app_whose_update_cannot_be_downloaded_is_never_quit(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "fetch_archive", offline)
    code, _ = update()
    assert (code, mac.happened, mac.open) == (1, [], True)
    assert json.loads((tmp_path / FAILED).read_text())["reason"] == "GitHub did not answer."


@pytest.mark.parametrize("place", ["with a record", "without a record"])
def test_an_app_that_is_not_ours_leaves_the_present_one_open_and_unchanged(mac, monkeypatch, tmp_path, place):
    if place == "without a record":
        (tmp_path / ".config/heinzel" / desktop._RECEIPT).unlink()
        (tmp_path / ".config/heinzel" / desktop._BINDING).unlink()
        monkeypatch.setattr(desktop, "not_genuine", lambda _bundle: None)
    mac.foreign = True
    monkeypatch.setattr(desktop, "_prepare_for_gatekeeper", lambda bundle, **_: mac.signature(bundle))
    code, error = update()
    assert (code, mac.happened, mac.open) == (1, ["download"], True)
    assert (mac.bundle / "release").read_text() == "0.0.1"
    assert "was not installed: it is not signed by this project" in " ".join(error.export_text().split())
    assert "not signed by this project" in json.loads((tmp_path / FAILED).read_text())["reason"]


def test_processes_that_never_end_leave_the_old_app_open_and_the_reason_on_record(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(_app_closing, "ended", lambda _bundle: False)
    code, _ = update()
    assert code == 1
    assert mac.happened == ["download", "quit", "open 0.0.1"]
    assert "is open" in json.loads((tmp_path / FAILED).read_text())["reason"]


def test_an_app_that_stays_open_is_left_alone_and_the_reason_is_on_record(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(desktop, "quit_app", lambda _bundle: False)
    code, _ = update()
    assert (code, mac.happened) == (_app.RESTART_DEFERRED, ["download"])
    assert "still open" in json.loads((tmp_path / FAILED).read_text())["reason"]
    assert not list(mac.bundle.parent.glob(".heinzel-desktop-*"))


@pytest.mark.parametrize("quits_later", [True, False])
def test_an_app_that_refuses_stays_as_it_is_and_is_never_opened_again(mac, monkeypatch, tmp_path, quits_later):
    def refuse(_bundle):
        mac.open = not quits_later  # the person quits it a moment after the refusal

    monkeypatch.setattr(desktop, "quit_app", refuse)
    code, error = update()
    assert (code, mac.happened) == (_app.RESTART_DEFERRED, ["download"])
    assert (mac.bundle / "release").read_text() == "0.0.1"
    assert error.export_text().count("is in use, so it was not replaced and stays open.") == 1
    assert "is in use" in json.loads((tmp_path / FAILED).read_text())["reason"]


def offline(*_args, **_kwargs):
    msg = "offline"
    raise desktop.DesktopInstallationError(msg, desktop.say.Problem("GitHub did not answer.", "Try again."))


def record(tmp_path):
    return json.loads((tmp_path / FAILED).read_text())


@pytest.mark.parametrize(
    "place", ["the user's own folder on an administrator's Mac", "without a record", "interrupted"]
)
def test_wherever_the_app_is_it_stays_open_until_the_new_one_is_here(mac, monkeypatch, tmp_path, place):
    config = tmp_path / ".config/heinzel"
    if place == "without a record":  # from a download, or its own updater replaced it
        (config / desktop._RECEIPT).unlink()
        (config / desktop._BINDING).unlink()
        monkeypatch.setattr(desktop, "not_genuine", lambda _bundle: None)
        (tmp_path / ".Trash").mkdir()
    elif place == "interrupted":
        (config / desktop._JOURNAL).write_text("{}")
    else:
        system = tmp_path / "system-Applications"
        system.mkdir()
        monkeypatch.setattr(desktop, "SYSTEM_APPLICATIONS", system)
        monkeypatch.setattr(desktop, "system_applications_usable", lambda _path=None: True)
    fetch = desktop.fetch_archive
    monkeypatch.setattr(desktop, "fetch_archive", offline)
    code, _ = update()
    assert (code, mac.happened, mac.open) == (1, [], True)
    assert (record(tmp_path)["restarts"], record(tmp_path)["reason"]) == (0, "GitHub did not answer.")
    monkeypatch.setattr(desktop, "fetch_archive", fetch)
    code, error = update()
    if place == "interrupted":  # this record is damaged, so the install is refused; the old app comes back
        assert mac.happened == ["download", "quit", "open 0.0.1"]
        return
    assert code == 0, error.export_text()
    assert mac.happened == ["download", "quit", f"open {__version__}"]


def test_an_app_this_account_may_not_replace_is_never_quit(mac, monkeypatch, tmp_path):
    for name in (desktop._RECEIPT, desktop._BINDING):
        (tmp_path / ".config/heinzel" / name).unlink()
    monkeypatch.setattr(desktop, "not_genuine", lambda _bundle: None)
    mac.bundle.chmod(0o555)  # as another account's app is to this one
    code, error = update()
    assert (code, mac.happened, mac.open) == (1, [], True)
    assert "another account installed it" in " ".join(error.export_text().split())
    [check] = desktop_app_checks(__version__, read_bundle(mac.bundle), tmp_path)
    assert "another account" in check.detail
    mac.bundle.chmod(0o755)


def test_a_plain_install_that_finds_the_app_open_is_no_failed_update(mac, tmp_path):
    group = _app.desktop_group(None, Console(record=True), Console(stderr=True, record=True))  # type: ignore[arg-type]
    assert CliRunner().invoke(group, ["install"]).exit_code == 1
    assert (mac.happened, mac.open) == ([], True)
    assert not (tmp_path / FAILED).exists()


def test_an_app_that_did_quit_while_another_accounts_copy_runs_comes_back(mac, monkeypatch, tmp_path):
    def quit_here_only(bundle):
        mac.quit(bundle)
        return False  # another session still runs something from the same bundle

    monkeypatch.setattr(desktop, "quit_app", quit_here_only)
    code, _ = update()
    assert (code, mac.happened) == (_app.RESTART_DEFERRED, ["download", "quit", "open 0.0.1"])
    assert record(tmp_path)["restarts"] == 1


def test_only_another_accounts_copy_is_never_asked_to_quit(mac, monkeypatch):
    monkeypatch.setattr(_app_closing, "own_copy_open", lambda _bundle: False)
    code, _ = update()
    assert (code, mac.happened, mac.open) == (1, ["download"], True)


def test_waiting_for_the_end_gives_up_after_its_time(monkeypatch):
    from heinzel.heads import _desktop_closing as closing

    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(widget, "in_use", lambda _bundle: True)
    monkeypatch.setattr(widget, "can_stage", lambda _bundle: False)

    def sleep(seconds):
        clock.now += seconds

    assert closing.ended(Path("/App.app"), wait=5, clock=lambda: clock.now, sleep=sleep) is False
    assert clock.now == pytest.approx(5, abs=0.2)
    monkeypatch.setattr(widget, "can_stage", lambda _bundle: True)  # only the widgets are left: they may stay
    assert closing.ended(Path("/App.app"), wait=5, clock=lambda: clock.now, sleep=sleep) is True


def test_doctor_and_the_update_name_the_failure_until_the_app_followed(mac, tmp_path):
    from heinzel.kernel._desktop_update_failure import desktop_update_failed

    def checks():
        return desktop_app_checks(__version__, read_bundle(mac.bundle), tmp_path)

    assert checks() == []  # behind, but nothing failed: it follows on its own
    desktop_update_failed(tmp_path, __version__, "GitHub did not answer.", time.time(), touched=False)
    [check] = checks()
    assert check.status is Status.DEGRADED
    assert "still 0.0.1" in check.detail
    assert "GitHub did not answer." in check.detail
    assert check.fix == "Run `hz app install --restart`"
    assert update()[0] == 0
    assert checks() == []


@pytest.mark.skipif(sys.platform != "darwin", reason="looks at real macOS processes")
def test_a_process_that_is_ending_still_counts_as_in_use():
    """Why the wait exists: the one check says it is closed while the other can't read it yet."""
    import subprocess

    from heinzel.heads._desktop_native import Native, NativeUnavailableError

    native, seen = Native(), False
    big = "b=bytearray(700*1024*1024)\nfor i in range(0,len(b),4096): b[i]=1\nprint('up',flush=True)\ninput()"
    for _ in range(5):
        child = subprocess.Popen([sys.executable, "-c", big], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert child.stdout is not None
        child.stdout.readline()
        child.terminate()
        while not native.zombie(child.pid):
            try:
                native.executable(child.pid)
            except NativeUnavailableError:
                seen = seen or not native.zombie(child.pid)
        child.communicate()
    assert seen


@pytest.mark.parametrize("network", [True, False])
def test_doctor_really_replaces_a_changed_app_of_the_same_version_or_leaves_it(mac, monkeypatch, tmp_path, network):
    """The real installer: an install of the version that is there already did nothing."""
    mac.open = False
    changed = mac.bundle / "Contents/changed"
    changed.touch()

    def foreign(bundle):
        return "it was changed." if (bundle / "Contents/changed").exists() else None

    monkeypatch.setattr(desktop, "foreign", foreign)
    monkeypatch.setattr(desktop, "inspect_bundle", lambda bundle: _desktop_seal.SealReport(bundle, None, "none", ""))
    monkeypatch.setattr(desktop, "clear_our_quarantine", lambda _bundle: False)
    if not network:
        monkeypatch.setattr(desktop, "fetch_archive", offline)
        with pytest.raises(desktop.DesktopInstallationError, match="nothing was changed"):
            desktop.doctor_desktop(fix=True, home=tmp_path)
        assert changed.exists()
        return
    _, repairs = desktop.doctor_desktop(fix=True, home=tmp_path)
    assert (len(repairs), mac.happened) == (1, ["download"])
    assert not changed.exists()
    assert (mac.bundle / "release").read_text() == "0.0.1"
    assert desktop.doctor_desktop(fix=True, home=tmp_path)[1] == []


def test_an_app_changed_after_its_check_is_never_moved_into_place(mac, monkeypatch, tmp_path):
    """The signature is asked once more, as the last thing before the move."""

    def changed_since(bundle):
        assert mac.happened == ["download", "quit"]  # nothing comes between this and the move
        assert (bundle / "release").read_text() == __version__
        reason = "it was changed since."
        raise _desktop_seal.ForeignAppError(reason)

    monkeypatch.setattr(desktop, "require_download", changed_since)
    code, _ = update()
    assert (code, mac.happened) == (1, ["download", "quit", "open 0.0.1"])
    assert (mac.bundle / "release").read_text() == "0.0.1"
    assert "changed since" in record(tmp_path)["reason"]
