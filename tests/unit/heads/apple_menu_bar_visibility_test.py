"""The menu bar icon has one way to change, the Dock menu and the reminder are wired, and the way back is documented."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
APPLE = ROOT / "apple"
pytestmark = pytest.mark.unit


def source(name: str) -> str:
    return (APPLE / "App" / name).read_text(encoding="utf-8")


def test_the_preference_is_written_only_by_the_visibility_type() -> None:
    for path in (APPLE / "App").glob("*.swift"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\.set\([^\n]*MenuBarPreferenceKey\.showStatusItem", text):
            assert path.name == "MenuBarSettings.swift", (path.name, match.group(0))


def test_the_delegate_serves_the_dock_menu_and_the_reminder() -> None:
    service = source("LocalService.swift")
    for name in ("applicationDockMenu", "applicationShouldHandleReopen", "applicationDidFinishLaunching"):
        assert f"func {name}(" in service
    assert "MacLoginLaunch.isLoginItem" in service


def test_the_words_of_the_hide_confirmation_and_the_dock_menu() -> None:
    settings = source("MenuBarSettings.swift")
    assert "Hide the Heinzel icon?" in settings
    assert 'right-click Heinzel in the Dock and choose \\"Show Icon in Menu Bar\\"' in settings
    assert '"Hide Icon"' in settings
    assert '"Keep It"' in settings
    features = source("MenuBarFeatures.swift")
    assert '"Show Icon in Menu Bar"' in features
    assert '"Hide Icon from Menu Bar…"' in features
    app = source("HeinzelApp.swift")
    assert 'Toggle("Show Icon in Menu Bar"' in app
    assert 'command("Workspace Settings…", .settings)' in app
    assert 'Button("Settings…") { MenuBarSettingsWindow.shared.show() }.keyboardShortcut(",")' in app


def test_there_is_one_settings_door_and_no_countdown_menu_row() -> None:
    for name in ("MenuBarContextMenu.swift", "MenuBarFeatures.swift"):
        text = source(name)
        for old in ("Show countdown window", "Show Countdown", "Launch at Login", "Menu Bar Settings"):
            assert old not in text, (name, old)
    assert "Show countdown window" in source("MenuBarPanel.swift")


def test_the_readme_documents_the_way_back() -> None:
    readme = (APPLE / "README.md").read_text(encoding="utf-8")
    assert "defaults write team.heinzel.apple showMenuBarStatusItem -bool true" in readme
