import CryptoKit
import Foundation
import Darwin

/// The band's albums the apps can play, newest first: the one list behind the picker, the saved files, the widgets and
/// the system player. The words are the web's (web/src/sound/albums.ts).
struct SoundscapeAlbum: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
    let line: String
    /// Owner-approved artwork identity, independent of the mutable catalogue: the cover and, by track id, each poster.
    let cover: String
    let posters: [String: String]
    /// The most a catalogue may ask this device to keep for the album.
    let maxTracks: Int
    let maxBytes: Int
    var maxObjects: Int { 2 * maxTracks + 1 }

    static let artist = "Latent Heinzels"
    static let all = [stayClose, electricSnow]
    /// Meant wherever a saved state, a page or a widget from before there were two names no album.
    static let first = electricSnow

    static func named(_ id: String?) -> Self { all.first { $0.id == id } ?? first }
    /// Track ids are unique over both albums, so a track names its album.
    static func of(track id: String?) -> Self? { id.flatMap { id in all.first { $0.posters[id] != nil } } }

    private static let stayClose = Self(
        id: "stay-close-until-we-see-the-light", title: "Stay Close Until We See the Light",
        line: "A DJ set: 14 midnights",
        cover: "f3ed7db29c0a95d5d7ceaa3df0de08db851c2d8d8793ec571ee41fb8a5576da7",
        posters: [
            "kiritimati-were-not-alone": "4d9b042b5189738bf2e296333eac3dd563de36fc9ede3f7b2a2304f6f04e3069",
            "melbourne-can-i-pay-for-your-drink": "f4a554290275a6da59d757f5d4c816ebdf6c7101a0518fee045b369cde9a9269",
            "tokyo-bounce": "5314781cbb4ab38b0d57aae4691b2ed70e0ab3e993058b459201a1e2791d93ce",
            "shanghai-whisper": "328473b4899b84e96d1bcd112dcd312115844a62232ed05089c1de8914cb0191",
            "goa-summit": "df905bf960594cba664e51ffe910dfb6ab48c626c7bfba53987e4bfa6d71defc",
            "tbilisi-fusion": "8e44f7c58d1d91465d2f048082c199c34f869a0f74364f07d6c5e0996436fc0d",
            "johannesburg-three-two-one-and": "8add6355c5b6ee7d2653e9531e8a3238bbd5e9dffb713571f513c5ba9390be97",
            "berlin-sisyphos-is-out-of-work": "f7efb10647476c0acfff85d5bf3cf2911e0d5e4d96ce3747b4a83dc3acf376f1",
            "london-can-they-kiss": "2008e4cdc38d994ed05ca81ce3e6cc7ede7350371da3e9c2e614ed43b30191d5",
            "sao-paulo-hold-my-hand": "eecc576d7bdf022e9bb784e59b450fe32257f718e47b9d6021c64d0e788d3083",
            "new-york-the-perfect-song-at-output": "5f902eadaff6b61d0ee3146cc3387cc8c89475d1c3cf12b0d8129cbf9ee7b83f",
            "san-francisco-drive-me-home-from-the-endup": "157209dcd6b5166b262e06605dd0c4085796eb11afd2a18886cc0d667c7bf650",
            "honolulu-fireworks-over-waikiki": "0e2bad43c8170f49b42ca6880c5b819360e975e04c60463fce54f2eec8a0f090",
            "berlin-breakfast-at-bar-25": "393eeb9a8087920f0b1dafa2bc6ddb1ec1ef9d4437a121af8aacb29c00843869",
        ], maxTracks: 16, maxBytes: 1_000_000_000)

    private static let electricSnow = Self(
        id: "dreaming-of-electric-snow", title: "Dreaming of Electric Snow",
        line: "One winter day in four cities",
        cover: "bb465f44cecd01f1f84b3353704ca9fa7b2bdc995ff495a8879b1dcaf570d84c",
        posters: [
            "berlin-morning": "763a964cc4c38c240d3bfabce097cd44ebaa695484e7f41a682b06bbfb453003",
            "berlin-morning-to-lunch": "81318ff897b886d388923de0d9ebfc9c0d4d4c762356d4ff1a3f0512abb507a9",
            "berlin-lunch": "7ebd70158e2cbe0683aca0c50fe7abc4e48db4db2fcf0a98a1535da3723215a8",
            "berlin-lunch-to-afternoon": "c48ba40358a0da807e901035a07635240c6a5071d8b48dca7b4799ac11ffd73e",
            "berlin-afternoon": "dee805ba6ca7b94c5bfb95d3256f110dae6dcda618979d4ee4bb62444f3a90a8",
            "berlin-afternoon-to-evening": "48931a8b4600171dc40645f95e85a2af3412ed17808f4fa11ce778beb2a6b563",
            "berlin-evening": "87d8cf437c37e1f55d35022031df2e2519c78dc96fc46bd5f7ed267ac38bf1af",
            "berlin-evening-to-night": "04fb7562010cfb021b0b9214bd92b75f31397cac4011fd58ff7eb8df1225407f",
            "berlin-night": "530686fad27106b58fb3b41ea9b0cdb85650c0cdbdcb9c71ca152834bb6327ab",
            "paris-morning": "103f9481b1173a0337a630e9909a40a59aae22b5e4b6ad6f4bc532e306b5b35a",
            "paris-morning-to-lunch": "a6c004830a9f5bdee497aeb9a37ffd96bb6e134c14635282226da85540c39e7d",
            "paris-lunch": "94427927713e2171b2636f1779852a584f473a403ee040989ab73320087471a9",
            "paris-lunch-to-afternoon": "c9a3648deb83bf069d5ced888f30213b187aed6ad6e8b0ca9fc13aa669a90a4c",
            "paris-afternoon": "35dbe174890f0945fbb3386ca6c109b2ab02f1b6dbc2cf20f344cc2c95242350",
            "paris-afternoon-to-evening": "87e829792c340d4bb82882126b255028994164fa6ae3ee7034d80d950e1ccb0c",
            "paris-evening": "c1f093f198bbf7c831e966ba032e56be255d3bc08e76b786188ff0d66084a409",
            "paris-evening-to-night": "853d6aaabe54502278ea28e1298b3efca55f2208d481459740cdbdf314e3e5cc",
            "paris-night": "7838f64760efa9fd6938693869522f2f979e521bd8da3a21f9ba866c108c654e",
            "san-francisco-morning": "97d21864bbc52ab9413a904fe06914fdacc2019eb9799fa8b3339a0004ae89b0",
            "san-francisco-morning-to-lunch": "592fe6991fb07603f20ba005cfe7970cd683c9ec142ce991d799dfd9d9f5e7b8",
            "san-francisco-lunch": "ca35ddbfcefc75110c29f89b14d927dbe2f754219bbfabb7d7b9c6079cb2f4e4",
            "san-francisco-lunch-to-afternoon": "3012738645c1f4674aaac1b4b30178f9175980331b926eb46c14448f302b578f",
            "san-francisco-afternoon": "9176233de641eaa8e69f77aedf615618106102fff7dcee6e9e850d2f4655c644",
            "san-francisco-afternoon-to-evening": "4c0eb70cce17c5d3d691470ab4cd70f3a46ffcc1782ca653906e11a44bc4462f",
            "san-francisco-evening": "20afdea76065f9b2d0d8bc85f2944c3dfaf13c65bd1119104320c3d56fd3d330",
            "san-francisco-evening-to-night": "d9c7b5964d98a48212ce5213dae05beb99ee67317eef45c1cecf259dc015ef43",
            "san-francisco-night": "daf79e91a4f6e6b653f61433305273eb2d24f7b85a1fa29f1642522e592694b9",
            "shenzhen-morning": "f1fc601ebbbcd37dd704ad596b91dd5670f957f39859be7ec7f5bee84ee9430e",
            "shenzhen-morning-to-lunch": "02caeb3c6d092024245a7b1a8d9b95690ff43d33712dc630fc5c7f7f65ad4f62",
            "shenzhen-lunch": "b9ede73c18cbd8eb821445db03dae61ffde555efdbe70aa7ba059b8510e9fb06",
            "shenzhen-lunch-to-afternoon": "4e6afceb36a156d8c56c27907650a3e4f4e1ef6919211406007ba59d473d583c",
            "shenzhen-afternoon": "fc7c6e7ae84295099d69a2a9b4a7c236732352d3bffd732444fcd65419842ccb",
            "shenzhen-afternoon-to-evening": "4169c51b1d5dec55a06dd65d2e212c1c57529671470f8629905a71cd07a31f25",
            "shenzhen-evening": "641e851af8d35b10357c8e8a8ff29a461c71ed4c380fc711c0ae36e2fb27b3f3",
            "shenzhen-evening-to-night": "f25af4e995206af1bd6c37f286a2e8ee6fef83ed83de81f187d1f0f7407745dd",
            "shenzhen-night": "caacf566f916d60e8a8947bdb5b955fa1f3da71e8b4e3f9d9d1dbcd3c7a34654",
            "berlin-evening-extended": "57f977d38e0a9aefa81ad0a5559ac9559a6dadee62c0363045d3716203a08802",
        ], maxTracks: 40, maxBytes: 2_000_000_000)
}

