import CoreFoundation
import SwiftUI
import WebKit
#if DEBUG
import OSLog
#endif

struct HeinzelChatRequest: Equatable {
    let id: String
    let workspaceScope: String
    var workTicket: UUID? = nil
    let request = UUID()
}

/// A widget's chat link waits until its workspace page can open it, then opens once. Opening the app from a widget
/// often reloads or replaces the page first; the newest link wins.
struct ChatDeepLink {
    private(set) var queued: HeinzelChatRequest?
    private var opened: HeinzelChatRequest?

    /// The request to open now; nil when it was opened already or waits for `ready`.
    mutating func offer(_ request: HeinzelChatRequest, ready: Bool,
                        permits: (HeinzelChatRequest) -> Bool = { $0.workTicket == nil }) -> HeinzelChatRequest? {
        guard permits(request) else { queued = nil; return nil }
        guard opened != request else { return nil }
        guard ready else {
            queued = request
            return nil
        }
        queued = nil
        opened = request
        return request
    }

    /// The waiting request, once its page is ready.
    mutating func retry(ready: Bool,
                        permits: (HeinzelChatRequest) -> Bool = { $0.workTicket == nil }) -> HeinzelChatRequest? {
        guard let queued else { return nil }
        return offer(queued, ready: ready, permits: permits)
    }
}

/// The name is for the person. The opaque ID separates adapters and unabridged destinations.
struct PromptPictureTarget: Equatable {
    let name: String
    let id: String

    init?(_ name: String?, _ id: String?) {
        guard let name, !name.isEmpty, name.count <= 120,
              name.trimmingCharacters(in: .whitespacesAndNewlines) == name,
              let id, id.wholeMatch(of: /v1-[0-9a-f]{64}/) != nil else { return nil }
        self.name = name
        self.id = id
    }
}

struct NativePromptRequest: Codable, Equatable {
    let workspaceScope: String
    let recipientID: String
    let recipientName: String
    let text: String
    let requestID: String
    // The host's chat-scoped receipt, never the pixels. Older drafts decode with no attachment.
    var screenshotID: String? = nil

    var screenshotDestination: String? = nil
    var screenshotDestinationID: String? = nil
    var pictureTarget: PromptPictureTarget? { PromptPictureTarget(screenshotDestination, screenshotDestinationID) }

    static func validScreenshotID(_ id: String) -> Bool {
        id.wholeMatch(of: /f-[abcdefghjkmnpqrstvwxyz23456789]{6}/) != nil
    }

    @MainActor
    func confirmsScreenshot(using lookup: (@MainActor (String, String) async -> PromptPictureTarget?)?) async -> Bool {
        guard screenshotID != nil else { return true }
        guard let expected = pictureTarget else { return false }
        return await lookup?(workspaceScope, recipientID) == expected
    }

    var isValid: Bool {
        workspaceScope.wholeMatch(of: /[a-f0-9]{64}/) != nil && NativeRoute.isSessionID(recipientID) &&
        UUID(uuidString: requestID) != nil && (screenshotID.map(Self.validScreenshotID) ?? true) &&
        (screenshotID != nil || !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) &&
        text.unicodeScalars.count <= 32_000
    }
}

enum NativePromptOutcome: Equatable {
    case accepted
    /// hz has the message and still works on the answer, longer than the app waits for it.
    case working
    case unavailable
    case destinationUnconfirmed
    case signIn
    case unconfirmed
    case rejected
}

/// A widget tap fixes both values before the app starts looking up the current workspace.
struct WidgetPromptTarget: Equatable {
    let scope: String
    let id: String
}

