import AppIntents
import Foundation
import WidgetKit
#if os(macOS)
import notify
#endif

/// What a press sends: which button of which card, and an id of its own so that the same press never counts twice.
struct HeinzelCardPress: Codable, Equatable, Sendable {
    static let action = "widget-press"

    let id: String
    let revision: String
    let key: String
    let press: String

    init(card: String, revision: String, key: String, press: String = UUID().uuidString.lowercased()) {
        (id, self.revision, self.key, self.press) = (card, revision, key, press)
    }

    var body: Data {
        (try? JSONSerialization.data(withJSONObject: ["id": id, "revision": revision, "key": key, "press": press], options: .sortedKeys)) ?? Data()
    }
}

/// How a press leaves this process: signed with the device's action key on iPhone and iPad (in the app, which alone
/// has the key), through the running app on a Mac. nil: there is no way now, so nothing is sent.
@MainActor enum HeinzelCardPressing {
    static var send: ((HeinzelCardPress, _ scope: String) async -> HeinzelCardAnswer?)? = usual

    private static var usual: ((HeinzelCardPress, _ scope: String) async -> HeinzelCardAnswer?)? {
        #if os(macOS)
        return { await HeinzelCardMacPress.ask($0, scope: $1, root: HeinzelCardStore.sharedRoot) }
        #else
        return nil
        #endif
    }

    /// Shows at once what hz said the press will lead to, then what hz answers. A press that did not arrive is shown
    /// as not counted; it is never sent again by itself.
    static func perform(scope: String, card id: String, revision: String, key: String,
                        store: HeinzelCardStore?, now: () -> Date = { .now },
                        reload: () -> Void = { WidgetCenter.shared.reloadTimelines(ofKind: ActivityWidgetData.cardsKind) }) async {
        guard let store, let card = store.card(for: .card(id), now: now())?.card, let button = card.button(key) else { return reload() }
        store.press(.init(revision: revision, expect: button.expect, at: now()), card: id)
        reload()
        let answer = await send?(HeinzelCardPress(card: id, revision: revision, key: key), scope)
        switch answer {
        case .fresh(let data, let tag)?:
            guard let card = try? HeinzelCardReading.card(data, now: now()), card.id == id, card.workspaceID == Self.workspace(of: store, id),
                  (try? store.keep(data, for: .card(id), tag: tag, seen: now())) != nil else { store.lost(id); break }
        case .gone?: store.drop(.card(id))
        // The button does something else by now: the card is asked for again, and this press did not count.
        case .changed?, .empty?, .notYet?, .refused?, .unreachable?, .unchanged?, nil: store.lost(id)
        }
        reload()
    }

    /// The workspace the kept card came from; an answer from another one is not taken.
    private static func workspace(of store: HeinzelCardStore, _ id: String) -> String? { store.card(for: .card(id))?.card.workspaceID }
}

/// A button of a card. Two of them, since only the kind of an intent can ask for the device to be unlocked first: the
/// second is for cards with private parts.
struct HeinzelCardPressIntent: AppIntent {
    static let title: LocalizedStringResource = "Press a button of a widget"
    static let isDiscoverable = false
    static let openAppWhenRun = false

    @Parameter(title: "Workspace") var scope: String
    @Parameter(title: "Widget") var card: String
    @Parameter(title: "Version") var revision: String
    @Parameter(title: "Button") var key: String

    init() {}
    init(scope: String, card: String, revision: String, key: String) {
        (self.scope, self.card, self.revision, self.key) = (scope, card, revision, key)
    }

    func perform() async throws -> some IntentResult {
        await HeinzelCardPressing.perform(scope: scope, card: card, revision: revision, key: key, store: HeinzelCardStore.shared(scope: scope))
        return .result()
    }
}

struct HeinzelCardPrivatePressIntent: AppIntent {
    static let title: LocalizedStringResource = "Press a button of a private widget"
    static let isDiscoverable = false
    static let openAppWhenRun = false
    static let authenticationPolicy: IntentAuthenticationPolicy = .requiresAuthentication

    @Parameter(title: "Workspace") var scope: String
    @Parameter(title: "Widget") var card: String
    @Parameter(title: "Version") var revision: String
    @Parameter(title: "Button") var key: String

