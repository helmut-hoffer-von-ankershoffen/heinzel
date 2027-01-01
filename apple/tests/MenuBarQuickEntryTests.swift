// Standalone collaborators: compile this file with App/NativePrompt.swift and App/MenuBarQuickEntryModel.swift only.
// Run with a fresh private directory as the only argument; it never reads shared defaults or contacts a host.
#if os(macOS)
import Foundation

struct WidgetHeinzel: Identifiable, Equatable {
    let id: String
    let name: String
    var state = "active"
    var lastApproved: Double?
    var widgetHeinzel: Self { self }
}
struct ActivityWidgetData {
    let workspaceScope: String
    let generation: String? = "fixture"
    nonisolated(unsafe) static var roster = [WidgetHeinzel(id: "example", name: "Example")]
    var roster: [WidgetHeinzel] { Self.roster }
    static func search(scope: String, generation: String, query: String, offset: Int) -> [WidgetHeinzel] { roster }
    static func find(scope: String, generation: String, id: String) -> WidgetHeinzel? { nil }
}
enum NativeRoute {
    static func isSessionID(_ id: String) -> Bool { !id.isEmpty && id.allSatisfy { $0.isLetter || $0 == "-" } }
}
@MainActor final class Navigation {
    func sendPrompt(_ request: NativePromptRequest, onDelivered: (@MainActor () -> Void)?) async -> NativePromptOutcome {
        preconditionFailure("The probe must use its injected transport")
    }
}

/// Holds each send open so the probe can report inbox acceptance and the reply separately.
@MainActor final class StagedTransport {
    var requests: [NativePromptRequest] = []
    var inbox: [@MainActor () -> Void] = []
    var replies: [CheckedContinuation<NativePromptOutcome, Never>] = []
    func send(_ request: NativePromptRequest, delivered: @escaping @MainActor () -> Void) async -> NativePromptOutcome {
        requests.append(request)
        inbox.append(delivered)
        return await withCheckedContinuation { replies.append($0) }
    }
    func finish(_ index: Int, _ outcome: NativePromptOutcome) { replies[index].resume(returning: outcome) }
}

@main struct MenuBarQuickEntryTests {
    @MainActor static func until(_ condition: () -> Bool) async {
        for _ in 0..<10000 {
            if condition() { return }
            await Task.yield()
        }
        preconditionFailure("Expected composer transition did not occur")
    }

    @MainActor static func state(_ composer: NativePromptComposer) -> QuickEntryState {
        .of(sending: composer.sending, delivered: composer.delivered, accepted: composer.accepted,
            working: composer.working, message: composer.message)
    }

