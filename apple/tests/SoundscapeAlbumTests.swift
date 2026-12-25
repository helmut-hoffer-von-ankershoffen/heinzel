import Foundation
import AVFoundation

/// Reusable CLI assertions for the injected product player; no singleton or widget publisher.
@MainActor
struct SoundscapeAlbumTests {
    struct Failure: Error, CustomStringConvertible { let description: String }

    static func require(_ value: Bool, _ message: String) throws {
        if !value { throw Failure(description: message) }
    }

    static func wait(_ message: String, until predicate: () throws -> Bool) async throws {
        for _ in 0..<300 {
            if try predicate() { return }
            try await Task.sleep(for: .milliseconds(100))
        }
        throw Failure(description: message)
    }

    static func offline(library: AlbumLibrary, defaults: UserDefaults) async throws {
        try await wait("copied store did not finish re-verification") { try library.savedTracks().count == 2 }
        try require(library.snapshot()["phase"] as? String == "ready", "cold complete album lost its ready status")
        let tracks = try library.savedTracks()
        var states: [SoundscapeWidgetState] = []
        let playback = SoundscapePlayback(libraries: [library], defaults: defaults, publish: { states.append($0) })
        playback.player.isMuted = true
        defer { playback.pause() }
        try require(tracks.allSatisfy { $0.url.isFileURL }, "offline queue contains remote media")
        try playback.playSavedAlbum()
        try require(playback.currentTitle == tracks[0].title, "cold Play selected wrong title")
        try await wait("local decode did not progress") {
            try require(playback.errorMessage == nil, "local decode failed")
            return playback.player.currentTime().seconds > 0.1
        }
        try await wait("Off did not naturally advance by title") { playback.currentTitle == tracks[1].title }
        try await wait("Off did not stop at album end") { !playback.isPlaying }
        try require(playback.currentTitle == tracks[1].title, "Off wrapped")
        playback.cycleRepeat()
        try require(playback.repeatMode == "Album", "Off → Album failed")
        try playback.select(tracks[1].id)
        try await wait("Album did not naturally wrap") { playback.currentTitle == tracks[0].title }
        try playback.previous()
        try require(playback.currentTitle == tracks[1].title, "Album previous failed to wrap")
        try playback.next()
        try require(playback.currentTitle == tracks[0].title, "Album next failed to wrap")
        playback.cycleRepeat()
        try require(playback.repeatMode == "Track", "Album → Track failed")
        try playback.select(tracks[0].id)
        var reachedEnd = false
        try await wait("Track did not repeat the selected title") {
            try require(playback.currentTitle == tracks[0].title, "Track advanced to another title")
            let seconds = playback.player.currentTime().seconds
            if seconds > 0.8 { reachedEnd = true }
            return reachedEnd && seconds < 0.4 && playback.isPlaying
        }
        playback.cycleRepeat()
        try require(playback.repeatMode == "Off", "Track → Off failed")
        playback.pause()
        try playback.toggle()
        try require(playback.isPlaying, "toggle did not resume")
        try playback.toggle()
        try require(!playback.isPlaying, "toggle did not pause")
        try playback.select(tracks[1].id)
        playback.openPicker()
        try require(playback.showingPicker && playback.showingDock, "picker route missing")
        playback.openVideo()
        try require(!playback.showingPicker && playback.showingDock, "Watch route missing")
        try require(playback.videoURL == tracks[1].url, "Watch did not use selected cached file")
        try await wait("selected cached video did not advance") { playback.player.currentTime().seconds > 0.1 }
        playback.pause()
        try require(states.last?.selectedID == tracks[1].id && states.last?.video == true &&
                    (states.last?.position ?? 0) > 0.1, "paused video position missing from widget snapshot")
        let snapshot = library.snapshot()
        try require(states.last?.verified == (snapshot["verified"] as? Int) &&
                    states.last?.total == (snapshot["total"] as? Int) &&
                    states.last?.phase == (snapshot["phase"] as? String), "published download snapshot differs")

        let savedPosition = states.last?.position ?? 0
        var restoredState: SoundscapeWidgetState?
        var firstAdvancingPosition: Double?
        let restored = SoundscapePlayback(libraries: [library], defaults: defaults, publish: { state in
            restoredState = state
            if state.advancing && firstAdvancingPosition == nil { firstAdvancingPosition = state.position }
        })
        restored.player.isMuted = true
        defer { restored.pause() }
        restored.openVideo(trackID: tracks[1].id)
        try require(restored.isResuming && abs((restoredState?.position ?? 0) - savedPosition) < 0.05 &&
                    restoredState?.advancing == false,
                    "opening saved video reset or advanced the widget clock while seeking")
        try await wait("widget never resumed after seeking") {
            restoredState?.advancing == true && restored.player.currentTime().seconds > savedPosition + 0.05
        }
        try require(!restored.isResuming && (firstAdvancingPosition ?? 0) >= savedPosition - 0.05,
                    "widget began advancing from before the checkpoint")
        restored.pause()

        var retryPosition: Double?
        var interruptedState: SoundscapeWidgetState?
        let interrupted = SoundscapePlayback(
            libraries: [library], defaults: defaults,
            resumeSeek: { _, time, completion in
                retryPosition = time.seconds
                completion(false)
            },
            publish: { interruptedState = $0 }
        )
        interrupted.player.isMuted = true
        defer { interrupted.pause() }
        interrupted.openVideo(trackID: tracks[1].id)
        try await wait("interrupted seek did not surface a playback error") { interrupted.errorMessage != nil }
        try require((retryPosition ?? 0) > 0.1 &&
                    abs((interruptedState?.position ?? 0) - (retryPosition ?? 0)) < 0.05, "interrupted seek did not retain checkpoint \(retryPosition ?? -1)")
        try require(interruptedState?.playing == false && !interrupted.isResuming,
                    "interrupted seek did not stop playback")
    }
    static let second = SoundscapeAlbum.named("stay-close-until-we-see-the-light")

