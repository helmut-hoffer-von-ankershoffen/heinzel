"""The iPhone and iPad app's own screens at the largest text size, and what it tells the page about its surroundings."""

import platform
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.timeout(func_only=True),  # The compiler has its own bounded deadline.
    pytest.mark.skipif(sys.platform != "darwin", reason="Native rendering requires SwiftUI and WebKit"),
]
ROOT = Path(__file__).resolve().parents[2]


def _probe(tmp_path: Path, *arguments: str) -> str:
    binary = tmp_path / "probe"
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *arguments, "-o", str(binary)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(120))
    done = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    return done.stdout


def _phone_probe(tmp_path: Path, *sources: str) -> str:
    # Mac Catalyst measures the iPhone's views without a simulator; whole screens need one (apple/tests/README.md).
    sdk = subprocess.run(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    ).stdout.strip()
    catalyst = f"{platform.machine()}-apple-ios18.0-macabi"
    frameworks = f"{sdk}/System/iOSSupport/System/Library/Frameworks"
    return _probe(tmp_path, "-target", catalyst, "-sdk", sdk, "-Fsystem", frameworks, *sources)


def test_quiet_buttons_take_a_finger_and_a_sheet_says_what_is_true(tmp_path: Path) -> None:
    said = _phone_probe(
        tmp_path,
        "apple/App/AttentionSheet.swift",
        "apple/App/PageSurroundings.swift",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/App/WorkspaceInformationSurface.swift",
        "apple/tests/PhoneLookTests.swift",
    )
    assert "PASS: quiet buttons take a finger, and the sheet says only what is true" in said
    assert "PASS: the offline line leaves the page its room" in said
    assert "PASS: the page follows the text size" in said


def test_the_page_leaves_room_for_window_buttons_and_follows_the_text_size(tmp_path: Path) -> None:
    said = _probe(tmp_path, "apple/App/PageSurroundings.swift", "apple/tests/PageSurroundingsTests.swift")
    assert "PASS: the page knows its surroundings" in said


def test_the_page_does_not_stand_past_its_end_after_a_turn(tmp_path: Path) -> None:
    """WebKit moves it there when an iPhone is turned while typing. The turn needs a simulator (SheetKeyboard)."""
    said = _phone_probe(tmp_path, "apple/App/PageEnd.swift", "apple/tests/PageEndTests.swift")
    assert "PASS: the page does not stand past its end" in said
    workspace = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
    phone = workspace.split("let view = WKWebView(", 1)[1].split("view.load(", 1)[0].split("#if os(iOS)", 1)[1]
    assert ".pageEnd = PageEnd.hold(view.scrollView)" in phone.split("#endif", 1)[0]


def test_a_new_phone_is_told_buttons_that_are_there() -> None:
    """The start of everything on a phone: the words of the sharing pane on the Mac, as it draws them."""
    source = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    told = source.split("private static let whereTheLinkIs =", 1)[1].split('"', 2)[1]
    pane = (ROOT / "web/src/components/ContributionToggle.tsx").read_text(encoding="utf-8")
    words = (ROOT / "web/src/messages/plugins.ts").read_text(encoding="utf-8")
    drawn = {
        key: words.split(f'"contrib.toggle.{key}": "', 1)[1].split('"', 1)[0]
        for key in ("shareUrl", "copyUrl", "copySignIn")
        if f't("contrib.toggle.{key}")' in pane
    }
    assert drawn == {"shareUrl": "Share", "copyUrl": "Copy link"}, "the pane changed: change the words on the phone too"
    assert "Press Share or Copy link," in told
    assert "sign-in link" not in told


def test_no_sheet_without_a_text_field_makes_room_for_the_keyboard() -> None:
    """What the way around SwiftUI's fault does only a simulator shows (apple/tests/SheetKeyboard/README.md).

    Here: every sheet has it that nothing is typed in, and one with a field makes room while its keyboard shows.
    """
    source = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")

    def part(name: str) -> str:
        return source.split(name, 1)[1].split("\n    }\n", 1)[0]

    room = ".makesNoRoomForKeyboard()"
    assert room in part("private func connectionSheet(")
    assert room in part("private var connectSheet: some View {")
    assert room in source.split(".sheet(item: $phone.preview) {", 1)[1].split("\n            }\n", 1)[0]
    dock = (ROOT / "apple/App/SoundDock.swift").read_text(encoding="utf-8")
    assert room in dock.split("NavigationStack {", 1)[1].split(".toolbar {", 1)[0], "inside, or the stack keeps it"
    assert room in source.split(".sheet(isPresented: $showConnectionHelp,", 1)[1].split("\n        }\n", 1)[0]
    assert source.count(room) == 4, "a new sheet: does anybody type in it?"
    assert ".makesNoRoomForKeyboard(exceptWhileTyping: true)" in part("private var heinzelPicker: some View {")
    assert "makesNoRoomForKeyboard" not in part("private var linkEntrySheet: some View {"), "it was right as it is"


def test_the_prompt_sheet_asks_for_no_height_a_phone_may_not_have() -> None:
    """Above the keyboard of an iPad in landscape are 370 points; at least 460 put the title and Close out of reach."""
    source = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    sheet = source.split("private struct NativePromptSheet: View {", 1)[1].split("\nprivate struct ", 1)[0]
    on_the_mac, everywhere = sheet.split("#if os(macOS)"), []
    everywhere.append(on_the_mac[0])
    everywhere += [part.split("#endif", 1)[1] for part in on_the_mac[1:]]
    window = "minHeight: inline ? 300 : 460"
    assert window in sheet
    assert window not in "".join(everywhere)
