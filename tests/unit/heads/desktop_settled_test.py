"""An app that did not start here, or needs a newer macOS, is not tried again by itself, and everything says why.

The installer, the web server's looks, the page's status, the holds and the cache are hz's own. GitHub, the processes
and the clock are fakes.
"""

import errno
import importlib.util
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import Status, __version__
from heinzel.heads import _desktop_bundle, _desktop_release, _desktop_seal
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_previous as previous
from heinzel.heads._desktop_ahead import AppAhead
from heinzel.heads._desktop_behind import AppBehind
from heinzel.heads.cli import _app, _app_closing
from heinzel.heads.web import _auto_update, _updates
from heinzel.kernel import HeadRefresh
from heinzel.kernel._desktop_app import read_bundle
from heinzel.kernel._desktop_update_failure import desktop_update_started
from heinzel.modules.system import _render
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system._render import render_update
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from heinzel.modules.system.updater import _update_heads, _update_steps
from heinzel.modules.system.updater._update_steps import _app_words
from heinzel.services.core import _desktop_update_settled
from heinzel.services.core._desktop_update_settled import desktop_update_settled, settle_desktop_update
from tests.unit.heads.desktop_installation_test import local_installation
from tests.unit.heads.desktop_previous_test import OLD, back, hz_app, mac, too_old

pytestmark = pytest.mark.unit
__all__ = ["local_installation", "mac"]
START = datetime(2026, 12, 24, 8, tzinfo=UTC)
TOO_NEW = "The Heinzelmännchen app needs macOS 15.0 or newer."
NOT_STARTED = "The new Heinzelmännchen app did not start on this Mac."
ENDS = pytest.mark.parametrize("macos", [True, False], ids=["macOS is too old", "it did not start"])


class Server(_auto_update.AutoUpdater):
    """The updater's part for the app, with a clock of its own; it has no update of hz to speak of."""

    def __init__(self, mac, folder, monkeypatch) -> None:
        self.now, self._version = START, __version__
        self._app_ahead, self._app_overdue = AppAhead(), None
        self._app_behind = AppBehind(folder, self._seconds)
        entry = SimpleNamespace(tool_entrypoints=lambda: [mac.executable])
        self._kernel = SimpleNamespace(resolve=lambda _: entry)
        monkeypatch.setattr(_updates.time, "time", self._seconds)

    def _clock(self):
        return self.now

    def _seconds(self):
        return self.now.timestamp()

    def looks(self, days):
        """What the page is told after each look, every quarter of an hour."""
        for _ in range(4 * 24 * days):
            self._refresh_desktop()
            yield _updates._desktop_status(lambda: self._app_ahead.holds(self._version, self.now))
            self.now += timedelta(minutes=15)


@pytest.fixture
def server(mac, monkeypatch, tmp_path):
    monkeypatch.setenv("HZ_CACHE_DIR", str(tmp_path / "cache"))

    def signed(version, directory, _reporter):
        server.downloads += 1
        archive = directory / f"heinzel-desktop-swift-{version}-darwin-arm64.tar.gz"
        archive.write_text(version)
        return archive

    def status(_schedule):
        found = SimpleNamespace(message=None, development=None, update_app=False)
        found.model_copy = lambda update: SimpleNamespace(**(vars(found) | update))
        return found

    monkeypatch.setattr(_desktop_release, "_fetch_signed", signed)
    monkeypatch.setattr(_desktop_release, "_refuse_withdrawn", lambda *_: None)
    monkeypatch.setattr(desktop, "fetch_archive", _desktop_release.fetch_archive)
    for module in (_updates, _auto_update):
        monkeypatch.setattr(module, "desktop_app_here", lambda: read_bundle(mac.bundle))
    monkeypatch.setattr(_updates, "may_replace_app", lambda _path: True)
    monkeypatch.setattr(_updates._github_limit, "waits_until", lambda _now: None)
    monkeypatch.setattr(_auto_update, "platform", SimpleNamespace(system=lambda: "Darwin"))
    monkeypatch.setattr(_auto_update, "desktop_isolated", lambda: False)
    monkeypatch.setattr(_auto_update.Schedule, "status", status)
    monkeypatch.setattr(_auto_update.Schedule, "dismiss", status)
    server = Server(mac, tmp_path, monkeypatch)
    server.downloads = 0
    return server


def test_a_version_that_did_not_start_is_not_started_again_by_itself(mac, server):
    mac.crashes, restarts = 0.0, []
    for status in server.looks(7):
        if status.behind and not status.held:  # the page's countdown ends: POST /update-status/desktop?automatic=true
            assert desktop_update_started(mac.home, __version__, server.now.timestamp())
            assert hz_app("install", "--restart")[0] == 1
            restarts.append(server.now)
    assert len(restarts) == 1, f"the person's app was quit {len(restarts)} times in a week"
    assert (status.behind, status.held) == (True, True)  # the page offers the button, and starts no countdown
    assert (status.waits_for, status.next_try_at) == (NOT_STARTED, None)
    said = server.status()
    assert said.message == f"{NOT_STARTED} The app you had ({OLD}) is back. hz tries its next version by itself."
    assert said.update_app
    mac.crashes = None
    assert hz_app("install", "--restart")[0] == 0  # the button
    assert mac.native
    assert desktop_update_settled(mac.home, __version__) is None


