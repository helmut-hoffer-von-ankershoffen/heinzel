"""A build of Dev (`X.Y.Z.devN`) has no Mac app: the installed one stays, and nothing calls that a failure."""

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel.heads import _desktop_installation as desktop
from heinzel.heads import _desktop_release
from heinzel.heads.cli import _app, _app_closing
from heinzel.heads.web import _auto_update, _updates
from heinzel.kernel._desktop_app import DesktopApp, read_bundle
from heinzel.kernel._desktop_update_failure import desktop_update_failed
from heinzel.kernel._desktop_update_promise import promise_update_on_quit, update_on_quit_promised
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system._render import render_update
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from heinzel.modules.system.updater import _update_heads
from tests.unit.heads.desktop_installation_test import local_installation
from tests.unit.heads.desktop_swap_on_restart_test import mac

pytestmark = pytest.mark.unit
__all__ = ["local_installation", "mac"]

BUILD, NEXT = "0.9.100.dev31", "0.9.100"
STAYS = "The Mac app stays at 0.0.1; Dev builds have none"
FAILED = Path(".config/heinzel/desktop-update-failed.json")
WHEEL_ONLY = [{"name": f"heinzel-{BUILD}-py3-none-any.whl"}, {"name": "provenance.sigstore.json"}]


@pytest.fixture
def on(mac, monkeypatch):
    """hz at `version`, beside the app 0.0.1; GitHub's release of the build has a wheel and no app."""

    def running(version):
        for module in (_app, _app_closing, _updates):
            monkeypatch.setattr(module, "__version__", version)

    fetch = desktop.fetch_archive

    def fetched(version, *args, **kwargs):
        if ".dev" in version:
            release = {"tag_name": f"v{version}", "draft": False, "prerelease": True, "assets": WHEEL_ONLY}
            monkeypatch.setattr(_desktop_release, "_api", lambda *_: release)
            _desktop_release._release_assets(f"v{version}", {"desktop-swift-artifact-manifest.json"})
        return fetch(version, *args, **kwargs)

    monkeypatch.setattr(desktop, "fetch_archive", fetched)
    monkeypatch.setattr(_app, "desktop_app_here", lambda: read_bundle(mac.bundle))  # it looks on a Mac only
    return running


def command(*arguments):
    output, error = (Console(width=200, record=True, stderr=stderr) for stderr in (False, True))
    code = CliRunner().invoke(_app.desktop_group(None, output, error), list(arguments)).exit_code  # type: ignore[arg-type]
    return code, output.export_text() + error.export_text()


@pytest.mark.parametrize("arguments", [["install"], ["install", "--restart"], ["update"], ["update", "--restart"]])
def test_the_app_commands_keep_the_installed_app_and_say_so_in_one_line(on, mac, tmp_path, arguments):
    on(BUILD)
    code, said = command(*arguments)
    assert (code, said.strip()) == (0, f"{STAYS}.")
    assert (mac.happened, mac.open) == ([], True)  # never quit, nothing downloaded
    assert not (tmp_path / FAILED).exists()


def test_a_candidate_without_an_app_is_still_an_error_and_the_next_one_with_an_app_brings_it(on, mac, monkeypatch):
    fetch = desktop.fetch_archive
    monkeypatch.setattr(desktop, "fetch_archive", lambda _version, *a, **k: fetch(BUILD, *a, **k))
    on(NEXT)
    assert command("install", "--restart")[0] == 1
    monkeypatch.setattr(desktop, "fetch_archive", fetch)
    assert command("install", "--restart")[0] == 0
    assert mac.happened[-1] == f"open {NEXT}"


def test_without_an_installed_app_a_build_says_that_it_brings_none(on, mac, monkeypatch):
    on(BUILD)
    monkeypatch.setattr(_app, "desktop_app_here", lambda: None)
    code, said = command("install")
    assert code == 1
    assert said.strip() == (
        "Dev builds have no Mac app, and none is installed here. The next candidate or release brings one."
    )


def test_quitting_the_app_on_a_build_changes_nothing_and_keeps_an_earlier_promise(on, mac, monkeypatch, tmp_path):
    promise_update_on_quit(tmp_path, "0.9.99")
    monkeypatch.setattr(_app, "_eligible_for_refresh", lambda _kernel: True)
    monkeypatch.setattr(_app.platform, "system", lambda: "Darwin")
    mac.open = False
    on(BUILD)
    _app._refresh_after_exit(None, tmp_path)
    assert mac.happened == []
    assert update_on_quit_promised(tmp_path)  # the next candidate still installs when the app quits
    on(NEXT)
    _app._refresh_after_exit(None, tmp_path)
    assert (mac.bundle / "release").read_text() == NEXT


