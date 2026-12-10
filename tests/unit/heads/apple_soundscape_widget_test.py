"""Guard the WidgetKit destination and transfer presentation contracts on both platforms."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
SOURCE = (Path(__file__).resolve().parents[3] / "apple/Widgets/HeinzelWidgets.swift").read_text(encoding="utf-8")


def view(name: str) -> str:
    start = SOURCE.index(f"var {name}:")
    return SOURCE[start : SOURCE.index("\n    }", start)]


@pytest.mark.parametrize("surface", ["artworkControl", "progressControl"])
def test_artwork_and_read_only_position_open_the_selected_track_or_picker(surface: str) -> None:
    body = view(surface)
    assert "if let id = state?.selectedID" in body
    assert "Link(destination: SoundscapeLink.track(id))" in body
    assert "Link(destination: SoundscapeLink.picker)" in body
    assert "Button(intent:" not in body
    assert "Slider(" not in view("timeline")
    assert "WatchSoundscapeIntent(trackID: id)" in view("information")


def test_album_cover_opens_picker_while_progress_still_targets_the_selected_track() -> None:
    assert "state?.albumArtwork != true" in view("artworkControl")
    assert "albumArtwork" not in view("progressControl")


def test_play_and_repeat_accept_a_loaded_selection_or_saved_playback() -> None:
    availability = view("canControlPlayback")
    assert "guard let state else { return false }" in availability
    assert 'state.playing || state.canPlaySaved || (state.selectedID != nil && state.origin != "none")' in availability
    assert ".disabled(!canControlPlayback)" in view("transport")
    assert ".disabled(!canControlPlayback)" in view("repeatControl")


def test_download_edge_is_attached_to_the_playback_rail_only_during_an_active_download() -> None:
    fraction = view("downloadFraction")
    assert 'state.phase == "downloading"' in fraction
    assert "state.verified < state.total" in fraction
    assert "state.downloadFraction" in fraction
    rail = view("timeline")
    assert rail.index("playbackProgress") < rail.index("if let downloadFraction") < rail.index(".fill(.yellow)")
    assert "geometry.size.width * downloadFraction" in rail
    assert "downloadLine" not in view("player")


@pytest.mark.parametrize("path", ["apple/Widgets/HeinzelWidgets.swift", "apple/App/SoundDock.swift"])
def test_a_saved_album_reads_downloaded_not_offline(path: str) -> None:
    source = (Path(__file__).resolve().parents[3] / path).read_text(encoding="utf-8")
    assert 'Label("Offline"' not in source
    assert "saved offline" not in source
    assert 'Label("Downloaded", systemImage: "arrow.down.circle.fill")' in source
    assert '"Saved on this device, plays without a connection"' in source


def test_artwork_renders_in_full_colour_on_the_card_background_with_concentric_corners() -> None:
    art = view("artwork")
    # An inactive or accented desktop widget flattened the opaque art into a light-grey square (8n26m).
    assert art.count(".widgetAccentedRenderingMode(.fullColor)") == 2
    # No separate panel fill: the bands beside aspect-fit art show the card's own background.
    assert ".fill(" not in art
    assert ".clipShape(ContainerRelativeShape())" in art


def test_widget_dock_and_intent_share_the_three_repeat_modes() -> None:
    root = Path(__file__).resolve().parents[3]
    assert "SoundscapeRepeat.symbol(repeatMode)" in view("repeatControl")
    assert "SoundscapeRepeat.label(repeatMode)" in view("repeatControl")
    dock = (root / "apple/App/SoundDock.swift").read_text(encoding="utf-8")
    assert "systemImage: SoundscapeRepeat.symbol(playback.repeatMode)" in dock
    intents = (root / "apple/Shared/SoundscapeIntents.swift").read_text(encoding="utf-8")
    repeat = intents[intents.index("struct RepeatSoundscapeIntent") :]
    assert "allowedExecutionTargets: IntentExecutionTargets { .main }" in repeat[: repeat.index("func perform")]
    playback = (root / "apple/Shared/SoundscapePlayback.swift").read_text(encoding="utf-8")
    assert "SoundscapeRepeat.next(after: repeatMode)" in playback
    assert "changeRepeatModeCommand" in playback


def test_playback_progress_advances_without_a_widget_re_render() -> None:
    widgets = Path(__file__).resolve().parents[3] / "apple/Widgets"
    # WidgetKit does not re-render a TimelineView: a bar drawn inside one stays put while the elapsed time runs.
    for source in widgets.rglob("*.swift"):
        assert "TimelineView" not in source.read_text(encoding="utf-8"), source.name
    progress = view("playbackProgress")
    assert "ProgressView(timerInterval: running, countsDown: false" in progress
    assert "running.upperBound > .now" in progress
    assert "positionBar(seconds: running == nil ? position : duration" in progress
    assert '.accessibilityLabel("Track playback progress")' in progress


def test_the_sound_sheet_and_widget_say_the_download_state_in_words() -> None:
    root = Path(__file__).resolve().parents[3]
    dock = (root / "apple/App/SoundDock.swift").read_text(encoding="utf-8")
    # The sheet printed the journal's own phase name ("2 of 9 files saved · idle").
    assert "files saved · \\(SoundscapeDownload.status(phase))" in dock
    assert r"· \(phase)" not in dock
    assert "SoundscapeDownload.status(state?.phase)" in SOURCE


def test_the_sound_sheet_marks_the_selected_track() -> None:
    dock = (Path(__file__).resolve().parents[3] / "apple/App/SoundDock.swift").read_text(encoding="utf-8")
    picker = dock[dock.index("ForEach(tracks, id: \\.id)") : dock.index(".buttonStyle(SoundDockButtonStyle())")]
    assert 'Image(systemName: "checkmark")' in picker
    assert ".opacity(track.id == playback.selectedID ? 1 : 0)" in picker
    assert ".accessibilityAddTraits(track.id == playback.selectedID ? .isSelected : [])" in picker


def test_the_activity_widget_counts_one_heinzel_in_the_singular() -> None:
    assert "Label(ActivityWidgetData.attentionSummary(snapshot.waiting)" in SOURCE
