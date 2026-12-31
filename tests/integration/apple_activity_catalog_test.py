"""Exercise the app and widget's shared catalog without launching either."""

import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The Apple catalog uses the macOS Swift SDK"),
]
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(75)
def test_mac_extra_large_roster_bounds_order_fallback_and_overflow(tmp_path: Path) -> None:
    probe = tmp_path / "roster-probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-wmo",
            "-Onone",
            "-swift-version",
            "6",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            str(ROOT / "apple/Shared/ActivityCatalog.swift"),
            str(ROOT / "apple/Shared/ActivityWidgetData.swift"),
            str(ROOT / "apple/Shared/NativeRoute.swift"),
            str(ROOT / "apple/Shared/SoundscapeRepeat.swift"),
            str(ROOT / "tests/fixtures/apple-widget-roster.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(55),
    )
    subprocess.run([str(probe)], check=True, timeout=process_hang())


def test_ipad_offers_a_large_and_extra_large_music_and_chat_widget() -> None:
    """iPad's Home Screen had only small and medium Heinzel widgets (bead iurvp)."""
    widgets = (ROOT / "apple/Widgets/HeinzelWidgets.swift").read_text(encoding="utf-8")
    bundle = widgets.split("struct HeinzelWidgets: WidgetBundle {", 1)[1].split("\n}\n", 1)[0]
    ios_only = bundle.split("#if os(iOS)", 1)[1].split("#endif", 1)[0]
    assert "MusicChatWidget()" in ios_only
    widget = widgets.split("private struct MusicChatWidget: Widget {", 1)[1].split("\n}\n", 1)[0]
    assert "kind: ActivityWidgetData.musicChatKind" in widget
    assert ".supportedFamilies([.systemLarge, .systemExtraLarge])" in widget
    provider = widgets.split("private struct MusicChatProvider: TimelineProvider {", 1)[1].split("\n}\n", 1)[0]
    # The chat side reuses the fenced status timeline; no second fetch path, no credential read of its own.
    assert "ActivityProvider()" in provider
    assert "WidgetCredentialStore" not in provider
    assert "WidgetSnapshotClient" not in provider
    data = (ROOT / "apple/Shared/ActivityWidgetData.swift").read_text(encoding="utf-8")
    assert "for kind in [kind, pinnedKind, rosterKind, musicChatKind, writeKind, chooserKind]" in data
    playback = (ROOT / "apple/Shared/SoundscapePlayback.swift").read_text(encoding="utf-8")
    assert "reloadTimelines(ofKind: ActivityWidgetData.musicChatKind)" in playback


@pytest.mark.timeout(75)
def test_catalog_publishes_complete_scoped_generations_atomically(tmp_path: Path) -> None:
    probe = tmp_path / "catalog-probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-wmo",
            "-Onone",
            "-swift-version",
            "6",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            str(ROOT / "apple/Shared/ActivityCatalog.swift"),
            str(ROOT / "apple/Shared/ActivityWidgetData.swift"),
            str(ROOT / "apple/Shared/NativeRoute.swift"),
            str(ROOT / "tests/fixtures/apple-activity-catalog.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(55),
    )
    subprocess.run([str(probe), str(tmp_path / "catalog.sqlite")], check=True, timeout=process_hang())


def test_refresh_keeps_old_requested_pin_in_bounded_artwork_and_all_eligible_choices() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the workspace bridge")
    source = "\n".join(
        (ROOT / "apple/App" / f"{n}.swift").read_text(encoding="utf-8")
        for n in ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    )
    selection = source.split("            const eligible =", 1)[1].split("            // The first dozen carry", 1)[0]
    script = (
        """
const assert = require('node:assert/strict');
const sessions = Array.from({length: 125}, (_, n) => ({
  session_id: 'hz-' + String(n).padStart(26, '0'),
  name: n === 2 || n === 124 ? 'Duplicate' : `Heinzel ${n}`,
  state: n === 60 ? 'retired' : 'awake', activity: n === 124 ? 'stuck' : 'idle',
  waiting_count: n === 124 ? 3 : 0, last_approved_at: '2026-01-01T00:00:00Z',
  secret: 'must not enter catalog'
}));
const seconds = value => typeof value === 'string' && Number.isFinite(Date.parse(value))
  ? Date.parse(value) / 1000 : null;
const detailIDs = [sessions[124].session_id];
const eligible ="""
        + selection
        + """
assert.equal(catalog.length, 124);
assert.equal(rich.length, 40);
assert.equal(rich[0].session_id, sessions[124].session_id);
assert.equal(catalog.filter(item => item.name === 'Duplicate').length, 2);
assert.deepEqual(Object.keys(catalog[0]).sort(), ['activity', 'asks', 'id', 'lastApproved', 'name', 'state']);
assert.deepEqual([catalog.at(-1).activity, catalog.at(-1).asks, catalog.at(-1).lastApproved], ['stuck', 3, 1767225600]);
"""
    )
    subprocess.run([node, "-e", script], check=True, timeout=process_hang())


