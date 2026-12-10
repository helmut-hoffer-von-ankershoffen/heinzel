#if os(macOS)
import Foundation

// The menu bar's registry, pure data and pure functions (no AppKit, no SwiftUI), so a probe checks it without the
// app. A feature is one `MenuBarFeatureSpec` constant listed in `MenuBarFeatureSpecs.all`; a plugin's section is a
// `MenuBarPluginSection` the workspace's page reports. Settings rows, the window's sections, their order and their
// preferences follow from those two. The right-click menu is fixed (`MenuBarMenuModel`).

/// Where in the large window a section sits. `menuOnly` and `top` are chrome that is not a section.
enum MenuBarPlace: String, Codable, CaseIterable { case top, chat, meetings, plugins, menuOnly }

/// The plain data of one feature. `preferenceKey` nil means it cannot be switched off.
struct MenuBarFeatureSpec: Identifiable, Equatable {
    let id: String
    let title: String
    let detail: String
    let place: MenuBarPlace
    let order: Int
    let preferenceKey: String?
    let defaultOn: Bool
    /// The plugin that provides it; nil for what the app itself draws.
    var origin: String?

    func isOn(_ defaults: UserDefaults) -> Bool {
        guard let preferenceKey else { return true }
        return defaults.object(forKey: preferenceKey) as? Bool ?? defaultOn
    }

    static func key(_ id: String) -> String { "menuBarFeature.\(id)" }
}

enum MenuBarFeatureSpecs {
    static let chat = MenuBarFeatureSpec(
        id: "chat", title: "Chat", detail: "Who you write to, and the message field.",
        place: .chat, order: 10, preferenceKey: nil, defaultOn: true)
    static let needs = MenuBarFeatureSpec(
        id: "needs", title: "Needs you", detail: "What waits for your approval.",
        place: .chat, order: 20, preferenceKey: MenuBarFeatureSpec.key("needs"), defaultOn: true)
    static let roster = MenuBarFeatureSpec(
        id: "roster", title: "Heinzels", detail: "Who is awake and who is waiting for you.",
        place: .chat, order: 30, preferenceKey: MenuBarFeatureSpec.key("roster"), defaultOn: true)
    static let meetings = MenuBarFeatureSpec(
        id: "meetings", title: "Meetings", detail: "The meeting now or next, and the one after.",
        place: .meetings, order: 40, preferenceKey: MenuBarFeatureSpec.key("meetings"), defaultOn: true)
    static let calendar = MenuBarFeatureSpec(
        id: "calendar", title: "Calendar", detail: "Your day and week.",
        place: .meetings, order: 50, preferenceKey: MenuBarFeatureSpec.key("calendar"), defaultOn: true)
    static let countdown = MenuBarFeatureSpec(
        id: "countdown", title: "Time beside the icon", detail: "The time left in your meeting, and the countdown while its window is put away.",
        place: .top, order: 60, preferenceKey: MenuBarFeatureSpec.key("countdown"), defaultOn: true)
    static let open = MenuBarFeatureSpec(
        id: "open", title: "Open Heinzel", detail: "The way into the app.",
        place: .top, order: 70, preferenceKey: nil, defaultOn: true)
    static let workspaces = MenuBarFeatureSpec(
        id: "workspaces", title: "Workspaces", detail: "Switch between workspaces.",
        place: .menuOnly, order: 80, preferenceKey: nil, defaultOn: true)

    /// Every built-in feature, sorted by order.
    static let all: [MenuBarFeatureSpec] = [chat, needs, roster, meetings, calendar, countdown, open, workspaces]
        .sorted { $0.order < $1.order }

    /// The built-in sections of the window that can be switched off and ordered in Settings.
    static var sections: [MenuBarFeatureSpec] {
        all.filter { ($0.place == .chat || $0.place == .meetings) && $0.preferenceKey != nil }
    }

    static func spec(_ id: String) -> MenuBarFeatureSpec? { all.first { $0.id == id } }
}

/// A section a plugin's widget offers, as the workspace's page reports it.
struct MenuBarPluginSection: Codable, Equatable {
    let id: String
    let title: String
    let plugin: String?
    let size: String
    let order: Int
}

/// The owner's choice for one section: its place in the order and whether it shows. A plugin section the workspace
/// stopped listing is kept (greyed in Settings) for 30 reads of the catalogue, then dropped.
struct MenuBarSectionChoice: Codable, Equatable {
    let id: String
    var on: Bool
    var missed = 0

