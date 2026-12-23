"""The Mac app's update asks GitHub once: beside an open app, after a failed install and once the limit is used up.

GitHub is a counting fake below the real release check; the installer runs for real on a throwaway home (`mac`).
"""

import errno
import hashlib
import io
import json
import time
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel import __version__
from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_kept, _desktop_seal, _install_channel
from heinzel.heads import _desktop_release as release
from heinzel.heads.cli import _app, _uninstall
from heinzel.heads.web import _auto_update, _updates
from heinzel.heads.web._auto_update import AppAhead, AutoUpdater
from heinzel.kernel import ReleaseSource
from heinzel.kernel._desktop_app import read_bundle
from heinzel.kernel._desktop_update_failure import desktop_update_failure
from heinzel.modules.system import _github
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from heinzel.services.core import _github_limit
from tests.unit.heads.desktop_installation_test import local_installation
from tests.unit.heads.desktop_swap_on_restart_test import mac, update

pytestmark = pytest.mark.unit
__all__ = ["local_installation", "mac"]
START = datetime(2026, 12, 22, 13, 0, tzinfo=UTC)
COMMIT = "a" * 40


class GitHub:
    """A release with its files; it counts each API request and each download, and refuses while `left` is 0."""

    def __init__(self, version):
        self.api, self.downloads, self.left, self.reset = [], [], 60, int(time.time()) + 1500
        name = f"heinzel-desktop-{version}-darwin-arm64.tar.gz"
        body = version.encode()
        producer = {"run_id": 1, "attempt": 1, "source_ref": "refs/heads/main", "workflow": "release-tag.yml"}
        archive = {"name": name, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        manifest = {"schema": 1, "version": version, "commit": COMMIT, "platform": "darwin", "arch": "arm64"}
        self.files = {
            release.MANIFEST_NAME: json.dumps(manifest | {"archive": archive}).encode(),
            release.CORE_MANIFEST_NAME: json.dumps(
                {"version": version, "commit": COMMIT, "producer": producer}
            ).encode(),
            release.PROOF_NAME: b"proof",
            name: body,
        }
        self.version, self.archive = version, name
        self.heads, self.public, self.gone = [], True, 404
        self.missing = False

    def open(self, request, timeout=None):
        url = request if isinstance(request, str) else request.full_url
        if not isinstance(request, str) and request.get_method() == "HEAD":
            self.heads.append(url)
            if self.public is None:
                raise URLError(OSError())
            raise HTTPError(url, 302 if self.public else self.gone, "", Message(), io.BytesIO())
        if not url.startswith("https://api.github.com/"):
            self.downloads.append(url.rsplit("/", 1)[1])
            return io.BytesIO(self.files[self.downloads[-1]])
        self.api.append(url)
        if self.left == 0:
            headers = Message()
            headers["X-RateLimit-Remaining"], headers["X-RateLimit-Reset"] = "0", str(self.reset)
            raise HTTPError(url, 403, "rate limit exceeded", headers, io.BytesIO())
        if self.missing:
            raise HTTPError(url, 404, "Not Found", Message(), io.BytesIO())
        self.left -= 1
        assets = [
            {"name": name, "id": number, "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
            for number, (name, data) in enumerate(self.files.items(), 1)
        ]
        found = {"tag_name": f"v{self.version}", "draft": False, "prerelease": "rc" in self.version, "assets": assets}
        return io.BytesIO(json.dumps(found).encode())


@pytest.fixture
def github(mac, monkeypatch):
    """The real release check over the fake; the attestation and the build record are covered elsewhere."""
    found = GitHub(__version__)
    monkeypatch.setattr(release, "VERSION", SimpleNamespace(fullmatch=lambda _version: True))
    monkeypatch.setattr(release.shutil, "which", lambda _name: "/fixture/gh")
    monkeypatch.setattr(release, "build_opener", lambda *_handlers: found)
    monkeypatch.setattr(_install_channel, "release_source", lambda _settings: ReleaseSource())  # no signed file
    monkeypatch.setattr(release, "_verify", lambda *_args: None)
    monkeypatch.setattr(release, "_check_producer", lambda *_args: None)

    def fetch(version, directory, reporter=desktop.SILENT, **_flavor):
        return release.fetch_archive(version, directory, reporter)  # these bundles are Electron

    monkeypatch.setattr(desktop, "fetch_archive", fetch)
    monkeypatch.setattr(_auto_update.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_auto_update, "desktop_isolated", lambda: False)
    app = SimpleNamespace(path=str(mac.bundle), version="0.0.1", variant="electron")
    monkeypatch.setattr("heinzel.heads._desktop_ahead.desktop_app_here", lambda: app)
    monkeypatch.setattr(_updates, "desktop_app_here", lambda: app)
    return found


class Server:
    """What `_refresh_desktop` needs of the web server's updater, with a clock of its own."""

    _app_refreshes = AutoUpdater._app_refreshes

    def __init__(self):
        self.now, self._version, self._app_ahead = START, __version__, AppAhead()
        self.looked_unseen = []
        entry = _app.desktop_executable(None)  # type: ignore[arg-type] - the fixture's
        self._kernel = SimpleNamespace(resolve=lambda _: SimpleNamespace(tool_entrypoints=lambda: [entry]))

    def _clock(self):
        return self.now

    def _restart_unseen(self, version, _now):
        self.looked_unseen.append(version)

    def check(self, minutes):
        for _ in range(minutes):
            AutoUpdater._refresh_desktop(self)  # type: ignore[arg-type]
            self.now += timedelta(minutes=1)


@pytest.mark.parametrize("opened", [True, False])
def test_beside_a_waiting_update_a_closed_app_is_fetched_and_not_said_to_be_open(mac, github, monkeypatch, opened):
    monkeypatch.setattr(
        _auto_update, "desktop_app_here", lambda: SimpleNamespace(path=str(mac.bundle), version="0.0.1")
    )
    monkeypatch.setattr(_auto_update, "is_open", lambda _bundle: opened)
    server = Server()
    AutoUpdater._fetch_desktop(server)  # type: ignore[arg-type]
    assert _desktop_kept.ready(__version__, "electron")
    assert server.looked_unseen == (["0.0.1"] if opened else [])


@pytest.mark.parametrize("network", [True, None])
def test_two_hours_beside_an_open_app_cost_one_lookup_and_one_download(mac, github, network):
    server = Server()
    server.check(120)
    asked = len(github.api)
    assert server.looked_unseen == ["0.0.1"] * 120  # each time whether nobody would see the restart
    assert asked == 2  # one lookup: the release's facts before and after the download, which must agree
    assert github.downloads.count(github.archive) == 1
    assert (mac.open, mac.happened) == (True, [])
    assert github.heads == []
    github.left, github.public = 0, network  # the network may be gone at the countdown's end
    code, error = update()
    assert code == 0, error.export_text()
    assert mac.happened == ["quit", f"open {__version__}"]
    assert (len(github.api), github.downloads.count(github.archive)) == (asked, 1)
    assert not _desktop_kept.ready(__version__, "electron")  # installed: nothing keeps 100 MB


def test_an_install_that_fails_after_the_download_does_not_download_again(mac, github, monkeypatch):
    monkeypatch.setattr(desktop, "quit_app", lambda _bundle: False)
    for _ in range(3):
        assert update()[0] == _app.RESTART_DEFERRED
    assert (len(github.api), github.downloads.count(github.archive)) == (2, 1)


@pytest.mark.parametrize("gone", [404, 410, 451])
def test_a_release_withdrawn_since_is_never_installed_from_the_kept_download(mac, github, tmp_path, gone):
    server = Server()
    server.check(1)
    github.public, github.gone = False, gone
    code, error = update()
    assert (code, mac.open, mac.happened) == (1, True, [])
    assert "was withdrawn: its release is no longer public" in error.export_text()
    assert github.heads == [
        f"https://github.com/{release.REPOSITORY}/releases/download/v{__version__}/{github.archive}"
    ]
    assert not _desktop_kept.ready(__version__, "electron")
    assert "withdrawn" in desktop_update_failure(tmp_path, __version__).reason


@pytest.mark.parametrize("command", ["app", "system"])
def test_an_uninstall_removes_the_kept_download(mac, github, monkeypatch, command):
    Server().check(1)
    assert _desktop_kept.ready(__version__, "electron")
    if command == "app":
        mac.open = False
        group = _app.desktop_group(None, Console(), Console(stderr=True))  # type: ignore[arg-type]
        assert CliRunner().invoke(group, ["uninstall"]).exit_code == 0
    else:
        result = SimpleNamespace(model_dump_json=lambda: "{}")
        service = SimpleNamespace(uninstall=lambda **_: result)
        kernel = SimpleNamespace(resolve_builtin_service=lambda *_: service)
        monkeypatch.setattr(_uninstall, "boot", lambda **_: kernel)
        assert _uninstall.main(["--yes", "--json"]) == 0
    assert not _desktop_kept._folder().exists()


def test_a_damaged_kept_download_is_fetched_again(mac, github):
    server = Server()
    server.check(1)
    [kept] = _desktop_kept._folder().glob("*.tar.gz")
    kept.write_bytes(b"damaged")
    code, error = update()
    assert code == 0, error.export_text()
    assert github.downloads.count(github.archive) == 2


def test_after_a_refusal_every_part_of_hz_waits_until_githubs_time_and_says_so(mac, github, tmp_path):
    github.left = 0
    server = Server()
    server.now = datetime.now(UTC)
    server.check(20)
    assert len(github.api) == 1
    with pytest.raises(_github.RateLimitedError) as caught:
        _github.get_json(f"{_github.GITHUB_API}/repos/o/r", None, 1.0)  # the release and plugin checks
    assert caught.value.reset == github.reset
    when = _github_limit.clock(github.reset)
    page = _updates._desktop_status()
    assert page is not None
    assert (page.held, page.waits_for) == (True, _github_limit.USED_UP)
    assert page.next_try_at == datetime.fromtimestamp(github.reset, UTC)

    code, error = update()  # a person's own try asks nothing either, and leaves the app open
    assert (code, len(github.api), mac.open) == (1, 1, True)
    assert f"after {when}" in error.export_text()
    failure = desktop_update_failure(tmp_path, __version__)
    assert failure is not None
    assert failure.next_try == github.reset
    [check] = desktop_app_checks(__version__, read_bundle(mac.bundle), tmp_path)
    assert f"{_github_limit.USED_UP} (hz tries again on its own after {when})" in check.detail


def test_it_goes_on_after_githubs_time(mac, github, monkeypatch):
    github.left = 0
    server = Server()
    server.now = datetime.now(UTC)
    server.check(1)
    github.left, server.now = 60, datetime.fromtimestamp(github.reset + 1, UTC)
    monkeypatch.setattr(_github_limit.time, "time", lambda: github.reset + 1.0)
    server.check(1)
    assert github.downloads.count(github.archive) == 1


@pytest.mark.parametrize(
    ("status", "headers", "wait"),
    [
        (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1600"}, 600),
        (403, {"Retry-After": "60"}, 60),
        (429, {}, _github_limit.UNNAMED),
        (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "999999"}, _github_limit.LONGEST),
        (403, {"X-RateLimit-Remaining": "12"}, None),  # no permission: not the limit
        (404, {}, None),
    ],
)
def test_only_the_limit_makes_hz_wait_and_never_for_longer_than_its_hour(status, headers, wait):
    until = _github_limit.refused(status, headers, now=1000.0)
    assert until == (None if wait is None else 1000.0 + wait)
    assert _github_limit.waits_until(1001.0) == until
    assert _github_limit.waits_until(1000.0 + _github_limit.LONGEST) is None


class Signed:
    """The release source with a signed channel file that names the app."""

    def __init__(self, archive, body, **changes):
        self.named = {"name": archive, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)} | changes

    def signed_app(self, version, flavor, timeout):
        assert (version, flavor) == (__version__, "electron")
        return self.named["name"], self.named["sha256"], self.named["size"]


def test_an_app_the_channel_file_names_needs_no_api_and_no_github_cli(mac, github, monkeypatch):
    signed = Signed(github.archive, github.files[github.archive])
    monkeypatch.setattr(_install_channel, "release_source", lambda _settings: signed)
    monkeypatch.setattr(release.shutil, "which", lambda _name: None)
    code, error = update()
    assert code == 0, error.export_text()
    assert (github.api, github.downloads) == ([], [github.archive])


@pytest.mark.parametrize("changes", [{"sha256": "0" * 64}, {"size": 1}, {"size": 99}])
def test_a_download_that_is_not_what_was_signed_is_refused_and_no_way_around_is_tried(
    mac, github, monkeypatch, changes
):
    signed = Signed(github.archive, github.files[github.archive], **changes)
    monkeypatch.setattr(_install_channel, "release_source", lambda _settings: signed)
    assert update()[0] == 1
    assert (github.api, mac.open, _desktop_kept.ready(__version__, "electron")) == ([], True, False)


@pytest.fixture
def changed(mac, monkeypatch, tmp_path):
    """An installed app of this very version that somebody changed; it is closed, so the doctor may replace it."""
    mac.open = False
    assert update()[0] == 0
    mark = mac.bundle / "Contents/changed"
    mark.touch()
    monkeypatch.setattr(desktop, "foreign", lambda b: "it was changed." if (b / "Contents/changed").exists() else None)
    monkeypatch.setattr(desktop, "inspect_bundle", lambda b: _desktop_seal.SealReport(b, None, "none", ""))
    monkeypatch.setattr(desktop, "clear_our_quarantine", lambda _bundle: False)
    return lambda: desktop.doctor_desktop(fix=True, home=tmp_path)


def _withdrawn(_monkeypatch, github):
    github.missing = True


def _offline(monkeypatch, _github):
    def fail(*_args, **_kwargs):
        raise URLError(OSError())

    monkeypatch.setattr(release, "build_opener", lambda *_handlers: SimpleNamespace(open=fail))
    monkeypatch.setattr(release, "RETRY_PAUSE", 0)


def _never_notarized(monkeypatch, _github):
    def refuse(_bundle):
        reason = "Apple's notarization of it can't be confirmed."
        raise _desktop_seal.ForeignAppError(reason)

    monkeypatch.setattr(desktop, "require_download", refuse)


def _limited(_monkeypatch, github):
    github.left = 0


@pytest.mark.parametrize(
    ("trouble", "advice"),
    [
        (_withdrawn, "Run hz system update for a newer version of Heinzel, then run hz app install."),
        (_never_notarized, "Run hz system update for a newer version of Heinzel, then run hz app install."),
        (_offline, "Check the network, then run hz app doctor --fix again."),
        (_limited, "When that is solved, run hz app doctor --fix again."),
    ],
)
def test_the_doctors_advice_fits_the_reason(github, changed, monkeypatch, trouble, advice):
    trouble(monkeypatch, github)
    with pytest.raises(desktop.DesktopInstallationError, match="nothing was changed") as caught:
        changed()
    assert caught.value.problem.action == advice


def test_a_repair_leaves_no_download_behind(github, changed):
    _, repairs = changed()
    assert "Installed the published app" in repairs[0]
    assert not _desktop_kept._folder().exists()


def test_no_countdown_starts_while_the_new_app_cannot_be_had(mac, github):
    """The page counted 30 seconds down every 6 hours, for a release that has no app."""
    github.missing = True
    server = Server()
    server.reason = lambda: None

    def desktop():
        found = _updates._desktop_status(lambda flavor: AutoUpdater.app_waits(server, flavor))
        assert found is not None
        return found

    first = desktop()
    assert (first.held, first.waits_for) == (True, "The new app is downloaded and checked first.")
    for _hour in range(24):
        server.check(60)
        assert desktop().held
        assert "No desktop app is published" in desktop().waits_for
    assert not (Path(mac.bundle).parents[1] / ".config/heinzel/desktop-update-failed.json").exists()
    github.missing = False
    server.check(31)
    assert (desktop().held, desktop().waits_for) == (False, None)


def test_an_app_nobody_fetches_ahead_still_follows_after_a_while(mac, github):
    server = Server()
    server.reason = lambda: None
    assert AutoUpdater.app_waits(server, "electron") is not None
    server.now += timedelta(minutes=10)
    assert AutoUpdater.app_waits(server, "electron") is None
    other = Server()
    other.reason = lambda: "Automatic updates are off."
    assert AutoUpdater.app_waits(other, "electron") is None  # no countdown there, so nothing to explain


def refuse(_bundle):
    reason = "it is not signed by this project."
    raise _desktop_seal.ForeignAppError(reason)


@pytest.mark.parametrize("way", ["fetched ahead", "installed by hand"])
def test_an_app_refused_for_its_signature_is_not_kept_and_never_counts_as_ready(mac, github, monkeypatch, way):
    """The refused file stayed in the cache and passed for the new app: the countdown ran, failed and came back."""
    monkeypatch.setattr(_desktop_seal, "require_release", refuse)
    monkeypatch.setattr(desktop, "_prepare_for_gatekeeper", lambda b, **_: _desktop_seal.require_download(b))
    server = Server()
    server.reason = lambda: None
    if way == "installed by hand":
        assert update()[0] == 1
        assert not _desktop_kept._folder().exists()
    server.check(5 * 60)
    assert not _desktop_kept._folder().exists()
    waits = AutoUpdater.app_waits(server, "electron")
    assert waits is not None
    assert "not signed by this project" in waits[0]
    loads = github.downloads.count(github.archive)
    server.check(24 * 60)
    assert github.downloads.count(github.archive) - loads == 4  # every 6 hours, not every 30 minutes
    assert mac.open


def test_a_download_the_installer_never_accepted_is_not_ready_but_is_not_loaded_again(mac, github):
    """A person's install ended between the download and the checks."""
    desktop.fetch_archive(__version__, _fresh(mac), desktop.SILENT)
    assert not _desktop_kept.ready(__version__, "electron")
    Server().check(1)
    assert _desktop_kept.ready(__version__, "electron")
    assert github.downloads.count(github.archive) == 1


def _fresh(mac):
    folder = mac.bundle.parents[1] / "fresh"
    folder.mkdir()
    return folder


def _behind_a_link(monkeypatch, tmp_path):
    (tmp_path / "real").mkdir()
    folder = tmp_path / "link"
    folder.symlink_to(tmp_path / "real")
    monkeypatch.setattr(_desktop_kept, "_folder", lambda: folder)


def _no_room_for_the_copy(monkeypatch, _tmp_path):
    def full(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(_desktop_kept.shutil, "copyfile", full)


def _emptied_by_macos(monkeypatch, _tmp_path):
    accept = _desktop_kept.accept

    def then_gone(version, flavor):
        accept(version, flavor)
        _desktop_kept.forget()

    monkeypatch.setattr(_desktop_kept, "accept", then_gone)


def _not_writable(monkeypatch, _tmp_path):
    def refuse(_folder):
        raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(_desktop_kept, "private_directory", refuse)


@pytest.mark.parametrize("trouble", [_behind_a_link, _no_room_for_the_copy, _emptied_by_macos, _not_writable])
def test_an_app_that_cannot_be_kept_is_downloaded_once_and_still_follows(mac, github, monkeypatch, tmp_path, trouble):
    """hz loaded up to 119 MB again at every check, 60 times an hour on Dev."""
    trouble(monkeypatch, tmp_path)
    server = Server()
    server.reason = lambda: None
    server.check(60)
    assert github.downloads.count(github.archive) == 1
    assert AutoUpdater.app_waits(server, "electron") is None  # the countdown may start: the installer loads it itself
    server.check(23 * 60)
    assert github.downloads.count(github.archive) == 4  # every 6 hours
    code, error = update()
    assert code == 0, error.export_text()
    assert (mac.bundle / "release").read_text() == __version__


@pytest.mark.parametrize(
    ("raised", "reason"),
    [
        (OSError(errno.ENOSPC, "No space left on device"), "No space left"),  # while the download is written
        (RuntimeError("a fault nobody expected"), "ended without a result"),
    ],
)
def test_a_download_that_ends_in_any_way_is_noted_and_not_repeated(mac, github, monkeypatch, raised, reason):
    loads = []

    def load(*_args, **_kwargs):
        loads.append(1)
        raise raised

    monkeypatch.setattr(desktop, "fetch_archive", load)
    server = Server()
    server.reason = lambda: None
    for _ in range(60):
        with suppress(RuntimeError):  # the scheduler logs it and goes on
            server.check(1)
        server.now += timedelta(minutes=1)
    assert len(loads) == 1
    assert reason in AutoUpdater.app_waits(server, "electron")[0]


def test_a_disk_that_is_full_while_the_download_is_written_waits_six_hours(mac, github, monkeypatch):
    """The installer words it as a failed download and tries three times; the cause says what it was."""
    monkeypatch.setattr(release, "RETRY_PAUSE", 0)
    written = []

    def full(target, *_args, **_kwargs):
        def write():
            written.append(target.name)
            raise OSError(errno.ENOSPC, "No space left on device")

        release._retrying(write, f"Downloading {target.name}", release.SILENT)

    monkeypatch.setattr(release, "_download", full)
    server = Server()
    server.check(5 * 60)
    assert len(written) == release.ATTEMPTS
