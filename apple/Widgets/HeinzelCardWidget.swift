import AppIntents
import ImageIO
import SwiftUI
import WidgetKit

/// "From my Heinzels": one widget whose content hz sends as data (HeinzelCard.swift). The person picks a card, or lets
/// their Heinzels choose; from then on a Heinzel changes it without a new app.
struct HeinzelCardWidget: Widget {
    var body: some WidgetConfiguration {
        let widget = AppIntentConfiguration(kind: ActivityWidgetData.cardsKind, intent: SelectHeinzelCardIntent.self,
                                            provider: HeinzelCardProvider()) { HeinzelCardWidgetView(entry: $0) }
            .configurationDisplayName("From my Heinzels")
            .description("Ask a Heinzel for a widget, then pick it here. Your Heinzels keep it up to date.")
            .supportedFamilies(Self.families)
        // A car's screen and somebody's Mac show an iPhone's widgets to others; a Mac has this widget of its own.
        #if os(iOS)
        if #available(iOS 26.0, *) { return widget.disfavoredLocations([.iPhoneWidgetsOnMac, .carPlay], for: [.systemSmall]) }
        return widget.disfavoredLocations([.iPhoneWidgetsOnMac], for: [.systemSmall])
        #else
        return widget
        #endif
    }

    static var families: [WidgetFamily] {
        #if os(macOS)
        [.systemSmall, .systemMedium, .systemLarge, .systemExtraLarge]
        #else
        [.systemSmall, .systemMedium, .systemLarge, .systemExtraLarge, .accessoryCircular, .accessoryRectangular, .accessoryInline]
        #endif
    }
}

// MARK: - The timeline

struct HeinzelCardEntry: TimelineEntry {
    let date: Date
    let shown: HeinzelCardShown
    var scope: String?
    var pictures: [String: Data] = [:]
}

struct HeinzelCardProvider: AppIntentTimelineProvider {
    func placeholder(in _: Context) -> HeinzelCardEntry { HeinzelCardEntry(date: .now, shown: .message(.loading)) }

    func snapshot(for configuration: SelectHeinzelCardIntent, in context: Context) async -> HeinzelCardEntry {
        let store = HeinzelCardStore.current()
        if !context.isPreview, let notice = workspaceNotice(configuration, store) {
            return HeinzelCardEntry(date: .now, shown: .message(notice))
        }
        if let choice = choice(configuration, store), let kept = store?.card(for: choice) {
            return entry((.now, .card(kept.card, faces: kept.card.faces, seen: kept.kept.seen, note: nil)), store: store, family: context.family)
        }
        if context.isPreview, let example = HeinzelCardExample.card {
            return HeinzelCardEntry(date: .now, shown: .card(example, faces: example.faces, seen: .now, note: nil))
        }
        return HeinzelCardEntry(date: .now, shown: .message(.empty))
    }

    func timeline(for configuration: SelectHeinzelCardIntent, in context: Context) async -> Timeline<HeinzelCardEntry> {
        let before = HeinzelCardStore.current()
        var plan = await plan(configuration, before: before)
        let store = HeinzelCardStore.current()
        if store?.folder != before?.folder {
            // A switch during a refresh must not attach old content or actions to the new workspace.
            plan = HeinzelCardPlan(message: workspaceNotice(configuration, store) ?? .open, now: .now)
        }
        return Timeline(entries: plan.entries.map { entry($0, store: store, family: context.family) }, policy: .after(plan.again))
    }

    private func choice(_ configuration: SelectHeinzelCardIntent, _ store: HeinzelCardStore?) -> HeinzelCardStore.Choice? {
        HeinzelCardEntity.choice(configuration.card?.id ?? "place/1", scope: store?.folder.lastPathComponent)
    }

    private func workspaceNotice(_ configuration: SelectHeinzelCardIntent, _ store: HeinzelCardStore?) -> HeinzelCardMessage? {
        guard let id = configuration.card?.id,
              let source = ActivityWidgetData.otherWorkspace(id, current: store?.folder.lastPathComponent),
              HeinzelCardEntity.choice(id, scope: source) != nil else { return nil }
        return .workspace(ActivityWidgetData.workspaceName(for: source))
    }

