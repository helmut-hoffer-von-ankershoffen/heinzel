"""Run the native footer geometry guard on macOS; simulator acceptance remains separate."""

import platform
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

# Swift fixtures of the native apps: the macOS lane runs them (marker macos_specific); Linux has no Swift SDK.
pytestmark = [pytest.mark.integration, pytest.mark.macos_specific]
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.skipif(sys.platform != "darwin", reason="Swift/AppKit fixture requires macOS")
def test_native_footer_rejects_untrusted_or_stale_geometry(tmp_path: Path) -> None:
    binary = tmp_path / "footer-geometry"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-whole-module-optimization",  # one compiler process: less CPU time than one for each file
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/BrowserNetwork.swift",
            "apple/App/Endpoint.swift",
            "apple/App/WorkspaceDirectory.swift",
            "apple/App/WorkspaceDirectoryRow.swift",
            "apple/tests/WorkspaceFooterGeometryTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    subprocess.run(["codesign", "--force", "--sign", "-", str(binary)], check=True, timeout=process_hang())
    subprocess.run(["codesign", "--verify", "--strict", str(binary)], check=True, timeout=process_hang())
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=True, timeout=process_hang())
    assert "PASS: native footer slot is bounded" in result.stdout
    assert "PASS: every native app sends its kind and platform" in result.stdout
    assert "PASS: a release candidate shows its full version, never TestFlight's X.Y.Z alone" in result.stdout
    assert "PASS: version refresh preserves offline cache and rejects superseded workspaces" in result.stdout
    assert "PASS: iCloud sign-in sync defaults on and keeps an explicit off" in result.stdout
    assert "PASS: iCloud sign-in uses a renewable device token" in result.stdout
    assert "PASS: iCloud sign-in is removed only when private sharing is switched off" in result.stdout
    assert "PASS: iCloud sync adds its login item once and respects the owner's choice" in result.stdout
    assert "PASS: the web version pane receives the app build and when it was first seen" in result.stdout
    assert "PASS: an iCloud-less build names its reason instead of an empty Keychain" in result.stdout
    assert "PASS: backend install source, channel and background service read only the report" in result.stdout


@pytest.fixture(scope="module")
def workspace_row_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("workspace-row") / "probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-whole-module-optimization",
            "apple/App/WorkspaceDirectoryRow.swift",
            "apple/tests/WorkspaceDirectoryRowTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(55),
    )
    return binary


@pytest.mark.skipif(sys.platform != "darwin", reason="Native row rendering requires SwiftUI and AppKit")
@pytest.mark.timeout(func_only=True)  # The compiler fixture has its own cold-SDK deadline.
def test_workspace_versions_follow_the_name_and_unused_actions_release_space(workspace_row_probe: Path) -> None:
    result = subprocess.run(
        [str(workspace_row_probe)], capture_output=True, text=True, check=False, timeout=process_hang()
    )
    assert result.returncode == 0, result.stderr
    for width in (320, 390, 420):
        assert f"PASS: width {width} " in result.stdout
    assert "PASS: rows without an action use the available width" in result.stdout
    for line in (
        "PASS: every row state has its mark, words, colour and at most one action",
        "PASS: iCloud rows show the iCloud glyph after the name in every state; others do not",
        "PASS: only the workspace you are in is tinted",
        "PASS: this Mac's row is marked after the machine name and says so to VoiceOver",
        "PASS: a row names the exact release with its rc suffix, the channel and a pending install",
        "PASS: the widget notice renders in the row and VoiceOver reads it with the workspace",
    ):
        assert line in result.stdout


@pytest.fixture(scope="module")
def workspace_information_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("workspace-information") / "probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-whole-module-optimization",
            "apple/App/WorkspaceInformationSurface.swift",
            "apple/tests/WorkspaceInformationSurfaceTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(55),
    )
    return binary


