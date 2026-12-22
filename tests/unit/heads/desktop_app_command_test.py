"""A packaged app's exit retries updates only under the current automatic policy."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from rich.console import Console
from typer.testing import CliRunner

from heinzel import Settings, __version__
from heinzel.heads import _desktop_installation as installer
from heinzel.heads import _desktop_release, _desktop_update
from heinzel.heads.cli import _app
from heinzel.kernel import CorePin
from heinzel.services.install import _chosen_wheel

pytestmark = pytest.mark.unit
RELEASES = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download"
EDGE_WHEEL = CorePin("url", "heinzel", ref=f"{RELEASES}/v0.9.99rc18/heinzel-0.9.99rc18-py3-none-any.whl")
FOREIGN_WHEEL = CorePin("url", "heinzel", ref="https://example.test/heinzel-0.9.99rc18-py3-none-any.whl")


@pytest.mark.parametrize(
    ("settings", "pin", "allowed"),
    [
        (Settings(auto_update=True, update_check=True), CorePin("index", "heinzel"), True),
        (Settings(auto_update=False, update_check=True), CorePin("index", "heinzel"), False),
        (Settings(auto_update=True, update_check=False), CorePin("index", "heinzel"), False),
        # The channels the scheduler moves hz on: the app follows on both, on edge also from its own release wheel.
        (Settings(auto_update=True, update_check=True, update_channel="edge"), CorePin("index", "heinzel"), True),
        (Settings(auto_update=True, update_check=True, update_channel="edge"), EDGE_WHEEL, True),
        (Settings(auto_update=False, update_check=True, update_channel="edge"), EDGE_WHEEL, False),
        (Settings(auto_update=True, update_check=False, update_channel="edge"), EDGE_WHEEL, False),
        (Settings(auto_update=True, update_check=True), EDGE_WHEEL, True),  # went back to Stable: hz's own wheel
        (Settings(auto_update=True, update_check=True, update_channel="edge"), FOREIGN_WHEEL, False),
        (Settings(auto_update=True, update_check=True, update_channel="main"), CorePin("index", "heinzel"), False),
        (Settings(auto_update=True, update_check=True), CorePin("index", "heinzel==0.9.21", ref="==0.9.21"), False),
    ],
)
def test_exit_refresh_respects_current_settings_and_core_source(monkeypatch, tmp_path, settings, pin, allowed):
    executable = tmp_path / "hz"
    config = SimpleNamespace(
        reread=lambda: SimpleNamespace(settings=lambda *_args: settings.model_copy(update={"state_dir": tmp_path}))
    )
    if pin == EDGE_WHEEL and settings.update_channel == "stable":
        _chosen_wheel.note_own(tmp_path, EDGE_WHEEL.ref)
    installation = SimpleNamespace(core_pin=lambda: pin, tool_entrypoints=lambda: (executable,))
    kernel = SimpleNamespace(config=config, resolve=lambda _service: installation)
    install = Mock(side_effect=["deferred", "updated"])
    monkeypatch.setattr(_app.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(_app.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(installer, "install_desktop", install)

    _app._refresh_after_exit(kernel)

    expected = call(__version__, executable, update_only=True)
    assert install.call_args_list == ([expected, expected] if allowed else [])


@pytest.mark.parametrize("command", ["install", "open", "doctor", "uninstall"])
def test_help_ends_before_the_docstring_sections(command):
    """`--help` is for the person: the docstring's `Raises:` section stays behind the form feed."""
    group = _app.desktop_group(None, Console(width=200), Console(stderr=True, width=200))  # type: ignore[arg-type]
    result = CliRunner().invoke(group, [command, "--help"])
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.output
    assert "Raises" not in result.output
    assert "typer.Exit" not in result.output


@pytest.mark.parametrize("command", ["install", "update"])
def test_install_and_update_help_explains_target_and_ownership(command):
    group, _, _ = _group()
    result = CliRunner().invoke(group, [command, "--help"])
    assert result.exit_code == 0, result.output
    help_text = " ".join(result.output.split())
    assert ("managed desktop" if command == "update" else "Install or refresh") in help_text
    for flag in ("--keep-quarantine", "--yes", "-y", "--replace"):
        assert flag in help_text
    assert "this hz version" in help_text
    assert "hz system update" in help_text
    assert "--flavor" in help_text
    assert "--restart" in help_text


@pytest.mark.parametrize("command", ["install", "update"])
def test_invalid_flavor_is_actionable_and_does_not_install(monkeypatch, command):
    install = Mock()
    monkeypatch.setattr(_app, "_install_app", install)
    group, _, _ = _group()
    result = CliRunner().invoke(group, [command, "--flavor", "unknown"])
    assert result.exit_code != 0
    assert "native, electron" in result.output
    install.assert_not_called()


def test_the_cli_reference_shows_no_docstring_sections():
    """The generated reference cuts help where `--help` does, for every command."""
    reference = (Path(__file__).resolve().parents[3] / "docs" / "CLI_REFERENCE.md").read_text(encoding="utf-8")
    assert "### `hz app install`" in reference
    assert "Raises:" not in reference
    assert "typer.Exit" not in reference


