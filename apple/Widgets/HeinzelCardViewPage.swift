import SwiftUI
import WidgetKit

/// What one entry of the widget shows.
enum HeinzelCardShown {
    /// `seen`: when hz last said that this is how it stands.
    case card(HeinzelCard, faces: [HeinzelCardSize: HeinzelCardFace], seen: Date, note: HeinzelCardNote?)
    case message(HeinzelCardMessage)
}

/// The app's own word beside a card.
enum HeinzelCardNote {
    /// The last content, no longer fresh: its age stands with it.
    case old
    /// The app must be opened before hz can be asked again: the age, and the line that says so.
    case open
    /// Still fresh, but the app was not opened for so long that this ends in a few days: that line alone.
    case soon
    /// A press did not reach hz.
    case notCounted
}

enum HeinzelCardMessage: Equatable {
    case loading, choose, empty, notYet, gone, open, unreachable, unfit, noFace(String)
    case workspace(String?)

    var symbol: String {
        switch self {
        case .loading: return "ellipsis"
        case .choose, .empty, .notYet, .unfit: return "square.on.square.dashed"
        case .gone: return "archivebox"
        case .workspace: return "point.3.connected.trianglepath.dotted"
        case .open, .noFace: return "arrow.up.right"
        case .unreachable: return "wifi.slash"
        }
    }

    var title: String {
        switch self {
        case .loading: return "Loading"
        case .choose: return "Choose a widget"
        case .empty: return "Ask a Heinzel for a widget"
        case .notYet: return "Nothing here yet"
        case .gone: return "This widget was taken away"
        case .workspace(let name): return name.map { "On " + $0 } ?? "Another workspace"
        case .open: return "Open Heinzel once"
        case .unreachable: return "Your hz did not answer"
        case .unfit: return "This widget can’t be shown"
        case .noFace: return "Open in Heinzel"
        }
    }

    var detail: String {
        switch self {
        case .loading: return "From my Heinzels"
        case .choose: return "Edit this widget to pick one, or let your Heinzels choose."
        case .empty: return "“Make a widget for my iPhone that shows …”"
        case .notYet: return "Switch on Widgets from your Heinzels in hz, under Settings, Heinzels, or update hz."
        case .gone: return "Edit this widget to pick another one."
        case .workspace: return "Open Workspaces"
        case .open: return "It then shows what is new."
        case .unreachable: return "It is tried again by itself."
        case .unfit: return "Ask the Heinzel who made it for a simpler one."
        case .noFace: return "This widget has no Lock Screen size."
        }
    }
}

struct HeinzelCardPage: View {
    let shown: HeinzelCardShown
    let look: HeinzelCardLook

    init(shown: HeinzelCardShown, look: HeinzelCardLook) {
        var look = look
        if case .card(let card, _, _, _) = shown { look.says = card.language }
        (self.shown, self.look) = (shown, look)
    }

    var body: some View {
        // The system writes dates and times by itself: in the card's language too.
        content.environment(\.locale, look.says.locale)
    }

    @ViewBuilder private var content: some View {
        switch shown {
        case .message(.workspace) where look.hidesPrivate || look.size.onLockScreen:
            HeinzelCardMessageView(message: .workspace(nil), look: look).unredacted()
        case .message(let message): HeinzelCardMessageView(message: message, look: look)
        case .card(let card, let faces, let seen, let note):
            if let face = Self.face(in: faces, look: look) {
                page(card, face, seen, note)
            } else if look.size == .circular {
                HeinzelCardNearest(card: card, faces: faces, look: look)
            } else {
                HeinzelCardMessageView(message: .noFace(card.name(hidden: look.hidesPrivate)), look: look)
            }
        }
    }

    /// The face for this size and place. Where a private part may not be seen, nothing of it reaches the drawing: not
    /// its colours, and not those of the face, which may follow its value.
    nonisolated static func face(in faces: [HeinzelCardSize: HeinzelCardFace], look: HeinzelCardLook) -> HeinzelCardFace? {
        let face = HeinzelCard.face(for: look.size, in: faces)
        return look.hidesPrivate ? face?.withoutPrivate() : face
    }

