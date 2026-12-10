// Probe for the menu bar's registry, section merge, needs block, right-click menu model and recovery rule. Compile with
// App/MenuBarFeatures.swift alone; it needs no app, no window and no network.
#if os(macOS)
import Foundation

func expect(_ condition: @autoclosure () -> Bool, _ message: @autoclosure () -> String) {
    precondition(condition(), message())
}

/// One compact line per row, so each fixture reads as the menu does: "[x]" checked, "!" disabled.
func describe(_ items: [MenuBarMenuItem]) -> [String] {
    items.map { item in
        switch item {
        case .separator: "---"
        case .header(let title): "# \(title)"
        case .action(let id, let title, let subtitle, _, let key, let enabled, _):
            "\(enabled ? "" : "!")\(id)|\(title)" + (subtitle.map { "|\($0)" } ?? "") + (key.map { "|⌘\($0)" } ?? "")
        case .toggle(let id, let title, let on, _, let enabled, _):
            "\(enabled ? "" : "!")\(id)|\(on ? "[x]" : "[ ]") \(title)"
        }
    }
}

func rows(_ extra: Bool = true) -> [MenuBarWorkspaceRow] {
    var list = [MenuBarWorkspaceRow(id: "local", title: "Mini (This Mac) — Online", symbol: "circle.fill", current: true, help: nil)]
    if extra {
        list.append(MenuBarWorkspaceRow(id: "recent:https://office.example", title: "Office — Online", symbol: "circle.fill",
                                        current: false, help: "https://office.example"))
    }
    return list
}

func plugin(_ id: String, _ origin: String, order: Int) -> MenuBarPluginSection {
    MenuBarPluginSection(id: id, title: id, plugin: origin, size: "medium", order: order)
}

func need(_ id: String, kind: String = "schedule", rev: String = "1") -> MenuBarNeed {
    MenuBarNeed(id: id, kind: kind, session: kind == "draft" ? nil : id, name: id, title: "\(id) wants to check in",
                detail: "Weekdays 08:00", rev: rev)
}

@main
struct MenuBarFeaturesTests {
    static func main() {
        registry()
        sections()
        needs()
        menus()
        recovery()
        print("PASS menu bar features")
    }

    static func registry() {
        let all = MenuBarFeatureSpecs.all
        expect(Set(all.map(\.id)).count == all.count, "ids are not unique")
        let keys = all.compactMap(\.preferenceKey)
        expect(Set(keys).count == keys.count, "preference keys are not unique")
        expect(zip(all, all.dropFirst()).allSatisfy { $0.order < $1.order }, "orders are not strictly increasing")
        for id in ["chat", "open", "workspaces"] {
            expect(all.first { $0.id == id }?.preferenceKey == nil, "\(id) must not be switchable")
        }
        expect(MenuBarFeatureSpecs.sections.map(\.id) == ["needs", "roster", "meetings", "calendar"], "section rows")
        let suite = UserDefaults(suiteName: "MenuBarFeaturesTests.\(UUID())")!
        expect(MenuBarFeatureSpecs.calendar.isOn(suite), "a missing value is the default (on)")
        suite.set(false, forKey: MenuBarFeatureSpecs.calendar.preferenceKey!)
        expect(!MenuBarFeatureSpecs.calendar.isOn(suite), "the stored value wins")
        expect(MenuBarFeatureSpecs.chat.isOn(suite), "chat cannot be off")
        expect(MenuBarSections.catalogueKey(scope: "abc") == "menuBarSectionCatalogue.abc", "catalogue key")
        print("PASS registry")
    }