    /// What `defaults` held for a person who used the first album before there were two.
    private static let oldState = """
        {"title":"Example Track 2","playing":true,"repeatMode":"Off","verified":4,"total":4,"phase":"ready","selectedID":\
        "example-track-2","albumArtwork":false,"video":false,"position":0.7,"sampledAt":0,"duration":1.5,"origin":"saved",\
        "advancing":true,"canPlaySaved":true,"canPrevious":true,"canNext":false,"canWatch":true}
        """

    private static func files(_ root: URL) throws -> [String: Data] {
        var found = [String: Data]()
        for url in try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: [.isRegularFileKey])
        where try url.resourceValues(forKeys: [.isRegularFileKey]).isRegularFile == true {
            found[url.lastPathComponent] = try Data(contentsOf: url)
        }
        return found
    }

    /// Two albums on a device that had one: the first as it was, the second beside it, neither inside the other.
    static func albums(root: URL, libraries: [AlbumLibrary], defaults: UserDefaults) async throws {
        let first = SoundscapeAlbum.first
        try require(SoundscapeAlbum.all.map(\.id) == [second.id, "dreaming-of-electric-snow"], "newest album not first")
        try require(SoundscapeAlbum.named(nil) == first && SoundscapeAlbum.named("gone") == first, "no id is not the first album")
        try require(second.posters.count == 14 && first.posters.count == 37 &&
                    Set(second.posters.keys).isDisjoint(with: first.posters.keys), "a track id names two albums")
        guard let old = libraries.first(where: { $0.album == first }), let new = libraries.first(where: { $0.album == second })
        else { throw Failure(description: "a library is missing") }
        // A copied file is checked afresh and its receipt rewritten: compare from when that is done.
        try await wait("old files did not verify") { old.snapshot()["verified"] as? Int == 4 }
        try require(try new.savedTracks().isEmpty && new.snapshot()["phase"] as? String == "idle", "second album was not empty")
        let before = try files(root)

        defaults.set(Data(oldState.utf8), forKey: "soundscapePlayback")
        let widget = try JSONDecoder().decode(SoundscapeWidgetState.self, from: Data(oldState.utf8))
        try require(widget.albumID == nil && widget.album == first, "an old widget state is not the first album")
        var states: [SoundscapeWidgetState] = []
        let playback = SoundscapePlayback(libraries: libraries, defaults: defaults, publish: { states.append($0) })
        playback.player.isMuted = true
        defer { playback.pause() }
        try require(playback.album == first && playback.selectedID == "example-track-2" && !playback.showsAlbumArtwork &&
                    playback.currentTitle == "Example Track 2" && playback.playbackPosition == 0.7, "old saved state changed")
        playback.publishWidgetState()
        try require(states.last?.albumID == first.id && states.last?.canPrevious == true && states.last?.canNext == false &&
                    states.last?.verified == 4 && states.last?.phase == "ready",
                    "first album's widget state changed")
        try playback.playSavedAlbum()
        try await wait("first album did not resume where it was") { playback.isAdvancing && playback.playbackPosition > 0.7 }

        // Picked: the first stops at once, the second takes its place at its first track.
        let picking = Task { try await playback.playAlbum(second) }
        await Task.yield()
        try require(playback.album == second && playback.selectedID == nil && playback.player.currentItem == nil &&
                    states.last?.albumID == second.id && states.last?.playing == false, "picked album did not take over at once")
        try await picking.value
        let tracks = try await new.catalogTracks()
        try require(tracks.map(\.id) == ["kiritimati-were-not-alone", "tokyo-bounce"], "second album's tracks wrong")
        try require(playback.selectedID == tracks[0].id && playback.currentTitle == tracks[0].title && playback.isPlaying,
                    "second album did not start at its first track")
        try require(new.mediaSnapshot(selectedID: tracks[0].id)["albumID"] as? String == second.id &&
                    old.mediaSnapshot(selectedID: nil)["albumID"] as? String == first.id, "page snapshot names the wrong album")
        try await wait("second album never saved") { new.snapshot()["phase"] as? String == "ready" }
        try require(try files(root) == before, "second album changed the first's files")
        try require(try new.savedTracks().allSatisfy { $0.url.path.contains("/\(second.id)/") }, "second album saved elsewhere")

        // Next and Previous stay inside it, at both ends.
        for tracksOf in [second, first] {
            if playback.album != tracksOf { try await playback.playAlbum(tracksOf) }
            let ids = try playback.savedTracks().map(\.id)
            try require(ids.count == 2 && playback.selectedID == ids[0], "\(tracksOf.id) did not start at its first track")
            try await playback.previousApp()
            try require(playback.selectedID == ids[0], "Previous left the start of \(tracksOf.id)")
            try await playback.nextApp()
            try await playback.nextApp()
            try require(playback.selectedID == ids[1] && !playback.isPlaying && playback.album == tracksOf, "Next left the end of \(tracksOf.id)")
            playback.cycleRepeat()
            try playback.next()
            try require(playback.selectedID == ids[0], "Repeat all left \(tracksOf.id) at its end")
            try playback.previous()
            try require(playback.selectedID == ids[1] && playback.album == tracksOf, "Repeat all left \(tracksOf.id) at its start")
            playback.setRepeat("Off")
        }
        // A track names its album: from the page's menu, a widget drawn earlier, or Watch.
        try await playback.selectApp(tracks[1].id)
        try require(playback.album == second && playback.selectedID == tracks[1].id, "a track did not bring its album")
        playback.pause()
        try await playback.playAlbum(first)
        await playback.openWidgetTrack(tracks[1].id)
        try require(playback.album == second && playback.selectedID == tracks[1].id && !playback.isPlaying, "an earlier widget's track")
        try await playback.playAlbum(first)
        playback.openVideo(trackID: tracks[1].id)
        try require(playback.album == second && playback.selectedID == tracks[1].id && playback.isPlaying, "Watch of an earlier widget")
        try await wait("second track did not advance") { playback.playbackPosition > 0.3 }
        playback.pause()
        try require(states.last?.albumID == second.id && states.last?.selectedID == tracks[1].id, "second album not saved")
        defaults.synchronize()
    }

    /// A fresh process: the second album, its track and its position are back, and play from the saved files.
    static func albumsAfterRestart(libraries: [AlbumLibrary], defaults: UserDefaults) async throws {
        let playback = SoundscapePlayback(libraries: libraries, defaults: defaults, publish: { _ in })
        playback.player.isMuted = true
        defer { playback.pause() }
        let position = playback.playbackPosition
        try require(playback.album == second && playback.selectedID == "tokyo-bounce" && position > 0.2, "restart lost the second album")
        try await wait("second album's files did not verify") { try playback.savedTracks().count == 2 }
        try playback.toggle()
        try await wait("second album did not resume") { playback.isAdvancing && playback.playbackPosition >= position }
        try require(playback.selectedID == "tokyo-bounce", "resume changed the track")
    }

    /// A catalogue without the second album: it says so, and the first plays on when picked again.
    static func albumMissing(libraries: [AlbumLibrary], defaults: UserDefaults) async throws {
        defaults.removeObject(forKey: "soundscapePlayback")
        let playback = SoundscapePlayback(libraries: libraries, defaults: defaults, publish: { _ in })
        playback.player.isMuted = true
        defer { playback.pause() }
        try await playback.playAlbum()
        try require(playback.album == .first && playback.isPlaying, "first album did not play")
        do { try await playback.playAlbum(second); throw Failure(description: "a missing album played") }
        catch let failure as Failure { throw failure }
        catch { try require(playback.album == second && playback.errorMessage != nil && !playback.isPlaying, "no word about it") }
        try await playback.playAlbum(.first)
        try require(playback.album == .first && playback.isPlaying && playback.errorMessage == nil, "first album did not come back")
    }

    /// Each album has its own limit: 17 tracks fit the first and are refused for the second.
    static func albumLimits(libraries: [AlbumLibrary]) async throws {
        for library in libraries {
            let count = try? await library.catalogTracks().count
            try require(count == (library.album == second ? nil : 17), "\(library.album.id) took \(count ?? 0) tracks")
        }
    }
}
