#if os(iOS)
import AppIntents
import Foundation

/// The meeting countdown's Live Activity buttons that run without unlocking: the system performs them in the app's
/// process, where the app has set `AttentionIntentRunner.run`. The widget extension only draws them.
@MainActor
enum AttentionIntentRunner {
    /// Object id, act, `on` for mute, whether it also accepts, and the mark of the meeting it was made for. True once hz answered that it is done.
    static var run: ((String, AttentionAct, Bool?, Bool, String?) async -> Bool)?

    static func perform(_ id: String, _ act: AttentionAct, on: Bool? = nil, accept: Bool = false, meeting: String? = nil) async throws {
        guard let run, await run(id, act, on, accept, meeting) else { throw AttentionIntentError.notDone }
    }
}

enum AttentionIntentError: Error, CustomLocalizedStringResourceConvertible {
    case notDone

    var localizedStringResource: LocalizedStringResource { "Not done. Open Heinzel to try again." }
}

struct AttentionMuteIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Mute the countdown"
    static let isDiscoverable = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed
    @Parameter(title: "Countdown") var id: String
    @Parameter(title: "Muted") var on: Bool

    init() {}
    init(id: String, on: Bool) {
        self.id = id
        self.on = on
    }

    func perform() async throws -> some IntentResult {
        try await AttentionIntentRunner.perform(id, .mute, on: on)
        return .result()
    }
}

/// One act of hz's row that needs nothing more than the click: on my way, meeting ended, I'm there, accept, maybe.
struct AttentionActIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Answer the countdown"
    static let isDiscoverable = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed
    @Parameter(title: "Countdown") var id: String
    @Parameter(title: "Answer") var act: String
    @Parameter(title: "Accept too") var accept: Bool
    @Parameter(title: "Meeting") var meeting: String?

    init() {}
    init(id: String, act: AttentionAct, accept: Bool, meeting: String?) {
        self.meeting = meeting
        self.id = id
        self.act = act.rawValue
        self.accept = accept
    }

    func perform() async throws -> some IntentResult {
        guard let known = AttentionAct(rawValue: act), CountdownPresentation.inPlace.contains(known)
        else { throw AttentionIntentError.notDone }
        try await AttentionIntentRunner.perform(id, known, accept: accept, meeting: meeting)
        return .result()
    }
}
#endif