    private func plan(_ configuration: SelectHeinzelCardIntent, before: HeinzelCardStore?) async -> HeinzelCardPlan {
        guard let before else { return HeinzelCardPlan(message: .open, now: .now) }
        if let notice = workspaceNotice(configuration, before) { return HeinzelCardPlan(message: notice, now: .now) }
        guard let choice = choice(configuration, before) else { return HeinzelCardPlan(message: .gone, now: .now) }
        let outcome = await HeinzelCardSource.update(choice, in: before.folder.lastPathComponent)
        let now = Date.now
        // The pairing may have ended while hz was asked.
        guard let store = HeinzelCardStore.current(), store.folder == before.folder else { return HeinzelCardPlan(message: .open, now: now) }
        switch outcome {
        case .current(let card)?:
            return HeinzelCardPlan(card: card, seen: now, pressed: store.pressed(card.id, now: now), asked: true, mayRefresh: true,
                                   openBy: openBy(store), now: now)
        case .gone?: return HeinzelCardPlan(message: .gone, now: now)
        case .empty?: return HeinzelCardPlan(message: .empty, now: now)
        case .refused?: return HeinzelCardPlan(message: .open, now: now)
        case .notYet?, .unreachable?, .unfit?, nil: break
        }
        if let kept = store.card(for: choice, now: now) {
            #if os(macOS)
            let mayRefresh = true
            #else
            let mayRefresh = outcome != nil
            #endif
            return HeinzelCardPlan(card: kept.card, seen: kept.kept.seen, pressed: store.pressed(kept.card.id, now: now),
                                   asked: false, mayRefresh: mayRefresh, openBy: openBy(store), now: now)
        }
        #if os(macOS)
        // The app laid down a list, and this one is not in it.
        if outcome == nil, let list = store.list() {
            if case .card(let id) = choice, !list.cards.contains(where: { $0.id == id }) { return HeinzelCardPlan(message: .gone, now: now) }
            if case .place = choice { return HeinzelCardPlan(message: .empty, now: now) }
        }
        #endif
        return HeinzelCardPlan(message: Self.message(outcome), now: now)
    }

    /// Nothing is kept, and this is why.
    private static func message(_ outcome: HeinzelCardUpdate.Outcome?) -> HeinzelCardMessage {
        switch outcome {
        case nil: return .open
        case .notYet?: return .notYet
        case .unfit?: return .unfit
        default: return .unreachable
        }
    }

    /// A Mac's widget shows what the running app laid down, so nobody has to open it for that.
    private func openBy(_ store: HeinzelCardStore) -> Date? {
        #if os(macOS)
        nil
        #else
        store.renewal?.openBy
        #endif
    }

    private func entry(_ planned: (at: Date, shown: HeinzelCardShown), store: HeinzelCardStore?, family: WidgetFamily) -> HeinzelCardEntry {
        var pictures: [String: Data] = [:]
        if case .card(_, let faces, _, _) = planned.shown, let face = HeinzelCard.face(for: HeinzelCardSize(family), in: faces) {
            for id in face.root.pictures { pictures[id] = store?.picture(id) }
        }
        return HeinzelCardEntry(date: planned.at, shown: planned.shown, scope: store?.folder.lastPathComponent, pictures: pictures)
    }
}

extension HeinzelCardSize {
    init(_ family: WidgetFamily) {
        switch family {
        case .systemMedium: self = .medium
        case .systemLarge: self = .large
        case .systemExtraLarge: self = .extraLarge
        case .accessoryCircular: self = .circular
        case .accessoryRectangular: self = .rectangular
        case .accessoryInline: self = .inline
        default: self = .small
        }
    }
}

// MARK: - The view

