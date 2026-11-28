"""Guard the iOS Now Playing wiring for the album and the page's YouTube player (65lg7)."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
PLAYBACK = (ROOT / "apple/Shared/SoundscapePlayback.swift").read_text(encoding="utf-8")
VIEW = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
NAVIGATION = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
STREAM = (ROOT / "web/src/sound/StreamPlayer.tsx").read_text(encoding="utf-8")


def _section(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin)]


def test_every_system_transport_command_has_a_target() -> None:
    install = _section(PLAYBACK, "private func installRemoteCommands", "var remoteCommandCount")
    for command in (
        "playCommand",
        "pauseCommand",
        "togglePlayPauseCommand",
        "nextTrackCommand",
        "previousTrackCommand",
        "stopCommand",
        "changePlaybackPositionCommand",
        "changeRepeatModeCommand",
    ):
        assert f"bind(center.{command})" in install, command


def test_now_playing_sets_the_playback_state_and_clears_to_stopped() -> None:
    update = _section(PLAYBACK, "func updateNowPlaying()", "static func nowPlayingInfo")
    assert "center.playbackState = isPlaying ? .playing : .paused" in update
    assert "center.playbackState = web.playing ? .playing : .paused" in update
    clear = _section(PLAYBACK, "private func clearNowPlaying()", "#endif")
    assert "nowPlayingInfo = nil" in clear
    assert "playbackState = .stopped" in clear


def test_a_track_change_keeps_the_now_playing_session() -> None:
    clear_item = _section(PLAYBACK, "private func clearItem()", "func transportSnapshot")
    assert "clearNowPlaying()" not in clear_item


def test_the_ios_page_can_report_its_player() -> None:
    assert 'name: "heinzelNowPlaying"' in VIEW
    assert "nowPlaying: state => window.webkit.messageHandlers.heinzelNowPlaying.postMessage(state)" in VIEW
    assert 'message.name == "heinzelNowPlaying"' in NAVIGATION
    assert 'forName: "heinzelNowPlaying"' in NAVIGATION
    assert "heinzel-now-playing-command" in NAVIGATION
    # Each new or lost document drops the previous page's report.
    assert NAVIGATION.count("publishWebNowPlaying(nil)") == 3
    assert "useNowPlaying(" in STREAM
