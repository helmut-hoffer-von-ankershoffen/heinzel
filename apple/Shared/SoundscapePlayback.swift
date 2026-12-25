import AVFoundation
import ImageIO
import Observation
import WidgetKit
#if os(macOS) && HEINZEL_APP_INTENTS
import AppKit
#endif
#if os(iOS) && HEINZEL_APP_INTENTS
import MediaPlayer
import UIKit
#endif

/// One atomic document contains both playback selection and observed download state.
struct SoundscapeWidgetState: Codable {
    var title = "Soundscape"
    var playing = false
    var repeatMode = "Off"
    var verified = 0
    var total = 0
    var phase = "unavailable"
    var downloadFraction: Double?
    var albumArtwork: Bool?
    /// A state saved before there were two albums names none and means the first.
    var albumID: String?
    var selectedID: String?
    var video = false
    var posterID: String?
    var position: Double?
    var sampledAt: Date?
    var duration: Double?
    var origin = "none"
    var advancing = false
    var canPlaySaved = false
    var canPrevious = false
    var canNext = false
    var canWatch = false

    var album: SoundscapeAlbum { .named(albumID) }

    var playbackOrigin: Date? {
        guard let sampledAt, let position, position.isFinite, position >= 0 else { return nil }
        return sampledAt.addingTimeInterval(-position)
    }

    var artworkURL: URL? {
        guard let id = posterID, Self.validPosterID(id),
              let folder = Self.url?.deletingLastPathComponent() else { return nil }
        return folder.appending(path: "soundscape-\(id).jpg")
    }

    private static func validPosterID(_ id: String) -> Bool {
        id.utf8.count == 64 && id.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    private static var url: URL? {
        ActivityWidgetData.sharedCatalogURL()?.deletingLastPathComponent()
            .appendingPathComponent("soundscape-state.json")
    }

    static func read() -> Self? {
        guard let url, let data = try? Data(contentsOf: url),
              let value = try? JSONDecoder().decode(Self.self, from: data),
              ["Off", "Album", "Track"].contains(value.repeatMode),
              value.verified >= 0, value.total >= value.verified,
              ["idle", "downloading", "paused", "cancelled", "ready", "failed"].contains(value.phase),
              ["none", "saved", "stream"].contains(value.origin),
              let sampledAt = value.sampledAt, sampledAt.timeIntervalSince1970.isFinite,
              let position = value.position, position.isFinite, (0...2_678_400).contains(position),
              value.duration.map({ $0.isFinite && $0 > 0 && $0 <= 2_678_400 }) ?? true,
              value.posterID.map(Self.validPosterID) ?? true,
              value.selectedID.map({ !$0.isEmpty }) ?? true,
              value.downloadFraction.map({ $0.isFinite && (0...1).contains($0) }) ?? true,
              !value.advancing || value.playing,
              !value.playing || (value.selectedID != nil && value.origin != "none"),
              value.canPlaySaved || (value.selectedID != nil && value.origin != "none") || !(value.canPrevious || value.canNext),
              !value.canWatch || value.selectedID != nil,
              !value.canPlaySaved || value.verified > 0
        else { return nil }
        return value
    }

    func write(poster: URL?) {
        guard let url = Self.url else { return }
        var state = self
        state.posterID = nil
        if let poster, Self.validPosterID(poster.deletingPathExtension().lastPathComponent) {
            let id = poster.deletingPathExtension().lastPathComponent
            let destination = url.deletingLastPathComponent().appending(path: "soundscape-\(id).jpg")
            if !FileManager.default.fileExists(atPath: destination.path),
               let source = CGImageSourceCreateWithURL(poster as CFURL, nil) {
                let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                                               kCGImageSourceThumbnailMaxPixelSize: 160,
                                               kCGImageSourceCreateThumbnailWithTransform: true]
                let bytes = NSMutableData()
                if let thumbnail = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
                   let writer = CGImageDestinationCreateWithData(bytes, "public.jpeg" as CFString, 1, nil) {
                    CGImageDestinationAddImage(writer, thumbnail, nil)
                    if CGImageDestinationFinalize(writer) { try? (bytes as Data).write(to: destination, options: .atomic) }
                }
            }
            if FileManager.default.fileExists(atPath: destination.path) { state.posterID = id }
        }
        do { try JSONEncoder().encode(state).write(to: url, options: .atomic) }
        catch { return }
        // Old entries may lose their thumbnail, but must never borrow a new selection's art.
        let keep = state.posterID.map { "soundscape-\($0).jpg" }
        let folder = url.deletingLastPathComponent()
        for file in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [] {
            let name = file.lastPathComponent
            if name.hasPrefix("soundscape-"), name.hasSuffix(".jpg"), name != keep,
               Self.validPosterID(String(name.dropFirst(11).dropLast(4))) {
                try? FileManager.default.removeItem(at: file)
            }
        }
    }
}

/// All transport commands run in the app process and share this queue.
@MainActor @Observable
final class SoundscapePlayback {
    static let shared: SoundscapePlayback = {
        let playback = SoundscapePlayback()
        playback.publishWidgetState()
        return playback
    }()
    static let changed = Notification.Name("SoundscapePlayback.changed")
    struct DockRequest: Equatable {
        enum Destination { case picker, track }
        let destination: Destination
        let id = UUID()
    }
    var dockRequest: DockRequest?
    static let dockRequested = Notification.Name("SoundscapePlayback.dockRequested")
    static let widgetPlaybackRequested = Notification.Name("SoundscapePlayback.widgetPlaybackRequested")
    /// A system transport command for the page's own player; `userInfo["action"]` is play, pause or stop.
    static let webCommandRequested = Notification.Name("SoundscapePlayback.webCommandRequested")
    typealias ResumeSeek = @MainActor (AVQueuePlayer, CMTime, @escaping @Sendable (Bool) -> Void) -> Void