struct HeinzelCardWidgetView: View {
    let entry: HeinzelCardEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.widgetRenderingMode) private var mode
    @Environment(\.colorScheme) private var scheme
    @Environment(\.isLuminanceReduced) private var dimmed
    @Environment(\.showsWidgetContainerBackground) private var hasGround
    @Environment(\.redactionReasons) private var redaction
    @Environment(\.dynamicTypeSize) private var letters
    @Environment(\.displayScale) private var scale
    @Environment(\.widgetContentMargins) private var margins

    var body: some View {
        let look = look
        HeinzelCardPage(shown: entry.shown, look: look)
            .widgetURL(tap(look))
            .containerBackground(for: .widget) {
                if look.size.onLockScreen { Color.clear } else { Rectangle().fill(HeinzelCardFaceView.ground(face(look), look: look)) }
            }
    }

    private var look: HeinzelCardLook {
        let size = HeinzelCardSize(family)
        var look = HeinzelCardLook(size: size, mode: mode == .fullColor ? .colour : mode == .vibrant ? .vibrant : .tinted, dark: scheme == .dark)
        look.hidesPrivate = Self.hidesPrivate(size: size, mode: look.mode, dimmed: dimmed, hasGround: hasGround, redacted: redaction.contains(.privacy))
        look.now = entry.date
        look.margins = CardMargins(
            top: margins.top, leading: margins.leading, bottom: margins.bottom, trailing: margins.trailing)
        look.letters = Self.letters(letters)
        look.pictures = entry.pictures.compactMapValues { Self.small($0, points: family == .systemLarge || family == .systemExtraLarge ? 340 : 170, scale: scale) }
        if case .card(let card, _, _, _) = entry.shown, let scope = entry.scope {
            look.press = { button, label in
                if card.hasPrivate {
                    AnyView(Button(intent: HeinzelCardPrivatePressIntent(scope: scope, card: card.id, revision: card.revision, key: button.key)) { label })
                } else {
                    AnyView(Button(intent: HeinzelCardPressIntent(scope: scope, card: card.id, revision: card.revision, key: button.key)) { label })
                }
            }
            look.link = { target, label in
                guard let url = HeinzelCardRoute.url(scope: scope, card: card.id, target: target) else { return label }
                return AnyView(Link(destination: url) { label })
            }
        }
        return look
    }

    /// Where a locked or shared screen can show it. WidgetKit does not say "locked", but such places look different:
    /// the Lock Screen (also an iPad's) draws without colours of its own, StandBy and a car's screen take the ground
    /// away in full colour, and the resting screen is dimmed.
    static func hidesPrivate(size: HeinzelCardSize, mode: HeinzelCardLook.Mode, dimmed: Bool, hasGround: Bool, redacted: Bool) -> Bool {
        size.onLockScreen || mode == .vibrant || dimmed || redacted || (mode == .colour && !hasGround)
    }

    static func letters(_ size: DynamicTypeSize) -> Double {
        switch size {
        case .xSmall: return 0.88
        case .small: return 0.92
        case .medium: return 0.96
        case .large: return 1
        case .xLarge: return 1.1
        case .xxLarge: return 1.2
        default: return 1.3
        }
    }

    private func face(_ look: HeinzelCardLook) -> HeinzelCardFace? {
        guard case .card(_, let faces, _, _) = entry.shown else { return nil }
        return HeinzelCardPage.face(in: faces, look: look)
    }

    private func tap(_ look: HeinzelCardLook) -> URL? {
        if case .message(.workspace) = entry.shown { return NativeRoute.workspaces.url }
        guard case .card(let card, _, _, _) = entry.shown, let scope = entry.scope else { return NativeRoute.workspace.url }
        return HeinzelCardRoute.url(scope: scope, card: card.id, target: face(look)?.opens ?? card.opens)
    }

    /// Never larger than it is shown, whatever was sent.
    static func small(_ data: Data, points: Double, scale: Double) -> Image? {
        guard HeinzelCardPictures.isPicture(data), let source = CGImageSourceCreateWithData(data as CFData, nil),
              let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let wide = properties[kCGImagePropertyPixelWidth] as? Int, let tall = properties[kCGImagePropertyPixelHeight] as? Int,
              (1...4096).contains(wide), (1...4096).contains(tall) else { return nil }
        let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                        kCGImageSourceThumbnailMaxPixelSize: Int(points * min(3, max(1, scale)))]
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary).map { Image(decorative: $0, scale: 1) }
    }
}

/// What the gallery shows before the first card is there.
enum HeinzelCardExample {
    static var card: HeinzelCard? {
        let time = Date.now.formatted(.iso8601)
        let bars = [3, 5, 2, 6, 4, 7, 5].enumerated().map { "[\"\($0.offset)\",\($0.element)]" }.joined(separator: ",")
        let face = """
            {"root":{"is":"column","parts":[{"is":"row","parts":[{"is":"icon","name":"sparkles","color":"accent"},{"is":"text","words":"Done today","role":"note","weight":"medium"}]},
            {"is":"number","value":5,"role":"hero"},{"is":"chart","form":"bars","mark":6,"grow":true,"series":[{"name":"Done","points":[\(bars)]}]}]}}
            """
        let body = """
            {"version":1,"workspace_id":"\(String(repeating: "0", count: 64))","generated_at":"\(time)","id":"example","title":"Example","maker":"Mika","revision":"1","faces":{"small":\(face),"medium":\(face)}}
            """
        return try? HeinzelCardReading.card(Data(body.utf8))
    }
}
