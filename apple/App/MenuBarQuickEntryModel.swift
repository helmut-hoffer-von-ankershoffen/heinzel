#if os(macOS)
import Foundation

/// Which Heinzel the menu bar quick entry addresses before the user picks one.
enum QuickEntryTarget {
    /// The Heinzel this Mac last sent to in the workspace, while it is still listed and not retired; otherwise the
    /// Heinzel most recently approved, otherwise the first one listed. Nil only when there is none to address.
    static func defaultRecipient(roster: [WidgetHeinzel], remembered: String?) -> String? {
        let candidates = roster.filter { $0.state != "retired" }
        if let remembered, candidates.contains(where: { $0.id == remembered }) { return remembered }
        var latest: (id: String, at: Double)?
        for item in candidates {
            guard let at = item.lastApproved, at.isFinite else { continue }
            // Strictly newer only, so a tie keeps the roster's order.
            if at > (latest?.at ?? -Double.infinity) { latest = (item.id, at) }
        }
        return latest?.id ?? candidates.first?.id
    }
}

/// The last Heinzel each workspace's quick entry delivered to; workspace scopes never share an entry.
@MainActor
final class QuickEntryRecents {
    static let shared = QuickEntryRecents()
    private let defaults: UserDefaults
    private static let key = "quickEntryRecentHeinzels"

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    func recent(scope: String) -> String? {
        (defaults.dictionary(forKey: Self.key) as? [String: String])?[scope]
    }

    func remember(_ id: String, scope: String) {
        guard scope.wholeMatch(of: /[a-f0-9]{64}/) != nil, !id.isEmpty else { return }
        var entries = (defaults.dictionary(forKey: Self.key) as? [String: String]) ?? [:]
        entries[scope] = id
        // Forgotten workspaces must not grow this without bound.
        if entries.count > 32 { entries = entries.filter { $0.key == scope } }
        defaults.set(entries, forKey: Self.key)
    }
}

/// What the quick entry says about the last send, from the shared composer's state.
enum QuickEntryState: Equatable {
    case composing, sending, sent, working, replied, failed(String)

    static func of(sending: Bool, delivered: Bool, accepted: Bool, working: Bool, message: String?) -> Self {
        if working { return .working }
        if accepted { return .replied }
        if delivered { return .sent }
        if sending { return .sending }
        if let message { return .failed(message) }
        return .composing
    }

    var announcement: String? {
        switch self {
        case .composing: nil
        case .sending: "Sending"
        case .sent: "Sent"
        case .working: "Sent. The Heinzel is still working on it."
        case .replied: "Sent. The Heinzel replied."
        case .failed(let message): "Not sent. \(message)"
        }
    }
}

/// Return sends, Shift-Return inserts a line break; any other modifier is left to the text view.
enum QuickEntryKey {
    enum Action: Equatable { case send, newline, ignore }
    static func action(shift: Bool, option: Bool, command: Bool, control: Bool) -> Action {
        if shift && !option && !command && !control { return .newline }
        if !shift && !option && !command && !control { return .send }
        return .ignore
    }
}

/// The Dock icon follows the main window while the menu bar item is on: the app stays an accessory without it.
enum MacDockPresence {
    enum Policy: Equatable { case regular, accessory }
    static func policy(statusItemShown: Bool, workspaceWindowVisible: Bool) -> Policy {
        statusItemShown && !workspaceWindowVisible ? .accessory : .regular
    }
}

enum MenuBarPreferenceKey {
    /// On by default: a missing value shows the item.
    static let showStatusItem = "showMenuBarStatusItem"
}
#endif
