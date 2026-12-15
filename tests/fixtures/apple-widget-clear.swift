import Foundation

/// A device with nothing to clear clears successfully, and a failure is retried once before it is shown.
@main struct WidgetClearProbe {
    @MainActor static func main() {
        let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let url = directory.appendingPathComponent("activity-catalog.sqlite")
        precondition(!FileManager.default.fileExists(atPath: url.path), "The probe needs an empty container")
        let first = ActivityCatalog.clear(url: url)
        precondition(first.complete && !first.stale, "Nothing to clear must count as cleared")
        precondition(ActivityCatalog.pendingCleanup(url: url) == nil, "A fresh container leaves no cleanup behind")
        precondition(ActivityCatalog.clear(url: url).complete, "Clearing twice stays cleared")

        var failures = 0
        let observer = NotificationCenter.default.addObserver(forName: ActivityWidgetData.clearFailed, object: nil,
                                                              queue: nil) { _ in failures += 1 }
        ActivityWidgetData.reportClearFailure("probe")
        NotificationCenter.default.removeObserver(observer)
        precondition(failures == 1)

        var retry = WidgetClearRetry()
        let now = Date(timeIntervalSince1970: 1_000)
        precondition(retry.failed(at: now) == .retrySilently)
        precondition(retry.failed(at: now.addingTimeInterval(2)) == .show)
        precondition(retry.failed(at: now.addingTimeInterval(3)) == .retrySilently, "A shown failure starts over")
        precondition(retry.failed(at: now.addingTimeInterval(60)) == .retrySilently, "A later failure is retried again")
        precondition(WidgetClearRetry.message(reason: "the widget keychain is not available")
            == "Widgets may still display information from the previous workspace: the widget keychain is not "
            + "available. Retry clearing it from this device.")
        print("PASS: nothing to clear is cleared; a failure is retried once silently, then shown with its reason")
    }
}
