import Foundation

@main
struct WorkspaceMenuEntryTests {
    static func main() {
        // Every state the list can show has its words and its mark in the menu.
        for state in WorkspaceRowState.allCases {
            let entry = WorkspaceMenuEntry(name: "Studio", state: state)
            precondition(entry.title == "Studio — " + state.text)
            precondition(entry.symbol == state.symbol)
        }
        let unknown = WorkspaceMenuEntry(name: "Studio", state: nil)
        precondition(unknown.title == "Studio — Checking…", "an unchecked workspace claims no status")
        precondition(unknown.symbol == WorkspaceRowState.checking.symbol)

        // A probe that has aged out reads as checking again, never as its old Online.
        let origin = URL(string: "https://studio.example")!
        let then = Date(timeIntervalSince1970: 1_000)
        var ledger = WorkspaceReachabilityLedger()
        ledger.record(WorkspaceHostProbe(.online, nil), for: origin, at: then)
        let fresh = WorkspaceRowStatus.state(network: true, fresh: ledger.fresh(origin, now: then), needsSignIn: false)
        precondition(fresh == .online)
        let later = then.addingTimeInterval(WorkspaceReachabilityLedger.freshness + 1)
        let stale = WorkspaceRowStatus.state(network: true, fresh: ledger.fresh(origin, now: later), needsSignIn: false)
        precondition(stale == .checking)
    }
}