struct AlbumPlayableTrack {
    let id: String
    let title: String
    let url: URL
}

private enum AlbumFailure: LocalizedError {
    case catalog, media, storage
    var errorDescription: String? {
        switch self {
        case .catalog: "The album catalog is unavailable or invalid."
        case .media: "The download did not match the album. Resume to try again."
        case .storage: "The album could not be saved. Free device storage, then Resume to try again."
        }
    }
}

private struct AlbumObject: Codable, Hashable, Sendable {
    let key: String
    let bytes: Int
    let sha256: String
    let mimeType: String?

    var filename: String { (key as NSString).lastPathComponent }

    func validate(video: Bool) throws {
        let ext = (filename as NSString).pathExtension
        guard sha256.utf8.count == 64, sha256.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              key == "/media/sha256/\(sha256).\(ext)", (1...1_500_000_000).contains(bytes),
              video ? (ext == "mp4" && mimeType == "video/mp4") : ["webp", "jpg", "png"].contains(ext)
        else { throw AlbumFailure.catalog }
    }
}

private struct SoundAlbum: Codable, Sendable {
    struct Track: Codable, Sendable {
        let id: String
        let title: String
        let position: Int
        let media: AlbumObject
        let poster: AlbumObject
    }

    let id: String
    let cover: AlbumObject
    let tracks: [Track]
    var objects: [AlbumObject] {
        var seen = Set<String>()
        return (tracks.flatMap { [$0.media, $0.poster] } + [cover]).filter { seen.insert($0.key).inserted }
    }

