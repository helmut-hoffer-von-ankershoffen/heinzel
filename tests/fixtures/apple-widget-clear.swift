import Foundation

/// The unscoped workspace-switch clear may be retried once without the person; a scoped failure never is, and a
/// missing shared container stays a failure with its reason.
private final class Received: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [(reason: String?, retryable: Bool?)] = []
    func add(_ note: Notification) {
        lock.withLock {
            items.append((note.userInfo?[ActivityWidgetData.clearFailureReason] as? String,
                          note.userInfo?[ActivityWidgetData.clearFailureRetryable] as? Bool))
        }
    }
    func take() -> [(reason: String?, retryable: Bool?)] { lock.withLock { defer { items = [] }; return items } }
}

@main struct WidgetClearProbe {
    @MainActor static func main() {
        let received = Received()
        let observer = NotificationCenter.default.addObserver(forName: ActivityWidgetData.clearFailed, object: nil,
                                                              queue: nil) { received.add($0) }
        defer { NotificationCenter.default.removeObserver(observer) }

        // This probe has no app group: the shared container is missing, as with a missing entitlement.
        precondition(ActivityWidgetData.sharedCatalogURL() == nil)
        precondition(!ActivityWidgetData.clear(), "A missing container is not cleared")
        var got = received.take()
        precondition(got.count == 1 && got[0].reason == "the shared widget storage is not available"
            && got[0].retryable == true, "\(got)")

        // A scoped clear (one activation's token) is never marked for the unscoped silent retry.
        precondition(!ActivityWidgetData.clear(expectedToken: Data("token".utf8)))
        got = received.take()
        precondition(got.count == 1 && got[0].retryable == false, "\(got)")

        // An enrollment's scoped cleanup failure: shown, never retried by clearing everything.
        ActivityWidgetData.reportClearFailure("an earlier widget sign-in on this device could not be deleted")
        got = received.take()
        precondition(got.count == 1 && got[0].retryable == false)

        var retry = WidgetClearRetry()
        let now = Date(timeIntervalSince1970: 1_000)
        precondition(retry.failed(at: now, retryable: false) == .show, "A scoped failure is shown, not retried")
        precondition(retry.failed(at: now, retryable: true) == .retrySilently)
        precondition(retry.failed(at: now.addingTimeInterval(2), retryable: true) == .show)
        precondition(retry.failed(at: now.addingTimeInterval(3), retryable: true) == .retrySilently,
                     "A shown failure starts over")
        precondition(retry.failed(at: now.addingTimeInterval(60), retryable: true) == .retrySilently,
                     "A later failure is retried again")
        precondition(WidgetClearRetry.message(reason: "the widget keychain is not available")
            == "Widgets may still display information from the previous workspace: the widget keychain is not "
            + "available. Retry clearing it from this device.")
        print("PASS: only the unscoped clear is retried silently; scoped and missing-container failures say why")
    }
}