    private let libraries: [AlbumLibrary]
    /// The picked album: Next, Previous, Repeat, the widgets and the system player stay inside it.
    private(set) var album: SoundscapeAlbum
    /// The picked album's files and download.
    var library: AlbumLibrary { library(of: album) }
    private let resumeSeek: ResumeSeek
    private let defaults: UserDefaults
    private let publish: @MainActor (SoundscapeWidgetState) -> Void
    private var downloadObserver: NSObjectProtocol?
    private var positionObserver: Any?
    private var restoredPosition: Double = 0
    /// The last known length of a track, also from the previous process: without a player item nothing reports it.
    private var lastDuration: (id: String, seconds: Double)?
    private var pendingResumePosition: Double?
    var isResuming: Bool { pendingResumePosition != nil }
    private var loadedURL: URL?
    private var albumEnded = false
    let player: AVQueuePlayer
    var hasActiveSession: Bool {
        loadedURL != nil && player.currentItem != nil && player.currentItem?.status != .failed && !albumEnded
    }
    var isAdvancing: Bool { isPlaying && !isResuming && player.timeControlStatus == .playing }
    var volume: Double { Double(player.volume) }
    var muted: Bool { player.isMuted || player.volume == 0 }
    var effectiveGain: Double { muted || !isPlaying ? 0 : volume }

    func setVolume(_ gain: Double) throws {
        guard gain.isFinite, (0...1).contains(gain) else { throw PlaybackError.invalidGain }
        player.volume = Float(gain)
        player.isMuted = gain == 0
        defaults.set(gain, forKey: "soundscapeVolume")
        publishWidgetState()
    }
    private(set) var errorMessage: String?
    private(set) var isPlaying = false
    private(set) var repeatMode: String
    private(set) var currentTitle: String
    private var watchGeneration = UUID()
    var dockWidth: CGFloat?
    #if os(macOS)
    var showingDock = false
    #else
    var showingDock = false { didSet { if !showingDock { watchGeneration = UUID() } } }
    #endif
    var showingPicker = false { didSet { if showingPicker { watchGeneration = UUID() } } }
    private(set) var videoURL: URL?
    private var tracks: [AlbumPlayableTrack] = []
    private(set) var selectedID: String?
    private var videoSelected: Bool
    private(set) var showsAlbumArtwork: Bool
    private var rateObservation: NSKeyValueObservation?
    private var itemObservation: NSKeyValueObservation?
    private var durationObservation: NSKeyValueObservation?
    private var timeControlObservation: NSKeyValueObservation?
    private var seekObserver: NSObjectProtocol?
    private var publishedDuration: Double?
    private var endObserver: NSObjectProtocol?
    private var failureObserver: NSObjectProtocol?
    private var quitObserver: NSObjectProtocol?
    /// The next track, already queued behind the current item so the player crosses the boundary by itself.
    private var upcoming: (item: AVPlayerItem, id: String)?
    private var currentItemObservation: NSKeyValueObservation?
    #if os(iOS) && HEINZEL_APP_INTENTS
    private var remoteTargets: [(MPRemoteCommand, Any)] = []
    private var lifecycleObservers: [NSObjectProtocol] = []
    private var artworkURL: URL?
    private var nowPlayingArtwork: MPMediaItemArtwork?
    private var nowPlayingSession: UUID?
    private(set) var webNowPlaying: WebNowPlaying?
    #endif

    // Restore only selection, never a previous process's transport availability.
    private struct Selection: Decodable {
        var title: String?
        var albumID: String?
        var selectedID: String?
        var repeatMode: String?
        var video: Bool?
        var position: Double?
        var duration: Double?
        var albumArtwork: Bool?
    }

