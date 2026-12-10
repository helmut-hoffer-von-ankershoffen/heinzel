import Foundation

/// Send to Heinzel (ADR 0183): what the share extension and the app agree on. hz takes links and text only.
enum SharedItem: Equatable, Sendable {
    case link(url: String, title: String?, text: String?)
    case text(String)

    static let filesRefused = "Files, PDFs and images can't be sent to a Heinzel yet. Share a link or text."

    /// The one item of a share: a web address wins over text; a file or any other scheme is refused.
    static func of(url: URL?, title: String?, text: String?) -> SharedItem? {
        let text = text.flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        let title = title.flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        if let url {
            guard let address = webAddress(url) else { return nil }
            return .link(url: address, title: title, text: text == address ? nil : text)
        }
        guard let text else { return nil }
        let bare = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if bare.rangeOfCharacter(from: .whitespacesAndNewlines) == nil, let link = URL(string: bare),
           let address = webAddress(link) { return .link(url: address, title: title, text: nil) }
        return .text(text)
    }

    private static func webAddress(_ url: URL) -> String? {
        let address = url.absoluteString
        guard ["http", "https"].contains(url.scheme?.lowercased() ?? ""), url.host?.isEmpty == false,
              address.unicodeScalars.count <= ShareManifest.maxURL else { return nil }
        return url.scheme!.lowercased() + address.dropFirst(url.scheme!.count)
    }

    /// The words a person sees, and what the Mac quick entry puts into its field.
    var words: String {
        switch self {
        case .link(let url, let title, let text): [title, url, text].compactMap { $0 }.joined(separator: "\n")
        case .text(let text): text
        }
    }
}

/// The signed body of `device-action/share`: hz's limits, counted in Unicode scalars, and at most 16 KB.
enum ShareManifest {
    static let maxText = 4000, maxTitle = 300, maxNote = 1000, maxURL = 2048, maxBody = 16 * 1024

    private static func cut(_ text: String, _ count: Int) -> String {
        String(String.UnicodeScalarView(text.unicodeScalars.prefix(count)))
    }

    /// Nil when the note is too long: it is the person's own words, so it is never cut silently.
    static func body(requestID: String, heinzel: String, item: SharedItem, note: String) -> Data? {
        let note = note.trimmingCharacters(in: .whitespacesAndNewlines)
        guard note.unicodeScalars.count <= maxNote else { return nil }
        var limit = maxText
        while true {
            var fields: [String: Any] = ["v": 1, "request_id": requestID, "heinzel": heinzel]
            if !note.isEmpty { fields["note"] = note }
            switch item {
            case .link(let url, let title, let text):
                fields["type"] = "link"
                fields["url"] = url
                if let title { fields["title"] = cut(title, maxTitle) }
                if let text, limit > 0 { fields["text"] = cut(text, limit) }
            case .text(let text):
                fields["type"] = "text"
                fields["text"] = cut(text, limit)
            }
            guard let data = try? JSONSerialization.data(withJSONObject: fields,
                                                         options: [.sortedKeys, .withoutEscapingSlashes])
            else { return nil }
            if data.count <= maxBody { return data }
            guard limit > 0 else { return nil }
            limit = max(0, limit - 250)
        }
    }
}

/// Where a share goes: the workspace the app last published its Heinzels for. No credential is in it.
struct ShareDestination: Codable, Equatable, Sendable {
    /// The workspace's origin.
    let origin: String
    /// The scope its push identity and action key are kept under.
    let workspace: String
    /// The scope of its Heinzels in the widget catalog.
    let catalog: String
}

/// One share that hz has not answered yet, kept with its request id so a retry sends once.
struct ShareEntry: Codable, Equatable, Sendable {
    let requestID: String
    let origin: String
    let workspace: String
    let heinzelName: String
    let body: Data
    let created: Date
}

enum ShareOutcome: Equatable, Sendable {
    case sent
    /// hz will not take this item; its words.
    case refused(String)
    /// Not delivered yet: the entry stays and is sent again with the same id.
    case saved
}