    init(id: String, on: Bool, missed: Int = 0) {
        self.id = id
        self.on = on
        self.missed = missed
    }

    init(from decoder: any Decoder) throws {
        let values = try decoder.container(keyedBy: Keys.self)
        id = try values.decode(String.self, forKey: .id)
        on = try values.decode(Bool.self, forKey: .on)
        missed = try values.decodeIfPresent(Int.self, forKey: .missed) ?? 0
    }

    private enum Keys: String, CodingKey { case id, on, missed }
}

enum MenuBarSections {
    static let key = "menuBarSections"
    static let widgetPrefix = "widget:"
    /// How many reads of the catalogue a vanished plugin section survives.
    static let keepReads = 30
    /// Plugin sections on beyond this many are not offered on by default.
    static let defaultPluginLimit = 6

    static func catalogueKey(scope: String) -> String { "menuBarSectionCatalogue.\(scope)" }

    static func place(of id: String) -> MenuBarPlace {
        if id.hasPrefix(widgetPrefix) { return .plugins }
        return MenuBarFeatureSpecs.spec(id)?.place ?? .menuOnly
    }

    /// "widget:clock:zones" is what the app keeps; the page knows "clock:zones".
    static func widgetID(_ module: String) -> String { widgetPrefix + module }

    /// The saved choices with what is new: saved entries keep order and state; a built-in not yet saved joins by its
    /// order, on by its default; a plugin section not yet saved joins by the widget's order, on when it is the first
    /// section of its plugin on this Mac and no more than six plugin sections are on, off otherwise. A saved plugin
    /// section the catalogue no longer lists counts one miss; after 30 it is dropped. `read` is false when the
    /// catalogue was not read (nothing vanishes then).
    static func merged(saved: [MenuBarSectionChoice], builtIn: [MenuBarFeatureSpec], plugins: [MenuBarPluginSection],
                       read: Bool = true) -> [MenuBarSectionChoice] {
        var result: [MenuBarSectionChoice] = []
        let listed = Set(plugins.map { widgetID($0.id) })
        for choice in saved {
            if choice.id.hasPrefix(widgetPrefix) {
                var kept = choice
                if listed.contains(choice.id) { kept.missed = 0 } else if read { kept.missed += 1 }
                if kept.missed > keepReads { continue }
                result.append(kept)
            } else if builtIn.contains(where: { $0.id == choice.id }) {
                result.append(choice)
            }
        }
        for spec in builtIn.sorted(by: { $0.order < $1.order }) where !result.contains(where: { $0.id == spec.id }) {
            result.append(MenuBarSectionChoice(id: spec.id, on: spec.defaultOn))
        }
        let origins = Dictionary(uniqueKeysWithValues: plugins.map { (widgetID($0.id), $0.plugin) })
        for section in plugins.sorted(by: { ($0.order, $0.id) < ($1.order, $1.id) })
        where !result.contains(where: { $0.id == widgetID(section.id) }) {
            let mine = widgetID(section.id)
            let sibling = result.contains { $0.on && $0.id.hasPrefix(widgetPrefix) && origins[$0.id] == section.plugin }
            let on = !sibling && pluginCount(result) < defaultPluginLimit
            result.append(MenuBarSectionChoice(id: mine, on: on))
        }
        return result
    }

    /// The ids switched on in one place, in order.
    static func ids(_ choices: [MenuBarSectionChoice], place: MenuBarPlace) -> [String] {
        choices.filter { $0.on && self.place(of: $0.id) == place }.map(\.id)
    }

    /// The page's ids for a place: the ids switched on, without the app's prefix. The panel event sends this array;
    /// the page's `heinzel:panel` handler maps over it (a joined string broke the plugins column in 0.9.78).
    static func pageIDs(_ choices: [MenuBarSectionChoice], place: MenuBarPlace) -> [String] {
        ids(choices, place: place).map { $0.hasPrefix(widgetPrefix) ? String($0.dropFirst(widgetPrefix.count)) : $0 }
    }

    /// The page's query value for a place: `pageIDs`, comma separated.
    static func query(_ choices: [MenuBarSectionChoice], place: MenuBarPlace) -> String {
        pageIDs(choices, place: place).joined(separator: ",")
    }

