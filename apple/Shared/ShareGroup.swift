import Foundation

extension ShareOutbox {
    /// The outbox in the widgets' App Group; nil in a build without the group.
    static var shared: ShareOutbox? {
        #if os(macOS)
        guard let group = Bundle.main.object(forInfoDictionaryKey: "HeinzelWidgetGroup") as? String,
              group.wholeMatch(of: /[A-Z0-9]{10}\.team\.heinzel\.apple\.activity/) != nil else { return nil }
        #else
        let group = "group.team.heinzel.apple.activity"
        #endif
        guard let root = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: group) else { return nil }
        return ShareOutbox(directory: root.appendingPathComponent("share", isDirectory: true))
    }
}