extension DeviceActionClient {
    private struct ShareWire: Decodable {
        let request_id: String?
        let error: String?
    }

    /// Success only when hz names this request id; anything unclear keeps the entry.
    func share(_ entry: ShareEntry, timeout: TimeInterval = 20) async -> ShareOutcome {
        guard let request = try? request("share", body: entry.body, timeout: timeout),
              let (data, response) = try? await perform(request),
              let http = response as? HTTPURLResponse else { return .saved }
        let wire = data.count <= 8192 ? try? JSONDecoder().decode(ShareWire.self, from: data) : nil
        switch http.statusCode {
        case 200: return wire?.request_id == entry.requestID ? .sent : .saved
        case 404: return .refused("Send to Heinzel is switched off in this Heinzel.")
        case 409, 413, 415, 422:
            return .refused(String((wire?.error ?? "Heinzel did not take this item.").prefix(300)))
        default: return .saved
        }
    }
}

/// The folder the extension and the app share: the destination, the last used Heinzel and the unsent entries.
/// Readable after the first unlock and left out of backups.
struct ShareOutbox: Sendable {
    static let capacity = 20
    let directory: URL

    init?(directory: URL) {
        var folder = directory
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try folder.setResourceValues(values)
        } catch { return nil }
        self.directory = folder
    }

    private func write<T: Encodable>(_ value: T, _ name: String) -> Bool {
        let url = directory.appendingPathComponent(name)
        guard let data = try? JSONEncoder().encode(value) else { return false }
        #if os(iOS)
        let options: Data.WritingOptions = [.atomic, .completeFileProtectionUntilFirstUserAuthentication]
        #else
        let options: Data.WritingOptions = [.atomic]
        #endif
        guard (try? data.write(to: url, options: options)) != nil else { return false }
        try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        return true
    }

    private func read<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
        guard let data = try? Data(contentsOf: directory.appendingPathComponent(name)) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }

    var destination: ShareDestination? { read(ShareDestination.self, "destination") }
    @discardableResult func setDestination(_ value: ShareDestination) -> Bool { write(value, "destination") }

    func recent(catalog: String) -> String? { read([String: String].self, "recent")?[catalog] }
    func remember(_ heinzel: String, catalog: String) {
        _ = write([catalog: heinzel], "recent")
    }

    /// The last used Heinzel first, the rest in their order.
    static func ordered<T>(_ items: [T], recent: String?, id: (T) -> String) -> [T] {
        items.filter { id($0) == recent } + items.filter { id($0) != recent }
    }

    func entries() -> [ShareEntry] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: directory.path)) ?? []
        return names.filter { $0.hasSuffix(".entry") }.compactMap { read(ShareEntry.self, $0) }
            .sorted { $0.created < $1.created }
    }

    /// False when it could not be kept, or the outbox is full.
    func save(_ entry: ShareEntry) -> Bool {
        guard UUID(uuidString: entry.requestID) != nil, entries().count < Self.capacity else { return false }
        return write(entry, entry.requestID + ".entry")
    }

    func remove(_ entry: ShareEntry) {
        try? FileManager.default.removeItem(at: directory.appendingPathComponent(entry.requestID + ".entry"))
    }

    /// Send what waits, oldest first. A delivered or refused entry leaves and is reported once.
    func drain(isolation: isolated (any Actor)? = #isolation,
               send: (ShareEntry) async -> ShareOutcome) async -> [(ShareEntry, ShareOutcome)] {
        var results: [(ShareEntry, ShareOutcome)] = []
        for entry in entries() {
            let outcome = await send(entry)
            if outcome == .saved { continue }
            // Another drain or the extension may have finished it meanwhile: only the one that removes it reports.
            guard (try? FileManager.default.removeItem(
                at: directory.appendingPathComponent(entry.requestID + ".entry"))) != nil else { continue }
            results.append((entry, outcome))
        }
        return results
    }
}
