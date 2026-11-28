"""Which desktop app is in Applications, the `native`/`electron` names and their old alias, and the quiet terminal."""

import logging
import plistlib
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console
from typer.testing import CliRunner

from heinzel import HeinzelError
from heinzel.heads import _desktop_installation, bootstrap
from heinzel.heads._desktop_release import DesktopFlavor, platform_flavor
from heinzel.heads.cli import people_only
from heinzel.heads.cli._app import desktop_group, parse_flavor
from heinzel.heads.web import _updates
from heinzel.kernel import _desktop_app
from heinzel.kernel._credentials import subprocess_environment
from heinzel.kernel._desktop_app import app_hint, installed_desktop_app, label, read_bundle
from heinzel.modules.system.updater._update_heads import UpdateHeads

pytestmark = pytest.mark.unit


def _bundle(folder, bundle_id, version="0.9.53", executable="Heinzel"):
    bundle = folder / _desktop_app.BUNDLE_NAME
    (bundle / "Contents").mkdir(parents=True)
    info = {"CFBundleIdentifier": bundle_id, "CFBundleShortVersionString": version, "CFBundleExecutable": executable}
    (bundle / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    return bundle


@pytest.mark.parametrize(
    ("bundle_id", "variant", "shown"),
    [
        ("team.heinzel.apple", "native", "Native app 0.9.53"),
        ("org.heinzelmaennchen.desktop", "electron", "Electron app 0.9.53"),
        ("com.example.other", None, "Desktop app 0.9.53"),
    ],
)
def test_the_bundle_id_tells_the_variant(tmp_path, bundle_id, variant, shown):
    found = read_bundle(_bundle(tmp_path, bundle_id))
    assert found is not None
    assert (found.variant, found.bundle_id, found.version, found.label) == (variant, bundle_id, "0.9.53", shown)


def test_a_missing_bundle_a_symlink_and_an_unreadable_plist(tmp_path):
    assert read_bundle(tmp_path / "absent.app") is None
    link = tmp_path / "link.app"
    link.symlink_to(tmp_path)
    assert read_bundle(link).symlink is True
    broken = tmp_path / "broken.app"
    (broken / "Contents").mkdir(parents=True)
    (broken / "Contents" / "Info.plist").write_text("not a plist")
    assert (read_bundle(broken).variant, read_bundle(broken).label) == (None, "Desktop app")


def test_system_applications_comes_before_the_users_folder(tmp_path):
    system, home = tmp_path / "system", tmp_path / "home"
    system.mkdir()
    (home / "Applications").mkdir(parents=True)
    assert installed_desktop_app(home, system) is None
    _bundle(home / "Applications", "org.heinzelmaennchen.desktop")
    assert installed_desktop_app(home, system).variant == "electron"
    _bundle(system, "team.heinzel.apple")
    assert installed_desktop_app(home, system).variant == "native"


@pytest.fixture
def desktop_profile(tmp_path, monkeypatch):
    """Use genuine plist files and an updater receipt, with all locations inside the fixture."""
    system = tmp_path / "system" / "Applications"
    home = tmp_path / "home"
    bundle = _bundle(system, _desktop_app.NATIVE_ID, "0.9.1")
    _bundle(home / "Applications", _desktop_app.ELECTRON_ID)
    receipt = home / ".config" / "heinzel" / "desktop-installation.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text('{"release":"0.9.53","flavor":"electron"}')
    monkeypatch.setattr(_desktop_app.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_desktop_app, "SYSTEM_APPLICATIONS", system)
    monkeypatch.setattr(_desktop_installation, "SYSTEM_APPLICATIONS", system)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("HZ_DESKTOP_ISOLATED", raising=False)
    return home, bundle, receipt


def test_disposable_profile_hides_both_application_locations(desktop_profile, monkeypatch):
    home, bundle, _receipt = desktop_profile
    updater = UpdateHeads(None, None)
    assert _desktop_app.desktop_app_here().path == str(bundle)
    assert _updates._desktop_status().version == "0.9.1"
    assert updater._found_app().path == str(bundle)
    assert updater._desktop_installed()
    assert updater._receipt()["release"] == "0.9.53"
    assert _desktop_installation.system_applications_usable()
    assert installed_desktop_app(home, home / "Applications").variant == "electron"

    monkeypatch.setenv("HZ_DESKTOP_ISOLATED", "1")
    assert _desktop_app.desktop_app_here() is None
    assert _updates._desktop_status() is None
    assert updater._found_app() is None
    assert updater._receipt() == {}
    assert updater._desktop_state() is None
    assert installed_desktop_app(home, home / "Applications") is None
    assert _desktop_installation.desktop_installed(home) is None
    assert _desktop_installation.desktop_to_update(home) is None
    assert _desktop_installation.desktop_location(home) is None
    assert not _desktop_installation.system_applications_usable()
    assert not bootstrap._app_choice([], {"--yes"}, interactive=False)


def test_disposable_profile_refuses_managed_desktop_operations(desktop_profile, monkeypatch):
    home, bundle, receipt = desktop_profile

    def snapshot():
        return {path: path.read_bytes() if path.is_file() else None for path in home.parent.rglob("*")}

    assert receipt.is_file()
    before = snapshot()
    monkeypatch.setenv("HZ_DESKTOP_ISOLATED", "1")
    match = "disabled by HZ_DESKTOP_ISOLATED"
    with pytest.raises(_desktop_installation.DesktopInstallationError, match=match):
        _desktop_installation.install_desktop("0.9.55", home / "hz", home=home, replace=True)
    with pytest.raises(_desktop_installation.DesktopInstallationError, match=match):
        _desktop_installation.uninstall_desktop(home=home)
    for fix in (False, True):
        with pytest.raises(_desktop_installation.DesktopInstallationError, match=match):
            _desktop_installation.doctor_desktop(fix=fix, home=home)

    def unexpected_process(*_args, **_kwargs):
        pytest.fail("Isolation must refuse before inspecting or starting a process")

    monkeypatch.setattr(_desktop_installation, "_in_use", unexpected_process)
    assert not _desktop_installation.is_open(bundle)
    assert not _desktop_installation.quit_app(bundle, run=unexpected_process)
    assert snapshot() == before

    updater = UpdateHeads(None, None, runner=SimpleNamespace(run=unexpected_process))
    assert not updater._app_open()
    code, detail = updater._app_install(restart=True)
    assert code == 1
    assert match in detail
    assert subprocess_environment()["HZ_DESKTOP_ISOLATED"] == "1"


@pytest.mark.parametrize("command", [["install"], ["open"], ["uninstall"], ["doctor", "--fix"]])
def test_isolated_cli_refuses_desktop_operation(desktop_profile, make_kernel, monkeypatch, command):
    monkeypatch.setenv("HZ_DESKTOP_ISOLATED", "1")
    group = desktop_group(make_kernel(), Console(width=200), Console(stderr=True, width=200))
    result = CliRunner().invoke(group, command)
    assert result.exit_code == 1
    assert "The desktop app is disabled" in result.stderr


def test_labels_and_the_switch_hint():
    assert (label("native"), label("electron"), label(None)) == ("Native app", "Electron app", "Desktop app")
    assert app_hint(type("Head", (), {"variant": "electron"})()).endswith("switches to the Native app")
    assert app_hint(type("Head", (), {"variant": "native"})()) == ""


def test_flavor_is_native_or_electron_and_swift_still_means_native():
    assert [flavor.value for flavor in DesktopFlavor] == ["electron", "native"]
    assert parse_flavor("native") is DesktopFlavor.NATIVE
    assert parse_flavor("swift") is DesktopFlavor.NATIVE  # hidden alias: old scripts keep working
    assert parse_flavor("Electron") is DesktopFlavor.ELECTRON
    assert DesktopFlavor("swift") is DesktopFlavor.NATIVE  # an old install record
    with pytest.raises(typer.BadParameter, match="not one of native, electron"):
        parse_flavor("qt")


def test_native_is_the_mac_default_and_linux_has_only_electron():
    assert platform_flavor(None, "darwin") is None  # the installer picks: the installed app's flavor, else native
    assert platform_flavor(DesktopFlavor.ELECTRON, "darwin") is DesktopFlavor.ELECTRON
    assert platform_flavor(None, "linux") is DesktopFlavor.ELECTRON
    assert platform_flavor(DesktopFlavor.ELECTRON, "linux") is DesktopFlavor.ELECTRON
    with pytest.raises(HeinzelError, match="The native app is macOS only"):
        platform_flavor(DesktopFlavor.NATIVE, "linux")


def test_structured_events_stay_off_the_terminal_at_the_default_level():
    event = logging.LogRecord("operation", logging.WARNING, __file__, 1, "operation.step.outcome", None, None)
    event.event = "operation.step.outcome"
    plain = logging.LogRecord("x", logging.WARNING, __file__, 1, "Something the person reads", None, None)
    assert people_only("WARNING")(event) is False
    assert people_only("WARNING")(plain) is True
    assert people_only("INFO")(event) is True  # asked for: every event shows


def test_desktop_isolated_is_one_function_at_every_path():
    """Heads take it from its own facade: a published process after an update holds an `_desktop_app` without it."""
    from heinzel.kernel import _desktop_isolation
    from heinzel.services.core import _desktop_isolation as home

    assert _desktop_app.desktop_isolated is _desktop_isolation.desktop_isolated is home.desktop_isolated