    static func sections() {
        let built = MenuBarFeatureSpecs.sections
        let plugins = [plugin("weather:weather-today", "Weather", order: 200), plugin("weather:forecast-today", "Weather", order: 210),
                       plugin("clock:zones", "World Clock", order: 100)]
        // First start: built-ins by order; the first section of each plugin is on, the second is off.
        let first = MenuBarSections.merged(saved: [], builtIn: built, plugins: plugins)
        expect(first.map(\.id) == ["needs", "roster", "meetings", "calendar", "widget:clock:zones",
                                   "widget:weather:weather-today", "widget:weather:forecast-today"], "first order \(first.map(\.id))")
        expect(first.map(\.on) == [true, true, true, true, true, true, false], "first states \(first.map(\.on))")
        expect(MenuBarSections.query(first, place: .meetings) == "meetings,calendar", "meetings query")
        expect(MenuBarSections.query(first, place: .plugins) == "clock:zones,weather:weather-today", "plugins query")
        // The panel event carries arrays: the page maps over them (a joined string broke the plugins column in 0.9.78).
        expect(MenuBarSections.pageIDs(first, place: .plugins) == ["clock:zones", "weather:weather-today"], "plugins ids")
        let event = try! JSONSerialization.data(withJSONObject: ["plugins": MenuBarSections.pageIDs(first, place: .plugins)],
                                                options: [.sortedKeys])
        expect(String(data: event, encoding: .utf8) == #"{"plugins":["clock:zones","weather:weather-today"]}"#,
               "plugins event is an array")
        expect(MenuBarSections.pluginCount(first) == 2, "plugin count")
        expect(MenuBarSections.pluginCount([]) == 0, "no plugin sections")

        // Saved order and state are kept; a new section joins at the end of its kind.
        var saved = first
        saved = MenuBarSections.moved(saved, id: "widget:weather:weather-today", by: -1)
        saved[saved.firstIndex { $0.id == "roster" }!].on = false
        let again = MenuBarSections.merged(saved: saved, builtIn: built,
                                           plugins: plugins + [plugin("news:top", "News", order: 300)])
        expect(again.prefix(7).map(\.id) == saved.map(\.id), "saved order kept")
        expect(!again.first { $0.id == "roster" }!.on, "saved state kept")
        expect(again.last?.id == "widget:news:top" && again.last?.on == true, "a new plugin's first section is on")

        // Beyond six plugin sections, new ones are off.
        let many = (0..<8).map { plugin("p\($0):w", "P\($0)", order: $0) }
        let eight = MenuBarSections.merged(saved: [], builtIn: built, plugins: many)
        expect(MenuBarSections.pluginCount(eight) == 6, "seventh and eighth are off: \(MenuBarSections.pluginCount(eight))")

        // moved stays inside its place and clamps.
        let order = first.map(\.id)
        expect(MenuBarSections.moved(first, id: "needs", by: 1).map(\.id).prefix(2) == ["roster", "needs"], "move down")
        expect(MenuBarSections.moved(first, id: "roster", by: 1).map(\.id) == order, "roster is last in its column")
        expect(MenuBarSections.moved(first, id: "meetings", by: -1).map(\.id) == order, "meetings is first in its column")
        expect(MenuBarSections.moved(first, id: "calendar", by: -1).map(\.id).dropFirst(2).prefix(2) == ["calendar", "meetings"], "calendar up")

        // A vanished plugin section is kept for 30 reads, then dropped.
        var kept = MenuBarSections.merged(saved: first, builtIn: built, plugins: [])
        expect(kept.contains { $0.id == "widget:clock:zones" }, "vanished section is kept")
        for _ in 0..<29 { kept = MenuBarSections.merged(saved: kept, builtIn: built, plugins: []) }
        expect(kept.contains { $0.id == "widget:clock:zones" }, "still kept at 30 reads")
        kept = MenuBarSections.merged(saved: kept, builtIn: built, plugins: [])
        expect(!kept.contains { $0.id == "widget:clock:zones" }, "dropped after 30 reads")
        let back = MenuBarSections.merged(saved: MenuBarSections.merged(saved: first, builtIn: built, plugins: []), builtIn: built, plugins: plugins)
        expect(back.first { $0.id == "widget:clock:zones" }?.missed == 0, "a returning section resets")
        let read = MenuBarSections.merged(saved: first, builtIn: built, plugins: [], read: false)
        expect(read.allSatisfy { $0.missed == 0 }, "no read, no miss")

        // Old saved data without `missed` still decodes.
        let data = Data(#"[{"id":"needs","on":false}]"#.utf8)
        let decoded = try! JSONDecoder().decode([MenuBarSectionChoice].self, from: data)
        expect(decoded == [MenuBarSectionChoice(id: "needs", on: false)], "decode without missed")
        print("PASS sections")
    }

    static func needs() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let draft = need("draft", kind: "draft")
        let a = need("a"), b = need("b"), c = need("c"), d = need("d")
        let both = MenuBarNeeds.shown(page: [a], draft: draft, snoozed: [:], now: now)
        expect(both.items.map(\.id) == ["draft", "a"] && both.more == 0, "draft first")
        let capped = MenuBarNeeds.shown(page: [a, b, c, d], draft: draft, snoozed: [:], now: now)
        expect(capped.items.map(\.id) == ["draft", "a", "b"] && capped.more == 2, "cap of three, two more")
        let table = MenuBarNeeds.snooze(a, into: [:], now: now)
        expect(MenuBarNeeds.shown(page: [a, b], draft: nil, snoozed: table, now: now).items.map(\.id) == ["b"], "snoozed is left out")
        expect(MenuBarNeeds.shown(page: [need("a", rev: "2")], draft: nil, snoozed: table, now: now).items.count == 1,
               "a changed proposal comes back")
        expect(MenuBarNeeds.shown(page: [a], draft: nil, snoozed: table, now: now.addingTimeInterval(36 * 3600)).items.count == 1,
               "the next day it comes back")
        expect(MenuBarNeeds.shown(page: [], draft: nil, snoozed: [:], now: now).items.isEmpty, "nothing")
        print("PASS needs")
    }

