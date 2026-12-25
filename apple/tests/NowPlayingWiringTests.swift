import AVFoundation
import CryptoKit
import Foundation
#if os(iOS) && HEINZEL_APP_INTENTS
@preconcurrency import MediaPlayer
import UIKit
#endif

/// System Now Playing, remote commands and the page's transport facts, for the album and a web player.
/// Build for the iOS Simulator with HEINZEL_APP_INTENTS and run with `simctl spawn` (apple/tests/README.md).
/// The album is one generated, silent local track in a scratch library; nothing is downloaded.
@main
struct NowPlayingWiringTests {
    struct Failure: Error, CustomStringConvertible { let description: String }

    static func main() async {
        #if os(iOS) && HEINZEL_APP_INTENTS
        do {
            try await MainActor.run { try infoFacts() }
            try await webSource()
            try await albumSource()
            try await pickedAlbumNames()
            try await quitWhilePlaying()
            print("PASS: Now Playing info, remote commands and transport snapshot follow the playing source")
        } catch {
            print("FAIL: \(error)")
            exit(1)
        }
        #else
        print("SKIP: requires the iOS app target condition HEINZEL_APP_INTENTS")
        #endif
    }

    static func require(_ condition: Bool, _ message: String) throws {
        if !condition { throw Failure(description: message) }
    }

