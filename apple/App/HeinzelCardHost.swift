import Foundation
import WidgetKit
#if os(macOS)
import notify
#endif

/// The app's side of the widget "From my Heinzels".
@MainActor enum HeinzelCardHost {
    /// Call once at launch, before any scene: a button of a widget may be what launched the app.
    static func install() {
        #if os(iOS)
        HeinzelCardPressing.send = { press, scope in
            guard let url = ActivityWidgetData.sharedCatalogURL(), let activation = ActivityCatalog.activation(url: url),
                  activation.scope == scope, let origin = URL(string: activation.endpoint) else { return nil }
            let request: URLRequest
            if let signer = DeviceActionSigner.ready(workspace: activation.endpoint) {
                guard let client = DeviceActionClient(origin: origin, signer: signer),
                      let signed = try? client.request(HeinzelCardPress.action, body: press.body, timeout: 8) else { return nil }
                request = signed
            } else {
                guard let signedIn = PhoneCountdown.sharedSignIn(),
                      let page = signedIn.cardPress(press.body, at: origin, scope: scope) else { return nil }
                request = page
            }
            return await HeinzelCardClient.send(request, most: HeinzelCardReading.maxBytes)
        }
        #else
        HeinzelCardMacFeed.shared.listen()
        #endif
    }

    #if os(iOS)
    /// The page of `endpoint` is open and paired; `fingerprint` names the pairing. The widget then keeps its reading
    /// credential up by itself (WidgetRenewal), and asks anew when it already said that the app must be opened.
    static func opened(endpoint: String, fingerprint: String, before: ActivityCatalog.Activation?, issued: Bool) {
        guard let active = ActivityWidgetData.currentActivation(), active.endpoint == endpoint, active.credentialGeneration != nil,
              let cards = HeinzelCardStore.shared(scope: active.scope) else { return }
        let told = cards.renewal?.openBy.map { $0.timeIntervalSinceNow < HeinzelCardStore.Renewal.told } ?? true
        cards.opened(fingerprint)
        if issued {
            cards.change(fingerprint) {
                $0.issued = .now
                if let before { $0.follow(before.id, by: active.id) }
            }
        }
        if told {
            cards.change(fingerprint) { $0.asked = nil }
            changed()
        }
    }
    #endif

    #if os(iOS)
    /// Whether the open page gives the widgets a new credential now although the one they have still reads: once each
    /// time the app is opened. Whoever holds a copy of the one before has nothing then.
    static func pageIsDue(_ active: ActivityCatalog.Activation?, after pause: TimeInterval) -> Bool {
        guard let active, active.credentialGeneration != nil else { return false }
        let issued = HeinzelCardStore.shared(scope: active.scope)?.renewal?.issued
        return issued.map { abs($0.timeIntervalSinceNow) >= pause } ?? true
    }
    #endif

    /// The page says hz changed a card. iPhone and iPad widgets then ask themselves; on a Mac the app fetches first.
    static func changed() {
        #if os(macOS)
        Task { await HeinzelCardMacFeed.shared.refresh() }
        #else
        WidgetCenter.shared.reloadTimelines(ofKind: ActivityWidgetData.cardsKind)
        #endif
    }

    /// A tap on a card: an address is looked up in the card kept here, never taken from the link.
    static func destination(_ url: URL) -> HeinzelCardRoute.Destination? {
        HeinzelCardRoute.destination(url) { HeinzelCardStore.current()?.folder.lastPathComponent == $0 ? HeinzelCardStore.shared(scope: $0) : nil }
    }
}

#if os(macOS)
/// A Mac's widget has neither network nor credential: the app asks through its signed-in page and lays the answers
/// where the widget reads them, as it does for the status widgets.
@MainActor final class HeinzelCardMacFeed {
    static let shared = HeinzelCardMacFeed()

    /// One question to hz through the page: path, query, the kept tag, and a body for a press.
    typealias Ask = @MainActor (_ name: String, _ query: [URLQueryItem], _ tag: String?, _ body: Data?, _ most: Int) async -> HeinzelCardMacPress.Answered?

