// Probe for the native right-click and Dock menus and the secondary-click rule. Compile with App/MenuBarFeatures.swift
// and App/MenuBarContextMenu.swift; the activation policy stays prohibited and nothing is shown.
#if os(macOS)
import AppKit

@MainActor
func need(_ condition: @autoclosure () -> Bool, _ message: @autoclosure () -> String) {
    precondition(condition(), message())
}

@MainActor
func menuTests() {
    let state = MenuBarMenuState(
        openLine: "Mini (This Mac) · 1 waiting for you",
        workspaces: [
            MenuBarWorkspaceRow(id: "local", title: "Mini (This Mac) — Online", symbol: "circle.fill", current: true, help: nil),
            MenuBarWorkspaceRow(id: "recent:https://office.example", title: "Office — Checking…", symbol: "circle.dotted",
                                current: false, help: "https://office.example"),
        ],
        canSwitch: true)
    let provider = MenuBarContextMenu()
    provider.state = { state }
    var performed: [String] = []
    provider.perform = { performed.append($0) }
    var opened = 0
    provider.willOpen = { opened += 1 }
    let menu = provider.menu()
    let items = menu.items

    need(items.count == 9, "nine rows: \(items.map(\.title))")
    let head = items[0]
    need(head.title == "Open Heinzel" && head.subtitle == "Mini (This Mac) · 1 waiting for you", "head row: \(head.title)")
    need(items[1].isSeparatorItem && items[2].isSectionHeader && items[2].title == "Workspace", "workspace header")
    need(items[3].state == .on && items[4].state == .off, "the current workspace is checked")
    need(items[3].image != nil && items[4].toolTip == "https://office.example", "status symbol and address tooltip")
    need(items[5].title == "Add or remove workspaces…", "manage row: \(items[5].title)")
    need(items[6].isSeparatorItem, "separator before Settings")
    let settingsRow = menu.items.first { $0.title == "Settings…" }
    need(settingsRow?.keyEquivalent == "," && settingsRow?.isEnabled == true
         && settingsRow?.subtitle == "Menu bar, shortcut, start at login", "settings row")
    let quit = menu.items.last
    need(quit?.title == "Quit Heinzel" && quit?.keyEquivalent == "q", "quit row")
    let texts = menu.items.map(\.title).joined(separator: "|")
    for word in ["Countdown", "countdown", "Launch at Login", "Hide from Menu Bar", "Quick Chat", "Menu Bar Settings"] {
        need(!texts.contains(word), "unexpected row \(word)")
    }
    for item in menu.items where item.isEnabled && !item.isSeparatorItem && !item.isSectionHeader {
        need(item.target === provider && item.action == #selector(MenuBarContextMenu.picked(_:)), "wiring of \(item.title)")
        need(item.representedObject is String, "id of \(item.title)")
    }
    print("PASS rendered menu")

    provider.menuWillOpen(menu)
    need(opened == 1, "willOpen runs when the menu opens")
    provider.picked(items[5])
    provider.picked(items[8])
    need(performed == ["workspace.manage", "quit"], "picked passes the id: \(performed)")
    print("PASS picked")

    var pending = state
    pending.canSwitch = false
    provider.state = { pending }
    let grey = provider.menu().items
    need(!grey[3].isEnabled && !grey[4].isEnabled && !grey[5].isEnabled, "workspace rows are disabled")
    need(grey[5].toolTip?.hasPrefix("Finish or clear") == true, "disabled rows say why")
    need(grey.first { $0.title == "Settings…" }?.isEnabled == true, "Settings stays enabled")
    print("PASS disabled rows")

    var docked: [String] = []
    provider.dockPerform = { docked.append($0) }
    for shown in [true, false] {
        provider.iconShown = { shown }
        let dock = provider.dockMenu()
        need(dock.items.count == 2, "the Dock menu has two items")
        need(dock.items[0].title == (shown ? "Hide Icon from Menu Bar…" : "Show Icon in Menu Bar"), "Dock title follows the icon")
        need(dock.items[1].title == "Settings…", "Dock settings row")
        provider.picked(dock.items[0])
        provider.picked(dock.items[1])
    }
    need(docked == ["visibility", "settings", "visibility", "settings"], "Dock picks go to the Dock handler: \(docked)")
    need(performed.count == 2, "and not to the menu's")
    print("PASS dock menu")

    typealias Click = StatusItemSecondaryClick
    let status = Click.statusWindowClass
    need(Click.shouldHandle(type: .rightMouseDown, control: false, windowClass: status, shown: true), "right click")
    need(Click.shouldHandle(type: .leftMouseDown, control: true, windowClass: status, shown: true), "Control-click")
    need(!Click.shouldHandle(type: .leftMouseDown, control: false, windowClass: status, shown: true), "plain click passes")
    need(!Click.shouldHandle(type: .rightMouseDown, control: false, windowClass: "NSWindow", shown: true), "other windows pass")
    need(!Click.shouldHandle(type: .rightMouseDown, control: false, windowClass: status, shown: false), "hidden icon passes")
    need(!Click.shouldHandle(type: .rightMouseUp, control: false, windowClass: status, shown: true), "up is not a click")
    print("PASS secondary click")
}

@main
struct MenuBarContextMenuTests {
    @MainActor static func main() {
        NSApplication.shared.setActivationPolicy(.prohibited)
        menuTests()
        print("PASS menu bar context menu")
    }
}
#endif