    /// Fixture dependencies isolate playback, publishing and the outcome of a resume seek.
    init(libraries: [AlbumLibrary] = AlbumLibrary.all, defaults: UserDefaults = .standard,
         player: AVQueuePlayer = AVQueuePlayer(),
         resumeSeek: @escaping ResumeSeek = { player, time, completion in
             player.seek(to: time, completionHandler: completion)
         },
         publish: @escaping @MainActor (SoundscapeWidgetState) -> Void = { state in
             let library = AlbumLibrary.of(state.album)
             state.write(poster: state.albumArtwork == true ? library.approvedSavedCover() : library.approvedSavedPoster(for: state.selectedID))
             WidgetCenter.shared.reloadTimelines(ofKind: "HeinzelSoundscape")
             WidgetCenter.shared.reloadTimelines(ofKind: ActivityWidgetData.musicChatKind)
         }) {
        self.player = player
        self.libraries = libraries
        self.resumeSeek = resumeSeek
        self.defaults = defaults
        self.publish = publish
        let gain = defaults.object(forKey: "soundscapeVolume") as? Double ?? 1
        player.volume = Float(gain.isFinite && (0...1).contains(gain) ? gain : 1)
        player.isMuted = player.volume == 0
        let saved = defaults.data(forKey: "soundscapePlayback")
            .flatMap { try? JSONDecoder().decode(Selection.self, from: $0) }
        album = .named(saved?.albumID)
        selectedID = saved?.selectedID
        let mode = saved?.repeatMode ?? "Off"
        repeatMode = ["Off", "Album", "Track"].contains(mode) ? mode : "Off"
        currentTitle = saved?.title ?? "Soundscape"
        videoSelected = saved?.video ?? false
        showsAlbumArtwork = saved?.albumArtwork ?? (saved?.selectedID == nil)
        let position = saved?.position ?? 0
        restoredPosition = position.isFinite ? min(max(0, position), 2_678_400) : 0
        if let id = saved?.selectedID, let seconds = saved?.duration, seconds.isFinite, seconds > 0 {
            lastDuration = (id, seconds)
        }
        downloadObserver = NotificationCenter.default.addObserver(
            forName: AlbumLibrary.changed, object: nil, queue: .main
        ) { [weak self] _ in
            Task { @MainActor [weak self] in self?.publishWidgetState() }
        }
        positionObserver = player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 5, preferredTimescale: 1), queue: .main) {
            [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self, isPlaying, let data = self.defaults.data(forKey: "soundscapePlayback"),
                      var checkpoint = try? JSONDecoder().decode(SoundscapeWidgetState.self, from: data),
                      checkpoint.selectedID == selectedID else { return }
                checkpoint.position = playbackPosition
                checkpoint.sampledAt = .now
                if let encoded = try? JSONEncoder().encode(checkpoint) { self.defaults.set(encoded, forKey: "soundscapePlayback") }
                #if os(iOS) && HEINZEL_APP_INTENTS
                // Keeps the system clock honest and reclaims Now Playing if anything else cleared it.
                self.updateNowPlaying()
                #endif
            }
        }
        rateObservation = player.observe(\.rate, options: [.new]) { [weak self] _, _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                let playing = self.loadedURL != nil && self.player.rate != 0
                self.setPlaying(playing)
            }
        }
        timeControlObservation = player.observe(\.timeControlStatus, options: [.new]) { [weak self] _, _ in
            Task { @MainActor [weak self] in self?.publishWidgetState() }
        }
        currentItemObservation = player.observe(\.currentItem, options: [.new]) { [weak self] _, _ in
            Task { @MainActor [weak self] in self?.adoptAdvancedItem() }
        }
        seekObserver = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemTimeJumped, object: nil, queue: .main
        ) { [weak self] note in
            guard let item = note.object as? AVPlayerItem else { return }
            Task { @MainActor [weak self] in
                guard let self, self.player.currentItem === item else { return }
                self.publishWidgetState()
            }
        }
        // A previous process's playing flag is not evidence of live playback.
        endObserver = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemDidPlayToEndTime, object: nil, queue: .main
        ) { [weak self] note in
            guard let item = note.object as? AVPlayerItem else { return }
            Task { @MainActor [weak self] in
                guard let self, self.player.currentItem === item else { return }
                self.watchGeneration = UUID()
                // A queued next item: the player advances by itself, also while the app is suspended (e42gs).
                if let upcoming = self.upcoming, self.player.items().contains(where: { $0 === upcoming.item }) { return }
                do {
                    if self.repeatMode == "Track" { self.albumEnded = true; try self.startSelected() }
                    else { try self.move(1) }
                } catch { self.fail(error.localizedDescription) }
            }
        }
        failureObserver = NotificationCenter.default.addObserver(
            forName: .AVPlayerItemFailedToPlayToEndTime, object: nil, queue: .main
        ) { [weak self] note in
            guard let item = note.object as? AVPlayerItem else { return }
            Task { @MainActor [weak self] in
                guard let self, self.player.currentItem === item else { return }
                self.failCurrentItem("Playback stopped. Open Sound and try again.")
            }
        }
        observeQuit()
    }

    /// Playback ends with the app, but the widget keeps what it was told last: Pause and a clock that runs on. The
    /// process is gone right after this notification, so the state is published before the handler returns.
    private func observeQuit() {
        #if HEINZEL_APP_INTENTS
        #if os(macOS)
        let quit = NSApplication.willTerminateNotification
        #else
        let quit = UIApplication.willTerminateNotification
        #endif
        quitObserver = NotificationCenter.default.addObserver(forName: quit, object: nil, queue: nil) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.isPlaying else { return }
                self.pause()
            }
        }
        #endif
    }

    func savedTracks() throws -> [AlbumPlayableTrack] {
        try library.savedTracks()
    }

    private func library(of album: SoundscapeAlbum) -> AlbumLibrary {
        libraries.first { $0.album == album } ?? libraries[0]
    }

    /// Turns to another album: what played stops, and that album waits at its first track.
    private func turn(to next: SoundscapeAlbum) {
        guard next != album else { return }
        clearItem()
        isPlaying = false
        album = next
        tracks = []
        selectedID = nil
        currentTitle = "Soundscape"
        showsAlbumArtwork = true
        videoSelected = false
        restoredPosition = 0
        albumEnded = false
        errorMessage = nil
    }

    private func loadSaved() throws {
        if loadedURL?.isFileURL == false {
            restoredPosition = playbackPosition
            clearItem()
            isPlaying = false
        }
        tracks = try savedTracks()
        guard !tracks.isEmpty else { clearItem(); throw PlaybackError.noSavedTracks }
        if !tracks.contains(where: { $0.id == selectedID }) {
            selectedID = tracks[0].id
            restoredPosition = 0
            clearItem()
        }
    }

    /// App entry: starts automatic saving and permits streaming while files arrive. An album picked by name turns to
    /// it at once, so its download, its words and a failure are its own; without one the picked album goes on.
    func playAlbum(_ picked: SoundscapeAlbum? = nil) async throws {
        watchGeneration = UUID()
        let generation = watchGeneration
        if let picked, picked != album {
            turn(to: picked)
            publishWidgetState()
        }
        do {
            let available = try await library.playableTracks()
            guard watchGeneration == generation else { return }
            tracks = available
            guard !tracks.isEmpty else { throw PlaybackError.noSavedTracks }
            if !tracks.contains(where: { $0.id == selectedID }) {
                selectedID = tracks[0].id
                restoredPosition = 0
                clearItem()
            }
            try startSelected()
        } catch {
            guard watchGeneration == generation else { return }
            fail(error.localizedDescription)
            throw error
        }
    }

    /// A cold widget session uses only locally verified, saved media.
    func playSavedAlbum() throws {
        watchGeneration = UUID()
        do { try loadSaved(); try startSelected() }
        catch { fail(error.localizedDescription); throw error }
    }

    func toggle() throws {
        watchGeneration = UUID()
        // Decide before local verification can replace an app's streaming item.
        if isPlaying || player.rate != 0 { pause(); return }
        do {
            if loadedURL == nil || player.currentItem == nil { try loadSaved() }
            try startSelected()
        } catch { fail(error.localizedDescription); throw error }
    }

    func previous() throws { try moveFromWidget(-1) }
    func next() throws { try moveFromWidget(1) }

    private func moveFromWidget(_ delta: Int) throws {
        watchGeneration = UUID()
        do {
            if loadedURL == nil || player.currentItem == nil { try loadSaved() }
            try move(delta)
        } catch { fail(error.localizedDescription); throw error }
    }

    func toggleApp() async throws {
        if isPlaying { pause() } else { try await playAlbum() }
    }

    func previousApp() async throws { try await moveApp(-1) }
    func nextApp() async throws { try await moveApp(1) }

    private func moveApp(_ delta: Int) async throws {
        watchGeneration = UUID()
        let generation = watchGeneration
        do {
            let available = try await library.playableTracks()
            guard watchGeneration == generation else { return }
            tracks = available
            guard !tracks.isEmpty else { throw PlaybackError.noSavedTracks }
            try move(delta)
        } catch {
            guard watchGeneration == generation else { return }
            fail(error.localizedDescription)
            throw error
        }
    }

    private func move(_ delta: Int) throws {
        if tracks.isEmpty { try loadSaved() }
        let index = tracks.firstIndex(where: { $0.id == selectedID }) ?? 0
        var next = index + delta
        if !tracks.indices.contains(next) {
            guard repeatMode == "Album" else {
                if delta > 0 { albumEnded = true; pause() }
                return
            }
            next = (next + tracks.count) % tracks.count
        }
        selectedID = tracks[next].id
        showsAlbumArtwork = false
        restoredPosition = 0
        clearItem()
        try startSelected()
    }

    func selectApp(_ id: String) async throws {
        watchGeneration = UUID()
        let generation = watchGeneration
        let target = SoundscapeAlbum.of(track: id) ?? album
        let available = try await library(of: target).playableTracks()
        guard watchGeneration == generation else { return }
        guard available.contains(where: { $0.id == id }) else { throw PlaybackError.noSavedTracks }
        turn(to: target)
        tracks = available
        if selectedID != id { restoredPosition = 0; clearItem() }
        selectedID = id
        showsAlbumArtwork = false
        try startSelected()
    }

    func select(_ id: String, video: Bool = false) throws {
        watchGeneration = UUID()
        do {
            try loadSaved()
            guard tracks.contains(where: { $0.id == id }) else { throw PlaybackError.noSavedTracks }
            if selectedID != id { restoredPosition = 0; clearItem() }
            selectedID = id
            showsAlbumArtwork = false
            videoSelected = video
            try startSelected()
        } catch { fail(error.localizedDescription); throw error }
    }

    func cycleRepeat() { setRepeat(SoundscapeRepeat.next(after: repeatMode)) }

    /// Off, repeat all (the album) or repeat one (the current track, replayed by the end observer).
    func setRepeat(_ mode: String) {
        guard SoundscapeRepeat.modes.contains(mode) else { return }
        repeatMode = mode
        if !albumEnded { scheduleUpcoming() }
        publishWidgetState()
    }

    private func activateAudio() throws {
        #if os(iOS)
        try AVAudioSession.sharedInstance().setCategory(.playback, mode: .default)
        try AVAudioSession.sharedInstance().setActive(true)
        #endif
    }

    private func startSelected(autoplay: Bool = true) throws {
        guard let track = tracks.first(where: { $0.id == selectedID })
        else { throw PlaybackError.noSavedTracks }
        currentTitle = track.title
        if autoplay { try activateAudio() }
        if loadedURL == track.url, player.currentItem != nil, player.currentItem?.status != .failed {
            if autoplay && albumEnded {
                pendingResumePosition = nil
                player.seek(to: .zero)
                albumEnded = false
            }
            currentTitle = track.title
            videoURL = videoSelected ? track.url : nil
            errorMessage = nil
            scheduleUpcoming()
            if autoplay { player.play() }
            setPlaying(player.rate != 0)
            return
        }
        let position = albumEnded ? 0 : playbackPosition
        clearItem()
        albumEnded = false
        // Without a queued next item, keep the completed item until the album-end transition runs.
        player.actionAtItemEnd = .pause
        let item = AVPlayerItem(url: track.url)
        observe(item)
        player.insert(item, after: nil)
        loadedURL = track.url
        if position > 0 {
            pendingResumePosition = position
            resumeSeek(player, CMTime(seconds: position, preferredTimescale: 600)) { [weak self] finished in
                Task { @MainActor [weak self] in
                    guard let self, self.player.currentItem === item, self.pendingResumePosition != nil else { return }
                    guard finished else {
                        self.failCurrentItem("Playback could not resume. Open Sound and try again.")
                        return
                    }
                    self.pendingResumePosition = nil
                    self.publishWidgetState()
                }
            }
        }
        restoredPosition = 0
        currentTitle = track.title
        videoURL = videoSelected ? track.url : nil
        errorMessage = nil
        scheduleUpcoming()
        if autoplay { player.play() }
        setPlaying(player.rate != 0)
    }

    private func observe(_ item: AVPlayerItem) {
        itemObservation = item.observe(\.status, options: [.new]) { [weak self] item, _ in
            Task { @MainActor [weak self] in
                guard let self, self.player.currentItem === item, item.status == .failed else { return }
                self.failCurrentItem("This track could not play. Open Sound and try again.")
            }
        }
        durationObservation = item.observe(\.duration, options: [.new]) { [weak self] item, _ in
            Task { @MainActor [weak self] in
                guard let self, self.player.currentItem === item,
                      item.duration.seconds.isFinite, item.duration.seconds > 0,
                      item.duration.seconds != self.publishedDuration else { return }
                self.publishWidgetState()
            }
        }
    }

    /// The track that follows the current one under the repeat mode, or nil at the end of the album with repeat off.
    private func followingTrack() -> AlbumPlayableTrack? {
        guard let index = tracks.firstIndex(where: { $0.id == selectedID }) else { return nil }
        if repeatMode == "Track" { return tracks[index] }
        if tracks.indices.contains(index + 1) { return tracks[index + 1] }
        return repeatMode == "Album" ? tracks.first : nil
    }

    /// Queue the following track behind the current item. AVQueuePlayer then crosses the boundary on its own, so
    /// playback continues while the app is suspended in the background (a widget start never foregrounds it).
    private func scheduleUpcoming() {
        guard let current = player.currentItem, loadedURL != nil,
              let next = followingTrack() else {
            dropUpcoming()
            return
        }
        if let upcoming, upcoming.id == next.id, (upcoming.item.asset as? AVURLAsset)?.url == next.url,
           player.items().contains(where: { $0 === upcoming.item }) {
            player.actionAtItemEnd = .advance
            return
        }
        dropUpcoming()
        let item = AVPlayerItem(url: next.url)
        guard player.canInsert(item, after: current) else { return }
        player.insert(item, after: current)
        upcoming = (item, next.id)
        player.actionAtItemEnd = .advance
    }

    private func dropUpcoming() {
        if let upcoming, player.items().contains(where: { $0 === upcoming.item }) { player.remove(upcoming.item) }
        upcoming = nil
        player.actionAtItemEnd = .pause
    }

    /// The player moved to the queued item: it is now the selected track.
    private func adoptAdvancedItem() {
        guard let upcoming, let item = player.currentItem, item === upcoming.item,
              let track = tracks.first(where: { $0.id == upcoming.id }) else { return }
        self.upcoming = nil
        watchGeneration = UUID()
        selectedID = track.id
        showsAlbumArtwork = false
        loadedURL = track.url
        currentTitle = track.title
        videoURL = videoSelected ? track.url : nil
        pendingResumePosition = nil
        restoredPosition = 0
        albumEnded = false
        publishedDuration = nil
        observe(item)
        scheduleUpcoming()
        setPlaying(player.rate != 0)
    }

    func releasePlayback() {
        watchGeneration = UUID()
        restoredPosition = playbackPosition
        clearItem()
        setPlaying(false)
    }

    func pause() { watchGeneration = UUID(); player.pause(); setPlaying(false) }

    private func requestDock(_ destination: DockRequest.Destination) {
        #if os(macOS)
        dockRequest = DockRequest(destination: destination)
        NotificationCenter.default.post(name: Self.dockRequested, object: nil)
        #endif
    }

    func reportWidgetPlaybackRequest() {
        NotificationCenter.default.post(name: Self.widgetPlaybackRequested, object: self)
    }

    func acknowledgeDockRequest(_ request: DockRequest) {
        guard dockRequest == request else { return }
        dockRequest = nil
        showingPicker = false
        showingDock = false
    }

    func chooseAlbumArtwork() {
        showsAlbumArtwork = true
        publishWidgetState()
    }

    func openPicker() {
        dockWidth = nil; showingPicker = true; showingDock = true
        requestDock(.picker)
        if (try? savedTracks().isEmpty) == true {
            Task {
                _ = try? await library.catalogTracks()
                publishWidgetState()
            }
        }
    }

    /// Open exactly the track shown by the widget. A warm view keeps its current
    /// transport and position. A cold view prepares a paused item for seeking.
    func openWidgetTrack(_ id: String) async {
        dockRequest = nil
        let generation = UUID()
        watchGeneration = generation
        // A widget drawn before the album changed still names its own track.
        let target = SoundscapeAlbum.of(track: id) ?? album
        do {
            var available = try library(of: target).savedTracks()
            if !available.contains(where: { $0.id == id }) {
                if selectedID == id, player.currentItem != nil { available = tracks }
                else { available = try await library(of: target).playableTracks() }
            }
            guard watchGeneration == generation else { return }
            guard available.contains(where: { $0.id == id }) else { throw PlaybackError.noSavedTracks }
            turn(to: target)
            if selectedID != id {
                clearItem()
                restoredPosition = 0
                videoSelected = false
            }
            if selectedID != id || player.currentItem == nil || player.currentItem?.status == .failed {
                selectedID = id
                tracks = available
                try startSelected(autoplay: false)
            }
            showsAlbumArtwork = false
            publishWidgetState()
            dockWidth = nil
            showingPicker = false
            showingDock = true
            requestDock(.track)
        } catch {
            guard watchGeneration == generation else { return }
            openPicker()
            errorMessage = "This track is unavailable. Choose another track."
        }
    }

    /// The app's legacy unparameterized route may choose the normal current/first track.
    func openVideo() { openVideo(trackID: selectedID) }

    /// A supplied ID is exact: only verified files or catalog entries may resolve it.
    /// Each foreground action owns a generation so late catalog results cannot reopen video.
    func openVideo(trackID requested: String?) {
        dockRequest = nil
        showingPicker = false
        showingDock = true
        watchGeneration = UUID()
        let generation = watchGeneration
        let selection = selectedID
        let target = SoundscapeAlbum.of(track: requested) ?? album
        let source = library(of: target)
        if requested != selectedID || requested == "" {
            player.pause()
            isPlaying = false
            videoSelected = false
            videoURL = nil
        }
        func apply(_ available: [AlbumPlayableTrack]) throws {
            guard let track = available.first(where: { requested == nil || $0.id == requested }) else {
                throw PlaybackError.watchUnavailable
            }
            turn(to: target)
            let sameSelection = selectedID == track.id
            let position = sameSelection ? playbackPosition : 0
            if !sameSelection {
                clearItem()
                restoredPosition = 0
            } else if loadedURL != track.url {
                clearItem()
                restoredPosition = position
            }
            tracks = available
            selectedID = track.id
            videoSelected = true
            showsAlbumArtwork = false
            try startSelected()
            requestDock(.track)
        }
        do {
            let saved = try source.savedTracks()
            if saved.contains(where: { requested == nil || $0.id == requested }) {
                try apply(saved)
                return
            }
            // A running catalog stream is already resolved. Never replace its player item.
            if let requested, selectedID == requested, player.currentItem != nil,
               loadedURL?.isFileURL == false,
               tracks.contains(where: { $0.id == requested && $0.url == loadedURL }) {
                videoSelected = true
                showsAlbumArtwork = false
                try startSelected()
                requestDock(.track)
                return
            }
        } catch { fail(error.localizedDescription); return }
        Task {
            do {
                let available = try await source.playableTracks()
                guard watchGeneration == generation, showingDock, !showingPicker,
                      selectedID == selection else { return }
                // Downloads may have completed while the catalog was loading.
                let saved = try source.savedTracks()
                let resolved = available.map { track in saved.first { $0.id == track.id } ?? track }
                do { try apply(resolved) }
                catch { fail(error.localizedDescription) }
            } catch {
                if watchGeneration == generation, showingDock, !showingPicker, selectedID == selection {
                    fail(error.localizedDescription)
                }
            }
        }
    }

    var albumDuration: Double? {
        guard let seconds = player.currentItem?.duration.seconds, seconds.isFinite, seconds > 0 else { return nil }
        return seconds
    }

    func seekSelectedTrack(_ trackID: String, to seconds: Double) async -> Bool {
        guard selectedID == trackID, seconds.isFinite, seconds >= 0,
              pendingResumePosition == nil, let item = player.currentItem, let duration = albumDuration else { return false }
        let target = CMTime(seconds: min(seconds, duration), preferredTimescale: 600)
        item.cancelPendingSeeks()
        let finished = await withCheckedContinuation { continuation in
            player.seek(to: target, toleranceBefore: .zero, toleranceAfter: .zero) {
                continuation.resume(returning: $0)
            }
        }
        return finished && player.currentItem === item && selectedID == trackID
    }

    var playbackPosition: Double {
        if let pendingResumePosition { return pendingResumePosition }
        let seconds = player.currentTime().seconds
        return loadedURL != nil && player.currentItem != nil && seconds.isFinite ? max(0, seconds) : restoredPosition
    }

    private func clearItem() {
        itemObservation = nil
        durationObservation = nil
        pendingResumePosition = nil
        player.pause()
        player.removeAllItems()
        upcoming = nil
        player.actionAtItemEnd = .pause
        loadedURL = nil
        videoURL = nil
        publishedDuration = nil
        // The system player follows at the next publish: every caller publishes after its transition,
        // so a track change keeps one Now Playing session instead of dropping and re-registering it.
    }

    /// The transport facts the workspace page renders: its player card and footer speaker follow these.
    func transportSnapshot() -> [String: Any] {
        var snapshot: [String: Any] = [
            "positionSeconds": playbackPosition,
            "playing": isPlaying,
            "volume": volume,
            "muted": muted,
            "effectiveGain": effectiveGain,
            "title": currentTitle,
            "repeatMode": repeatMode,
        ]
        snapshot["durationSeconds"] = albumDuration
        #if os(iOS)
        snapshot["active"] = hasActiveSession
        snapshot["advancing"] = isAdvancing
        snapshot["albumArtwork"] = showsAlbumArtwork
        #endif
        return snapshot
    }

    func publishWidgetState() {
        #if os(iOS) && HEINZEL_APP_INTENTS
        updateNowPlaying()
        #endif
        let download = library.snapshot()
        var state = SoundscapeWidgetState()
        state.title = currentTitle
        state.playing = isPlaying
        state.repeatMode = repeatMode
        state.albumID = album.id
        state.selectedID = selectedID
        state.albumArtwork = showsAlbumArtwork || selectedID == nil
        state.video = videoSelected
        state.position = playbackPosition
        state.sampledAt = .now
        state.origin = loadedURL.map { $0.isFileURL ? "saved" : "stream" } ?? "none"
        let duration = player.currentItem?.duration.seconds
        state.duration = duration.flatMap { $0.isFinite && $0 > 0 ? $0 : nil }
        publishedDuration = state.duration
        if let id = selectedID, let seconds = state.duration {
            lastDuration = (id, seconds)
        } else if let lastDuration, lastDuration.id == selectedID {
            state.duration = lastDuration.seconds
        }
        // Waiting/buffering must freeze the widget clock until media actually advances.
        state.advancing = isAdvancing
        let saved = (try? savedTracks()) ?? []
        let queue = loadedURL == nil || player.currentItem == nil ? saved : tracks
        let index = queue.firstIndex(where: { $0.id == selectedID }) ?? 0
        state.canPlaySaved = !saved.isEmpty
        state.canPrevious = !queue.isEmpty && (index > 0 || repeatMode == "Album")
        state.canNext = !queue.isEmpty && (index + 1 < queue.count || repeatMode == "Album")
        // Watch opens the foreground app, whose selected-video path may stream.
        state.canWatch = selectedID != nil
        state.verified = download["verified"] as? Int ?? 0
        state.total = download["total"] as? Int ?? 0
        state.phase = download["phase"] as? String ?? "unavailable"
        if state.phase == "downloading", state.verified < state.total,
           let received = download["receivedBytes"] as? Int, let total = download["totalBytes"] as? Int, total > 0 {
            state.downloadFraction = min(1, max(0, Double(received) / Double(total)))
        }
        if let data = try? JSONEncoder().encode(state) {
            defaults.set(data, forKey: "soundscapePlayback")
        }
        publish(state)
        NotificationCenter.default.post(name: Self.changed, object: self)
    }

    /// Explicit lifecycle boundary for a host that releases its playback controller.
    func teardown() {
        watchGeneration = UUID()
        clearItem()
        isPlaying = false
        if let positionObserver { player.removeTimeObserver(positionObserver) }
        positionObserver = nil
        for observer in [downloadObserver, seekObserver, endObserver, failureObserver, quitObserver].compactMap({ $0 }) {
            NotificationCenter.default.removeObserver(observer)
        }
        downloadObserver = nil
        seekObserver = nil
        endObserver = nil
        failureObserver = nil
        quitObserver = nil
        rateObservation = nil
        timeControlObservation = nil
        currentItemObservation = nil
        publishWidgetState()
    }

    #if os(iOS) && HEINZEL_APP_INTENTS
    // HEINZEL_APP_INTENTS is an existing app-target condition, absent in widgets.
    // No persisted widget state drives the system player: only the live album item or the page's report.

    /// The page's own player (a YouTube soundscape in the workspace view), as the page reports it.
    struct WebNowPlaying: Equatable {
        var title: String
        var artist: String
        var playing: Bool
    }

    enum NowPlayingSource: Equatable { case album, web }

    enum NowPlayingCommand: Equatable {
        case play, pause, toggle, next, previous, stop
        case seek(Double)
        case repeatMode(String)
    }

    /// The live album item wins; otherwise the page's player, if it reported one.
    var nowPlayingSource: NowPlayingSource? {
        if hasActiveSession, selectedID != nil { return .album }
        return webNowPlaying == nil ? nil : .web
    }

    /// The page reports its player's state, or nil once that player is gone.
    func publishWebNowPlaying(_ state: WebNowPlaying?) {
        webNowPlaying = state
        // iOS shows Now Playing only for an app with an active playback session.
        if state?.playing == true, !hasActiveSession { try? activateAudio() }
        updateNowPlaying()
    }

    func updateNowPlaying() {
        guard let source = nowPlayingSource else {
            clearNowPlaying()
            return
        }
        if nowPlayingSession == nil {
            let session = UUID()
            nowPlayingSession = session
            installRemoteCommands(session: session)
            for name in [UIApplication.didEnterBackgroundNotification, UIApplication.didBecomeActiveNotification] {
                lifecycleObservers.append(NotificationCenter.default.addObserver(
                    forName: name, object: nil, queue: .main
                ) { [weak self] _ in
                    Task { @MainActor [weak self] in self?.updateNowPlaying() }
                })
            }
        }
        let center = MPNowPlayingInfoCenter.default()
        let commands = MPRemoteCommandCenter.shared()
        let playsAlbum = source == .album
        for command in [commands.nextTrackCommand, commands.previousTrackCommand,
                        commands.changePlaybackPositionCommand, commands.changeRepeatModeCommand] as [MPRemoteCommand] {
            command.isEnabled = playsAlbum
        }
        guard playsAlbum else {
            let web = webNowPlaying ?? WebNowPlaying(title: "Soundscape", artist: "", playing: false)
            center.nowPlayingInfo = Self.nowPlayingInfo(title: web.title, artist: web.artist, album: nil,
                                                        duration: nil, elapsed: nil, rate: web.playing ? 1 : 0)
            center.playbackState = web.playing ? .playing : .paused
            return
        }
        var info = Self.nowPlayingInfo(title: currentTitle, artist: SoundscapeAlbum.artist, album: album.title,
                                       duration: albumDuration, elapsed: playbackPosition,
                                       rate: isAdvancing ? Double(player.rate) : 0)
        let poster = showsAlbumArtwork ? nil : library.approvedSavedPoster(for: selectedID)
        let approved = poster ?? library.approvedSavedCover()
        if approved != artworkURL {
            artworkURL = approved
            nowPlayingArtwork = nil
            if let approved, approved.isFileURL, let image = UIImage(contentsOfFile: approved.path) {
                nowPlayingArtwork = Self.nowPlayingArtwork(image)
            }
        }
        if let nowPlayingArtwork { info[MPMediaItemPropertyArtwork] = nowPlayingArtwork }
        center.nowPlayingInfo = info
        center.playbackState = isPlaying ? .playing : .paused
        commands.changeRepeatModeCommand.currentRepeatType = Self.systemRepeat(repeatMode)
    }

    /// The system player's facts; a source without a duration plays as a live stream.
    static func nowPlayingInfo(title: String, artist: String, album: String?, duration: Double?,
                               elapsed: Double?, rate: Double) -> [String: Any] {
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: title,
            MPNowPlayingInfoPropertyMediaType: MPNowPlayingInfoMediaType.audio.rawValue,
            MPNowPlayingInfoPropertyPlaybackRate: rate.isFinite ? max(0, rate) : 0,
            MPNowPlayingInfoPropertyDefaultPlaybackRate: 1.0,
        ]
        if !artist.isEmpty { info[MPMediaItemPropertyArtist] = artist }
        if let album { info[MPMediaItemPropertyAlbumTitle] = album }
        if let duration, duration.isFinite, duration > 0 { info[MPMediaItemPropertyPlaybackDuration] = duration }
        if let elapsed { info[MPNowPlayingInfoPropertyElapsedPlaybackTime] = elapsed.isFinite ? max(0, elapsed) : 0 }
        if duration == nil && elapsed == nil { info[MPNowPlayingInfoPropertyIsLiveStream] = true }
        return info
    }

    static func systemRepeat(_ mode: String) -> MPRepeatType {
        switch mode {
        case "Album": .all
        case "Track": .one
        default: .off
        }
    }

    /// MediaPlayer asks for artwork on its own queue. A handler formed in this main-actor
    /// class would inherit that isolation and trap there, so it is built nonisolated.
    nonisolated static func nowPlayingArtwork(_ image: UIImage) -> MPMediaItemArtwork {
        MPMediaItemArtwork(boundsSize: image.size) { @Sendable _ in image }
    }

    /// One path for every system command: the album's transport, or the page's player through its view.
    func perform(_ command: NowPlayingCommand) async throws {
        switch nowPlayingSource {
        case .album?:
            switch command {
            case .play: if player.rate == 0 { try startSelected() }
            case .pause: pause()
            case .toggle: if player.rate != 0 { pause() } else { try startSelected() }
            case .next: try await nextApp()
            case .previous: try await previousApp()
            case .stop: releasePlayback()
            case .seek(let seconds):
                if let id = selectedID, await seekSelectedTrack(id, to: seconds) { publishWidgetState() }
            case .repeatMode(let mode): setRepeat(mode)
            }
        case .web?:
            let playing = webNowPlaying?.playing == true
            let action: String? = switch command {
            case .play: "play"
            case .pause: "pause"
            case .toggle: playing ? "pause" : "play"
            case .stop: "stop"
            default: nil
            }
            guard let action else { return }
            NotificationCenter.default.post(name: Self.webCommandRequested, object: self, userInfo: ["action": action])
        case nil: return
        }
    }

    private func installRemoteCommands(session: UUID) {
        let center = MPRemoteCommandCenter.shared()
        func bind(_ command: MPRemoteCommand, _ action: @escaping @Sendable (MPRemoteCommandEvent) -> NowPlayingCommand?) {
            command.isEnabled = true
            let target = command.addTarget { [weak self] event in
                guard self != nil, let request = action(event) else { return .commandFailed }
                Task { @MainActor [weak self] in
                    guard let self, self.nowPlayingSession == session else { return }
                    do { try await self.perform(request) }
                    catch { self.fail(error.localizedDescription) }
                }
                return .success
            }
            remoteTargets.append((command, target))
        }
        bind(center.playCommand) { _ in .play }
        bind(center.pauseCommand) { _ in .pause }
        bind(center.togglePlayPauseCommand) { _ in .toggle }
        bind(center.nextTrackCommand) { _ in .next }
        bind(center.previousTrackCommand) { _ in .previous }
        bind(center.stopCommand) { _ in .stop }
        bind(center.changePlaybackPositionCommand) { event in
            (event as? MPChangePlaybackPositionCommandEvent).map { .seek($0.positionTime) }
        }
        // The system player's repeat control offers the same three modes as the app and the widget.
        bind(center.changeRepeatModeCommand) { event in
            guard let change = event as? MPChangeRepeatModeCommandEvent else { return nil }
            let mode = switch change.repeatType {
            case .all: "Album"
            case .one: "Track"
            default: "Off"
            }
            return .repeatMode(mode)
        }
        // Skip intervals would replace next and previous in the system player.
        center.skipForwardCommand.isEnabled = false
        center.skipBackwardCommand.isEnabled = false
    }

    /// The installed system command targets, for the wiring probe.
    var remoteCommandCount: Int { remoteTargets.count }

    private func clearNowPlaying() {
        guard nowPlayingSession != nil else { return }
        nowPlayingSession = nil
        nowPlayingArtwork = nil
        artworkURL = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
        MPNowPlayingInfoCenter.default().playbackState = .stopped
        for (command, target) in remoteTargets {
            command.removeTarget(target)
        }
        remoteTargets.removeAll()
        for observer in lifecycleObservers { NotificationCenter.default.removeObserver(observer) }
        lifecycleObservers.removeAll()
    }
    #endif

    private func failCurrentItem(_ message: String) {
        restoredPosition = playbackPosition
        clearItem()
        videoSelected = false
        fail(message)
    }

    private func fail(_ message: String) { errorMessage = message; pause() }
    private func setPlaying(_ value: Bool) { isPlaying = value; publishWidgetState() }

    enum PlaybackError: LocalizedError {
        case invalidGain
        case noSavedTracks
        case watchUnavailable
        var errorDescription: String? {
            switch self {
            case .invalidGain: "Volume must be a finite number from 0 to 1."
            case .watchUnavailable: "This video is unavailable. Open Sound and choose a track."
            case .noSavedTracks: "No saved tracks are available. Save the album in Sound first."
            }
        }
    }
}