    func validate(as album: SoundscapeAlbum) throws {
        guard id == album.id, (1...album.maxTracks).contains(tracks.count), Set(tracks.map(\.id)).count == tracks.count
        else { throw AlbumFailure.catalog }
        try cover.validate(video: false)
        var sizes = [String: Int]()
        for (index, track) in tracks.enumerated() {
            guard !track.id.isEmpty, !track.title.isEmpty, track.position == index + 1 else { throw AlbumFailure.catalog }
            try track.media.validate(video: true)
            try track.poster.validate(video: false)
            for item in [track.media, track.poster, cover] {
                if let size = sizes[item.key], size != item.bytes { throw AlbumFailure.catalog }
                sizes[item.key] = item.bytes
            }
        }
        guard objects.count <= album.maxObjects, objects.reduce(0, { $0 + $1.bytes }) <= album.maxBytes else {
            throw AlbumFailure.catalog
        }
    }
}

// The band site's addresses, listed one by one: the current download host, its earlier spelling, and the new hosts
// it may redirect to.
enum AlbumHosts {
    static let band: Set<String> = ["latent-heinzels.heinzel.team", "latentheinzels.heinzel.team",
                                    "latent-heinzels.com", "hard-felt.com"]

    /// A band address may redirect only to the same HTTPS path on another band address.
    static func admits(_ target: URL?, from source: URL?) -> Bool {
        guard let source, let target, source.scheme == "https", band.contains(source.host() ?? ""),
              let host = target.host(), band.contains(host),
              var expected = URLComponents(url: source, resolvingAgainstBaseURL: true) else { return false }
        expected.host = host
        return target.absoluteString == expected.url?.absoluteString
    }
}

private final class AlbumTransfer: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(AlbumHosts.admits(request.url, from: task.originalRequest?.url) ? request : nil)
    }
}