    @MainActor static func main() async throws {
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        precondition(!FileManager.default.fileExists(atPath: root.path), "Use a fresh private directory")
        let suite = "MenuBarQuickEntryTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

        // Target default: the remembered Heinzel, else the most recently approved, else the first listed.
        let ada = WidgetHeinzel(id: "ada", name: "Ada", lastApproved: 100)
        let bo = WidgetHeinzel(id: "bo", name: "Bo", lastApproved: 300)
        let cy = WidgetHeinzel(id: "cy", name: "Cy", state: "retired", lastApproved: 900)
        let dee = WidgetHeinzel(id: "dee", name: "Dee")
        precondition(QuickEntryTarget.defaultRecipient(roster: [ada, bo, cy], remembered: "ada") == "ada")
        precondition(QuickEntryTarget.defaultRecipient(roster: [ada, bo, cy], remembered: nil) == "bo")
        precondition(QuickEntryTarget.defaultRecipient(roster: [ada, bo, cy], remembered: "cy") == "bo",
                     "A retired Heinzel is never the default")
        precondition(QuickEntryTarget.defaultRecipient(roster: [ada, bo], remembered: "gone") == "bo",
                     "A remembered Heinzel that is no longer listed falls back")
        precondition(QuickEntryTarget.defaultRecipient(
            roster: [WidgetHeinzel(id: "a", name: "A", lastApproved: 5), WidgetHeinzel(id: "b", name: "B", lastApproved: 5)],
            remembered: nil) == "a", "Ties keep roster order")
        precondition(QuickEntryTarget.defaultRecipient(roster: [dee, ada.withoutApproval], remembered: nil) == "dee")
        precondition(QuickEntryTarget.defaultRecipient(roster: [cy], remembered: nil) == nil)
        precondition(QuickEntryTarget.defaultRecipient(roster: [], remembered: "ada") == nil)
        print("PASS target-default-remembered-approved-first-retired")

        let scopeA = String(repeating: "a", count: 64), scopeB = String(repeating: "b", count: 64)
        let recents = QuickEntryRecents(defaults: defaults)
        recents.remember("bo", scope: scopeA)
        recents.remember("ada", scope: scopeB)
        recents.remember("dee", scope: "not-a-scope")
        precondition(recents.recent(scope: scopeA) == "bo" && recents.recent(scope: scopeB) == "ada")
        precondition(recents.recent(scope: "not-a-scope") == nil)
        precondition(QuickEntryRecents(defaults: defaults).recent(scope: scopeA) == "bo", "Recents persist")
        let legacy = String(repeating: "c", count: 64)
        var stored = defaults.dictionary(forKey: "quickEntryRecentHeinzels")!
        stored[legacy] = "ada"
        defaults.set(stored, forKey: "quickEntryRecentHeinzels")
        precondition(recents.ids(scope: legacy) == ["ada"])
        for id in ["bo", "cy", "dee", "elm", "fox", "bo", "../invalid"] { recents.remember(id, scope: legacy) }
        precondition(recents.ids(scope: legacy) == ["bo", "fox", "elm", "dee", "cy"])
        precondition(recents.recipients(scope: legacy, roster: [dee, cy, ada, bo]).map(\.id) == ["bo", "dee"])
        precondition(recents.ids(scope: scopeB) == ["ada"])
        print("PASS recents-per-workspace-persisted")

        // Send path: inbox acceptance is "Sent" while the reply still runs; the reply then confirms it.
        ActivityWidgetData.roster = [ada, bo]
        let transport = StagedTransport()
        let composer = NativePromptComposer(storageRoot: root, stagedDelivery: transport.send)
        composer.prepareCatalog(scope: scopeA, snapshot: ActivityWidgetData(workspaceScope: scopeA))
        composer.recipientID = QuickEntryTarget.defaultRecipient(roster: composer.roster,
                                                                remembered: recents.recent(scope: scopeA)) ?? ""
        precondition(composer.recipientID == "bo")
        precondition(!composer.canSend, "Empty text cannot be sent")
        composer.text = "Summarise today"
        precondition(state(composer) == .composing && composer.canSend)
        composer.startSend()
        await until { transport.requests.count == 1 }
        let first = transport.requests[0]
        precondition(first.recipientID == "bo" && first.text == "Summarise today" && first.workspaceScope == scopeA)
        precondition(state(composer) == .sending && !composer.canSend)
        let drafts = root.appendingPathComponent("HeinzelPromptDrafts").appendingPathComponent(scopeA)
        let saved = drafts.appendingPathComponent(first.requestID + ".json")
        precondition(FileManager.default.fileExists(atPath: saved.path), "A retry copy exists before delivery")
        transport.inbox[0]()
        precondition(state(composer) == .sent && composer.sending, "Inbox acceptance shows Sent before the reply")
        transport.finish(0, .accepted)
        await until { !composer.sending }
        precondition(state(composer) == .replied && composer.text.isEmpty)
        precondition(!FileManager.default.fileExists(atPath: saved.path), "A confirmed send drops its retry copy")
        precondition(composer.pending?.requestID == first.requestID, "Open chat still knows the recipient")
        composer.newPrompt()
        precondition(state(composer) == .composing && composer.pending == nil && !composer.delivered)
        print("PASS send-sent-then-replied-open-chat-new")

        // Delivered but the reply was not confirmed: still Sent, and a new message needs no retry copy.
        composer.recipientID = "ada"
        composer.text = "Second"
        composer.startSend()
        await until { transport.requests.count == 2 }
        transport.inbox[1]()
        transport.finish(1, .unconfirmed)
        await until { !composer.sending }
        precondition(state(composer) == .sent && composer.message?.hasPrefix("Sent.") == true)
        let second = drafts.appendingPathComponent(transport.requests[1].requestID + ".json")
        composer.newPrompt()
        precondition(composer.pending == nil && !FileManager.default.fileExists(atPath: second.path))
        print("PASS delivered-unconfirmed-stays-sent")

        // Not delivered: failed with the reason, retry keeps the same request identity.
        composer.recipientID = "ada"
        composer.text = "Third"
        composer.startSend()
        await until { transport.requests.count == 3 }
        transport.finish(2, .signIn)
        await until { !composer.sending }
        guard case .failed(let reason) = state(composer) else { preconditionFailure("Sign-in must fail visibly") }
        precondition(reason.contains("Sign in") && composer.pending != nil && !composer.delivered)
        composer.startSend()
        await until { transport.requests.count == 4 }
        precondition(transport.requests[3].requestID == transport.requests[2].requestID, "Retry is idempotent")
        // A late inbox callback from an earlier request must not mark this one sent.
        transport.inbox[0]()
        precondition(!composer.delivered)
        transport.finish(3, .rejected)
        await until { !composer.sending }
        guard case .failed = state(composer) else { preconditionFailure("Rejected must fail visibly") }
        precondition(composer.pending == nil)
        print("PASS failed-sign-in-retry-rejected-stale-inbox")

        // A long answer: the send is done, there is nothing to retry, and the chat shows how far it is.
        composer.recipientID = "ada"
        composer.text = "A long one"
        composer.startSend()
        await until { transport.requests.count == 5 }
        transport.inbox[4]()
        transport.finish(4, .working)
        await until { !composer.sending }
        precondition(state(composer) == .working && composer.accepted && composer.text.isEmpty)
        precondition(state(composer).announcement == "Sent. The Heinzel is still working on it.")
        let long = drafts.appendingPathComponent(transport.requests[4].requestID + ".json")
        precondition(!FileManager.default.fileExists(atPath: long.path), "What hz works on needs no retry copy")
        composer.newPrompt()
        precondition(state(composer) == .composing && !composer.working)
        print("PASS long-answer-still-working")

        precondition(QuickEntryKey.action(shift: false, option: false, command: false, control: false) == .send)
        precondition(QuickEntryKey.action(shift: true, option: false, command: false, control: false) == .newline)
        precondition(QuickEntryKey.action(shift: false, option: true, command: false, control: false) == .ignore)
        precondition(QuickEntryKey.action(shift: true, option: false, command: true, control: false) == .ignore)
        print("PASS return-sends-shift-return-newline")

        precondition(MacDockPresence.policy(statusItemShown: true, workspaceWindowVisible: false) == .accessory)
        precondition(MacDockPresence.policy(statusItemShown: true, workspaceWindowVisible: true) == .regular)
        precondition(MacDockPresence.policy(statusItemShown: false, workspaceWindowVisible: false) == .regular,
                     "Without the menu bar item the Dock icon is the only way back")
        print("PASS dock-presence")
    }
}

extension WidgetHeinzel {
    var withoutApproval: Self { WidgetHeinzel(id: id, name: name, state: state, lastApproved: nil) }
}
#endif
