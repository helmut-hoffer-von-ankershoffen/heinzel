"""Guard the native album track menu: its trusted change event counts as the user's input (raws4)."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
SCRIPT = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
CONTROLS = (ROOT / "web/src/sound/AlbumControls.tsx").read_text(encoding="utf-8")


def test_a_trusted_track_menu_change_records_the_activation_the_album_gate_consumes() -> None:
    start = SCRIPT.index('addEventListener("change"')
    listener = SCRIPT[start : SCRIPT.index("}, true);", start)]
    assert "event.target instanceof HTMLSelectElement" in listener
    assert 'hasAttribute("data-album-track")' in listener
    assert "activate(event)" in listener
    assert "if (event.isTrusted)" in SCRIPT[SCRIPT.index("const activate = event =>") :]


def test_the_web_track_menu_carries_the_marker() -> None:
    select = CONTROLS[CONTROLS.index("<select") : CONTROLS.index("</select>")]
    assert "data-album-track" in select


def test_share_reaches_the_system_sheet_only_after_input_and_for_a_vetted_link() -> None:
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    gate = navigation[navigation.index('if message.name == "heinzelShare" {') :]
    assert gate.index("externalLinks.consumeActivation()") < gate.index("replyHandler(false, nil)")
    handled = navigation[
        navigation.index('if message.name == "heinzelShare" {', navigation.index("private func handle(")) :
    ]
    assert "ShareTarget(message.body)" in handled[:400]
    assert "NSSharingServicePicker" in navigation
    assert "UIActivityViewController" in navigation
    assert 'name: "heinzelShare"' in SCRIPT
    assert "share, addFiles: true, screenshot, workspaceAudio" in SCRIPT
    assert 'removeScriptMessageHandler(forName: "heinzelShare"' in navigation