@pytest.mark.skipif(sys.platform != "darwin", reason="Native information surface requires SwiftUI and AppKit")
@pytest.mark.timeout(func_only=True)
def test_information_and_back_preserve_the_same_surface(workspace_information_probe: Path) -> None:
    result = subprocess.run(
        [str(workspace_information_probe)], capture_output=True, text=True, check=True, timeout=process_hang()
    )
    assert "PASS: Mac footer stays at bottom center" in result.stdout
    assert "PASS: large text at the smallest window scrolls the whole page" in result.stdout
    assert "PASS: information and Back keep the original directory and geometry for both surface sizes" in result.stdout


@pytest.mark.skipif(sys.platform != "darwin", reason="Code signature checks require the macOS Security framework")
def test_app_information_reads_signing_from_the_signature(tmp_path: Path) -> None:
    binary = tmp_path / "signing-facts"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "apple/App/AppSigningFacts.swift",
            "apple/tests/AppSigningFactsTests.swift",
            "-o",
            str(binary),
        ],
        cwd=ROOT,
        check=True,
        timeout=scaled(90),
    )
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
    assert "PASS: app signing facts come from the signature, never a guess" in result.stdout


@pytest.fixture(scope="module")
def connect_sheet_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    # Mac Catalyst draws the iPhone's buttons without a simulator.
    sdk = subprocess.run(
        ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
        capture_output=True,
        text=True,
        check=True,
        timeout=process_hang(),
    ).stdout.strip()
    return _compile(
        tmp_path_factory.mktemp("probe"),
        "connect-sheet",
        "-target",
        f"{platform.machine()}-apple-ios18.0-macabi",
        "-sdk",
        sdk,
        "-Fsystem",
        f"{sdk}/System/iOSSupport/System/Library/Frameworks",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/tests/WorkspaceConnectSheetTests.swift",
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Native rendering requires SwiftUI")
@pytest.mark.timeout(func_only=True)
def test_prominent_button_labels_are_readable(connect_sheet_probe: Path) -> None:
    result = subprocess.run(
        [str(connect_sheet_probe)], capture_output=True, text=True, check=False, timeout=process_hang()
    )
    assert result.returncode == 0, result.stderr
    assert "PASS: the failed sheet's Retry label contrasts with its fill" in result.stdout
    assert "PASS: a disabled prominent button keeps a readable label" in result.stdout


def _compile(tmp_path: Path, name: str, *sources: str) -> Path:
    binary = tmp_path / name
    subprocess.run(
        ["xcrun", "swiftc", "-wmo", "-Onone", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)],
        cwd=ROOT,
        check=True,
        timeout=scaled(120),
    )
    return binary


