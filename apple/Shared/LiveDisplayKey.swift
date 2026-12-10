import CryptoKit
import Foundation

/// A workspace's display key and the name its activities go by (ADR 0182).
struct LiveDisplayKey {
    /// The `scope` of the workspace's activities: random, because Apple and the relay read it. The widgets' scope is a
    /// plain digest of the workspace address, which they could guess.
    let scope: String
    /// The widgets' scope of the workspace; it never leaves the device in the clear.
    let workspace: String
    let key: SymmetricKey
}

/// One symmetric display key per workspace, as a file in the app group: the widget extension reads it while it renders
/// a Live Activity, where the sandbox refuses the Keychain. It opens only what an activity shows; it is not a
/// credential. Readable after the first unlock, so a locked device still renders; never backed up.
struct LiveDisplayKeyStore {
    static let appGroup = "group.team.heinzel.apple.activity"
    let directory: URL

    /// The store of this build; nil when the app group container is not available.
    static var current: LiveDisplayKeyStore? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup).map {
            LiveDisplayKeyStore(directory: $0.appendingPathComponent("live-keys", isDirectory: true))
        }
    }

    private static func isScope(_ value: String) -> Bool { value.wholeMatch(of: /[a-f0-9]{64}/) != nil }

    private func file(_ scope: String) -> URL? {
        Self.isScope(scope) ? directory.appendingPathComponent(scope + ".key") : nil
    }

    /// The entry an activity's scope names. The file is the 32 key bytes, then the workspace's scope.
    func load(scope: String) -> LiveDisplayKey? {
        guard let file = file(scope), let data = try? Data(contentsOf: file), data.count == 32 + 64,
              let workspace = String(data: data.dropFirst(32), encoding: .utf8), Self.isScope(workspace)
        else { return nil }
        return LiveDisplayKey(scope: scope, workspace: workspace, key: SymmetricKey(data: data.prefix(32)))
    }

    func find(workspace: String) -> LiveDisplayKey? {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: directory.path)) ?? []
        return names.sorted().lazy
            .compactMap { $0.hasSuffix(".key") ? load(scope: String($0.dropLast(4))) : nil }
            .first { $0.workspace == workspace }
    }

    /// The workspace's key, made once. Only the app makes keys.
    func loadOrCreate(workspace: String) -> LiveDisplayKey? {
        guard Self.isScope(workspace) else { return nil }
        if let entry = find(workspace: workspace) { return entry }
        let random = { SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) } }
        let scope = random().map { String(format: "%02x", $0) }.joined()
        guard let file = file(scope) else { return nil }
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            var excluded = directory
            var values = URLResourceValues()
            values.isExcludedFromBackup = true
            try excluded.setResourceValues(values)
            try (random() + Data(workspace.utf8))
                .write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        } catch {
            return nil
        }
        return load(scope: scope)
    }

    func delete(workspace: String) {
        while let entry = find(workspace: workspace), let file = file(entry.scope) {
            guard (try? FileManager.default.removeItem(at: file)) != nil else { return }
        }
    }
}
