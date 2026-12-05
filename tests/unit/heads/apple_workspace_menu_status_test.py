"""The Switch Workspace menu shows each workspace's status and marks the current one without waiting on a probe."""

from pathlib import Path

import pytest

APP = (Path(__file__).resolve().parents[3] / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
pytestmark = pytest.mark.unit


def between(start: str, end: str) -> str:
    return APP.split(start, 1)[1].split(end, 1)[0]


def test_every_entry_carries_the_list_status_and_the_current_one_is_checked() -> None:
    switcher = between("private struct MacWorkspaceSwitcher: View {", "/// Applies `CloudLoginItemPlan`")
    assert "WorkspaceMenuEntry(name: menu.thisMacTitle, state: menu.thisMacState)" in switcher
    assert "WorkspaceMenuEntry(name: item.name, state: menu.workspaceStates[item.address])" in switcher
    assert "Toggle(isOn: Binding(get: { current }" in switcher
    assert "systemImage: entry.symbol" in switcher


def test_the_menu_publishes_what_is_known_and_probes_aside() -> None:
    switcher = between("private struct MacWorkspaceSwitcher: View {", "/// Applies `CloudLoginItemPlan`")
    assert "await" not in switcher
    publish = between("private func refreshWorkspaceMenu() {", "private func checkMenuStatuses() {")
    assert "await" not in publish
    assert "directoryEntries(thisMac.others(recentWorkspaces), now: .now)" in publish
    check = between("private func checkMenuStatuses() {", "private var canSwitchWorkspaceFromMenu")
    assert "menuStatusCheck = Task" in check
    assert "refreshWorkspaceMenu()" in check