def test_the_first_dozen_carry_their_words_and_an_older_workspace_has_none() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the workspace bridge")
    source = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    block = source.split("            // The first dozen carry", 1)[1].split("            const roster =", 1)[0]
    script = (
        """
const assert = require('node:assert/strict');
const options = {};
const rich = Array.from({length: 40}, (_, n) => ({ session_id: 'hz-' + String(n).padStart(26, '0') }));
const ask = async (fetch) => {
//"""
        + block
        + """
  return words;
};
(async () => {
  let asked = '';
  const words = await ask(async (url) => {
    asked = url;
    return { ok: true, json: async () => [{ session_id: rich[3].session_id, words: 'Hello' }] };
  });
  assert.equal(asked.split('?')[0], '/api/heinzel/last-words');
  const ids = new URLSearchParams(asked.split('?')[1]).getAll('session_ids');
  assert.deepEqual(ids, rich.slice(0, 12).map(one => one.session_id));
  assert.deepEqual([...words.keys()], [rich[3].session_id]);
  assert.equal((await ask(async () => ({ ok: false }))).size, 0);
  assert.equal((await ask(async () => { throw new Error('offline'); })).size, 0);
  assert.equal((await ask(async () => ({ ok: true, json: async () => ({ detail: 'odd' }) }))).size, 0);
})().catch(error => { console.error(error); process.exit(1); });
"""
    )
    subprocess.run([node, "-e", script], check=True, timeout=process_hang())


def test_foreground_waiting_count_matches_pending_nonretired_sessions() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the workspace bridge")
    source = "\n".join(
        (ROOT / "apple/App" / f"{n}.swift").read_text(encoding="utf-8")
        for n in ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    )
    expression = source.split("                waiting: ", 1)[1].split(",\n", 1)[0]
    script = """
const assert = require('node:assert/strict');
let sessions = [
  {state:'awake', waiting_count:1}, {state:'waiting', waiting_count:0},
  {state:'retired', waiting_count:2}, {state:'asleep', waiting_count:3}
];
const count = () => EXPR;
assert.equal(count(), 2);
sessions = Array.from({length: 10001}, () => ({state:'awake', waiting_count:1}));
assert.equal(count(), 9999);
""".replace("EXPR", expression)
    subprocess.run([node, "-e", script], check=True, timeout=process_hang())


@pytest.mark.timeout(75)
def test_only_the_unscoped_clear_is_retried_silently(tmp_path: Path) -> None:
    probe = tmp_path / "clear-probe"
    container = tmp_path / "container"
    container.mkdir()
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-wmo",
            "-Onone",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            str(ROOT / "apple/Shared/ActivityCatalog.swift"),
            str(ROOT / "apple/Shared/ActivityWidgetData.swift"),
            str(ROOT / "apple/Shared/NativeRoute.swift"),
            str(ROOT / "apple/Shared/SoundscapeRepeat.swift"),
            str(ROOT / "tests/fixtures/apple-widget-clear.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(55),
    )
    result = subprocess.run(
        [str(probe), str(container)], capture_output=True, text=True, check=False, timeout=process_hang()
    )
    assert result.returncode == 0, result.stderr
    assert (
        "PASS: only the unscoped clear is retried silently; scoped and missing-container failures say why"
        in result.stdout
    )


def test_widget_cleanup_stays_in_workspaces_and_only_retries_the_captured_target() -> None:
    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    directory = app.split("private func workspaceDirectoryRows(", 1)[1].split("private var tailnetCard", 1)[0]
    assert "widgetNotice: widgetNotice?.forRow($0)" in directory
    retry = app.split("publisher(for: ActivityWidgetData.clearFailed)", 1)[1].split(
        "publisher(for: WidgetCredentialStore.activationChanged)", 1
    )[0]
    assert "widgetClearNotice" in directory
    assert "Retry widget cleanup" in directory
    assert "notice.resolved(by: note)" in retry
    for handler in (retry, directory):
        assert "WidgetCredentialStore.retryShared(target)" in handler
        assert "clearWidgetActivity()" not in handler
        assert "clearShared()" not in handler
    assert "widgetClearFailed" not in app
    assert 'alert("Widget information could not be cleared"' not in app