    init() {}
    init(scope: String, card: String, revision: String, key: String) {
        (self.scope, self.card, self.revision, self.key) = (scope, card, revision, key)
    }

    func perform() async throws -> some IntentResult {
        await HeinzelCardPressing.perform(scope: scope, card: card, revision: revision, key: key, store: HeinzelCardStore.shared(scope: scope))
        return .result()
    }
}

#if os(iOS)
// The system performs these in the app's process, where the action key is; the widget only draws the button.
extension HeinzelCardPressIntent: LiveActivityIntent {}
extension HeinzelCardPrivatePressIntent: LiveActivityIntent {}
#endif

extension HeinzelCardStore {
    static var sharedRoot: URL? { ActivityWidgetData.sharedCards() }

    static func shared(scope: String?) -> HeinzelCardStore? { HeinzelCardStore(root: sharedRoot, scope: scope) }

    /// The workspace whose cards may be shown now, also while its sign-in is being renewed; none once it was revoked.
    static func current() -> HeinzelCardStore? {
        guard let url = ActivityWidgetData.sharedCatalogURL() else { return nil }
        if WidgetCredentialStore.enrollmentEnabled {
            guard ActivityCatalog.pendingCleanup(url: url) == nil else { return nil }
            return shared(scope: (ActivityCatalog.activation(url: url) ?? ActivityCatalog.pendingEnrollment(url: url)?.previous)?.scope)
        }
        return shared(scope: ActivityWidgetData.read()?.workspaceScope)
    }
}

#if os(macOS)
/// On a Mac the widget has no network and no key. It lays the press into the shared folder, calls the running app and
/// waits for its answer; without one the press is taken back, so it cannot count later.
enum HeinzelCardMacPress {
    static let called = "team.heinzel.apple.card-press"
    static let patience: TimeInterval = 8

    struct Asked: Codable, Equatable { let press: HeinzelCardPress; let scope: String; let until: Date }
    struct Answered: Codable, Equatable { let status: Int; let body: Data; let tag: String? }

    static func file(_ name: String, _ root: URL) -> URL { root.appending(path: name) }

    static func ask(_ press: HeinzelCardPress, scope: String, root: URL?, patience: TimeInterval = patience,
                    call: () -> Void = { notify_post(called) }) async -> HeinzelCardAnswer? {
        guard let root else { return nil }
        let asked = file("asked-\(press.press).json", root), answered = file("answered-\(press.press).json", root)
        defer { for file in [asked, answered] { try? FileManager.default.removeItem(at: file) } }
        let until = Date.now.addingTimeInterval(patience)
        guard (try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)) != nil,
              let data = try? JSONEncoder().encode(Asked(press: press, scope: scope, until: until)),
              (try? data.write(to: asked, options: .atomic)) != nil else { return nil }
        call()
        while Date.now < until {
            if let data = try? Data(contentsOf: answered), let answer = try? JSONDecoder().decode(Answered.self, from: data) {
                return HeinzelCardAnswer(status: answer.status, body: answer.body, tag: answer.tag)
            }
            guard (try? await Task.sleep(for: .milliseconds(100))) != nil else { return nil }
        }
        return nil
    }

    /// In the app: each press waiting now, once. Taking it out of the folder first is what makes it once.
    static func waiting(root: URL?, now: Date = .now) -> [Asked] {
        guard let root, let files = try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil) else { return [] }
        return files.filter { $0.lastPathComponent.hasPrefix("asked-") }.compactMap { file in
            guard let data = try? Data(contentsOf: file), (try? FileManager.default.removeItem(at: file)) != nil,
                  let asked = try? JSONDecoder().decode(Asked.self, from: data), asked.until > now,
                  asked.until.timeIntervalSince(now) <= patience + 1 else { return nil }
            return asked
        }
    }

    static func answer(_ press: HeinzelCardPress, _ answered: Answered, root: URL?) {
        guard let root, press.press.wholeMatch(of: /[a-f0-9-]{36}/) != nil, let data = try? JSONEncoder().encode(answered) else { return }
        try? data.write(to: file("answered-\(press.press).json", root), options: .atomic)
    }
}
#endif