// Receipts live in app-private storage. Copying an object (even with preserved mtime)
// changes its inode or POSIX change time and requires a fresh digest.
private struct AlbumIdentity: Codable, Equatable, Sendable {
    let device: Int32
    let inode: UInt64
    let size: Int64
    let changed: Int64
    let changedNanos: Int64
    let modified: Int64
    let modifiedNanos: Int64

    static func read(_ url: URL) throws -> Self {
        var info = stat()
        guard lstat(url.path, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG else { throw AlbumFailure.media }
        return Self(device: info.st_dev, inode: info.st_ino, size: info.st_size,
                    changed: Int64(info.st_ctimespec.tv_sec), changedNanos: Int64(info.st_ctimespec.tv_nsec),
                    modified: Int64(info.st_mtimespec.tv_sec), modifiedNanos: Int64(info.st_mtimespec.tv_nsec))
    }
}

private struct AlbumReceipt: Codable, Sendable {
    let object: AlbumObject
    let identity: AlbumIdentity
}

/// One album's saved files, catalogue entry and download. Each album has its own, so one never touches the other's.
@MainActor
final class AlbumLibrary {
    static let changed = Notification.Name("HeinzelAlbumChanged")
    static let progress = Notification.Name("HeinzelAlbumProgress")
    /// One library per album, newest first.
    static let all: [AlbumLibrary] = {
        let root = URL.applicationSupportDirectory.appending(path: "Heinzel/SoundAlbums", directoryHint: .isDirectory)
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        let session = URLSession(configuration: config)
        return SoundscapeAlbum.all.map {
            AlbumLibrary(root: folder(for: $0, in: root),
                         catalogURL: URL(string: "https://latent-heinzels.heinzel.team/media/catalog.json")!,
                         session: session, album: $0)
        }
    }()

    /// The first album keeps the folder it always had; every other one gets its own inside it.
    static func folder(for album: SoundscapeAlbum, in root: URL) -> URL {
        album == .first ? root : root.appending(path: album.id, directoryHint: .isDirectory)
    }

    static func of(_ album: SoundscapeAlbum) -> AlbumLibrary { all.first { $0.album == album } ?? all[0] }

    private struct Journal: Codable {
        var album: SoundAlbum
        var phase: Phase
    }
    private enum Phase: String, Codable { case idle, downloading, paused, cancelled, ready, failed }
    let album: SoundscapeAlbum
    private let root: URL
    private let catalogURL: URL
    private let session: URLSession
    private var journal: Journal?
    private var phase: Phase = .idle
    private var errorText: String?
    private var transfer: Task<Void, Never>?
    private var loading: Task<SoundAlbum, Error>?
    private var generation = 0
    private var activeObject: String?
    private var activeBytes = 0
    private var verified = [String: AlbumReceipt]()
    private var rejected = [String: AlbumIdentity]()
    private var checking = [String: Task<AlbumReceipt?, Never>]()
    private var intent: Phase = .idle
    private var verificationTail: Task<AlbumReceipt?, Never>?

    init(root: URL, catalogURL: URL, session: URLSession, album: SoundscapeAlbum = .first) {
        self.album = album
        self.root = root
        self.catalogURL = catalogURL
        self.session = session
        let intentFile = root.appending(path: "intent.json")
        if FileManager.default.fileExists(atPath: intentFile.path) {
            do {
                intent = try JSONDecoder().decode(Phase.self, from: Data(contentsOf: intentFile))
                phase = intent == .downloading ? .paused : intent
            } catch {
                intent = .paused
                phase = .failed
                errorText = AlbumFailure.storage.localizedDescription
            }
        }
        let file = root.appending(path: "album.json")
        guard FileManager.default.fileExists(atPath: file.path) else { return }
        do {
            let previous = try JSONDecoder().decode(Journal.self, from: Data(contentsOf: file))
            try previous.album.validate(as: album)
            journal = previous
            if intent == .idle || intent == .downloading {
                phase = previous.phase == .downloading ? .paused : previous.phase
            }
        } catch { phase = .failed; errorText = AlbumFailure.storage.localizedDescription }
    }

    private func local(_ object: AlbumObject) -> URL { root.appending(path: object.filename) }

