"""The Apple Diagnostics screen's names and compact header (source guards; the formats have Swift tests)."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

APP = Path(__file__).resolve().parents[3] / "apple" / "App"
SCREEN = (APP / "WorkspaceInformationSurface.swift").read_text(encoding="utf-8")
SECTIONS = (APP / "HeinzelApp.swift").read_text(encoding="utf-8")


def test_the_screen_is_called_diagnostics():
    assert 'Text("Diagnostics").font(.headline)' in SCREEN
    assert '.accessibilityLabel("Diagnostics")' in SCREEN
    assert '"Information"' not in SCREEN


def test_copy_all_sits_on_the_title_line_not_in_a_row_of_its_own():
    title_line = SCREEN.split("private var titleLine")[1].split("private func copy(")[0]
    assert 'Label("Copy all"' in title_line
    assert 'Label("Copy all"' not in SECTIONS


def test_the_device_section_is_called_device():
    assert 'InformationSection(title: "Device"' in SECTIONS
    assert '"This device", rows' not in SECTIONS


def test_the_workspace_section_carries_the_machine_rows_even_on_this_mac():
    workspace = SECTIONS.split("private var workspaceSection")[1].split("private func uptime")[0]
    for label in ("Directory", "Operating system", "Processor", "Memory", "Disk", "Load"):
        assert f'"{label}"' in workspace