def test_each_version_that_did_not_start_is_told_until_it_was_read(mac, server, monkeypatch):
    mac.crashes = 0.0
    for version in (__version__, "99.0.0"):
        for module in (_app, _app_closing, _updates):
            monkeypatch.setattr(module, "__version__", version)
        server._version = version
        mac.happened.clear()
        for status in server.looks(2):
            if status.behind and not status.held:
                assert desktop_update_started(mac.home, version, server.now.timestamp())
                assert hz_app("install", "--restart")[0] == 1
        assert mac.happened[0] == "quit"
        said = server.status().message
        assert said is not None, f"the app was quit and opened again for {version}, and nobody says why"
        assert "did not start" in said
        server.dismiss()
        assert [*server.looks(1)]
        assert server.status().message is None


def nobody_watches(mac, server, monkeypatch, why):
    """The page restarts the app for its update, and what goes wrong is said to a terminal nobody has."""

    def refuse(bundle):
        if read_bundle(bundle).variant == "electron":
            raise OSError(errno.ENOSPC, why) if "disk" in why else _desktop_seal.ForeignAppError(why)

    monkeypatch.setattr(desktop, "require_download", refuse)
    monkeypatch.setattr(_desktop_seal, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    monkeypatch.setattr(_auto_update, "is_open", mac.running)
    mac.crashes, terminal = 0.0, []
    for status in server.looks(2):
        if status.behind and not status.held:
            assert desktop_update_started(mac.home, __version__, server.now.timestamp())
            code, said = hz_app("install", "--restart")
            assert code == 1
            terminal.append(said)
    assert (mac.native, mac.open, len(terminal)) == (True, False, 1)
    return terminal[0]


def the_doctor_says(mac):
    return [check.detail for check in desktop_app_checks(__version__, read_bundle(mac.bundle), mac.home)]


@pytest.mark.parametrize("why", ["it was changed", "the disk is full"])
def test_browser_and_doctor_say_what_nobody_read_in_the_terminal(mac, server, monkeypatch, why):
    said = nobody_watches(mac, server, monkeypatch, why)
    where = "It is in the Trash, as " if why == "it was changed" else f"It is still in {mac.kept()[0]}/app."
    assert where in said
    assert said.endswith(server.status().message)  # word for word, after the steps of the install
    assert not server.status().update_app  # the app is this hz's own: no button brings another
    told = server.status().message
    assert the_doctor_says(mac) == [told]
    assert hz_app("open") == (1, told)  # also where the old app went at an earlier try
    assert server.status().message == told
    server.dismiss()
    assert [*server.looks(1)]
    assert server.status().message is None  # read once
    assert the_doctor_says(mac) != []


@pytest.mark.parametrize("why", ["it was changed", "the disk is full"])
@pytest.mark.parametrize("seen", ["the server looks", "it quits", "hz app open"])
def test_nothing_is_said_any_more_once_the_new_app_ran(mac, server, monkeypatch, why, seen):
    nobody_watches(mac, server, monkeypatch, why)
    mac.crashes = None
    if seen == "hz app open":
        assert hz_app("open")[0] == 0
    elif seen == "the server looks":
        mac.open, mac.opened_at = True, mac.now
        assert [*server.looks(1)]
    else:
        after = SimpleNamespace(create_time=lambda: mac.bundle.stat().st_ctime + 1)
        monkeypatch.setattr(previous, "psutil", SimpleNamespace(Process=lambda: after))
        monkeypatch.setattr(_app, "_eligible_for_refresh", lambda _kernel: False)
        _app._refresh_after_exit(None, mac.home)
    assert (the_doctor_says(mac), server.status().message) == ([], None)
    assert (mac.kept(), mac.trashed()) == ([], [OLD])


def test_nothing_is_said_of_an_app_of_the_same_version_that_is_back(mac, monkeypatch):
    """The person had downloaded this hz's own version, and that one runs here."""
    back(mac, monkeypatch, "native", __version__)
    assert the_doctor_says(mac) == []


def test_an_old_macos_is_told_once_and_truthfully(mac, server, monkeypatch, caplog):
    too_old(monkeypatch)
    caplog.set_level(logging.INFO, logger="heinzel.heads.web._auto_update")
    status = [*server.looks(5)][-1]
    assert (server.downloads, mac.happened, mac.release) == (1, [], OLD)
    assert (
        len([record for record in caplog.records if record.levelno >= logging.WARNING and "auto" in record.name]) == 1
    )
    assert (status.behind, status.held, status.waits_for, status.next_try_at) == (False, False, TOO_NEW, None)
    said = server.status()
    assert said.message == (
        f"{TOO_NEW} So the Mac app stays at {OLD}. Heinzel in the browser goes on being updated: hz ui open."
    )
    assert not said.update_app  # a button could not help
    server.dismiss()
    for version in ("99.0.0", "99.1.0"):  # the next hz, whose app needs the same macOS
        server._version = version
        assert [*server.looks(2)]
        assert server.downloads == 1
        assert server.status().message is None


@pytest.mark.parametrize("here", ["14.8", "15.0", "15.1", "26.0"])
@pytest.mark.parametrize("version", [__version__, "99.0.0"])
def test_an_app_that_needed_a_newer_macos_comes_once_that_is_here(mac, server, monkeypatch, here, version):
    mac.open = False
    too_old(monkeypatch)
    assert [*server.looks(1)]
    assert not mac.native
    newer = SimpleNamespace(mac_ver=lambda: (here, ("", "", ""), "arm64"))
    monkeypatch.setattr(_desktop_bundle, "platform", newer)
    monkeypatch.setattr(_desktop_update_settled, "platform", newer)
    server._version = version
    assert [*server.looks(1)]
    comes = here != "14.8"  # another macOS, and still too old
    assert mac.native is comes
    assert comes or server.downloads == 1


def fail(mac, monkeypatch, *, macos: bool) -> str:
    """Settle this hz's app the way it happens; what is said of it."""
    if macos:
        too_old(monkeypatch)
    mac.crashes = 0.0
    assert hz_app("install", "--restart")[0] == 1
    return TOO_NEW if macos else NOT_STARTED


@ENDS
def test_doctor_says_that_the_app_stays_and_promises_no_other_try(mac, monkeypatch, macos):
    reason = fail(mac, monkeypatch, macos=macos)
    [check] = desktop_app_checks(__version__, read_bundle(mac.bundle), mac.home)
    assert check.status is (Status.UP if macos else Status.DEGRADED)
    assert f"stays at {OLD}: {reason}" in check.detail
    assert "tries again" not in check.detail
    assert bool(check.fix) is not macos


@ENDS
@pytest.mark.parametrize("known", [False, True])
def test_an_update_of_hz_says_so_and_does_not_try_what_is_settled(mac, monkeypatch, macos, known):
    if known:
        reason = fail(mac, monkeypatch, macos=macos)
    asked = []

    def install(**_restart):
        nonlocal reason
        asked.append("install")
        reason = fail(mac, monkeypatch, macos=macos)
        return 1, "two lines\nof the installer"

    heads = _update_heads.UpdateHeads.__new__(_update_heads.UpdateHeads)
    heads._home, heads._lifecycle, heads._web = mac.home, None, None
    monkeypatch.setattr(heads, "_desktop", install, raising=False)
    monkeypatch.setattr(heads, "_desktop_installed", lambda: True)
    app = _update_heads.App(OLD, running=True, variant="electron")
    monkeypatch.setattr(heads, "_desktop_state", lambda: app)
    assert heads._app_comes_along(__version__) is not known
    result = UpdateResult(
        before=OLD, after=__version__, latest=__version__, pinned_to=None, updated=True, message="", next=[]
    )
    head = heads._app_head(result, app, (True, True, False))
    assert asked == ([] if known else ["install"])
    assert head.detail.startswith(f"The Mac app stays at {OLD}: {reason}")
    assert "hz app install` again" not in head.detail
    assert _app_words(head) == head.detail.removesuffix(".")
    shown = render_update(result.model_copy(update={"heads": [head]})).plain
    assert " ".join(reason.split()[:4]) in " ".join(shown.split())
    assert ("Finished with warnings" in shown) is not macos
    [beside] = heads._refresh_heads(__version__, core_changed=False)
    assert (beside.status, beside.detail) == (head.status, head.detail)


def test_an_hz_updated_in_place_shows_its_update(monkeypatch):
    """Its own `_update_steps` is in memory since its list of steps began; `_render` comes from the new files."""
    monkeypatch.delattr(_update_steps, "APP_STAYS")
    spec = importlib.util.spec_from_file_location("heinzel.modules.system._render_of_the_new_files", _render.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    detail = "Updated by `hz app install`."
    head = HeadRefresh(head="desktop", status="verified", version="1.0.0", detail=detail, before=OLD)
    result = UpdateResult(
        before=OLD, after="1.0.0", latest="1.0.0", pinned_to=None, updated=True, message="", next=[], heads=[head]
    )
    assert f"{OLD} → 1.0.0" in fresh.render_update(result).plain


def test_a_note_that_can_not_be_written_or_read_settles_nothing(mac):
    note = mac.home / _desktop_update_settled.UPDATE_SETTLED
    settle_desktop_update(mac.home, "1.0.0", "It did not start.")
    assert desktop_update_settled(mac.home, "1.0.0") is not None
    assert desktop_update_settled(mac.home, "1.0.1") is None
    for damaged in (b"", b"{}", b"\xff", b'{"version": 1}'):
        note.write_bytes(damaged)
        assert desktop_update_settled(mac.home, "1.0.0") is None
    note.unlink()
    note.mkdir()
    settle_desktop_update(mac.home, "1.0.0", "It did not start.")
    assert desktop_update_settled(mac.home, "1.0.0") is None
