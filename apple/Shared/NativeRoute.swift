import Foundation

/// Presentation retained while a status-menu connection is verified.
struct MacWorkspaceSwitchState {
    var choosingWorkspace: Bool
    var connectionPresented: Bool
    let hasEndpoint: Bool

    static func protectsEditor(link: String, focused: Bool) -> Bool {
        focused || !link.isEmpty
    }

    mutating func localStartFailed() {
        // Setup already displays errors inline; an active workspace needs its connection sheet.
        if hasEndpoint && !choosingWorkspace { connectionPresented = true }
    }
}

/// Distinguishes an explicit menu request made during an asynchronous connection.
struct MacConnectionIntent {
    private(set) var revision = 0

    mutating func requestSetup() { revision += 1 }

    func keepSetup(afterStartedAt startRevision: Int) -> Bool {
        revision != startRevision
    }
}

/// Menu availability and routing are independent of the embedded workspace's lifetime.
struct MacMenuState {
    let hasEndpoint: Bool
    let choosingWorkspace: Bool
    let starting: Bool
    let loading: Bool
    let hasProblem: Bool
    let connectionPresented: Bool
    let otherSheetPresented: Bool

    var workspaceAvailable: Bool {
        hasEndpoint && !choosingWorkspace && !starting && !loading && !hasProblem &&
            !connectionPresented && !otherSheetPresented
    }

    enum ConnectionRoute: Equatable { case setup, connection, alreadyVisible, unavailable }

    var connectionRoute: ConnectionRoute {
        if otherSheetPresented { return .unavailable }
        if connectionPresented || choosingWorkspace || (!hasEndpoint && !starting) { return .alreadyVisible }
        return hasEndpoint ? .connection : .setup
    }
}

enum MacMenuDelivery {
    static func allowed(available: Bool, visible: Bool, keyWindow: Bool,
                        ownsOrigin: Bool, committed: Bool, loading: Bool) -> Bool {
        available && visible && keyWindow && ownsOrigin && committed && !loading
    }
}

#if os(macOS)
enum WorkspaceMenuAction: String {
    case about
    case settings, updates, search, sidebar, terminal, browser, chat, notifications
    case newChat = "new-chat"
    case today = "go:today", heinzel = "go:heinzel", team = "go:team", plugins = "go:plugins"
    case help, changelog, doctor, copy, daemon, calendar, suggest
    case reload, zoomIn, zoomOut, resetZoom
}

/// A workspace can claim the request synchronously, then acknowledge it from the page.
@MainActor
final class WorkspaceMenuRequest {
    static let notification = Notification.Name("heinzelWorkspaceMenuAction")

    let action: WorkspaceMenuAction
    private var claimed = false
    private var onUnhandled: (() -> Void)?

    private init(_ action: WorkspaceMenuAction, onUnhandled: (() -> Void)?) {
        self.action = action
        self.onUnhandled = onUnhandled
    }

    static func send(_ action: WorkspaceMenuAction, onUnhandled: (() -> Void)? = nil) {
        let request = WorkspaceMenuRequest(action, onUnhandled: onUnhandled)
        NotificationCenter.default.post(name: notification, object: request)
        if !request.claimed { request.complete(nil) }
    }

    func claim() -> Bool {
        guard !claimed else { return false }
        claimed = true
        return true
    }

    func complete(_ acknowledgment: Any?, error: Error? = nil) {
        let fallback = onUnhandled
        onUnhandled = nil
        if error != nil || acknowledgment as? Bool != true { fallback?() }
    }
}
#endif

/// Routes within the native app. Shared workspace URLs are handled separately.
enum NativeRoute: Equatable {
    case workspace
    case workspaces
    case connectionHelp
    case chooseHeinzel
    case writePrompt
    case chat(workspace: String, id: String)
    /// A message to this Heinzel: the field open, the keyboard up.
    case write(workspace: String, id: String)

    var url: URL {
        let path: String
        switch self {
        case .workspace: path = "workspace"
        case .workspaces: path = "workspaces"
        case .connectionHelp: path = "connection-help"
        case .chooseHeinzel: path = "choose-heinzel"
        case .writePrompt: path = "write-prompt"
        case .chat(let workspace, let id): path = "chat/\(workspace)/\(id)"
        case .write(let workspace, let id): path = "write/\(workspace)/\(id)"
        }
        return URL(string: "heinzel://app/\(path)")!
    }

    /// A chat link only for a well-formed workspace scope and session id; nil instead of a crash on anything else.
    static func chatLink(workspace: String, id: String) -> URL? { link(to: "chat", workspace: workspace, id: id) }

    /// The same for a message to that Heinzel.
    static func writeLink(workspace: String, id: String) -> URL? { link(to: "write", workspace: workspace, id: id) }

    private static func link(to place: String, workspace: String, id: String) -> URL? {
        guard workspace.wholeMatch(of: /[a-f0-9]{64}/) != nil, isSessionID(id) else { return nil }
        var parts = URLComponents()
        parts.scheme = "heinzel"
        parts.host = "app"
        parts.path = "/\(place)/\(workspace)/\(id)"
        return parts.url
    }

    init?(url: URL) {
        guard let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.scheme == "heinzel", parts.host == "app", parts.user == nil, parts.password == nil,
              parts.port == nil, parts.query == nil, parts.fragment == nil else { return nil }
        switch parts.percentEncodedPath {
        case "/workspace": self = .workspace
        case "/workspaces": self = .workspaces
        case "/connection-help": self = .connectionHelp
        case "/choose-heinzel": self = .chooseHeinzel
        case "/write-prompt": self = .writePrompt
        default:
            let path = parts.percentEncodedPath.dropFirst().split(separator: "/", omittingEmptySubsequences: false)
            guard path.count == 3, path[1].wholeMatch(of: /[a-f0-9]{64}/) != nil,
                  Self.isSessionID(String(path[2])) else { return nil }
            switch path[0] {
            case "chat": self = .chat(workspace: String(path[1]), id: String(path[2]))
            case "write": self = .write(workspace: String(path[1]), id: String(path[2]))
            default: return nil
            }
        }
    }

    /// Whether it opens the sheet for a message.
    var writes: Bool {
        switch self {
        case .writePrompt, .write: true
        default: false
        }
    }

    static func isSessionID(_ value: String) -> Bool {
        value.wholeMatch(of: /hz-[0-9A-HJKMNP-TV-Z]{26}/) != nil
    }
}

/// A system shortcut can arrive while a nested sign-in sheet is covering Connection.
struct ShortcutSheetDismissal {
    enum Sheet { case entry, connection }
    private(set) var waiting: Sheet?

    mutating func next(entry: Bool, connection: Bool) -> Sheet? {
        guard waiting == nil else { return nil }
        if entry { waiting = .entry } else if connection { waiting = .connection }
        return waiting
    }

    mutating func finished(_ sheet: Sheet) -> Bool {
        guard waiting == sheet else { return false }
        waiting = nil
        return true
    }
}

/// A repeated invocation has its own identity and keeps the workspace it was requested for.
struct ShortcutRequest: Equatable {
    let id = UUID()
    let route: NativeRoute
    let origin: URL?
    /// A Live Activity tap is checked again after any sheet handoff or workspace restore.
    var workTicket: UUID? = nil

    enum Destination: Equatable {
        case current, restore(URL), superseded
    }

    func destination(selected: URL?, saved: URL?) -> Destination {
        if route == .connectionHelp { return .current }
        if let selected { return selected == origin ? .current : .superseded }
        guard let origin else { return .current }
        return saved == origin ? .restore(origin) : .superseded
    }
}
