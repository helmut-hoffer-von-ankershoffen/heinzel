"""The right-click menu shows each workspace's status and marks the current one without waiting on a probe."""

from pathlib import Path

import pytest

APP = (Path(__file__).resolve().parents[3] / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
pytestmark = pytest.mark.unit


def between(start: str, end: str) -> str:
    return APP.split(start, 1)[1].split(end, 1)[0]


def test_every_row_carries_the_list_status_and_the_current_one_is_checked() -> None:
    state = between(
        "    func contextMenuState() -> MenuBarMenuState {", "    /// A row of the right-click menu was picked."
    )
    assert "WorkspaceMenuEntry(name: thisMacTitle, state: thisMacState)" in state
    assert "WorkspaceMenuEntry(name: item.name, state: workspaceStates[item.address])" in state
    assert "current: thisMacSelected" in state
    assert "current: item.address == selectedWorkspace" in state
    assert "symbol: entry.symbol" in state
    assert "await" not in state


def test_a_pick_switches_only_when_nothing_is_pending() -> None:
    perform = between("    func perform(_ id: String) {", '    /// "Open calendar in app"')
    assert "guard canSwitchWorkspace, pendingWorkspace == nil else { return }" in perform
    assert "pendingWorkspace = choice" in perform
    assert 'case "settings":' in perform
    assert "MenuBarSettingsWindow.shared.show()" in perform


def test_the_menu_publishes_what_is_known_and_probes_aside() -> None:
    publish = between("private func refreshWorkspaceMenu() {", "private func checkMenuStatuses() {")
    assert "await" not in publish
    assert "directoryEntries(thisMac.others(recentWorkspaces), now: .now)" in publish
    check = between("private func checkMenuStatuses() {", "private var canSwitchWorkspaceFromMenu")
    assert "menuStatusCheck = Task" in check
    assert "refreshWorkspaceMenu()" in check


def test_the_old_switcher_and_the_countdown_row_in_the_menu_are_gone() -> None:
    assert "MacWorkspaceSwitcher" not in APP
    assert 'Menu("Switch Workspace")' not in APP
    assert "DisclosureGroup(isExpanded: $showingSettings)" not in APP
    menu = (Path(__file__).resolve().parents[3] / "apple/App/MenuBarFeatures.swift").read_text(encoding="utf-8")
    model = menu.split("enum MenuBarMenuModel {", 1)[1].split("/// When to remind", 1)[0]
    for text in (
        "Show countdown window",
        "Show Countdown",
        "Launch at Login",
        "Hide from Menu Bar…",
        "Menu Bar Settings",
    ):
        assert text not in model, text