def _group(kernel=None):
    output, error = Console(width=200, record=True), Console(stderr=True, width=200, record=True)
    return _app.desktop_group(kernel, output, error), output, error  # type: ignore[arg-type]


@pytest.mark.parametrize("command", ["install", "update"])
def test_cli_passes_selected_swift_flavor_to_its_handler(monkeypatch, tmp_path, command):
    install = Mock(return_value="current")
    target, name = (installer, "install_desktop") if command == "install" else (_desktop_update, "update_desktop")
    monkeypatch.setattr(target, name, install)
    monkeypatch.setattr(_app, "desktop_executable", lambda _kernel: tmp_path / "hz")
    monkeypatch.setattr(_app, "_located", lambda _error: tmp_path / "Heinzelmaennchen.app")
    monkeypatch.setattr(_desktop_release.sys, "platform", "darwin")  # the native app exists only on macOS
    group, _, _ = _group()
    result = CliRunner().invoke(group, [command, "--flavor", "swift"])
    assert result.exit_code == 0, result.output
    assert install.call_args.kwargs["flavor"] == installer.DesktopFlavor.NATIVE


def test_update_replace_directs_the_person_to_install(monkeypatch):
    update = Mock()
    monkeypatch.setattr(_desktop_update, "update_desktop", update)
    group, _, _ = _group()
    result = CliRunner().invoke(group, ["update", "--replace", "-y"])
    assert result.exit_code == 2
    assert "hz app install --replace --yes" in result.output
    update.assert_not_called()


def test_update_forwards_quarantine_and_restart(monkeypatch, tmp_path):
    update = Mock(return_value="updated")
    monkeypatch.setattr(_desktop_update, "update_desktop", update)
    monkeypatch.setattr(_app, "desktop_executable", lambda _: tmp_path / "hz")
    group, _, _ = _group()
    result = CliRunner().invoke(group, ["update", "--keep-quarantine", "--restart", "--yes"])
    assert result.exit_code == 0, result.output
    assert update.call_args.kwargs["keep_quarantine"] is True
    assert update.call_args.kwargs["restart"] is True


def test_cli_refuses_the_native_app_off_macos_in_one_line(monkeypatch):
    monkeypatch.setattr(_desktop_release.sys, "platform", "linux")
    monkeypatch.setattr(installer, "install_desktop", Mock(side_effect=AssertionError("never installs")))
    group, _, error = _group()
    result = CliRunner().invoke(group, ["install", "--flavor", "native"])
    assert result.exit_code == 1
    assert error.export_text().strip() == "The native app is macOS only: use --flavor electron here."


@pytest.mark.parametrize("failure", [OSError("disk is read-only"), _app.HeinzelError("locked by another process")])
def test_hidden_refresh_reports_a_failed_update_without_failing_the_exit(monkeypatch, failure):
    """An orderly native exit never fails on its refresh: the reason is printed and the command exits 0."""

    def refuse(_kernel):
        raise failure

    monkeypatch.setattr(_app, "_refresh_after_exit", refuse)
    group, _output, error = _group()
    result = CliRunner().invoke(group, ["refresh"])
    assert result.exit_code == 0, result.output
    printed = error.export_text()
    assert "Desktop update failed." in printed
    assert str(failure) in printed


def test_uninstall_failure_prints_the_notes_and_the_reason_and_exits_1(monkeypatch):
    """A refused removal keeps what the installer set aside visible and names why it failed."""

    def refuse(*, notes, reporter):
        notes.append("Set aside an older copy.")
        msg = "the app is still running"
        raise OSError(msg)

    monkeypatch.setattr(installer, "uninstall_desktop", refuse)
    group, _output, error = _group()
    result = CliRunner().invoke(group, ["uninstall"])
    assert result.exit_code == 1
    printed = error.export_text()
    assert "Set aside an older copy." in printed
    assert "Desktop uninstall failed." in printed
    assert "the app is still running" in printed


def test_uninstall_cancelled_leaves_the_app_and_exits_130(monkeypatch):
    """Ctrl-C during removal says the app was left as it was."""

    def cancel(*, notes, reporter):
        raise KeyboardInterrupt

    monkeypatch.setattr(installer, "uninstall_desktop", cancel)
    group, _output, error = _group()
    result = CliRunner().invoke(group, ["uninstall"])
    assert result.exit_code == 130
    assert "Cancelled. The app was left as it was." in error.export_text()


def test_installed_pending_status_does_not_claim_widget_adoption(monkeypatch, tmp_path):
    monkeypatch.setattr(installer, "install_desktop", Mock(return_value="installed-pending"))
    monkeypatch.setattr(_app, "desktop_executable", lambda _: tmp_path / "hz")
    monkeypatch.setattr(_app, "_located", lambda _: tmp_path / "Heinzelmaennchen.app")
    group, output, _ = _group()
    result = CliRunner().invoke(group, ["install"])
    assert result.exit_code == 0, result.output
    printed = output.export_text()
    assert "app is installed" in printed
    assert "still pending" in printed
    assert "hz app install again" in printed
