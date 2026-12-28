/// The published Mac app asks no hz for its widgets (`localOnly`): they show what the app stored, so nothing but the
/// age of that state can end it. Asked of the real providers, with the gallery's common part. Fictional Heinzel.
@main @MainActor private struct Oldest {
    static func stored(_ age: TimeInterval) -> ActivityWidgetData {
        let mika = WidgetHeinzel(id: "hz-" + String(repeating: "0", count: 26), name: "Mika", state: "awake",
                                 activity: "waiting_for_you", asks: 1, lastApproved: nil, nextWake: nil, portrait: nil,
                                 says: "Shall I book the train?", saidBy: "heinzel")
        var data = ActivityWidgetData(awake: 1, waiting: 1, updatedAt: .now.addingTimeInterval(-age), heinzels: [mika])
        data.workspaceScope = String(repeating: "a", count: 64)
        return data
    }

    static func main() {
        let day: TimeInterval = 24 * 60 * 60
        let provider = ActivityProvider(), pinned = PinnedHeinzelProvider()
        for hours in [30.0, 216] {
            let old = stored(hours * 60 * 60)
            let timeline = provider.timeline(access: .localOnly, read: { old })
            precondition(timeline.entries.allSatisfy { $0.activity == nil }, "FAIL a card shows a state \(hours) h old")
            precondition(provider.current(at: .now, read: { old }).activity == nil, "FAIL a preview shows \(hours) h old")
            let plan = pinned.timelinePlan(identifier: nil, configured: false, access: .localOnly, read: { old })
            precondition(plan.entries.allSatisfy { $0.heinzel == nil }, "FAIL One Heinzel shows a state \(hours) h old")
        }
        // One that may be shown ends by itself: the Mac widget is not asked to read again.
        for age in [40, 3600] as [TimeInterval] {
            let new = stored(age), end = new.updatedAt.addingTimeInterval(day)
            let timeline = provider.timeline(access: .localOnly, read: { new })
            precondition(timeline.entries.first?.activity == new, "FAIL the card lost its state")
            precondition(timeline.entries.last?.date == end && timeline.entries.last?.activity == nil, "FAIL the card never ends")
            precondition(timeline.entries.map(\.date) == timeline.entries.map(\.date).sorted(), "FAIL the order")
            precondition(provider.current(at: .now, read: { new }).activity == new, "FAIL the preview lost its state")
            let plan = pinned.timelinePlan(identifier: nil, configured: false, access: .localOnly, read: { new })
            precondition(plan.entries.first?.heinzel?.name == "Mika", "FAIL One Heinzel lost its state")
            precondition(plan.entries.last?.date == end && plan.entries.last?.heinzel == nil, "FAIL One Heinzel never ends")
            precondition(plan.entries.map(\.date) == plan.entries.map(\.date).sorted(), "FAIL the order")
        }
        print("PASS: no widget keeps a state longer than a day")
    }
}