    private func receiptURL(_ object: AlbumObject) -> URL { root.appending(path: object.filename + ".receipt.json") }

    private func available(_ object: AlbumObject) -> URL? {
        let url = local(object)
        guard let identity = try? AlbumIdentity.read(url), identity.size == object.bytes else { return nil }
        if verified[object.key] == nil,
           let data = try? Data(contentsOf: receiptURL(object)),
           let receipt = try? JSONDecoder().decode(AlbumReceipt.self, from: data),
           receipt.object == object, receipt.identity == identity {
            verified[object.key] = receipt
        }
        if let receipt = verified[object.key], receipt.object == object, receipt.identity == identity { return url }
        if checking[object.key] == nil, rejected[object.key] != identity {
            let task = verification(object)
            Task {
                let receipt = await task.value
                checking[object.key] = nil
                verified[object.key] = receipt
                if receipt == nil { rejected[object.key] = identity }
                notify()
            }
        }
        return nil
    }

    private func verification(_ object: AlbumObject) -> Task<AlbumReceipt?, Never> {
        if let task = checking[object.key] { return task }
        let url = local(object), receiptFile = receiptURL(object)
        let predecessor = verificationTail
        let task = Task.detached(priority: .utility) { () -> AlbumReceipt? in
            _ = await predecessor?.value
            do {
                let before = try AlbumIdentity.read(url)
                guard before.size == object.bytes, try Self.matches(url, object),
                      try AlbumIdentity.read(url) == before else { return nil }
                let receipt = AlbumReceipt(object: object, identity: before)
                try JSONEncoder().encode(receipt).write(to: receiptFile, options: .atomic)
                return receipt
            } catch { return nil }
        }
        checking[object.key] = task
        verificationTail = task
        return task
    }

    private nonisolated static func matches(_ url: URL, _ object: AlbumObject) throws -> Bool {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var digest = SHA256()
        var size = 0
        while let chunk = try handle.read(upToCount: 512 * 1024), !chunk.isEmpty {
            size += chunk.count
            guard size <= object.bytes else { return false }
            digest.update(data: chunk)
        }
        return size == object.bytes && digest.finalize().map { String(format: "%02x", $0) }.joined() == object.sha256
    }

    func approvedSavedCover() -> URL? {
        guard let cover = journal?.album.cover,
              cover.sha256 == album.cover else { return nil }
        return available(cover)
    }

    func approvedSavedPoster(for id: String?) -> URL? {
        guard let id, let track = journal?.album.tracks.first(where: { $0.id == id }),
              album.posters[id] == track.poster.sha256 else { return nil }
        return available(track.poster)
    }

    func savedPoster(for id: String?) -> URL? {
        guard let track = journal?.album.tracks.first(where: { $0.id == id }) else { return nil }
        return available(track.poster)
    }

    func savedTracks() throws -> [AlbumPlayableTrack] {
        journal?.album.tracks.compactMap { track in
            available(track.media).map { AlbumPlayableTrack(id: track.id, title: track.title, url: $0) }
        } ?? []
    }

    private func remote(_ object: AlbumObject) -> URL {
        URL(string: object.key, relativeTo: catalogURL)!.absoluteURL
    }

    private func load() async throws -> SoundAlbum {
        struct Catalog: Decodable { let schemaVersion: Int; let albums: [SoundAlbum] }
        let limit = 2 * 1024 * 1024
        let (stream, response) = try await session.bytes(from: catalogURL, delegate: AlbumTransfer())
        guard (response as? HTTPURLResponse)?.statusCode == 200, response.url == catalogURL || AlbumHosts.admits(response.url, from: catalogURL),
              response.expectedContentLength <= limit else { throw AlbumFailure.catalog }
        var data = Data()
        for try await byte in stream {
            guard data.count < limit else { throw AlbumFailure.catalog }
            data.append(byte)
        }
        let catalog = try JSONDecoder().decode(Catalog.self, from: data)
        guard catalog.schemaVersion == 1, let entry = catalog.albums.first(where: { $0.id == album.id }),
              Set(catalog.albums.map(\.id)).count == catalog.albums.count else { throw AlbumFailure.catalog }
        try entry.validate(as: album)
        return entry
    }