    @ViewBuilder private func page(_ card: HeinzelCard, _ face: HeinzelCardFace, _ seen: Date, _ note: HeinzelCardNote?) -> some View {
        switch look.size {
        case .inline: HeinzelCardInline(face: face, look: look)
        case .circular:
            HeinzelCardFaceView(face: face, look: look)
                .accessibilityElement(children: .contain)
                .accessibilityLabel(Text(verbatim: card.name(hidden: look.hidesPrivate) + ", " + Self.from(card)))
        default:
            let gap = look.size == .rectangular ? 1.0 : 4.0, update = face.root.needsUpdate, wave = look.size.onLockScreen ? nil : HeinzelCardFaceView.wave(face)
            let shared = note == nil && !update && !look.size.onLockScreen && HeinzelCardFaceView.endsInList(face.root)
            let place = HeinzelCardPlace(look: look, grounds: HeinzelCardFaceView.grounds(face, look: look), tint: HeinzelCardFaceView.tint(face))
            VStack(alignment: .leading, spacing: gap) {
                HeinzelCardFaceView(face: face, look: look, foot: shared ? gap : nil)
                HeinzelCardFooter(card: card, update: update, seen: seen, note: note, shared: shared, look: look,
                                  grounds: place.grounds + (wave.map { [place.rgb($0.style.color ?? place.tint, usual: .accent)] } ?? []))
                    // Outside the face and never smaller: no part can cover it or push it away.
                    .layoutPriority(1)
            }
            .background {
                if let wave {
                    HeinzelCardPart(node: wave, place: place)
                        .padding(.top, -look.margins.top).padding(.leading, -look.margins.leading)
                        .padding(.bottom, -look.margins.bottom).padding(.trailing, -look.margins.trailing)
                }
            }
        }
    }

    nonisolated static func from(_ card: HeinzelCard) -> String { card.maker.isEmpty ? card.language("from a Heinzel") : card.language("from %@", card.maker) }
}

/// The app's own line: who made this, how old it is, and what did not work.
struct HeinzelCardFooter: View {
    let card: HeinzelCard
    let update: Bool
    let seen: Date
    let note: HeinzelCardNote?
    /// A list may write "and N more" at the end of this line.
    let shared: Bool
    let look: HeinzelCardLook
    let grounds: [HeinzelCardRGB]

    static func letters(_ size: HeinzelCardSize) -> Double { size == .rectangular ? 9 : 10 }

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            if update { Text(verbatim: look.says("Update the app to see all of this")).fontWeight(.medium) }
            if asksToOpen, !low { open.fontWeight(.medium) }
            HStack(spacing: 4) {
                if asksToOpen, low { open } else { Text(verbatim: HeinzelCardPage.from(card)).truncationMode(.tail) }
                Spacer(minLength: shared ? 66 : 2)
                trailing.layoutPriority(1)
            }
        }
        .font(.system(size: Self.letters(look.size)))
        .foregroundStyle(HeinzelCardPlace(look: look, grounds: grounds).ink(.role(.quiet)))
        .lineLimit(1)
        .minimumScaleFactor(0.8)
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .combine)
    }

    private var asksToOpen: Bool { note == .open || note == .soon }
    /// On the Lock Screen there is room for one line only.
    private var low: Bool { look.size == .rectangular }

    private var open: some View {
        ViewThatFits(in: .horizontal) {
            Text(verbatim: look.says("Open Heinzel to keep this up to date"))
            Text(verbatim: look.says("Open Heinzel to go on"))
            Text(verbatim: look.says("Open Heinzel"))
        }
    }

    @ViewBuilder private var trailing: some View {
        switch note {
        case nil, .soon?: EmptyView()
        case .old?, .open?: age
        case .notCounted?: Label(look.says("Not counted"), systemImage: "exclamationmark.circle").labelStyle(.titleAndIcon)
        }
    }

    /// In one unit, counted when this entry is drawn; the entries that follow keep it right.
    private var age: some View {
        Text(verbatim: Self.age(from: seen, to: look.now, locale: look.says.locale))
            .fixedSize()
    }

    nonisolated static func age(from seen: Date, to now: Date, locale: Locale = .current) -> String {
        let style = Date.RelativeFormatStyle(presentation: .numeric, unitsStyle: .abbreviated, locale: locale)
        // The style counts from the real now, so the span is moved there.
        return Date.now.addingTimeInterval(min(-60, seen.timeIntervalSince(now))).formatted(style)
    }
}

/// One line of words beside one sign: all the system draws there.
struct HeinzelCardInline: View {
    let face: HeinzelCardFace
    let look: HeinzelCardLook

    var body: some View {
        if let icon { Label { words } icon: { Image(systemName: icon) } } else { words }
    }

    private var parts: [HeinzelCardNode] { Self.visible(face.root) }

    static func visible(_ node: HeinzelCardNode) -> [HeinzelCardNode] {
        // Inline stands on the Lock Screen only, so private parts are never in it.
        if node.style.isPrivate || node.kind == .hidden { return [HeinzelCardNode(kind: .hidden)] }
        return node.parts.isEmpty ? [node] : node.parts.flatMap(visible)
    }

    private var icon: String? { Self.icon(parts) }

    static func icon(_ parts: [HeinzelCardNode]) -> String? {
        parts.lazy.compactMap { if case .icon(let name, _) = $0.kind { return name ?? "circle.fill" } else { return nil } }.first
    }