    /// Moves a choice up (negative) or down inside its own place; the others keep their places.
    static func moved(_ choices: [MenuBarSectionChoice], id: String, by step: Int) -> [MenuBarSectionChoice] {
        guard step != 0, choices.contains(where: { $0.id == id }) else { return choices }
        let mine = place(of: id)
        let slots = choices.indices.filter { place(of: choices[$0].id) == mine }
        var items = slots.map { choices[$0] }
        guard let from = items.firstIndex(where: { $0.id == id }) else { return choices }
        let to = min(max(from + step, 0), items.count - 1)
        items.insert(items.remove(at: from), at: to)
        var result = choices
        for (slot, index) in slots.enumerated() { result[index] = items[slot] }
        return result
    }

    /// How many plugin sections are on: the layout falls to two columns at none.
    static func pluginCount(_ choices: [MenuBarSectionChoice]) -> Int { ids(choices, place: .plugins).count }

    static func isOn(_ id: String, in choices: [MenuBarSectionChoice]) -> Bool {
        choices.first { $0.id == id }?.on ?? MenuBarFeatureSpecs.spec(id)?.defaultOn ?? false
    }

    static func load(_ defaults: UserDefaults = .standard) -> [MenuBarSectionChoice] {
        defaults.data(forKey: key).flatMap { try? JSONDecoder().decode([MenuBarSectionChoice].self, from: $0) } ?? []
    }

    static func save(_ choices: [MenuBarSectionChoice], _ defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(choices) { defaults.set(data, forKey: key) }
    }

    static func loadCatalogue(scope: String, _ defaults: UserDefaults = .standard) -> [MenuBarPluginSection] {
        defaults.data(forKey: catalogueKey(scope: scope))
            .flatMap { try? JSONDecoder().decode([MenuBarPluginSection].self, from: $0) } ?? []
    }

    static func saveCatalogue(_ sections: [MenuBarPluginSection], scope: String, _ defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(sections) { defaults.set(data, forKey: catalogueKey(scope: scope)) }
    }
}

// MARK: - Needs you

/// One thing that waits for the owner: a Heinzel's proposed check-in schedule (`schedule`, from the page) or a
/// countdown message waiting for approval (`draft`, native).
struct MenuBarNeed: Codable, Equatable, Identifiable {
    let id: String
    let kind: String
    let session: String?
    let name: String
    let title: String
    let detail: String
    let rev: String

    var isDraft: Bool { kind == "draft" }
}

/// "Not now" on a check-in item: hidden until its proposal changes or the day ends.
struct MenuBarSnooze: Codable, Equatable {
    let rev: String
    let day: String
}

enum MenuBarNeeds {
    static let limit = 3
    static let snoozeKey = "menuBarNeedsSnoozed"

    static func dayKey(_ now: Date, calendar: Calendar = .current) -> String {
        let parts = calendar.dateComponents([.year, .month, .day], from: now)
        return "\(parts.year ?? 0)-\(parts.month ?? 0)-\(parts.day ?? 0)"
    }

    /// What the block shows: the countdown draft first, then the proposals as the page listed them (oldest first),
    /// snoozed ones left out, at most three; `more` counts the rest.
    static func shown(page: [MenuBarNeed], draft: MenuBarNeed?, snoozed: [String: MenuBarSnooze], now: Date,
                      calendar: Calendar = .current) -> (items: [MenuBarNeed], more: Int) {
        let today = dayKey(now, calendar: calendar)
        let proposals = page.filter { need in
            guard let hold = snoozed[need.id] else { return true }
            return !(hold.rev == need.rev && hold.day == today)
        }
        let all = (draft.map { [$0] } ?? []) + proposals
        return (Array(all.prefix(limit)), max(all.count - limit, 0))
    }

    static func snooze(_ need: MenuBarNeed, into table: [String: MenuBarSnooze], now: Date,
                       calendar: Calendar = .current) -> [String: MenuBarSnooze] {
        var table = table
        table[need.id] = MenuBarSnooze(rev: need.rev, day: dayKey(now, calendar: calendar))
        return table
    }

    static func loadSnoozed(_ defaults: UserDefaults = .standard) -> [String: MenuBarSnooze] {
        defaults.data(forKey: snoozeKey).flatMap { try? JSONDecoder().decode([String: MenuBarSnooze].self, from: $0) } ?? [:]
    }

    static func saveSnoozed(_ table: [String: MenuBarSnooze], _ defaults: UserDefaults = .standard) {
        if let data = try? JSONEncoder().encode(table) { defaults.set(data, forKey: snoozeKey) }
    }
}