    func catalogTracks() async throws -> [AlbumPlayableTrack] {
        if journal == nil {
            if loading == nil { loading = Task { try await self.load() } }
            guard let request = loading else { throw AlbumFailure.catalog }
            do {
                let album = try await request.value
                loading = nil
                if journal == nil {
                    let initial = (intent == .paused || intent == .cancelled) ? intent : Phase.idle
                    let record = Journal(album: album, phase: initial)
                    try writeJournal(record)
                    journal = record
                    phase = initial
                }
            } catch {
                loading = nil
                if journal == nil { phase = .failed; errorText = (error as? AlbumFailure)?.localizedDescription ?? AlbumFailure.catalog.localizedDescription; notify() }
                throw error
            }
        }
        guard let album = journal?.album else { throw AlbumFailure.catalog }
        let tracks = album.tracks.map { track in
            AlbumPlayableTrack(id: track.id, title: track.title, url: available(track.media) ?? remote(track.media))
        }
        return tracks
    }

    func playableTracks() async throws -> [AlbumPlayableTrack] {
        let tracks = try await catalogTracks()
        if phase == .idle || (phase == .ready && journal?.album.objects.contains { available($0) == nil } == true) {
            try resumeDownloads()
        }
        return tracks
    }

    private func notify() { NotificationCenter.default.post(name: Self.changed, object: nil) }

    private func clearProgress() {
        activeObject = nil
        activeBytes = 0
        NotificationCenter.default.post(name: Self.progress, object: nil)
    }

    private func writeJournal(_ record: Journal) throws {
        do {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
            try JSONEncoder().encode(record).write(to: root.appending(path: "album.json"), options: .atomic)
        } catch {
            phase = .failed
            clearProgress()
            errorText = AlbumFailure.storage.localizedDescription
            notify()
            throw AlbumFailure.storage
        }
    }

    private func persist(_ next: Phase) throws {
        if var record = journal {
            record.phase = next
            try writeJournal(record)
            journal = record
        }
        phase = next
        errorText = nil
        notify()
    }

    private func stop(_ next: Phase) throws {
        generation += 1
        transfer?.cancel()
        // The catalog is shared with playback; transfer intent must not cancel it.
        clearProgress()
        try writeIntent(next)
        try persist(next)
    }

    private func writeIntent(_ next: Phase) throws {
        // The latest command also wins in memory if persisting it fails.
        intent = next
        do {
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
            try JSONEncoder().encode(next).write(to: root.appending(path: "intent.json"), options: .atomic)
        } catch { throw AlbumFailure.storage }
    }

    func pauseDownloads() throws { try stop(.paused) }
    func cancelDownloads() throws { try stop(.cancelled) }

    func resumeDownloads() throws {
        try writeIntent(.downloading)
        guard let album = journal?.album else {
            // Also fetch a catalog when Resume is the first action after relaunch.
            Task { _ = try? await playableTracks() }
            return
        }
        try persist(.downloading)
        // A cancelled worker still owns its partial until its awaited cleanup ends.
        // Its defer will restart only if this remains the latest intent.
        guard transfer == nil else { return }
        let ticket = generation
        transfer = Task {
            defer {
                clearProgress()
                transfer = nil
                if ticket != generation && intent == .downloading {
                    do { try resumeDownloads() }
                    catch {
                        phase = .failed
                        errorText = AlbumFailure.storage.localizedDescription
                    }
                }
                notify()
            }
            do {
                for object in album.objects {
                    try Task.checkCancellation()
                    if available(object) != nil { continue }
                    let repair = verification(object)
                    if let receipt = await repair.value {
                        checking[object.key] = nil
                        verified[object.key] = receipt
                        continue
                    }
                    checking[object.key] = nil
                    try Task.checkCancellation()
                    guard ticket == generation else { return }
                    let remaining = album.objects.filter { available($0) == nil }.reduce(0) { $0 + $1.bytes }
                    let destination = local(object), remoteURL = remote(object), root = self.root, session = self.session
                    activeObject = object.key
                    activeBytes = 0
                    let worker = Task.detached(priority: .utility) {
                        try await Self.download(object, from: remoteURL, to: destination, root: root,
                                                session: session, remaining: remaining) { bytes in
                            await self.reportProgress(bytes, object: object.key, ticket: ticket)
                        }
                    }
                    let receipt = try await withTaskCancellationHandler {
                        try await worker.value
                    } onCancel: { worker.cancel() }
                    // Completed verified objects survive cancellation and are reusable after restart.
                    verified[object.key] = receipt
                    rejected[object.key] = nil
                    clearProgress()
                    try Task.checkCancellation()
                    guard generation == ticket else { return }
                    notify()
                }
                try Task.checkCancellation()
                guard ticket == generation else { return }
                try persist(.ready)
            } catch {
                clearProgress()
                guard ticket == generation else { return }
                try? persist(.failed)
                errorText = (error as? AlbumFailure)?.localizedDescription ?? "Download interrupted. Resume to try again."
                notify()
            }
        }
    }