    #if os(iOS) && HEINZEL_APP_INTENTS
    @MainActor
    static func infoFacts() throws {
        let album = SoundscapePlayback.nowPlayingInfo(title: "Example Track 1", artist: "Example Artist",
                                                      album: "Example Album", duration: 180, elapsed: 12, rate: 1)
        try require(album[MPMediaItemPropertyTitle] as? String == "Example Track 1", "album title")
        try require(album[MPMediaItemPropertyArtist] as? String == "Example Artist", "album artist")
        try require(album[MPMediaItemPropertyAlbumTitle] as? String == "Example Album", "album name")
        try require(album[MPMediaItemPropertyPlaybackDuration] as? Double == 180, "album duration")
        try require(album[MPNowPlayingInfoPropertyElapsedPlaybackTime] as? Double == 12, "album elapsed")
        try require(album[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 1, "album rate")
        try require(album[MPNowPlayingInfoPropertyIsLiveStream] == nil, "album is not live")
        let web = SoundscapePlayback.nowPlayingInfo(title: "Example Stream", artist: "YouTube", album: nil,
                                                    duration: nil, elapsed: nil, rate: 0)
        try require(web[MPNowPlayingInfoPropertyIsLiveStream] as? Bool == true, "web stream is live")
        try require(web[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 0, "paused web rate")
        try require(web[MPMediaItemPropertyPlaybackDuration] == nil, "web has no duration")
    }

    @MainActor
    static func scratch() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appending(path: "now-playing-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        return root
    }

    @MainActor
    static func playback(_ library: AlbumLibrary, defaults: UserDefaults? = nil,
                         publish: @escaping @MainActor (SoundscapeWidgetState) -> Void = { _ in }) -> SoundscapePlayback {
        let defaults = defaults ?? UserDefaults(suiteName: "example.now-playing.\(UUID().uuidString)")!
        return SoundscapePlayback(libraries: [library], defaults: defaults, player: AVQueuePlayer(), publish: publish)
    }

    @MainActor
    static func webSource() async throws {
        let library = AlbumLibrary(root: try scratch(), catalogURL: URL(string: "https://example.invalid/catalog.json")!,
                                   session: .shared)
        let playback = playback(library)
        let center = MPNowPlayingInfoCenter.default()
        let remote = MPRemoteCommandCenter.shared()
        try require(playback.nowPlayingSource == nil && playback.remoteCommandCount == 0, "idle has no source")
        let idle = playback.transportSnapshot()
        try require(idle["playing"] as? Bool == false && idle["active"] as? Bool == false, "idle snapshot")
        try require(idle["effectiveGain"] as? Double == 0, "idle speaker is off")

        playback.publishWebNowPlaying(.init(title: "Example Stream", artist: "YouTube", playing: true))
        try require(playback.nowPlayingSource == .web, "web source")
        try require(center.nowPlayingInfo?[MPMediaItemPropertyTitle] as? String == "Example Stream", "web title")
        try require(center.nowPlayingInfo?[MPMediaItemPropertyArtist] as? String == "YouTube", "web artist")
        try require(center.nowPlayingInfo?[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 1, "web rate")
        try require(center.playbackState == .playing, "web playback state")
        try require(playback.remoteCommandCount == 8, "remote targets: \(playback.remoteCommandCount)")
        try require(remote.playCommand.isEnabled && remote.pauseCommand.isEnabled
                    && remote.togglePlayPauseCommand.isEnabled, "web play/pause commands")
        try require(!remote.nextTrackCommand.isEnabled && !remote.changePlaybackPositionCommand.isEnabled,
                    "web has no tracks to skip or seek")

        var sent = [String]()
        let observer = NotificationCenter.default.addObserver(
            forName: SoundscapePlayback.webCommandRequested, object: playback, queue: nil
        ) { note in
            if let action = note.userInfo?["action"] as? String { MainActor.assumeIsolated { sent.append(action) } }
        }
        defer { NotificationCenter.default.removeObserver(observer) }
        try await playback.perform(.toggle)
        try await playback.perform(.next)
        try require(sent == ["pause"], "toggle while playing asks the page to pause: \(sent)")

        playback.publishWebNowPlaying(.init(title: "Example Stream", artist: "YouTube", playing: false))
        try require(center.nowPlayingInfo?[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 0, "paused web rate")
        try require(center.playbackState == .paused, "paused web state")
        try await playback.perform(.toggle)
        try require(sent == ["pause", "play"], "toggle while paused asks the page to play: \(sent)")

        playback.publishWebNowPlaying(nil)
        try require(playback.nowPlayingSource == nil && center.nowPlayingInfo == nil, "web clear")
        try require(center.playbackState == .stopped && playback.remoteCommandCount == 0, "web clear removes commands")
        playback.teardown()
    }

    /// One silent AAC track in an MPEG-4 file, journaled as a saved album track.
    @MainActor
    static func savedLibrary(_ picked: SoundscapeAlbum = .first) throws -> AlbumLibrary {
        let root = try scratch()
        let source = root.appending(path: "tone.m4a")
        let settings: [String: Any] = [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 44_100,
                                       AVNumberOfChannelsKey: 1]
        do {
            let file = try AVAudioFile(forWriting: source, settings: settings)
            let format = file.processingFormat
            let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 44_100)!
            buffer.frameLength = 44_100
            for _ in 0..<4 { try file.write(from: buffer) }
        }
        let data = try Data(contentsOf: source)
        let sha = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        try FileManager.default.moveItem(at: source, to: root.appending(path: "\(sha).mp4"))
        let poster = String(repeating: "a", count: 64)
        let cover = String(repeating: "b", count: 64)
        let object: (String, String, Int, String?) -> [String: Any] = { sha, ext, bytes, mime in
            var value: [String: Any] = ["key": "/media/sha256/\(sha).\(ext)", "bytes": bytes, "sha256": sha]
            if let mime { value["mimeType"] = mime }
            return value
        }
        let journal: [String: Any] = [
            "phase": "ready",
            "album": [
                "id": picked.id,
                "cover": object(cover, "jpg", 10, nil),
                "tracks": [["id": "example-track-1", "title": "Example Track 1", "position": 1,
                            "media": object(sha, "mp4", data.count, "video/mp4"),
                            "poster": object(poster, "jpg", 10, nil)]],
            ],
        ]
        try JSONSerialization.data(withJSONObject: journal).write(to: root.appending(path: "album.json"))
        return AlbumLibrary(root: root, catalogURL: URL(string: "https://example.invalid/catalog.json")!, session: .shared,
                            album: picked)
    }

    @MainActor
    static func wait(_ what: String, _ condition: () -> Bool) async throws {
        let deadline = Date.now.addingTimeInterval(15)
        while !condition() {
            guard Date.now < deadline else { throw Failure(description: "timed out: \(what)") }
            try await Task.sleep(for: .milliseconds(50))
        }
    }

    @MainActor
    static func albumSource() async throws {
        let library = try savedLibrary()
        try await wait("saved track verified") { ((try? library.savedTracks()) ?? []).count == 1 }
        let playback = playback(library)
        let center = MPNowPlayingInfoCenter.default()
        let remote = MPRemoteCommandCenter.shared()
        try playback.setVolume(0)
        try playback.playSavedAlbum()
        try await wait("album advancing") { playback.isAdvancing }
        try await wait("album duration") { playback.albumDuration != nil }
        playback.publishWidgetState()
        try require(playback.nowPlayingSource == .album, "album source")
        let info = center.nowPlayingInfo
        try require(info?[MPMediaItemPropertyTitle] as? String == "Example Track 1", "album track title")
        try require(info?[MPMediaItemPropertyArtist] as? String == SoundscapeAlbum.artist, "album artist")
        try require(info?[MPMediaItemPropertyAlbumTitle] as? String == SoundscapeAlbum.first.title, "album title")
        try require((info?[MPMediaItemPropertyPlaybackDuration] as? Double).map { abs($0 - 4) < 0.5 } == true, "duration")
        try require(info?[MPNowPlayingInfoPropertyElapsedPlaybackTime] is Double, "elapsed")
        try require(info?[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 1, "album rate")
        try require(center.playbackState == .playing, "album playback state")
        try require(playback.remoteCommandCount == 8, "album remote targets")
        try require(remote.nextTrackCommand.isEnabled && remote.previousTrackCommand.isEnabled
                    && remote.changePlaybackPositionCommand.isEnabled && remote.togglePlayPauseCommand.isEnabled,
                    "album transport commands")
        try require(!remote.skipForwardCommand.isEnabled && !remote.skipBackwardCommand.isEnabled, "no skip intervals")

        // The page's player card and footer speaker read these facts.
        var snapshot = playback.transportSnapshot()
        try require(snapshot["playing"] as? Bool == true && snapshot["active"] as? Bool == true
                    && snapshot["advancing"] as? Bool == true, "playing album snapshot")
        try require(snapshot["muted"] as? Bool == true && snapshot["effectiveGain"] as? Double == 0, "muted speaker")
        try playback.setVolume(0.5)
        snapshot = playback.transportSnapshot()
        try require(snapshot["muted"] as? Bool == false && snapshot["effectiveGain"] as? Double == 0.5, "audible speaker")
        try playback.setVolume(0)

        // A web report never takes the system player from a live album.
        playback.publishWebNowPlaying(.init(title: "Example Stream", artist: "YouTube", playing: true))
        try require(playback.nowPlayingSource == .album, "album keeps Now Playing")

        try await playback.perform(.pause)
        try require(!playback.isPlaying && center.playbackState == .paused, "paused state")
        try require(center.nowPlayingInfo?[MPNowPlayingInfoPropertyPlaybackRate] as? Double == 0, "paused rate")
        snapshot = playback.transportSnapshot()
        try require(snapshot["playing"] as? Bool == false && snapshot["active"] as? Bool == true, "paused snapshot")

        try await playback.perform(.seek(1))
        try require(abs(playback.playbackPosition - 1) < 0.1, "seek moved to \(playback.playbackPosition)")
        try await playback.perform(.toggle)
        try await wait("resumed") { playback.isAdvancing }
        playback.publishWidgetState()
        try require(center.playbackState == .playing, "resumed state")

        try await playback.perform(.stop)
        try require(playback.nowPlayingSource == .web, "released album hands over to the page's player")
        playback.publishWebNowPlaying(nil)
        try require(center.nowPlayingInfo == nil && playback.remoteCommandCount == 0, "cleared")
        playback.teardown()
    }

    /// The system player and the widget name the album that plays, whichever it is.
    @MainActor
    static func pickedAlbumNames() async throws {
        let libraries = try SoundscapeAlbum.all.map { try savedLibrary($0) }
        try await wait("saved tracks verified") { libraries.allSatisfy { ((try? $0.savedTracks()) ?? []).count == 1 } }
        var shown = SoundscapeWidgetState()
        let playback = SoundscapePlayback(
            libraries: libraries, defaults: UserDefaults(suiteName: "example.now-playing.\(UUID().uuidString)")!,
            player: AVQueuePlayer(), publish: { shown = $0 })
        try playback.setVolume(0)
        for album in SoundscapeAlbum.all {
            try await playback.playAlbum(album)
            try await wait("\(album.id) advancing") { playback.isAdvancing }
            playback.publishWidgetState()
            let info = MPNowPlayingInfoCenter.default().nowPlayingInfo
            try require(info?[MPMediaItemPropertyAlbumTitle] as? String == album.title, "system player names \(album.title)")
            try require(shown.album == album, "widget names \(album.title)")
        }
        playback.teardown()
    }

    /// Nothing plays once the app has ended, so the widget must not keep showing Pause and a running clock (mbrtk).
    @MainActor
    static func quitWhilePlaying() async throws {
        let library = try savedLibrary()
        try await wait("saved track verified") { ((try? library.savedTracks()) ?? []).count == 1 }
        var shown = SoundscapeWidgetState()
        let defaults = UserDefaults(suiteName: "example.now-playing.\(UUID().uuidString)")!
        let playback = playback(library, defaults: defaults) { shown = $0 }
        try playback.setVolume(0)
        try playback.playSavedAlbum()
        try await wait("album advancing") { shown.playing && shown.advancing && shown.duration != nil }
        NotificationCenter.default.post(name: UIApplication.willTerminateNotification, object: nil)
        try require(!shown.playing && !shown.advancing, "the widget is told before the app is gone")
        try require(shown.selectedID == "example-track-1" && shown.canPlaySaved, "the track stays ready to resume")
        playback.teardown()

        // The next start has no player item yet: the widget's bar needs the track's length beside its position.
        let next = Self.playback(library, defaults: defaults) { shown = $0 }
        shown = SoundscapeWidgetState()
        next.publishWidgetState()
        try require(!shown.playing && shown.duration.map { abs($0 - 4) < 0.5 } == true, "restored length: \(String(describing: shown.duration))")
        next.teardown()
    }
    #endif
}