    static func menus() {
        let usual = describe(MenuBarMenuModel.items(MenuBarMenuState(openLine: "Mini (This Mac) · Up to date", workspaces: rows())))
        expect(usual == [
            "open|Open Heinzel|Mini (This Mac) · Up to date", "---", "# Workspace",
            "workspace.local|[x] Mini (This Mac) — Online", "workspace.recent:https://office.example|[ ] Office — Online",
            "workspace.manage|Add or remove workspaces…", "---", "settings|Settings…|Menu bar, shortcut, start at login|⌘,",
            "quit|Quit Heinzel|⌘q",
        ], "usual menu\n\(usual.joined(separator: "\n"))")
        let offline = describe(MenuBarMenuModel.items(MenuBarMenuState(openLine: "Mini (This Mac) · Offline", workspaces: rows(false))))
        expect(offline == [
            "open|Open Heinzel|Mini (This Mac) · Offline", "---", "# Workspace", "workspace.local|[x] Mini (This Mac) — Online",
            "workspace.manage|Add or remove workspaces…", "---", "settings|Settings…|Menu bar, shortcut, start at login|⌘,",
            "quit|Quit Heinzel|⌘q",
        ], "offline menu\n\(offline.joined(separator: "\n"))")
        let pending = describe(MenuBarMenuModel.items(MenuBarMenuState(openLine: "Mini (This Mac) · 1 waiting for you",
                                                                     workspaces: rows(), canSwitch: false)))
        expect(pending.contains("!workspace.local|[x] Mini (This Mac) — Online") && pending.contains("!workspace.manage|Add or remove workspaces…"),
               "pending link greys the workspace rows")
        expect(pending.contains("settings|Settings…|Menu bar, shortcut, start at login|⌘,"), "Settings stays enabled")
        // Nothing the design removed comes back, and no separator is first, last or doubled.
        for state in [MenuBarMenuState(), MenuBarMenuState(openLine: "x", workspaces: rows())] {
            let list = MenuBarMenuModel.items(state)
            let text = describe(list).joined(separator: "\n")
            for word in ["Countdown", "countdown", "Launch at Login", "Hide from Menu Bar", "Quick Chat", "Menu Bar Settings"] {
                expect(!text.contains(word), "unexpected row text \(word)")
            }
            expect(list.first != .separator && list.last != .separator, "separator at an edge")
            expect(!zip(list, list.dropFirst()).contains { $0 == .separator && $1 == .separator }, "two separators")
        }
        expect(describe(MenuBarMenuModel.dockItems(shown: true)) == ["visibility|Hide Icon from Menu Bar…", "settings|Settings…"], "dock shown")
        expect(describe(MenuBarMenuModel.dockItems(shown: false)) == ["visibility|Show Icon in Menu Bar", "settings|Settings…"], "dock hidden")
        expect(MenuBarMenuModel.statusPill(status: "healthy", waiting: 0) == "Up to date", "pill healthy")
        expect(MenuBarMenuModel.statusPill(status: "attention", waiting: 1) == "1 waiting for you", "pill attention")
        expect(MenuBarMenuModel.statusPill(status: "attention", waiting: 0) == "Needs attention", "pill attention zero")
        expect(MenuBarMenuModel.statusPill(status: "stale", waiting: 0) == "Out of date", "pill stale")
        expect(MenuBarMenuModel.statusPill(status: "offline", waiting: 0) == "Offline", "pill offline")
        // "Needs attention" names who and why, and whose chat opens.
        typealias A = MenuBarMenuModel.Attention
        expect(MenuBarMenuModel.attention(heinzels: [("h1", "Helmi", "stuck"), ("h2", "Ada", "idle")], waiting: 0)
            == A(text: "Helmi is stuck", heinzel: "h1"), "attention stuck")
        expect(MenuBarMenuModel.attention(heinzels: [("a", "A", "stuck"), ("b", "B", "waiting_for_you"),
                                                     ("c", "C", "overloaded")], waiting: 0)
            == A(text: "A is stuck, B is waiting for you, +1 more", heinzel: "a"), "attention several")
        expect(MenuBarMenuModel.attention(heinzels: [("h1", "Helmi", "idle")], waiting: 2)
            == A(text: "2 waiting for you", heinzel: nil), "attention waiting")
        expect(MenuBarMenuModel.attention(heinzels: [("h1", "Helmi", "working")], waiting: 0) == nil, "no attention")
        print("PASS menus")
    }

    static func recovery() {
        for shown in [true, false] {
            for reminded in [true, false] {
                for login in [true, false] {
                    expect(MenuBarRecovery.due(shown: shown, reminded: reminded, loginLaunch: login) == (!shown && !reminded && !login),
                           "due(\(shown), \(reminded), \(login))")
                }
            }
        }
        print("PASS recovery truth table")
    }
}
#endif