/// Draft text stays in the app's private container, never in widget storage or a URL.
@MainActor @Observable
final class NativePromptComposer {
    let widgetTarget: WidgetPromptTarget?
    @ObservationIgnored fileprivate weak var workspaceComposer: NativePromptComposer?
    var recipientID = "" {
        didSet {
            if oldValue != recipientID {
                screenshotTarget = nil
                if screenshotData != nil, pending == nil, !sending {
                    screenshotData = nil
                    message = "Screenshot removed because the recipient changed."
                }
            }
        }
    }
    var text = ""
    private(set) var screenshotData: Data?
    private var screenshotTarget: PromptPictureTarget?
    var screenshotDestination: String? { screenshotTarget?.name }
    @ObservationIgnored var pictureSupport: (@MainActor (String, String) async -> PromptPictureTarget?)?
    @ObservationIgnored var onDelivery: (@MainActor (String, String) -> Void)?
    @ObservationIgnored var uploadScreenshot: (@MainActor (String, String, Data, PromptPictureTarget) async -> String?)?

    @discardableResult
    func checkScreenshots() async -> Bool {
        let chat = recipientID
        guard let scope, !chat.isEmpty, catalogAvailable, roster.contains(where: { $0.id == chat && $0.state != "retired" }),
              pending == nil, !sending else { return false }
        let target = await pictureSupport?(scope, chat)
        guard self.scope == scope, recipientID == chat, !Task.isCancelled, !sending, pending == nil else { return false }
        if screenshotData != nil { return target != nil && screenshotTarget == target }
        screenshotTarget = target
        return target != nil
    }

    @discardableResult
    func attachScreenshot(_ png: Data) -> Bool {
        guard !sending, pending == nil, !accepted, scope != nil, catalogAvailable, screenshotDestination != nil,
              png.count <= 20 * 1024 * 1024, png.count > 8,
              png.starts(with: [137, 80, 78, 71, 13, 10, 26, 10]) else { return false }
        screenshotData = png
        message = nil
        return true
    }

    func removeScreenshot() {
        guard !sending, pending == nil else { return }
        screenshotData = nil
        message = nil
    }
    /// The Heinzel a link named is not here any more: the person says who gets the message, not a guess.
    private(set) var mustChoose = false
    var roster: [WidgetHeinzel] = []
    var search = ""
    var page = 0
    private(set) var pageCount = 0
    private(set) var scope: String?
    private(set) var catalogAvailable = false
    private(set) var pending: NativePromptRequest?
    private(set) var sending = false
    private(set) var accepted = false
    /// The send is done, and its answer is still being worked on.
    private(set) var working = false
    /// The host wrote this request to the Heinzel's inbox; its reply may still be running.
    private(set) var delivered = false
    private(set) var message: String?
    @ObservationIgnored weak var navigation: Navigation?
    @ObservationIgnored private var sendTask: Task<Void, Never>?
    @ObservationIgnored private var sends = 0

    @ObservationIgnored private let storageRoot: URL?
    typealias StagedDelivery = @MainActor (NativePromptRequest, @escaping @MainActor () -> Void) async -> NativePromptOutcome
    @ObservationIgnored private let deliver: StagedDelivery?

    init(storageRoot: URL? = nil, widgetTarget: WidgetPromptTarget? = nil,
         deliver: (@MainActor (NativePromptRequest) async -> NativePromptOutcome)? = nil) {
        self.widgetTarget = widgetTarget
        self.storageRoot = storageRoot
        if let deliver {
            self.deliver = { request, _ in await deliver(request) }
        } else {
            self.deliver = nil
        }
    }

    /// A transport that also reports when the host accepted the request into the inbox, before the reply.
    init(storageRoot: URL? = nil, stagedDelivery: @escaping StagedDelivery) {
        self.storageRoot = storageRoot
        self.widgetTarget = nil
        self.deliver = stagedDelivery
    }

    var canSend: Bool {
        if let target = widgetTarget {
            guard scope == target.scope, recipientID == target.id, roster.contains(where: { $0.id == target.id && $0.state != "retired" }),
                  pending.map({ $0.recipientID == target.id && $0.workspaceScope == target.scope }) ?? true else { return false }
        }
        return scope != nil && catalogAvailable && !sending && !accepted &&
        (pending != nil || roster.contains { $0.id == recipientID && $0.state != "retired" }) &&
        (pending?.screenshotID != nil || screenshotData != nil || !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) &&
        text.unicodeScalars.count <= 32_000
    }

