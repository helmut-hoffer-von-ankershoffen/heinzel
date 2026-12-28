import Foundation

/// What the entries of a timeline are, apart from WidgetKit so that a test can hold it.
struct HeinzelCardPlan {
    let entries: [(at: Date, shown: HeinzelCardShown)]
    let again: Date

    static let soonest: TimeInterval = 15 * 60
    static let most = 60

    init(message: HeinzelCardMessage, now: Date) {
        entries = [(now, .message(message))]
        again = now.addingTimeInterval(Self.soonest)
    }

    /// `asked`: hz answered just now. `mayRefresh`: false once the app must be opened before hz can be asked again.
    /// `openBy`: the day this happens unless the app is opened before; it is said some days ahead.
    init(card: HeinzelCard, seen: Date, pressed: HeinzelCardStore.Pressed?, asked: Bool, mayRefresh: Bool, openBy: Date? = nil, now: Date) {
        let told = mayRefresh ? openBy?.addingTimeInterval(-HeinzelCardStore.Renewal.told) ?? .distantFuture : .distantPast
        let freshUntil = card.freshUntil.map { max($0, seen) } ?? .distantFuture, asOf = card.asOf.map { min($0, seen) } ?? seen
        let privateEnd = card.hasPrivate ? seen.addingTimeInterval(HeinzelCardStore.privateStays) : .distantFuture
        let bare = card.hasPrivate ? card.withoutPrivate() : card
        var times: Set<Date> = [now]
        let later = card.later.filter { $0.at > now }
        times.formUnion(later.map(\.at))
        times.formUnion([freshUntil, privateEnd, told].filter { $0 > now && $0 < now.addingTimeInterval(7 * 86_400) })
        // The age is written in words, so it moves on: by quarters of an hour, then by hours.
        let old = min(max(now, freshUntil), now.addingTimeInterval(30 * 86_400))
        if card.freshUntil != nil {
            times.formUnion((1...8).map { old.addingTimeInterval(Double($0) * 900) } + (3...36).map { old.addingTimeInterval(Double($0) * 3600) })
        }
        var lostAt: Date?, lostEnd = now
        if let pressed {
            lostAt = pressed.lost ? now : pressed.at.addingTimeInterval(HeinzelCardStore.Pressed.patience)
            lostEnd = pressed.at.addingTimeInterval(HeinzelCardStore.Pressed.told)
            times.formUnion([lostAt!, lostEnd].filter { $0 > now })
        }
        entries = times.sorted().prefix(Self.most).map { at in
            var shown = at >= privateEnd ? bare : card
            var note: HeinzelCardNote? = at < freshUntil ? (at >= told && mayRefresh ? .soon : nil) : (at >= told ? .open : .old)
            if let pressed, let lostAt, at < lostAt { shown = shown.expecting(pressed.expected) }
            if let lostAt, at >= lostAt, at < lostEnd { note = .notCounted }
            let faces = shown.later.last { $0.at <= at }?.faces ?? shown.faces
            return (at, .card(shown, faces: faces, seen: asOf, note: note))
        }
        let wished = card.lookAgain ?? now.addingTimeInterval(1800)
        again = max(now.addingTimeInterval(Self.soonest), asked ? min(wished, now.addingTimeInterval(6 * 3600)) : now)
    }
}
