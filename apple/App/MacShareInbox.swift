#if os(macOS)
import AppKit
import SwiftUI

/// The Mac's other ways in (ADR 0183): the Services entry and a drop on the menu bar item or its panel. What arrives
/// goes into the quick entry's field, for the person to send. Nothing is taken while the workspace's hz has
/// `share_to_heinzel` off.
@MainActor @Observable
final class MacShareInbox: NSObject {
    static let shared = MacShareInbox()
    static let open = Notification.Name("heinzelShareOpenQuickEntry")

    private(set) var pending: String?
    @ObservationIgnored private var installed = false

    static var enabled: Bool {
        guard let endpoint = MenuBarWorkspaceLink.shared.navigation?.countdownEndpoint else { return false }
        return PushNotifications.shared.takesShares(scope: WorkspaceNotifications.shared.scope(for: endpoint))
    }

    func install() {
        guard !installed else { return }
        installed = true
        NSApp.servicesProvider = self
    }

    /// `NSMessage` of the Services entry in Info.plist.
    @objc func sendToHeinzel(_ pasteboard: NSPasteboard, userData: String, error: AutoreleasingUnsafeMutablePointer<NSString>) {
        if let refusal = accept(MacSharePayload.read(pasteboard)) { error.pointee = refusal as NSString }
    }

    /// Takes the item and opens the quick entry; the words of a refusal otherwise.
    @discardableResult
    func accept(_ payload: MacSharePayload) -> String? {
        guard Self.enabled else { return "Send to Heinzel is switched off in this Heinzel." }
        guard let item = payload.item else { return SharedItem.filesRefused }
        pending = item.words
        NSApp.activate()
        NotificationCenter.default.post(name: Self.open, object: nil)
        return nil
    }

    func consume(into composer: NativePromptComposer) {
        guard let pending, composer.scope != nil, composer.pending == nil, !composer.sending else { return }
        composer.text = MacSharePayload.compose(draft: composer.text, shared: pending)
        self.pending = nil
    }
}

/// A drop target laid over the app's status item. SwiftUI's menu bar extra takes no drops of its own.
private final class StatusDropView: NSView {
    override init(frame: NSRect) {
        super.init(frame: frame)
        registerForDraggedTypes([.URL, .fileURL, .string])
    }
    required init?(coder: NSCoder) { nil }
    /// Clicks keep going to the status item.
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
    override func draggingEntered(_ sender: any NSDraggingInfo) -> NSDragOperation {
        MacShareInbox.enabled && MacSharePayload.read(sender.draggingPasteboard).item != nil ? .copy : []
    }
    override func performDragOperation(_ sender: any NSDraggingInfo) -> Bool {
        MacShareInbox.shared.accept(MacSharePayload.read(sender.draggingPasteboard)) == nil
    }
}

/// Lives with the status item's label: opens the quick entry for a shared item and keeps the drop target in place.
struct MacShareStatusHost: ViewModifier {
    @Environment(\.openWindow) private var openWindow

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: MacShareInbox.open)) { _ in
                openWindow(id: "quick-chat")
            }
            .task {
                MacShareInbox.shared.install()
                // The status item's window appears shortly after the label.
                for _ in 0..<20 {
                    if let host = NSApp.windows.first(where: { $0.className == "NSStatusBarWindow" })?.contentView {
                        if !host.subviews.contains(where: { $0 is StatusDropView }) {
                            let drop = StatusDropView(frame: host.bounds)
                            drop.autoresizingMask = [.width, .height]
                            host.addSubview(drop)
                        }
                        return
                    }
                    try? await Task.sleep(for: .milliseconds(500))
                }
            }
    }
}

/// Fills the quick entry with what arrived, and takes drops on the panel itself.
struct MacShareEntryHost: ViewModifier {
    let composer: NativePromptComposer?
    private var inbox: MacShareInbox { .shared }

    func body(content: Content) -> some View {
        content
            .dropDestination(for: URL.self) { urls, _ in
                inbox.accept(MacSharePayload(url: urls.first, text: nil)) == nil
            }
            .dropDestination(for: String.self) { texts, _ in
                inbox.accept(MacSharePayload(url: nil, text: texts.first)) == nil
            }
            .task(id: [inbox.pending, composer?.scope]) {
                if let composer { inbox.consume(into: composer) }
            }
    }
}
#endif
