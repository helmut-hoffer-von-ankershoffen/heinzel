import Foundation
import Observation

struct WidgetHeinzel { let id: String; let name: String; var state = "active" }
struct CatalogEntry {
    let id: String
    var widgetHeinzel: WidgetHeinzel { WidgetHeinzel(id: id, name: id) }
}
struct ActivityWidgetData {
    let workspaceScope: String?
    let generation: String?
    let roster: [WidgetHeinzel]
    static func search(scope: String, generation: String, query: String, offset: Int) -> [CatalogEntry] {
        [CatalogEntry(id: "heinzel")]
    }
    static func find(scope: String, generation: String, id: String) -> CatalogEntry? {
        generation == "gone" ? nil : CatalogEntry(id: id)
    }
}
enum NativeRoute {
    static func isSessionID(_ value: String) -> Bool { !value.isEmpty }
}
@MainActor final class Navigation {
    var calls: [NativePromptRequest] = []
    var continuation: CheckedContinuation<NativePromptOutcome, Never>?
    var wasCancelled = false
    var delivered: (@MainActor () -> Void)?
    func sendPrompt(_ request: NativePromptRequest,
                    onDelivered: (@MainActor () -> Void)? = nil) async -> NativePromptOutcome {
        calls.append(request)
        delivered = onDelivered
        let outcome: NativePromptOutcome = await withCheckedContinuation { continuation = $0 }
        wasCancelled = Task.isCancelled
        return outcome
    }
}