@pytest.mark.parametrize(("version", "behind"), [(BUILD, False), (NEXT, True)])
def test_the_web_page_never_calls_the_app_behind_a_build(on, monkeypatch, version, behind):
    on(version)
    app = DesktopApp(path="/Applications/x.app", variant="native", bundle_id=None, version="0.0.1")
    monkeypatch.setattr(_updates, "desktop_app_here", lambda: app)
    status = _updates._desktop_status()
    assert (status.behind, status.version) == (behind, "0.0.1")


def test_doctor_finds_nothing_wrong_with_the_app_on_a_build(mac, tmp_path):
    for version in (BUILD, NEXT):
        desktop_update_failed(tmp_path, version, "It has no macOS app.", 1.0, touched=False)
        found = desktop_app_checks(version, read_bundle(mac.bundle), tmp_path)
        assert bool(found) is (version == NEXT)


def result(version, heads=()):
    return UpdateResult(
        before="0.9.99", after=version, latest=version, pinned_to=None, updated=True, message="", next=[], heads=heads
    )


@pytest.mark.parametrize("asked", [(True, True, False), (True, False, False), (True, True, True)])
@pytest.mark.parametrize("own", [False, True])
def test_an_update_to_a_build_leaves_the_app_and_finishes_without_a_warning(monkeypatch, tmp_path, asked, own):
    heads = _update_heads.UpdateHeads.__new__(_update_heads.UpdateHeads)
    heads._home = tmp_path
    monkeypatch.setattr(heads, "_desktop", lambda **_: pytest.fail("no app is asked for"), raising=False)
    app = _update_heads.App("0.0.1", running=True, variant="native", self_updating=own)
    head = heads._app_head(result(BUILD), app, asked)
    assert (head.status, head.version, head.detail) == ("verified", "0.0.1", f"{STAYS}.")
    assert not update_on_quit_promised(tmp_path)  # nothing is promised for a version without an app
    shown = render_update(result(BUILD, [head])).plain
    assert STAYS in shown
    assert "Finished with warnings" not in shown
    assert json.loads(head.model_dump_json())["status"] == "verified"


def test_an_automatic_update_to_a_build_says_the_same(monkeypatch, tmp_path):
    heads = _update_heads.UpdateHeads.__new__(_update_heads.UpdateHeads)
    heads._home, heads._lifecycle, heads._web = tmp_path, None, None
    monkeypatch.setattr(heads, "_desktop_installed", lambda: True)
    monkeypatch.setattr(heads, "_desktop_state", lambda: _update_heads.App("0.0.1", running=True, variant="native"))
    [head] = heads._refresh_heads(BUILD, core_changed=False)
    assert (head.status, head.detail) == ("verified", f"{STAYS}.")
    [head] = heads._refresh_heads(NEXT, core_changed=False)
    assert head.status == "pending"


@pytest.mark.parametrize(("newest", "comes"), [(BUILD, False), (NEXT, True), ("0.9.100.dev31+local", True)])
def test_the_plan_offers_the_app_only_with_a_version_that_has_one(monkeypatch, tmp_path, newest, comes):
    heads = _update_heads.UpdateHeads.__new__(_update_heads.UpdateHeads)
    heads._home = tmp_path
    monkeypatch.setattr(heads, "_desktop_installed", lambda: True)
    assert heads._app_comes_along(newest) is comes


@pytest.mark.parametrize("case", [(BUILD, 0), (NEXT, 1)])
def test_the_web_servers_check_never_asks_github_for_a_builds_app(on, mac, monkeypatch, case):
    """With the app closed it asked at every check, each minute on Dev: the whole hourly limit of the address."""
    version, asked = case
    on(version)
    mac.open = False
    fetched = []
    fetch = desktop.fetch_archive
    monkeypatch.setattr(desktop, "fetch_archive", lambda *a, **k: fetched.append(a[0]) or fetch(*a, **k))
    monkeypatch.setattr(_auto_update.platform, "system", lambda: "Darwin")
    monkeypatch.delenv("HZ_DESKTOP_ISOLATED", raising=False)
    entry = _app.desktop_executable(None)  # type: ignore[arg-type] - the fixture's
    server = SimpleNamespace(
        _version=version,
        _app_ahead=_auto_update.AppAhead(),
        _clock=lambda: datetime.now(UTC),
        _kernel=SimpleNamespace(resolve=lambda _: SimpleNamespace(tool_entrypoints=lambda: [entry])),
    )
    server._app_refreshes = lambda: _auto_update.AutoUpdater._app_refreshes(server)  # type: ignore[arg-type]
    for _ in range(3):
        _auto_update.AutoUpdater._refresh_desktop(server)  # type: ignore[arg-type]
    assert len(fetched) == asked
    assert (mac.bundle / "release").read_text() == ("0.0.1" if version == BUILD else NEXT)