    /// The page that may ask now and the workspace it belongs to.
    var page: (() -> (scope: String, ask: Ask)?)?
    var store: (String) -> HeinzelCardStore? = { HeinzelCardStore.shared(scope: $0) }
    var root: () -> URL? = { HeinzelCardStore.sharedRoot }
    var reload: () -> Void = { WidgetCenter.shared.reloadTimelines(ofKind: ActivityWidgetData.cardsKind) }
    /// What the widgets on this Mac show; nil when the system does not say, then every card is fetched.
    var wanted: () async -> Set<HeinzelCardStore.Choice>? = HeinzelCardMacFeed.placed

    private var token: Int32 = NOTIFY_TOKEN_INVALID
    private var running = false
    private var again = false

    func listen() {
        guard token == NOTIFY_TOKEN_INVALID else { return }
        notify_register_dispatch(HeinzelCardMacPress.called, &token, .main) { _ in
            Task { @MainActor in await HeinzelCardMacFeed.shared.answerPresses() }
        }
    }

    func answerPresses() async {
        for asked in HeinzelCardMacPress.waiting(root: root()) {
            guard let page = page?(), page.scope == asked.scope,
                  let answer = await page.ask("my-widget-press", [], nil, asked.press.body, HeinzelCardReading.maxBytes) else { continue }
            HeinzelCardMacPress.answer(asked.press, answer, root: root())
        }
    }

    /// Fetches the picker's list and the cards somebody placed; one run at a time, and once more when asked meanwhile.
    func refresh() async {
        guard !running else { again = true; return }
        running = true
        defer { running = false }
        repeat {
            again = false
            await fetch()
        } while again
    }

    private func fetch() async {
        guard let page = page?(), let store = store(page.scope) else { return }
        store.wipeOthers()
        let version = URLQueryItem(name: "version", value: String(HeinzelCardReading.version))
        @MainActor @Sendable func ask(_ name: String, _ query: [URLQueryItem], _ tag: String?, _ most: Int) async -> HeinzelCardAnswer {
            guard let answer = await page.ask(name, query, tag, nil, most) else { return .unreachable }
            return HeinzelCardAnswer(status: answer.status, body: answer.body, tag: answer.tag)
        }
        let before = store.list()
        let list = HeinzelCardUpdate(store: store, workspaceID: nil).take(list: await ask("my-widget-cards", [version], nil, HeinzelCardReading.maxBytes))
        guard let list, self.page?()?.scope == page.scope else { return }
        let update = HeinzelCardUpdate(store: store, workspaceID: list.workspaceID)
        let everything = Set(list.cards.map { HeinzelCardStore.Choice.card($0.id) } + (1...HeinzelCardList.places).map { .place($0) })
        var different = before != list
        for choice in await wanted() ?? everything {
            let old = store.card(for: choice)
            let outcome = await update.card(choice, ask: { await ask("my-widget-card", [version, HeinzelCardClient.query(choice)], $0, HeinzelCardReading.maxBytes) },
                                            picture: { await ask("my-widget-picture", [URLQueryItem(name: "id", value: $0)], nil, HeinzelCardPictures.maxBytes) })
            let new = store.card(for: choice)
            if outcome != .unreachable, old?.kept.body != new?.kept.body || Self.wasOld(old?.card, old?.kept.seen) { different = true }
        }
        // A widget is drawn anew only for something new: the system counts how often.
        if different { reload() }
    }

    /// It stood there with its age, so the good news is worth a redraw as well.
    private static func wasOld(_ card: HeinzelCard?, _ seen: Date?) -> Bool {
        guard let card, seen != nil else { return false }
        return card.freshUntil.map { $0 <= .now } ?? false
    }

    static func placed() async -> Set<HeinzelCardStore.Choice>? {
        await withCheckedContinuation { done in
            WidgetCenter.shared.getCurrentConfigurations { result in
                guard case .success(let widgets) = result else { return done.resume(returning: nil) }
                let cards = widgets.filter { $0.kind == ActivityWidgetData.cardsKind }
                done.resume(returning: Set(cards.compactMap { widget in
                    let id = widget.widgetConfigurationIntent(of: SelectHeinzelCardIntent.self)?.card?.id ?? "place/1"
                    return HeinzelCardEntity.choice(id, scope: String(id.prefix(64)))
                }))
            }
        }
    }
}
#endif
