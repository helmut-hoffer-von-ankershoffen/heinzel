#if os(iOS)
import ActivityKit
import CryptoKit
import Foundation

/// The app's side of Live Activities (ADR 0182). Nothing in a release build starts one yet: the feature
/// `live_activities` is dark, and hz and the local start come later.
@MainActor
enum LiveActivityController {
    /// The address behind a Join tap, read from the sealed state of the activity it names.
    static func joinURL(_ id: String) -> URL? {
        Activity<MeetingActivity>.activities.first { $0.attributes.id == id }
            .flatMap { $0.attributes.open($0.content.state)?.joinURL }
    }

    #if DEBUG
    private static let demoWorkspace = String(repeating: "0", count: 64)
    private static let demoSession = "hz-01J00000000000000000000000"

    /// `-HeinzelDemoActivity meeting|work` shows an example. `-HeinzelDemoPhase now|generic|done|waiting|end`
    /// picks another state; `-HeinzelDemoStartIn <seconds>` schedules the start (iOS 26).
    static func startDemoIfRequested(_ defaults: UserDefaults = .standard) async {
        guard let kind = defaults.string(forKey: "HeinzelDemoActivity").flatMap(LiveKind.init(rawValue:)) else { return }
        let phase = defaults.string(forKey: "HeinzelDemoPhase") ?? ""
        let delay = defaults.double(forKey: "HeinzelDemoStartIn")
        await endAll()
        guard phase != "end" else { return }
        do {
            guard let entry = LiveDisplayKeyStore.current?.loadOrCreate(workspace: demoWorkspace) else {
                NSLog("Heinzel live demo: no display key")
                return
            }
            // A generic demo is sealed with a key this device does not keep.
            let sealing = phase == "generic" ? SymmetricKey(size: .bits256) : entry.key
            let now = Date.now
            switch kind {
            case .meeting:
                let start = now.addingTimeInterval(phase == "now" ? -30 : delay + 600)
                let attributes = MeetingActivity(id: "demo-meeting", scope: entry.scope)
                let state = try LiveSeal.seal(
                    MeetingContent(title: "Design review", start: start.timeIntervalSince1970, place: "Room Linden",
                                   join: "https://meet.example.com/design"),
                    for: attributes.identity, key: sealing
                )
                try request(attributes, state: state, stale: start, delay: delay, alert: "LIVE_MEETING_ALERT")
            case .work:
                let attributes = WorkActivity(id: "demo-work", scope: entry.scope)
                let shown = WorkContent.Phase(rawValue: phase) ?? .working
                let state = try LiveSeal.seal(
                    WorkContent(name: "Ada", session: demoSession, others: 2, doing: "Reading the quarterly figures",
                                since: now.addingTimeInterval(-95).timeIntervalSince1970, phase: shown,
                                result: shown == .waiting ? "Which of the two drafts?" : "The summary is ready"),
                    for: attributes.identity, key: sealing
                )
                try request(attributes, state: state, stale: now.addingTimeInterval(3600), delay: delay,
                            alert: "LIVE_WORK_ALERT")
            }
            NSLog("Heinzel live demo: requested %@ delay=%.0f", kind.rawValue, delay)
        } catch {
            NSLog("Heinzel live demo failed: %@", String(describing: error))
        }
    }

    private static func request<Attributes: ActivityAttributes>(
        _ attributes: Attributes, state: LiveSealedState, stale: Date, delay: TimeInterval, alert: String.LocalizationValue
    ) throws where Attributes.ContentState == LiveSealedState {
        let content = ActivityContent(state: state, staleDate: stale)
        if delay > 0, #available(iOS 26.0, *) {
            _ = try Activity.request(
                attributes: attributes, content: content, pushType: nil, style: .standard,
                alertConfiguration: AlertConfiguration(title: "Heinzel", body: LocalizedStringResource(alert), sound: .default),
                start: Date.now.addingTimeInterval(delay)
            )
        } else {
            _ = try Activity.request(attributes: attributes, content: content, pushType: nil)
        }
    }

    private static func endAll() async {
        for activity in Activity<MeetingActivity>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
        for activity in Activity<WorkActivity>.activities {
            await activity.end(nil, dismissalPolicy: .immediate)
        }
    }
    #endif
}
#endif
