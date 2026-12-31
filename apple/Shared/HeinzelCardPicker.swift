import AppIntents
import Foundation
import WidgetKit

// MARK: - The picker

struct HeinzelCardEntity: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Widget"
    static let defaultQuery = HeinzelCardEntityQuery()

    /// `place/1` to `place/4`, or the workspace and the card.
    let id: String
    let name: String
    let detail: String

    var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)", subtitle: "\(detail)") }

    static func place(_ place: Int, _ list: HeinzelCardList?) -> HeinzelCardEntity {
        let chosen = list?.cards.filter(\.chosen) ?? []
        let now = chosen.count >= place ? "Now: " + chosen[place - 1].name : "Place \(place)"
        return HeinzelCardEntity(id: "place/\(place)", name: place == 1 ? "Let my Heinzels choose" : "Let my Heinzels choose, place \(place)", detail: now)
    }

    static func card(_ card: HeinzelCardListing, scope: String) -> HeinzelCardEntity {
        HeinzelCardEntity(id: scope + "/" + card.id, name: card.name,
                          detail: (card.maker.isEmpty ? "" : "from \(card.maker), ") + card.sizes.map(sizeName).joined(separator: ", "))
    }

    private static func sizeName(_ size: HeinzelCardSize) -> String {
        switch size {
        case .small: return "small"
        case .medium: return "medium"
        case .large: return "large"
        case .extraLarge: return "extra large"
        case .circular, .rectangular, .inline: return "Lock Screen (\(size.rawValue))"
        }
    }

    static func choice(_ id: String, scope: String?) -> HeinzelCardStore.Choice? {
        if let place = id.wholeMatch(of: /place\/([1-4])/).flatMap({ Int($0.1) }) { return .place(place) }
        guard let scope, id.hasPrefix(scope + "/") else { return nil }
        let card = String(id.dropFirst(scope.count + 1))
        return HeinzelCardReading.isID(card) ? .card(card) : nil
    }
}

struct HeinzelCardEntityQuery: EntityStringQuery {
    func entities(for identifiers: [String]) async throws -> [HeinzelCardEntity] {
        // A chosen card stays chosen while hz cannot be reached and after it was taken away: the widget says which.
        let known = await all()
        return identifiers.prefix(50).compactMap { id in
            known.first { $0.id == id } ?? (HeinzelCardEntity.choice(id, scope: String(id.prefix(64))) == nil
                ? nil : HeinzelCardEntity(id: id, name: "Not available", detail: "Taken away, or from another workspace"))
        }
    }

    func suggestedEntities() async throws -> [HeinzelCardEntity] { await all() }

    func entities(matching string: String) async throws -> [HeinzelCardEntity] {
        await all().filter { $0.name.localizedStandardContains(string) || $0.detail.localizedStandardContains(string) }
    }

    /// A widget added without choosing shows something at once.
    func defaultResult() async -> HeinzelCardEntity? { .place(1, HeinzelCardStore.current()?.list()) }

    private func all() async -> [HeinzelCardEntity] {
        let list = await HeinzelCardSource.list()
        let scope = HeinzelCardStore.current()?.folder.lastPathComponent
        return (1...HeinzelCardList.places).map { .place($0, list) } + (scope.map { scope in (list?.cards ?? []).map { .card($0, scope: scope) } } ?? [])
    }
}

struct SelectHeinzelCardIntent: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Choose a widget"
    /// Only the widget's own settings use it. Siri, Shortcuts and Spotlight never offer the names of cards.
    static let isDiscoverable = false

    @Parameter(title: "Widget") var card: HeinzelCardEntity?
}

// MARK: - Where the cards come from

/// iPhone, iPad and a Mac whose widget has a credential of its own ask hz; every other Mac shows what the app laid down.
enum HeinzelCardSource {
    @MainActor private static func capture() -> (credential: WidgetCredential, scope: String)? {
        guard WidgetCredentialStore.enrollmentEnabled, let store = WidgetCredentialStore.configured() else { return nil }
        if let capture = store.capture(), let scope = capture.activation.scope { return (capture.credential, scope) }
        guard let replaced = store.replaced(), let scope = replaced.scope else { return nil }
        return (replaced.credential, scope)
    }

    static func list() async -> HeinzelCardList? {
        guard let capture = await capture(), let cards = HeinzelCardStore.shared(scope: capture.scope) else { return HeinzelCardStore.current()?.list() }
        let answer = await HeinzelCardClient(credential: capture.credential).list()
        guard HeinzelCardStore.current()?.folder == cards.folder else { return nil }
        return HeinzelCardUpdate(store: cards, workspaceID: capture.credential.workspaceID).take(list: answer)
    }

    /// nil: this process cannot ask; the kept card is all there is.
    static func update(_ choice: HeinzelCardStore.Choice, in scope: String) async -> HeinzelCardUpdate.Outcome? {
        // First of all: a renewal whose answer was lost is taken up here also when the one before has run out.
        await WidgetRenewal.keepUp()
        // The user may have picked a different workspace during renewal. Keep this choice with
        // its original workspace, including before any local cleanup or request is made.
        guard let held = await capture(), held.scope == scope,
              let cards = HeinzelCardStore.shared(scope: scope) else { return nil }
        cards.wipeOthers()
        func ask(_ credential: WidgetCredential) async -> HeinzelCardUpdate.Outcome {
            let client = HeinzelCardClient(credential: credential)
            return await HeinzelCardUpdate(store: cards, workspaceID: credential.workspaceID)
                .card(choice, ask: { await client.card(choice, tag: $0) }, picture: { await client.picture($0) })
        }
        var outcome = await ask(held.credential)
        // Renewed meanwhile by the app or by another widget: once more with the newer one.
        if outcome == .refused, let newer = await capture(), newer.scope == held.scope, newer.credential.token != held.credential.token {
            outcome = await ask(newer.credential)
        }
        guard outcome == .refused else { return outcome }
        // The app or another widget is just being given a new one: the kept card stays meanwhile.
        if let url = ActivityWidgetData.sharedCatalogURL(), ActivityCatalog.pendingEnrollment(url: url) != nil { return .unreachable }
        // An older hz refuses every route it does not know. Only the status widgets' own question, which each hz
        // answers, tells whether the sign-in is over; it then also ends the credential.
        if case .permitted = await WidgetTimelineRefresh.shared.refreshIfConfigured() { return .notYet }
        if HeinzelCardStore.current() == nil { HeinzelCardStore.wipe(root: HeinzelCardStore.sharedRoot) }
        return .refused
    }
}