@main struct Probe {
    @MainActor static func main() async throws {
        let scope = String(repeating: "a", count: 64)
        let roster = [WidgetHeinzel(id: "heinzel", name: "Heinzel")]
        var link = ChatDeepLink()
        let first = HeinzelChatRequest(id: "hz-first", workspaceScope: scope)
        precondition(link.offer(first, ready: false) == nil && link.queued == first)
        precondition(link.retry(ready: false) == nil && link.queued == first)
        precondition(link.retry(ready: true) == first && link.queued == nil)
        precondition(link.offer(first, ready: true) == nil && link.retry(ready: true) == nil)
        let later = HeinzelChatRequest(id: "hz-later", workspaceScope: scope)
        precondition(link.offer(HeinzelChatRequest(id: "hz-stale", workspaceScope: scope), ready: false) == nil)
        precondition(link.offer(later, ready: false) == nil && link.queued == later)
        precondition(link.retry(ready: true) == later && link.queued == nil)
        print("PASS: a widget chat link waits for its workspace page and opens once")
        let work = HeinzelChatRequest(id: "hz-first", workspaceScope: scope, workTicket: UUID())
        var activeTicket = work.workTicket
        let permits: (HeinzelChatRequest) -> Bool = { request in
            request.workTicket == activeTicket && request.id == "hz-first" && request.workspaceScope == scope
        }
        precondition(link.offer(work, ready: false, permits: permits) == nil && link.queued == work)
        activeTicket = nil // The card expired before the page became ready.
        precondition(link.retry(ready: true, permits: permits) == nil && link.queued == nil)
        let navigation = Navigation()
        let root = URL(fileURLWithPath: ProcessInfo.processInfo.environment["PROMPT_TEST_ROOT"]!)
        let drafts = NativePromptDrafts { NativePromptComposer(storageRoot: root, widgetTarget: $0) }
        let composer = drafts.composer(for: scope)
        precondition(composer === drafts.composer(for: scope))
        precondition(composer !== drafts.composer(for: String(repeating: "b", count: 64)))
        composer.navigation = navigation
        let snapshot = ActivityWidgetData(workspaceScope: scope, generation: "g1", roster: roster)
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(composer.roster.first?.id == "heinzel" && composer.pageCount == 1)
        precondition(!drafts.unsent)
        composer.openGenericWrite(lastCorrespondent: "heinzel")
        precondition(composer.recipientID == "heinzel")
        // A widget can reopen a Quick Chat draft, but must never transfer it or its attachment.
        composer.pictureSupport = { _, _ in PromptPictureTarget("Local", "v1-" + String(repeating: "a", count: 64)) }
        let supportsPicture = await composer.checkScreenshots()
        precondition(supportsPicture)
        let picture = Data([137, 80, 78, 71, 13, 10, 26, 10, 0])
        precondition(composer.attachScreenshot(picture))
        composer.openGenericWrite(lastCorrespondent: "another")
        precondition(composer.recipientID == "heinzel" && composer.screenshotData == picture)
        composer.removeScreenshot()
        composer.pictureSupport = nil
        composer.text = "Hello"
        precondition(composer.canSend)
        precondition(drafts.unsent, "A restart of the app would lose this text, also with Quick Chat closed")
        composer.prepareCatalog(scope: scope, snapshot: nil)
        precondition(composer.scope == scope && composer.text == "Hello" && composer.recipientID == "heinzel" && !composer.canSend)
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(composer.text == "Hello" && composer.recipientID == "heinzel" && composer.canSend)
        let otherScope = String(repeating: "b", count: 64)
        composer.prepareCatalog(scope: scope, snapshot: ActivityWidgetData(workspaceScope: otherScope, generation: "g2", roster: []))
        precondition(composer.text == "Hello" && composer.recipientID == "heinzel" && !composer.canSend)
        composer.prepareCatalog(scope: otherScope, snapshot: nil)
        precondition(composer.scope == otherScope && composer.text.isEmpty && composer.recipientID.isEmpty && !composer.canSend)
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        composer.recipientID = "heinzel"
        composer.text = "Hello"
        composer.openGenericWrite(lastCorrespondent: "another")
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        composer.addressIfOpen("another")
        precondition(composer.recipientID == "heinzel" && composer.text == "Hello" && composer.canSend)
        // The presenting task may be cancelled when its sheet disappears.
        let presentingTask = Task { @MainActor in
            composer.startSend()
            while !Task.isCancelled { await Task.yield() }
        }
        while navigation.continuation == nil { await Task.yield() }
        presentingTask.cancel()
        await presentingTask.value
        precondition(composer.sending && !composer.canSend && composer.pending != nil && drafts.unsent)
        let request = composer.pending!
        precondition(request.recipientID == "heinzel" && request.text == "Hello")
        composer.startSend()
        composer.discardPending()
        precondition(navigation.calls == [request] && composer.pending == request)
        // Closing and reopening a sheet does not own the task; a fresh composer also finds the saved identity.
        precondition(drafts.composer(for: scope) === composer)
        let reopened = NativePromptComposer(storageRoot: root)
        reopened.prepare(scope: scope, roster: roster)
        precondition(reopened.pending == request && reopened.text == "Hello")
        composer.prepare(scope: String(repeating: "b", count: 64), roster: roster)
        precondition(composer.pending == request && composer.scope == scope)
        navigation.continuation!.resume(returning: .unconfirmed)
        while composer.sending { await Task.yield() }
        precondition(!navigation.wasCancelled)
        precondition(composer.pending == request && composer.canSend)
        composer.prepareCatalog(scope: scope, snapshot: nil)
        precondition(composer.pending == request && !composer.canSend)
        composer.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(composer.pending == request && composer.canSend)
        composer.startSend()
        while navigation.calls.count < 2 { await Task.yield() }
        precondition(navigation.calls == [request, request])
        navigation.continuation!.resume(returning: .accepted)
        while composer.sending { await Task.yield() }
        precondition(composer.accepted && composer.pending == request)
        precondition(!navigation.wasCancelled && !composer.canSend && composer.text.isEmpty)
        let recovered = NativePromptComposer(storageRoot: root)
        recovered.prepare(scope: scope, roster: roster)
        precondition(recovered.pending == nil)
        // A widget names the Heinzel; the sheet opens again on a new message, not on the last one's receipt.
        composer.openGenericWrite(lastCorrespondent: "heinzel")
        precondition(!composer.accepted && composer.pending == nil && composer.recipientID == "heinzel" && composer.text.isEmpty)
        composer.text = "Half a sentence"
        composer.addressIfOpen("other")
        precondition(composer.recipientID == "heinzel" && composer.text == "Half a sentence")
        // The Heinzel a card still shows is gone: nobody is guessed.
        composer.address(nil)
        composer.addressIfOpen("heinzel")
        precondition(composer.mustChoose && composer.recipientID.isEmpty && !composer.canSend && composer.text == "Half a sentence")
        composer.recipientID = "heinzel"
        precondition(composer.canSend)
        // Written before the page is up: nothing left the app, so it goes once the page can take it, under one identity.
        composer.navigation = nil
        composer.startSend()
        while !composer.sending { await Task.yield() }
        let early = composer.pending!
        composer.navigation = navigation
        navigation.continuation = nil
        while navigation.continuation == nil { try await Task.sleep(for: .milliseconds(20)) }
        navigation.continuation!.resume(returning: .unavailable)
        navigation.continuation = nil
        while navigation.continuation == nil { try await Task.sleep(for: .milliseconds(20)) }
        precondition(navigation.calls.suffix(2) == [early, early] && composer.sending)
        // In the inbox: the next message can be written while the Heinzel still works on this one.
        navigation.delivered?()
        precondition(composer.delivered)
        composer.handOver()
        precondition(!composer.sending && !composer.delivered && composer.pending == nil && composer.text.isEmpty)
        composer.addressIfOpen("heinzel")
        precondition(composer.recipientID == "heinzel", "The next message has the last Heinzel again")
        composer.text = "And one more"
        precondition(composer.canSend)
        navigation.continuation!.resume(returning: .accepted)
        try await Task.sleep(for: .milliseconds(50))
        precondition(!composer.accepted && composer.text == "And one more" && !navigation.wasCancelled)
        let clean = NativePromptComposer(storageRoot: root)
        clean.prepare(scope: scope, roster: roster)
        precondition(clean.pending == nil)
        let target = WidgetPromptTarget(scope: scope, id: "selected")
        let pinned = drafts.composer(for: target)
        let second = drafts.composer(for: WidgetPromptTarget(scope: scope, id: "another"))
        precondition(pinned !== composer && pinned !== second && pinned === drafts.composer(for: target))
        pinned.prepareCatalog(scope: scope, snapshot: snapshot)
        pinned.text = "For the selected Heinzel only"
        precondition(pinned.canSend && pinned.recipientID == target.id && second.text.isEmpty)
        let directory = root.appendingPathComponent("HeinzelPromptDrafts/").appendingPathComponent(scope).appendingPathComponent(target.id)
        precondition(!FileManager.default.fileExists(atPath: directory.path))
        var recent: WidgetPromptTarget?
        composer.onDelivery = { recent = WidgetPromptTarget(scope: $0, id: $1) }
        let before = navigation.calls
        pinned.prepareCatalog(scope: otherScope, snapshot: nil)
        pinned.startSend()
        pinned.prepareCatalog(scope: scope, snapshot: ActivityWidgetData(workspaceScope: scope, generation: "gone", roster: roster))
        pinned.startSend()
        precondition(!pinned.canSend && navigation.calls == before)
        pinned.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(pinned.canSend && pinned.pending == nil && navigation.calls == before)
        navigation.continuation = nil
        pinned.startSend()
        while navigation.continuation == nil { await Task.yield() }
        let sent = navigation.calls.last!
        precondition(navigation.calls.count == before.count + 1 && sent.workspaceScope == scope && sent.recipientID == target.id)
        precondition(sent.text == "For the selected Heinzel only" && composer.text == "And one more")
        precondition(recent == nil)
        navigation.delivered?()
        precondition(recent == target, "A delivered widget prompt updates the workspace’s recent recipient")
        navigation.continuation!.resume(returning: .unconfirmed)
        while pinned.sending { await Task.yield() }
        let restored = NativePromptComposer(storageRoot: root, widgetTarget: target)
        restored.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(restored.pending == sent && restored.canSend)
        restored.prepare(scope: scope, roster: [WidgetHeinzel(id: target.id, name: "Former recipient", state: "retired")])
        precondition(!restored.canSend && restored.pending == sent)
        restored.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(restored.canSend)
        navigation.continuation = nil
        restored.navigation = navigation
        restored.startSend()
        while navigation.continuation == nil { await Task.yield() }
        precondition(navigation.calls.count == before.count + 2 && navigation.calls.last == sent)
        navigation.continuation!.resume(returning: .accepted)
        while restored.sending { await Task.yield() }
        let afterRetry = NativePromptComposer(storageRoot: root, widgetTarget: target)
        afterRetry.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(afterRetry.pending == nil && afterRetry.text.isEmpty)
        second.prepareCatalog(scope: scope, snapshot: snapshot)
        precondition(second.pending == nil && second.text.isEmpty)
        print("PASS: a widget's message has its Heinzel, waits for the page and makes room for the next")
    }
}