    private func reportProgress(_ bytes: Int, object: String, ticket: Int) {
        guard ticket == generation, phase == .downloading, activeObject == object else { return }
        activeBytes = bytes
        NotificationCenter.default.post(name: Self.progress, object: nil)
    }

    private nonisolated static func requireSpace(_ root: URL, bytes: Int) throws {
        let attributes = try FileManager.default.attributesOfFileSystem(forPath: root.path)
        guard let free = attributes[.systemFreeSize] as? NSNumber,
              free.int64Value >= Int64(bytes) + 256_000_000 else { throw AlbumFailure.storage }
    }

    private nonisolated static func download(_ object: AlbumObject, from remote: URL, to destination: URL,
                                             root: URL, session: URLSession, remaining: Int,
                                             progress: @Sendable (Int) async -> Void) async throws -> AlbumReceipt {
        let temporary = root.appending(path: object.filename + ".partial")
        try? FileManager.default.removeItem(at: temporary)
        try requireSpace(root, bytes: remaining)
        // Streaming avoids URLSession's potentially unbounded download temporary file.
        let (stream, response) = try await session.bytes(from: remote, delegate: AlbumTransfer())
        guard (response as? HTTPURLResponse)?.statusCode == 200, response.url == remote || AlbumHosts.admits(response.url, from: remote),
              response.expectedContentLength <= object.bytes else { throw AlbumFailure.media }
        guard FileManager.default.createFile(atPath: temporary.path, contents: nil) else { throw AlbumFailure.storage }
        defer { try? FileManager.default.removeItem(at: temporary) }
        let handle = try FileHandle(forWritingTo: temporary)
        defer { try? handle.close() }
        var count = 0
        var buffer = Data()
        var digest = SHA256()
        let clock = ContinuousClock()
        var lastProgress = clock.now
        for try await byte in stream {
            try Task.checkCancellation()
            guard count < object.bytes else { throw AlbumFailure.media }
            count += 1
            buffer.append(byte)
            if buffer.count == 64 * 1024 {
                try requireSpace(root, bytes: buffer.count)
                try handle.write(contentsOf: buffer)
                digest.update(data: buffer)
                buffer.removeAll(keepingCapacity: true)
                if lastProgress.duration(to: clock.now) >= .milliseconds(200) {
                    await progress(count)
                    lastProgress = clock.now
                }
            }
        }
        try requireSpace(root, bytes: buffer.count)
        try handle.write(contentsOf: buffer)
        digest.update(data: buffer)
        await progress(count)
        guard count == object.bytes,
              digest.finalize().map({ String(format: "%02x", $0) }).joined() == object.sha256 else { throw AlbumFailure.media }
        try handle.synchronize()
        try handle.close()
        // POSIX rename publishes a complete object atomically, preserving existing verified objects on failure.
        guard rename(temporary.path, destination.path) == 0 else { throw AlbumFailure.storage }
        let receipt = AlbumReceipt(object: object, identity: try AlbumIdentity.read(destination))
        try JSONEncoder().encode(receipt).write(to: destination.appendingPathExtension("receipt.json"), options: .atomic)
        return receipt
    }