    func prepare(scope newScope: String?, roster: [WidgetHeinzel]) {
        guard !sending else { return }
        self.roster = roster
        guard scope != newScope else { return }
        scope = newScope
        screenshotData = nil
        screenshotTarget = nil
        pending = nil
        recipientID = widgetTarget?.id ?? ""
        mustChoose = false
        text = ""
        message = nil
        accepted = false
        working = false
        delivered = false
        guard let newScope else { return }
        do {
            let directory = try draftDirectory(scope: newScope)
            let files = try FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)
            guard let url = files.filter({ $0.pathExtension == "json" })
                .sorted(by: { $0.lastPathComponent < $1.lastPathComponent }).first else { return }
            let saved = try JSONDecoder().decode(NativePromptRequest.self, from: Data(contentsOf: url))
            guard saved.isValid, saved.workspaceScope == newScope, widgetTarget.map({ $0.id == saved.recipientID }) ?? true,
                  url.deletingPathExtension().lastPathComponent == saved.requestID else { throw CocoaError(.fileReadCorruptFile) }
            pending = saved
            recipientID = saved.recipientID
            screenshotTarget = saved.pictureTarget
            text = saved.text
            message = "Delivery wasn’t confirmed. Retry this saved prompt safely, or check the chat."
        } catch CocoaError.fileReadNoSuchFile {
            // A new recipient has no retry directory until somebody actually presses Send.
            return
        } catch {
            message = "The saved prompt could not be read. Open the chat to check its delivery before writing another."
            // Keep a corrupt pending file from being silently replaced by a new request.
            scope = nil
        }
    }

    func prepareCatalog(scope newScope: String?, snapshot: ActivityWidgetData?) {
        guard !sending else { return }
        if let target = widgetTarget, target.scope != newScope {
            catalogAvailable = false
            roster = []
            return
        }
        if scope != newScope {
            catalogAvailable = false
            prepare(scope: newScope, roster: [])
        }
        guard let newScope, scope == newScope, let snapshot, snapshot.workspaceScope == newScope,
              let generation = snapshot.generation else {
            if widgetTarget != nil { roster = [] }
            catalogAvailable = false
            return
        }
        if let target = widgetTarget {
            let item = ActivityWidgetData.find(scope: newScope, generation: generation, id: target.id)?.widgetHeinzel
            roster = item.flatMap { $0.state == "retired" ? nil : [$0] } ?? []
            catalogAvailable = true
            return
        }
        var entries = ActivityWidgetData.search(scope: newScope, generation: generation, query: search, offset: page * 50)
        pageCount = entries.count
        if !recipientID.isEmpty, !entries.contains(where: { $0.id == recipientID }),
           let selected = ActivityWidgetData.find(scope: newScope, generation: generation, id: recipientID) { entries.append(selected) }
        let items = entries.map { entry in
            snapshot.roster.first(where: { $0.id == entry.id }) ?? entry.widgetHeinzel
        }
        prepare(scope: newScope, roster: items)
        catalogAvailable = true
    }

    /// A generic widget opens the same draft as Quick Chat. Only a fresh message takes a default recipient.
    func openGenericWrite(lastCorrespondent: String?) {
        if accepted || delivered { handOver() }
        addressIfOpen(lastCorrespondent)
    }

    /// The person chose a recipient explicitly, or a stale selection needs a new choice.
    func address(_ id: String?) {
        if accepted || delivered { handOver() }
        guard pending == nil, !sending else { return }
        recipientID = id ?? ""
        mustChoose = id == nil
    }

    /// The Heinzel written to last, until the person or a link names one.
    func addressIfOpen(_ id: String?) {
        guard recipientID.isEmpty, text.isEmpty, screenshotData == nil, !mustChoose,
              pending == nil, !sending, let id else { return }
        recipientID = id
    }

    func startSend() {
        guard sendTask == nil, canSend else { return }
        sends += 1
        let number = sends
        // The composer outlives the sheet, so closing it does not cancel an accepted turn.
        sendTask = Task { [self] in
            await send()
            if number == sends { sendTask = nil }
        }
    }

    /// The message is in the Heinzel's inbox and its chat shows the answer: the next one can be written at once. The
    /// task that waits for the answer runs on, and what it reports is of no use here any more.
    func handOver() {
        guard accepted || delivered, accepted || removePendingFile() else { return }
        sends += 1
        sendTask = nil
        sending = false
        clear()
    }

    private func send() async {
        guard !sending, !accepted else { return }
        guard canSend, let scope else { return }
        var request = pending ?? NativePromptRequest(
            workspaceScope: scope, recipientID: recipientID,
            recipientName: roster.first { $0.id == recipientID }?.name ?? "Heinzel",
            text: text, requestID: UUID().uuidString
        )
        if pending == nil, let png = screenshotData {
            // A retry reuses the saved receipt and request ID. Never downgrade a failed upload to a text-only send.
            sending = true
            guard let target = screenshotTarget, let checked = await pictureSupport?(scope, request.recipientID),
                  target == checked, self.scope == scope, recipientID == request.recipientID else {
                sending = false
                message = "Can’t confirm the original destination. Retry, or remove the screenshot before sending."
                return
            }
            let receipt = await uploadScreenshot?(scope, request.recipientID, png, target)
            sending = false
            guard let receipt, NativePromptRequest.validScreenshotID(receipt),
                  self.scope == scope, recipientID == request.recipientID, text == request.text else {
                message = "The workspace didn’t confirm the screenshot. No chat message was sent. Retry or remove it."
                return
            }
            request.screenshotID = receipt
            request.screenshotDestination = target.name
            request.screenshotDestinationID = target.id
        }
        guard request.isValid else { return }
        // Retain the identity even if an atomic write succeeds but a later file operation fails.
        pending = request
        do {
            let url = try draftDirectory(scope: scope, create: true).appendingPathComponent(request.requestID + ".json")
            let data = try JSONEncoder().encode(request)
            #if os(iOS)
            try data.write(to: url, options: [.atomic, .completeFileProtection])
            #else
            try data.write(to: url, options: .atomic)
            #endif
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
        } catch {
            message = request.screenshotID == nil
                ? "Your prompt couldn’t be saved safely. Nothing was sent. Try again."
                : "The workspace received the screenshot, but the message wasn’t sent. Retry to finish sending."
            return
        }
        sending = true
        delivered = false
        message = nil
        let inbox: @MainActor () -> Void = { [weak self] in
            guard let self, self.pending == request, self.sending else { return }
            self.delivered = true
            let onDelivery = self.onDelivery ?? self.workspaceComposer?.onDelivery
            onDelivery?(request.workspaceScope, request.recipientID)
        }
        let outcome: NativePromptOutcome
        if let deliver {
            outcome = await request.confirmsScreenshot(using: pictureSupport) ? await deliver(request, inbox) : .destinationUnconfirmed
        } else { outcome = await sendOnceReady(request, onDelivered: inbox) }
        // A delayed transport result must only finish the request it started.
        guard self.scope == request.workspaceScope, pending == request else { return }
        sending = false
        switch outcome {
        case .accepted, .working:
            accepted = true
            screenshotData = nil
            working = outcome == .working
            text = ""
            message = working ? "Sent. The Heinzel is still working on it. Open the chat to follow it."
                : "Response received. Open the chat to read it."
            if let directory = try? draftDirectory(scope: scope) {
                try? FileManager.default.removeItem(at: directory.appendingPathComponent(request.requestID + ".json"))
            }
        case .destinationUnconfirmed:
            message = "Can’t confirm the original screenshot destination. The prompt is saved. Check the chat or retry."
        case .unavailable:
            message = "The workspace isn’t ready. Open it, then retry this saved prompt."
        case .signIn:
            message = "Sign in to the workspace, then retry this saved prompt."
        case .unconfirmed:
            message = delivered
                ? "Sent. The reply wasn’t confirmed here. Open the chat to read it."
                : "The response wasn’t confirmed. Retry this saved prompt or open the chat to check its status."
        case .rejected:
            if removePendingFile() {
                reloadPending()
                message = "The host rejected this prompt. Check the recipient and text, then send again."
            }
        }
    }

    /// From a widget the person has often written before the page is up. `unavailable` means that nothing left the app.
    private func sendOnceReady(_ request: NativePromptRequest,
                               onDelivered: @escaping @MainActor () -> Void) async -> NativePromptOutcome {
        for _ in 0..<40 {
            if let navigation = workspaceComposer?.navigation ?? navigation {
                let outcome = await navigation.sendPrompt(request, onDelivered: onDelivered)
                if outcome != .unavailable { return outcome }
            }
            do { try await Task.sleep(for: .milliseconds(500)) } catch { break }
        }
        return .unavailable
    }

    func discardPending() {
        guard !sending, removePendingFile() else { return }
        reloadPending()
    }

    private func reloadPending() {
        let previousScope = scope
        scope = nil
        prepare(scope: previousScope, roster: roster)
    }

    @discardableResult
    private func removePendingFile() -> Bool {
        guard let pending else { return true }
        do {
            let url = try draftDirectory(scope: pending.workspaceScope).appendingPathComponent(pending.requestID + ".json")
            if FileManager.default.fileExists(atPath: url.path) { try FileManager.default.removeItem(at: url) }
            return true
        } catch {
            message = "The saved prompt couldn’t be removed. It is still available to retry."
            return false
        }
    }

    func newPrompt() {
        guard accepted || delivered, !sending else { return }
        // A delivered request is in the Heinzel's inbox; the chat recovers its reply, so no retry copy is kept.
        if !accepted, !removePendingFile() { return }
        clear()
    }

    private func clear() {
        let previousScope = scope
        scope = nil
        accepted = false
        working = false
        delivered = false
        pending = nil
        text = ""
        message = nil
        prepare(scope: previousScope, roster: roster)
    }

    private func draftDirectory(scope: String, create: Bool = false) throws -> URL {
        guard scope.wholeMatch(of: /[a-f0-9]{64}/) != nil else { throw CocoaError(.fileWriteInvalidFileName) }
        var directory = try (storageRoot ?? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                    appropriateFor: nil, create: create))
            .appendingPathComponent("HeinzelPromptDrafts", isDirectory: true)
            .appendingPathComponent(scope, isDirectory: true)
        if let target = widgetTarget {
            guard target.scope == scope, NativeRoute.isSessionID(target.id) else { throw CocoaError(.fileWriteInvalidFileName) }
            directory.appendPathComponent(target.id, isDirectory: true)
        }
        guard create else { return directory }
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                               attributes: [.posixPermissions: 0o700])
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try directory.setResourceValues(values)
        return directory
    }
}

