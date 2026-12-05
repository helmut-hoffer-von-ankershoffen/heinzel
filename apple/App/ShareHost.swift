import SwiftUI
import UserNotifications
#if os(macOS)
import AppKit
#endif

/// The app's half of Send to Heinzel (ADR 0183): tells the share extension where shares go, and sends what it could
/// not deliver, once, with the same request id.
struct ShareHost: ViewModifier {
    let origin: URL?
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: ActivityWidgetData.changed)) { _ in publish() }
            .task(id: scenePhase == .active ? origin : nil) {
                #if os(macOS)
                MacShareInbox.shared.install()
                #endif
                guard scenePhase == .active else { return }
                publish()
                await ShareDrain.shared.run()
            }
    }

    private func publish() {
        guard let origin, let endpoint = Endpoint(origin.absoluteString),
              let catalog = ActivityWidgetData.currentScope(for: origin),
              ActivityWidgetData.read()?.workspaceScope == catalog else { return }
        ShareOutbox.shared?.setDestination(ShareDestination(
            origin: origin.absoluteString, workspace: WorkspaceNotifications.shared.scope(for: endpoint),
            catalog: catalog))
    }
}

@MainActor
final class ShareDrain {
    static let shared = ShareDrain()
    private var running = false

    func run() async {
        guard !running, let outbox = ShareOutbox.shared else { return }
        running = true
        defer { running = false }
        let results = await outbox.drain { entry in
            // The Mac's own service listens on a new port at each launch.
            let origin = entry.workspace == "local" ? PushNotifications.shared.localOrigin() : URL(string: entry.origin)
            guard let origin, let signer = DeviceActionSigner.ready(workspace: entry.workspace),
                  let client = DeviceActionClient(origin: origin, signer: signer) else { return .saved }
            return await client.share(entry)
        }
        for (entry, outcome) in results {
            let content = UNMutableNotificationContent()
            switch outcome {
            case .sent: content.title = "Sent to \(entry.heinzelName)"
            case .refused(let words):
                content.title = "Not sent to \(entry.heinzelName)"
                content.body = words
            case .saved: continue
            }
            try? await UNUserNotificationCenter.current().add(
                UNNotificationRequest(identifier: "share:" + entry.requestID, content: content, trigger: nil))
        }
    }
}