    func snapshot() -> [String: Any] {
        let objects = journal?.album.objects ?? []
        let saved = objects.filter { available($0) != nil }
        if phase == .ready && saved.count != objects.count && checking.isEmpty {
            phase = .failed
            clearProgress()
            errorText = "Some saved files are missing or damaged. Resume to download them again."
        }
        let verifiedBytes = saved.reduce(0) { $0 + $1.bytes }
        let totalBytes = objects.reduce(0) { $0 + $1.bytes }
        let partialBytes = phase == .downloading && !saved.contains(where: { $0.key == activeObject }) ? activeBytes : 0
        return ["phase": phase.rawValue, "verified": saved.count, "total": objects.count,
                "verifiedBytes": verifiedBytes, "receivedBytes": min(totalBytes, verifiedBytes + partialBytes), "totalBytes": totalBytes,
                "error": errorText as Any? ?? NSNull()]
    }

    static let approvedFilmHash = "306c4b7f00c9f89aa80b624f7dcaeace22c52a14ece3b3f7a1e9b107d6c0f126"
    func approvedFilm(for id: String?) -> Bool {
        guard id == "berlin-evening-extended",
              let track = journal?.album.tracks.first(where: { $0.id == id }) else { return false }
        return track.media.sha256 == Self.approvedFilmHash
    }

    static var approvedFilmWebURL: URL {
        URL(string: "heinzel-album://film/\(approvedFilmHash).mp4")!
    }

    // Every workspace's page admits this address in its content security policy.
    static var approvedFilmStreamURL: URL {
        URL(string: "https://latent-heinzels.heinzel.team/media/sha256/\(approvedFilmHash).mp4")!
    }

    // Never resolve a path supplied by a web document.
    func availableApprovedFilm() -> URL? {
        guard approvedFilm(for: "berlin-evening-extended"),
              let track = journal?.album.tracks.first(where: { $0.id == "berlin-evening-extended" }),
              track.media.sha256 == Self.approvedFilmHash else { return nil }
        return available(track.media)
    }

    func mediaSnapshot(selectedID: String?) -> [String: Any] {
        let entry = journal?.album
        let selected = entry?.tracks.first { $0.id == selectedID }
        let film = approvedFilm(for: selectedID)
        // Expose only catalogue-derived HTTPS URLs, never native filesystem paths.
        func publicURL(_ object: AlbumObject?) -> Any {
            guard let object else { return NSNull() }
            let url = remote(object)
            guard url.scheme == "https", AlbumHosts.band.contains(url.host ?? "") else { return NSNull() }
            return url.absoluteString
        }
        let still = selected.flatMap { album.posters[$0.id] == $0.poster.sha256 ? $0.poster : nil }
        let cover = entry?.cover.sha256 == album.cover ? entry?.cover : nil
        // The album is known before its catalogue is.
        return ["albumID": album.id,
                "selectedTrackID": selected?.id as Any? ?? NSNull(),
                "tracks": entry?.tracks.map { ["id": $0.id, "title": $0.title] } ?? [],
                "standardMediaID": selected?.media.sha256 as Any? ?? NSNull(),
                "extendedMediaID": film ? Self.approvedFilmHash as Any : NSNull(),
                "cover": publicURL(cover), "still": publicURL(still),
                "extendedVideo": film ? ["url": (availableApprovedFilm() != nil ? Self.approvedFilmWebURL : Self.approvedFilmStreamURL).absoluteString,
                    "sha256": Self.approvedFilmHash, "trackID": "berlin-evening-extended",
                    "admission": availableApprovedFilm() != nil ? "local" : "remote"] as Any : NSNull(),
                "visualApproval": film ? "approved" : (still != nil ? "still" : "unavailable")]
    }
    static func byteRange(_ value: String?, count: Int) -> Range<Int>? {
        guard count > 0 else { return nil }
        guard let value else { return 0..<count }
        guard value.hasPrefix("bytes=") else { return nil }
        let parts = value.dropFirst(6).split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2 else { return nil }
        func number(_ text: Substring) -> Int? {
            guard !text.isEmpty, text.allSatisfy({ $0.isASCII && $0.isNumber }) else { return nil }
            return Int(text)
        }
        if parts[0].isEmpty {
            guard let suffix = number(parts[1]), suffix > 0 else { return nil }
            return max(0, count - suffix)..<count
        }
        guard let start = number(parts[0]), start < count else { return nil }
        if parts[1].isEmpty { return start..<count }
        guard let end = number(parts[1]), end >= start else { return nil }
        return start..<(min(end, count - 1) + 1)
    }


}
