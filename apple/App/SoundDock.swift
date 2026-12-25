import AVKit
import Combine
import SwiftUI

struct SoundDock: View {
    @Bindable var playback: SoundscapePlayback
    var availableSize = CGSize(width: 600, height: 800)
    @Environment(\.dismiss) private var dismiss
    @State private var error: String?
    @State private var tracks: [AlbumPlayableTrack] = []
    @State private var phase = "idle"
    @State private var verified = 0
    @State private var total = 0
    @State private var verifiedBytes = 0
    @State private var totalBytes = 0
    @State private var videoAspect: CGFloat = 16 / 9
    @State private var seekDraft: Double?
    @State private var seekTrack: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    if showsFilm {
                        let videoSize = SoundDockGeometry.videoSize(
                            width: SoundDockGeometry.width(requested: playback.dockWidth, available: availableSize.width) - 32,
                            height: availableSize.height, aspect: videoAspect
                        )
                        ZStack {
                            Color.black
                            if playback.isResuming {
                                ProgressView().tint(.white).accessibilityLabel("Resuming video")
                            } else {
                                SoundscapeNativeVideo(player: playback.player)
                            }
                        }
                        .frame(width: videoSize.width, height: videoSize.height)
                        .frame(maxWidth: .infinity)
                    }
                    if !showsFilm,
                       let poster = playback.selectedID == nil
                        ? playback.library.approvedSavedCover()
                        : playback.library.approvedSavedPoster(for: playback.selectedID) {
                        // One square for every track: a square cover fills it, an upright poster stands whole in it.
                        Color.clear.aspectRatio(1, contentMode: .fit).overlay {
                            AsyncImage(url: poster) { image in
                                image.resizable().scaledToFit()
                                    .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                            } placeholder: { Color.clear }
                        }
                    }
                    HStack(spacing: 4) {
                        Text("By")
                        Link("Latent Heinzels", destination: SoundscapeLink.artist)
                    }.font(.caption)
                    Button { playback.showingPicker.toggle() } label: {
                        HStack {
                            Text(playback.currentTitle).font(.headline)
                            Image(systemName: "chevron.down")
                        }
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .accessibilityHint("Choose a saved track")
                    Text(playback.album.title).font(.headline)
                    if let message = error ?? playback.errorMessage {
                        Text(message).foregroundStyle(.red).accessibilityAddTraits(.updatesFrequently)
                    }
                    if total > 0 && verified == total && phase == "ready" {
                        Label("Downloaded", systemImage: "arrow.down.circle.fill")
                            .help("Saved on this device, plays without a connection")
                            .accessibilityHint("Saved on this device, plays without a connection")
                    } else if total > 0 {
                        Text("\(verified) of \(total) files saved · \(SoundscapeDownload.status(phase))")
                        if totalBytes > 0 {
                            ProgressView(value: Double(verifiedBytes), total: Double(totalBytes))
                                .accessibilityLabel("Saved album download")
                        }
                        if verified < total {
                            HStack {
                                if phase == "downloading" {
                                    Button("Pause download") { transfer(.pause) }
                                }
                                if ["paused", "cancelled", "failed"].contains(phase) {
                                    Button("Resume download") { transfer(.resume) }
                                }
                                if ["downloading", "paused", "failed"].contains(phase) {
                                    Button("Cancel download", role: .destructive) { transfer(.cancel) }
                                }
                            }
                        }
                    }
                    timeline
                    HStack {
                        Button("Previous", systemImage: "backward.end.fill") {
                            performAsync { try await playback.previousApp() }
                        }
                        Button(playback.isPlaying ? "Pause" : "Play",
                               systemImage: playback.isPlaying ? "pause.fill" : "play.fill") {
                            performAsync { try await playback.toggleApp() }
                        }
                        Button("Next", systemImage: "forward.end.fill") {
                            performAsync { try await playback.nextApp() }
                        }
                    }
                    Button(SoundscapeRepeat.label(playback.repeatMode),
                           systemImage: SoundscapeRepeat.symbol(playback.repeatMode)) { playback.cycleRepeat() }
                        .accessibilityHint("Cycles off, repeat all, repeat one")
                    Button("Watch", systemImage: "video") { playback.openVideo() }
                    if playback.showingPicker {
                        ForEach(SoundscapeAlbum.all) { album in albumRow(album) }
                        Divider()
                        if tracks.isEmpty { Text("No tracks available.") }
                        ForEach(tracks, id: \.id) { track in
                            Button { performAsync { try await playback.selectApp(track.id) } } label: {
                                HStack {
                                    Image(systemName: "checkmark")
                                        .opacity(track.id == playback.selectedID ? 1 : 0)
                                        .accessibilityHidden(true)
                                    Text(track.title).frame(maxWidth: .infinity, alignment: .leading)
                                }
                            }
                            .frame(minHeight: 44)
                            .accessibilityAddTraits(track.id == playback.selectedID ? .isSelected : [])
                        }
                    }
                }
                .buttonStyle(SoundDockButtonStyle())
                .padding()
            }
            .makesNoRoomForKeyboard()
            .navigationTitle("Sound")
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
        .frame(width: SoundDockGeometry.width(requested: playback.dockWidth, available: availableSize.width))
        .frame(minHeight: min(350, max(1, availableSize.height)), maxHeight: max(1, availableSize.height))
        .task { refresh() }
        .onReceive(playback.player.publisher(for: \.currentItem).map { item -> AnyPublisher<CGSize, Never> in
            guard let item else { return Just(.zero).eraseToAnyPublisher() }
            return item.publisher(for: \.presentationSize).prepend(.zero).eraseToAnyPublisher()
        }.switchToLatest()) { size in
            // Reset on item replacement; presentation size includes the selected movie's orientation.
            videoAspect = SoundDockGeometry.aspect(size)
        }
        .task(id: playback.showingPicker ? playback.album.id : nil) {
            guard playback.showingPicker else { return }
            let album = playback.album
            tracks = (try? playback.savedTracks()) ?? []
            do {
                let listed = try await playback.library.catalogTracks()
                if playback.album == album { tracks = listed }
            } catch { self.error = error.localizedDescription }
        }
        .onReceive(NotificationCenter.default.publisher(for: AlbumLibrary.progress)) { _ in refresh() }
        .onReceive(NotificationCenter.default.publisher(for: AlbumLibrary.changed)) { _ in refresh() }
    }

    /// Only an approved film moves; every other track shows its poster, also after Watch.
    private var showsFilm: Bool { playback.videoURL != nil && playback.library.approvedFilm(for: playback.selectedID) }

    private func albumRow(_ album: SoundscapeAlbum) -> some View {
        let picked = album == playback.album
        return Button {
            performAsync {
                try await playback.playAlbum(album)
                playback.chooseAlbumArtwork()
            }
        } label: {
            HStack(spacing: 12) {
                Image("AlbumCover-\(album.id)").resizable().scaledToFit()
                    .frame(width: 56, height: 56)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(album.title).font(.headline)
                    Text(album.line).font(.subheadline).foregroundStyle(.secondary)
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "checkmark").opacity(picked ? 1 : 0).accessibilityHidden(true)
            }
        }
        .accessibilityAddTraits(picked ? .isSelected : [])
    }

    private func performAsync(_ action: @escaping () async throws -> Void) {
        Task { @MainActor in
            do { try await action(); error = nil }
            catch { self.error = error.localizedDescription }
            refresh()
        }
    }

    private var timeline: some View {
        TimelineView(.periodic(from: .now, by: 1)) { _ in
            if let duration = playback.albumDuration, let id = playback.selectedID {
                let elapsed = min(duration, seekDraft ?? playback.playbackPosition)
                VStack(spacing: 1) {
                    Slider(value: Binding(get: { elapsed }, set: { seconds in
                        if seekTrack != nil { seekDraft = seconds }
                        else { moveTrack(id, to: seconds) }
                    }), in: 0...duration, onEditingChanged: { editing in
                        if editing { seekTrack = id }
                        else {
                            if let seekTrack, let seekDraft { moveTrack(seekTrack, to: seekDraft) }
                            seekTrack = nil
                            seekDraft = nil
                        }
                    })
                    .accessibilityLabel("Seek in track")
                    .accessibilityValue("\(time(elapsed)) of \(time(duration))")
                    HStack {
                        Text(time(elapsed))
                        Spacer()
                        Text(time(duration))
                    }
                    .font(.caption.monospacedDigit())
                    .accessibilityHidden(true)
                }
                .onChange(of: playback.selectedID) { _, _ in
                    seekTrack = nil
                    seekDraft = nil
                }
            }
        }
    }

    private func moveTrack(_ id: String, to seconds: Double) {
        Task { _ = await playback.seekSelectedTrack(id, to: seconds) }
    }

    private func time(_ seconds: Double) -> String {
        let whole = Int(seconds)
        return String(format: "%d:%02d", whole / 60, whole % 60)
    }

    private func transfer(_ action: SoundscapeTransferAction) {
        perform { try action.apply(to: playback.library) }
    }

    private func perform(_ action: () throws -> Void) {
        do { try action(); error = nil }
        catch { self.error = error.localizedDescription }
        refresh()
    }

    private func refresh() {
        let state = playback.library.snapshot()
        phase = state["phase"] as? String ?? "unavailable"
        verified = state["verified"] as? Int ?? 0
        total = state["total"] as? Int ?? 0
        verifiedBytes = state["receivedBytes"] as? Int ?? 0
        totalBytes = state["totalBytes"] as? Int ?? 0
        if !playback.showingPicker { tracks = (try? playback.savedTracks()) ?? [] }
        if let message = state["error"] as? String { error = message }
    }
}

private struct SoundDockButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
            .opacity(configuration.isPressed ? 0.6 : 1)
    }
}

// Native controls supply seeking; aspect fit preserves portrait and widescreen movies.
#if os(macOS)
private struct SoundscapeNativeVideo: NSViewRepresentable {
    let player: AVPlayer
    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.videoGravity = .resizeAspect
        view.player = player
        return view
    }
    func updateNSView(_ view: AVPlayerView, context: Context) { view.player = player }
}
#else
private struct SoundscapeNativeVideo: UIViewControllerRepresentable {
    let player: AVPlayer
    func makeUIViewController(context: Context) -> AVPlayerViewController {
        let view = AVPlayerViewController()
        view.showsPlaybackControls = true
        view.videoGravity = .resizeAspect
        view.player = player
        return view
    }
    func updateUIViewController(_ view: AVPlayerViewController, context: Context) { view.player = player }
}
#endif