@pytest.fixture(scope="module")
def directory_status_is_live_sorted_and_recovers_without_the_user_probe(
    tmp_path_factory: pytest.TempPathFactory,
) -> Path:
    return _compile(
        tmp_path_factory.mktemp("probe"),
        "directory-status",
        "apple/App/BrowserNetwork.swift",
        "apple/App/Endpoint.swift",
        "apple/App/WorkspaceDirectory.swift",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/tests/WorkspaceDirectoryStatusTests.swift",
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Swift fixture requires macOS")
@pytest.mark.timeout(func_only=True)
def test_directory_status_is_live_sorted_and_recovers_without_the_user(
    directory_status_is_live_sorted_and_recovers_without_the_user_probe: Path,
) -> None:
    binary = directory_status_is_live_sorted_and_recovers_without_the_user_probe
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
    for line in (
        "PASS: removing a workspace clears its WebKit data and keeps other workspaces' data",
        "PASS: the app starts with the workspace used last",
        "PASS: offline keeps the page and what is written in it",
        "PASS: this Mac is listed once and never matched by name",
        "PASS: removing a workspace clears its own web storage even on a shared domain",
        "PASS: the directory sorts by name, locale-aware and stable, ties by address",
        "PASS: Online comes only from a fresh live probe and turns Not reachable when the host goes away",
        "PASS: the row status shows live reachability and the problem, never Current",
        "PASS: a refresh updates rows in place and never empties or blanks the list",
        "PASS: a blocked session loses its checkmark and tint and can be removed; recovery uses the row's words",
        "PASS: removing an iCloud workspace deletes its synced item and keeps the row on failure",
        "PASS: re-adding a workspace reads its restarted host's version immediately",
        "PASS: pause and resume after a failed first load loads the workspace again",
        "PASS: a live version wins; a recorded one is labelled last seen",
        "PASS: an online row shows the version read live without a sign-in, a record only as last seen",
        "PASS: a row's release is read right after its own probe, with its channel, never waiting for slow hosts",
        "PASS: the public answer carries the exact release, the installed one and the channel",
        "PASS: the connect sheet offers Retry, Choose another workspace and Close and ends on success",
        "PASS: an unreachable tailnet host gets the Tailscale advice on both failure screens",
        "PASS: reachable, unreachable, reachable reconnects without user action",
    ):
        assert line in result.stdout


@pytest.fixture(scope="module")
def start_screen_actions_logo_and_title_line_up_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _compile(
        tmp_path_factory.mktemp("probe"),
        "start-alignment",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/tests/WorkspaceStartAlignmentTests.swift",
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Native rendering requires SwiftUI and AppKit")
@pytest.mark.timeout(func_only=True)
def test_start_screen_actions_logo_and_title_line_up(start_screen_actions_logo_and_title_line_up_probe: Path) -> None:
    binary = start_screen_actions_logo_and_title_line_up_probe
    logo = ROOT / "apple/Shared/Brand.xcassets/HeinzelCrew.imageset/HeinzelCrew.svg"
    result = subprocess.run(
        [str(binary), str(logo)], capture_output=True, text=True, check=False, timeout=process_hang()
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("PASS: + and - share one vertical axis") == 3
    assert "PASS: the logo ink and title block share a centre and the rows' leading inset" in result.stdout


@pytest.fixture(scope="module")
def information_is_a_property_list_that_copies_in_full_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _compile(
        tmp_path_factory.mktemp("probe"),
        "information-list",
        "apple/App/WorkspaceInformationSurface.swift",
        "apple/tests/WorkspaceInformationListTests.swift",
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Native rendering requires SwiftUI and AppKit")
@pytest.mark.timeout(func_only=True)
def test_information_is_a_property_list_that_copies_in_full(
    information_is_a_property_list_that_copies_in_full_probe: Path,
) -> None:
    binary = information_is_a_property_list_that_copies_in_full_probe
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
    assert "PASS: Information text shortens for display and copies every value in full" in result.stdout
    assert "PASS: Information is one column on iPhone, two from 700 pt, stacked at accessibility sizes" in result.stdout
    assert "PASS: the first section header has the same space above it as every later one" in result.stdout


@pytest.fixture(scope="module")
def directory_merges_machines_and_says_why_unreachable_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _compile(
        tmp_path_factory.mktemp("probe"),
        "directory-merge",
        "apple/App/BrowserNetwork.swift",
        "apple/App/Endpoint.swift",
        "apple/App/WorkspaceDirectory.swift",
        "apple/App/WorkspaceDirectoryRow.swift",
        "apple/App/WorkspaceInformationSurface.swift",
        "apple/tests/WorkspaceDirectoryMergeTests.swift",
    )


@pytest.mark.skipif(sys.platform != "darwin", reason="Swift fixture requires macOS")
@pytest.mark.timeout(func_only=True)
def test_directory_merges_machines_and_says_why_unreachable(
    directory_merges_machines_and_says_why_unreachable_probe: Path,
) -> None:
    binary = directory_merges_machines_and_says_why_unreachable_probe
    result = subprocess.run([str(binary)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert result.returncode == 0, result.stderr
    for line in (
        "PASS: the merge key ignores case, apostrophes, spaces and punctuation, never words",
        "PASS: one entry per machine, the live one wins, iCloud twins and one host's ports stay apart",
        "PASS: removing a row removes exactly what it stands for",
        "PASS: the merged row shows the newest last-seen version of its machine",
        "PASS: an unreachable workspace says why: Tailscale off here, not on the tailnet, asleep, Heinzel not running",
        "PASS: this device counts as on the tailnet only with a Tailscale address",
        "PASS: the start screen's logo sits lower on phones and more on iPads, not in short windows",
        "PASS: only the current origin and selection can show a widget connection notice",
    ):
        assert line in result.stdout
