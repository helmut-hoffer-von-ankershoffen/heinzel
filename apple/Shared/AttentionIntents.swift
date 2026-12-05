#if os(iOS)
import AppIntents
import Foundation

/// The meeting countdown's Live Activity buttons that run without unlocking: the system performs them in the app's
/// process, where the app has set `AttentionIntentRunner.run`. The widget extension only draws them.
@MainActor
enum AttentionIntentRunner {
    /// Object id, act, and `on` for mute. True once hz answered that it is done.
    static var run: ((String, AttentionAct, Bool?) async -> Bool)?

    static func perform(_ id: String, _ act: AttentionAct, on: Bool? = nil) async throws {
        guard let run, await run(id, act, on) else { throw AttentionIntentError.notDone }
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

struct AttentionGoNextIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Go to next"
    static let isDiscoverable = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed
    @Parameter(title: "Countdown") var id: String

    init() {}
    init(id: String) { self.id = id }

    func perform() async throws -> some IntentResult {
        try await AttentionIntentRunner.perform(id, .gonext)
        return .result()
    }
}

struct AttentionEndedIntent: LiveActivityIntent {
    static let title: LocalizedStringResource = "Meeting ended"
    static let isDiscoverable = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .alwaysAllowed
    @Parameter(title: "Countdown") var id: String

    init() {}
    init(id: String) { self.id = id }

    func perform() async throws -> some IntentResult {
        try await AttentionIntentRunner.perform(id, .ended)
        return .result()
    }
}
#endif
