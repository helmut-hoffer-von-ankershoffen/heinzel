import Foundation

@main
struct WidgetRosterTests {
    static func main() {
        let items = (0..<40).map {
            WidgetHeinzel(id: "fixture-\($0)", name: String(repeating: "Example ", count: 30),
                          state: "active", activity: "waiting_for_you", asks: nil,
                          lastApproved: nil, nextWake: nil, portrait: nil)
        }
        func testExtraLargeBoundsAndOverflow() {
            let display = WidgetRosterColumns(items: items, totalCount: 125, rowsPerColumn: 6)
            precondition(display.columns.map(\.count) == [6, 6])
            precondition(display.columns.flatMap { $0 }.map(\.id) == items.prefix(12).map(\.id))
            precondition(display.remaining == 113)
        }
        func testFallbackCountsActualVisibleRows() {
            let display = WidgetRosterColumns(items: items, totalCount: 125, rowsPerColumn: 4)
            precondition(display.columns.map(\.count) == [4, 4] && display.remaining == 117)
            let short = WidgetRosterColumns(items: Array(items.prefix(3)), totalCount: 125, rowsPerColumn: 6)
            precondition(short.columns.map(\.count) == [3] && short.remaining == 122)
        }
        func testEmptyAndInconsistentTotalsStaySafe() {
            precondition(WidgetRosterColumns(items: [], totalCount: nil, rowsPerColumn: 6).columns.isEmpty)
            for total in [nil, -1, 1] as [Int?] {
                let display = WidgetRosterColumns(items: items, totalCount: total, rowsPerColumn: 100)
                precondition(display.columns.map(\.count) == [6, 6] && display.remaining == 28)
            }
            precondition(WidgetRosterColumns(items: items, totalCount: nil, rowsPerColumn: 0)
                .columns.map(\.count) == [1, 1])
        }
        func testLowerThanDeliveredTotalAcrossFittingAlternatives() {
            for limit in [12, 8, 6, 4, 3, 2, 1] {
                let overflow = WidgetRosterOverflow(deliveredCount: items.count, totalCount: 1,
                                                   visibleCount: items.prefix(limit).count)
                precondition(overflow.total == 40 && overflow.remaining == 40 - limit)
            }
            let short = WidgetRosterOverflow(deliveredCount: 3, totalCount: 125,
                                              visibleCount: 3)
            precondition(short.total == 125 && short.remaining == 122)
        }
        func testDownloadPhasesReadAsWords() {
            for phase in ["idle", "downloading", "paused", "cancelled", "ready", "failed"] {
                let words = SoundscapeDownload.status(phase)
                precondition(words.first?.isUppercase == true && words != "Download status unknown")
            }
            precondition(SoundscapeDownload.status("idle") == "Incomplete")
            precondition(SoundscapeDownload.status("unavailable") == "Download status unknown")
            precondition(SoundscapeDownload.status(nil) == "Download status unknown")
        }
        func testOnlyAWakeStillAheadIsScheduled() {
            let now = Date(timeIntervalSince1970: 1_800_000_000)
            func item(_ wake: Double?) -> WidgetHeinzel {
                WidgetHeinzel(id: "fixture", name: "Example", state: "active", activity: "asleep", asks: nil,
                              lastApproved: nil, nextWake: wake, portrait: nil)
            }
            precondition(item(now.timeIntervalSince1970 + 60).upcomingWake(after: now) == now.addingTimeInterval(60))
            for wake in [nil, now.timeIntervalSince1970, now.timeIntervalSince1970 - 60, .infinity, .nan] as [Double?] {
                precondition(item(wake).upcomingWake(after: now) == nil)
            }
            let today = WidgetHeinzel.scheduleText(now, now: now)
            let later = WidgetHeinzel.scheduleText(now.addingTimeInterval(172_800), now: now)
            precondition(today.hasPrefix("Scheduled ") && later.hasPrefix("Scheduled ") && later.count > today.count)
        }
        func testMusicChatPanelStatesOrderAndBounds() {
            let now = Date(timeIntervalSince1970: 1_800_000_000)
            func heinzel(_ id: String, _ activity: String) -> WidgetHeinzel {
                WidgetHeinzel(id: id, name: id, state: "active", activity: activity, asks: nil,
                              lastApproved: nil, nextWake: nil, portrait: nil)
            }
            let roster = [heinzel("a", "idle"), heinzel("b", "working"), heinzel("c", "waiting_for_you"),
                          heinzel("d", "idle"), heinzel("e", "stuck")]
            var snapshot = ActivityWidgetData(awake: 5, waiting: 2, updatedAt: now, heinzels: roster)
            snapshot.rosterCount = 9
            let large = WidgetChatPanel(snapshot: snapshot, fresh: true, signedOut: false,
                                        limit: WidgetChatPanel.rowLimit(wide: false))
            precondition(large.state == .chats && large.rows.map(\.id) == ["c", "e", "b", "a"] && large.remaining == 5)
            let wide = WidgetChatPanel(snapshot: snapshot, fresh: false, signedOut: false,
                                       limit: WidgetChatPanel.rowLimit(wide: true))
            precondition(wide.rows.map(\.id) == ["c", "e", "b", "a", "d"] && wide.remaining == 4)
            precondition(WidgetChatPanel(snapshot: snapshot, fresh: true, signedOut: false, limit: 0).rows.count == 1)
            precondition(WidgetChatPanel(snapshot: snapshot, fresh: true, signedOut: false, limit: 99).rows.count == 5)
            precondition(WidgetChatPanel(snapshot: nil, fresh: false, signedOut: true, limit: 3).state == .signedOut)
            precondition(WidgetChatPanel(snapshot: nil, fresh: false, signedOut: false, limit: 3).state == .refresh)
            let empty = ActivityWidgetData(awake: 0, waiting: 0, updatedAt: now, heinzels: [])
            precondition(WidgetChatPanel(snapshot: empty, fresh: true, signedOut: false, limit: 3).state == .empty)
            precondition(WidgetChatPanel(snapshot: empty, fresh: false, signedOut: false, limit: 3).state == .refresh)
            let unknown = ActivityWidgetData(awake: 0, waiting: 0, updatedAt: now, heinzels: nil)
            precondition(WidgetChatPanel(snapshot: unknown, fresh: true, signedOut: false, limit: 3).state == .refresh)
            precondition(WidgetChatPanel.prioritized(roster).map(\.id) == ["c", "e", "b", "a", "d"])
            let asking = WidgetHeinzel(id: "x", name: "Nora", state: "active", activity: "waiting_for_you", asks: 2,
                                       lastApproved: nil, nextWake: nil, portrait: nil)
            precondition(WidgetChatPanel.accessibilityLabel(asking, fresh: true) == "Nora, Waiting for you, 2 open asks")
            precondition(WidgetChatPanel.accessibilityLabel(roster[0], fresh: false) == "a, last known: Idle")
        }
        func testAttentionWithOnlyPartOfTheRoster() {
            let now = Date(timeIntervalSince1970: 1_800_000_000)
            let working = WidgetHeinzel(id: "first", name: "Working", state: "active", activity: "working",
                                        asks: 0, lastApproved: nil, nextWake: nil)
            let needsReply = WidgetHeinzel(id: "second", name: "Mika", state: "active", activity: "idle",
                                          asks: 1, lastApproved: nil, nextWake: nil, says: "Private question")
            precondition(WidgetChatPanel.prioritized([working, needsReply], now: now).first == needsReply)
            precondition(!WidgetChatPanel.accessibilityLabel(needsReply, fresh: true, includeWords: false).contains("Private"))
            precondition(ActivityWidgetData.waitingSummary(["Mika"], atLeast: 3) == "3 wait for you")
            precondition(ActivityWidgetData.waitingSummary([], atLeast: 1) == "1 waits for you")
            var asked = needsReply
            asked.question = true
            asked.saidAt = now.addingTimeInterval(-3 * 86400).timeIntervalSince1970
            precondition(asked.waits(at: now) && asked.recentQuestion(at: now) == nil)
            precondition(!WidgetChatPanel.accessibilityLabel(asked, fresh: true, now: now).contains("Private"))
            asked.saidAt = now.addingTimeInterval(-60).timeIntervalSince1970
            precondition(asked.recentQuestion(at: now) == "Private question")
            let retired = WidgetHeinzel(id: "old", name: "Old", state: "retired", activity: "waiting_for_you",
                                        asks: 2, lastApproved: nil, nextWake: nil, wants: "An old ask")
            precondition(!retired.waits(at: now))
        }
        testAttentionWithOnlyPartOfTheRoster()
        testMusicChatPanelStatesOrderAndBounds()
        testOnlyAWakeStillAheadIsScheduled()
        testDownloadPhasesReadAsWords()
        precondition(ActivityWidgetData.waitingSummary([]) == nil)
        precondition(ActivityWidgetData.waitingSummary(["Mika"]) == "Mika waits for you")
        precondition(ActivityWidgetData.waitingSummary(["Mika", "Lea"]) == "2 wait for you")
        testLowerThanDeliveredTotalAcrossFittingAlternatives()
        testExtraLargeBoundsAndOverflow()
        testFallbackCountsActualVisibleRows()
        testEmptyAndInconsistentTotalsStaySafe()
        print("PASS: Mac extra-large roster bounds, order, fallback and overflow; music and chat panel")
    }
}