// MARK: - The right-click menu

/// A row of the right-click and Dock menus.
enum MenuBarMenuItem: Equatable {
    case action(id: String, title: String, subtitle: String? = nil, symbol: String? = nil, key: String? = nil,
                enabled: Bool = true, help: String? = nil)
    case toggle(id: String, title: String, on: Bool, symbol: String? = nil, enabled: Bool = true, help: String? = nil)
    case header(String)
    case separator
}

/// One workspace row of the menu, as plain values.
struct MenuBarWorkspaceRow: Equatable {
    var id: String            // "local" or "recent:<address>"
    var title: String
    var symbol: String
    var current: Bool
    var help: String?
}

/// Plain values the app copies out of its model; the probe builds it by hand.
struct MenuBarMenuState: Equatable {
    /// "Mini (This Mac) · Up to date": the second line of "Open Heinzel".
    var openLine = "Offline"
    var workspaces: [MenuBarWorkspaceRow] = []
    var canSwitch = true
}

enum MenuBarMenuModel {
    static let switchHelp = "Finish or clear your workspace link before switching workspaces."
    static let settingsLine = "Menu bar, shortcut, start at login"

    /// The five rows of the design: Open Heinzel, the workspaces with their manage row, Settings, Quit. Nothing else.
    static func items(_ state: MenuBarMenuState) -> [MenuBarMenuItem] {
        var result: [MenuBarMenuItem] = [
            .action(id: "open", title: "Open Heinzel", subtitle: state.openLine, help: "Open the Heinzel window"),
            .separator, .header("Workspace"),
        ]
        for row in state.workspaces {
            result.append(.toggle(id: "workspace.\(row.id)", title: row.title, on: row.current, symbol: row.symbol,
                                  enabled: state.canSwitch, help: state.canSwitch ? row.help : switchHelp))
        }
        result.append(.action(id: "workspace.manage", title: "Add or remove workspaces…", enabled: state.canSwitch,
                              help: state.canSwitch ? nil : switchHelp))
        result += [
            .separator,
            .action(id: "settings", title: "Settings…", subtitle: settingsLine, key: ","),
            .action(id: "quit", title: "Quit Heinzel", key: "q"),
        ]
        return result
    }

    /// The Dock menu: a verb for the icon, then Settings.
    static func dockItems(shown: Bool) -> [MenuBarMenuItem] {
        [.action(id: "visibility", title: shown ? "Hide Icon from Menu Bar…" : "Show Icon in Menu Bar"),
         .action(id: "settings", title: "Settings…")]
    }

    /// "Up to date", "Working", "1 waiting for you", "Offline" or "Out of date" from `MacMenuStatus`'s case name.
    static func statusPill(status: String, waiting: Int) -> String {
        switch status {
        case "healthy": "Up to date"
        case "working": "Working"
        case "attention": waiting > 0 ? "\(waiting) waiting for you" : "Needs attention"
        case "stale": "Out of date"
        default: "Offline"
        }
    }

    /// What "Needs attention" is about, and whose chat fixes it: each Heinzel that is stuck, waits for the person or is
    /// overloaded, by name; otherwise the count waiting. Nil when nothing needs attention.
    struct Attention: Equatable {
        let text: String
        /// The Heinzel to open; nil opens the app.
        let heinzel: String?
    }

    static func attention(heinzels: [(id: String, name: String, activity: String?)], waiting: Int) -> Attention? {
        let words: [String: String] = ["stuck": "is stuck", "waiting_for_you": "is waiting for you", "overloaded": "is overloaded"]
        let named = heinzels.compactMap { item in words[item.activity ?? ""].map { (id: item.id, text: "\(item.name) \($0)") } }
        if let first = named.first {
            let shown = named.prefix(2).map(\.text).joined(separator: ", ")
            let more = named.count > 2 ? ", +\(named.count - 2) more" : ""
            return Attention(text: shown + more, heinzel: first.id)
        }
        return waiting > 0 ? Attention(text: "\(waiting) waiting for you", heinzel: nil) : nil
    }
}

/// When to remind a person once that the icon is hidden, and where they can bring it back.
enum MenuBarRecovery {
    static let remindedKey = "menuBarHiddenReminded"
    static func due(shown: Bool, reminded: Bool, loginLaunch: Bool) -> Bool { !shown && !reminded && !loginLaunch }
}
#endif