/// Both surfaces share one composer per workspace for the app lifetime.
@MainActor
final class NativePromptDrafts {
    static let shared = NativePromptDrafts()
    private let makeComposer: (WidgetPromptTarget?) -> NativePromptComposer

    init(makeComposer: @escaping (WidgetPromptTarget?) -> NativePromptComposer = { NativePromptComposer(widgetTarget: $0) }) {
        self.makeComposer = makeComposer
    }
    private var drafts: [String: NativePromptComposer] = [:]

    func composer(for scope: String) -> NativePromptComposer {
        if let draft = drafts[scope] { return draft }
        let draft = makeComposer(nil)
        drafts[scope] = draft
        return draft
    }

    func composer(for target: WidgetPromptTarget) -> NativePromptComposer {
        let key = target.scope + "/" + target.id
        if let draft = drafts[key] { return draft }
        let draft = makeComposer(target)
        draft.workspaceComposer = composer(for: target.scope)
        drafts[key] = draft
        return draft
    }

    /// Whether a restart would lose a text nobody sent yet, or interrupt one on its way. A prompt that waits for its
    /// confirmation is kept on disk.
    var unsent: Bool {
        drafts.values.contains { draft in
            draft.sending || draft.pending == nil &&
                (draft.screenshotData != nil || !draft.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
    }
}