    private var words: Text {
        let words = parts.compactMap { part -> Text? in
            switch part.kind {
            case .text(let words, _, _, _): return Text(verbatim: words)
            case .number(let value, let unit, _, _, let digits):
                return Text(verbatim: [HeinzelCardNumber.written(value, digits: digits, locale: look.says.locale), unit].filter { !$0.isEmpty }.joined(separator: " "))
            case .clock(let at, .timer, _):
                return at > look.now ? Text(timerInterval: look.now...at, countsDown: true) : Text(at, style: .timer)
            case .clock(let at, .time, _): return Text(at, format: .dateTime.hour().minute())
            case .clock(let at, .date, _): return Text(at, format: .dateTime.day().month(.abbreviated))
            case .clock(let at, _, _): return Text(at, style: .relative)
            case .gauge(_, _, _, _, let label) where !label.isEmpty: return Text(verbatim: label)
            case .hidden: return Text(verbatim: look.says("Private"))
            case .unknown(let other?): return Text(verbatim: other)
            default: return nil
            }
        }
        guard let first = words.first else { return Text(verbatim: look.says("From my Heinzels")) }
        return words.dropFirst().reduce(first) { Text("\($0) \($1)") }
    }
}

/// A round Lock Screen widget of a card without a round face: its first number or date, never only an arrow.
struct HeinzelCardNearest: View {
    let card: HeinzelCard
    let faces: [HeinzelCardSize: HeinzelCardFace]
    let look: HeinzelCardLook

    var body: some View {
        VStack(spacing: 0) { content }
            .lineLimit(1)
            .minimumScaleFactor(0.5)
            .widgetAccentable()
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .accessibilityElement(children: .combine)
            .accessibilityHint(Text(verbatim: card.name(hidden: look.hidesPrivate)))
    }

    private var parts: [HeinzelCardNode] {
        [HeinzelCardSize.rectangular, .inline, .small, .medium, .large].compactMap { faces[$0] }.flatMap { HeinzelCardInline.visible($0.root) }
    }

    /// The first part that says something in so little room.
    private var telling: HeinzelCardNode? {
        parts.first {
            switch $0.kind {
            case .number(let value, _, _, _, _): return value != nil
            case .clock, .hidden: return true
            default: return false
            }
        }
    }

    @ViewBuilder private var content: some View {
        switch telling?.kind {
        case .number(let value, _, _, _, _): Text(verbatim: HeinzelCardNumber.short(value, locale: look.says.locale)).font(.system(size: 24, weight: .semibold, design: .rounded))
        case .clock(let at, .time, _): Text(at, format: .dateTime.hour().minute()).font(.system(size: 17, weight: .semibold, design: .rounded))
        case .clock(let at, _, _):
            Text(at, format: .dateTime.month(.abbreviated)).font(.system(size: 11, weight: .medium))
            Text(at, format: .dateTime.day()).font(.system(size: 24, weight: .semibold, design: .rounded))
        case .hidden:
            Image(systemName: "lock.fill").font(.system(size: 15)).accessibilityHidden(true)
            Text(verbatim: look.says("Private")).font(.system(size: 11, weight: .medium))
        default:
            Image(systemName: HeinzelCardInline.icon(parts) ?? HeinzelCardMessage.noFace(card.name(hidden: look.hidesPrivate)).symbol).font(.system(size: 22))
                .accessibilityLabel(Text(verbatim: card.name(hidden: look.hidesPrivate)))
        }
    }
}

struct HeinzelCardMessageView: View {
    let message: HeinzelCardMessage
    let look: HeinzelCardLook

    var body: some View {
        let place = HeinzelCardPlace(look: look, grounds: [HeinzelCardColour.role(.ground).rgb(dark: look.dark)])
        switch look.size {
        case .inline: Label { Text(verbatim: look.says(message.title)) } icon: { Image(systemName: message.symbol) }
        case .circular:
            Image(systemName: message.symbol).font(.system(size: 22)).widgetAccentable()
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .accessibilityLabel(Text(verbatim: look.says(message.title)))
        case .rectangular:
            VStack(alignment: .leading, spacing: 2) {
                (name.map { Text(verbatim: $0) } ?? Text(verbatim: look.says("From my Heinzels"))).font(place.font(.note, weight: .medium)).lineLimit(1)
                Text(verbatim: look.says(message.title)).font(place.font(.body, weight: .bold)).lineLimit(2).minimumScaleFactor(0.8)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        default:
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: message.symbol).font(place.font(.title, weight: nil)).widgetAccentable().accessibilityHidden(true)
                Spacer(minLength: 0)
                Text(verbatim: look.says(message.title)).font(place.font(.body, weight: .medium)).lineLimit(3).minimumScaleFactor(0.85)
                Text(verbatim: look.says(message.detail)).font(place.font(.note, weight: nil)).foregroundStyle(place.ink(.role(.quiet))).lineLimit(4).minimumScaleFactor(0.85)
            }
            .foregroundStyle(place.ink(nil))
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    private var name: String? {
        guard case .noFace(let title) = message, !title.isEmpty else { return nil }
        return title
    }
}
