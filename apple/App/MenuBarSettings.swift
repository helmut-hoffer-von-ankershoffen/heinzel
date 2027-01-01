#if os(macOS)
import AppKit
import SwiftUI

/// The one way to show or hide the menu bar icon. The Settings window, the app menu and the Dock menu all call `set`;
/// nothing else writes the preference, so the confirmation and the reminder are never skipped.
@MainActor
enum MenuBarVisibility {
    /// Missing means shown.
    static var shown: Bool { UserDefaults.standard.object(forKey: MenuBarPreferenceKey.showStatusItem) as? Bool ?? true }

    /// Opens the workspace window; set at startup. Hiding the icon always leaves a window, never a running app with
    /// no surface.
    static var showWorkspace: (@MainActor () -> Void)?

    /// The wording of the confirmation, tested as text.
    static let confirmTitle = "Hide the Heinzel icon?"
    static let confirmText = "Heinzel keeps running and shows in the Dock instead. To get the icon back: right-click Heinzel in the Dock and choose \"Show Icon in Menu Bar\", or open Settings (⌘,) and switch it on again."

    /// Hiding asks first and names the ways back. Returns whether the value changed.
    @discardableResult
    static func set(_ shown: Bool, confirm: Bool = true) -> Bool {
        let defaults = UserDefaults.standard
        guard shown != Self.shown else { return false }
        if shown {
            defaults.set(true, forKey: MenuBarPreferenceKey.showStatusItem)
            defaults.set(false, forKey: MenuBarRecovery.remindedKey)
            return true
        }
        if confirm {
            let alert = NSAlert()
            alert.messageText = confirmTitle
            alert.informativeText = confirmText
            alert.addButton(withTitle: "Hide Icon")
            alert.addButton(withTitle: "Keep It")
            NSApp.activate(ignoringOtherApps: true)
            guard alert.runModal() == .alertFirstButtonReturn else { return false }
        }
        defaults.set(false, forKey: MenuBarPreferenceKey.showStatusItem)
        defaults.set(false, forKey: MenuBarRecovery.remindedKey)
        showWorkspace?()
        return true
    }

    /// The one-time reminder, once per hide: Settings with its row highlighted.
    static func remindIfDue(loginLaunch: Bool) {
        let defaults = UserDefaults.standard
        guard MenuBarRecovery.due(shown: shown, reminded: defaults.bool(forKey: MenuBarRecovery.remindedKey),
                                  loginLaunch: loginLaunch) else { return }
        defaults.set(true, forKey: MenuBarRecovery.remindedKey)
        MenuBarSettingsWindow.shared.show(highlight: true)
    }
}

/// The section choices of the large window on this Mac, kept in `UserDefaults` and shared by Settings and the window.
@MainActor @Observable
final class MenuBarSectionStore {
    static let shared = MenuBarSectionStore()

    private(set) var choices: [MenuBarSectionChoice]
    private(set) var plugins: [MenuBarPluginSection]
    private(set) var scope: String?
    @ObservationIgnored private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        choices = MenuBarSections.merged(saved: MenuBarSections.load(defaults), builtIn: MenuBarFeatureSpecs.sections,
                                         plugins: [], read: false)
        plugins = []
    }

    /// A workspace's page reported the widgets that offer a section. Merges them into the saved choices.
    func update(catalogue: [MenuBarPluginSection], scope: String?) {
        self.scope = scope
        plugins = catalogue
        if let scope { MenuBarSections.saveCatalogue(catalogue, scope: scope, defaults) }
        choices = MenuBarSections.merged(saved: choices, builtIn: MenuBarFeatureSpecs.sections, plugins: catalogue)
        MenuBarSections.save(choices, defaults)
    }

    /// The workspace changed: show what it listed last (Settings offline), without counting a read.
    func use(scope: String?) {
        self.scope = scope
        plugins = scope.map { MenuBarSections.loadCatalogue(scope: $0, defaults) } ?? []
    }

    func title(_ id: String) -> (title: String, origin: String?) {
        if let spec = MenuBarFeatureSpecs.spec(id) { return (spec.title, nil) }
        let name = id.hasPrefix(MenuBarSections.widgetPrefix) ? String(id.dropFirst(MenuBarSections.widgetPrefix.count)) : id
        if let section = plugins.first(where: { $0.id == name }) { return (section.title, section.plugin) }
        return (name, nil)
    }

    func listed(_ id: String) -> Bool {
        !id.hasPrefix(MenuBarSections.widgetPrefix)
            || plugins.contains { MenuBarSections.widgetID($0.id) == id }
    }

    func setOn(_ id: String, _ on: Bool) {
        guard let index = choices.firstIndex(where: { $0.id == id }) else { return }
        choices[index].on = on
        persist()
    }

    /// The sections of one place that Settings shows. One that the workspace's last list no longer names is left out:
    /// there is nothing to switch on. Its choice stays saved, for the day a plugin offers it again.
    func shown(_ place: MenuBarPlace) -> [MenuBarSectionChoice] {
        choices.filter { MenuBarSections.place(of: $0.id) == place && listed($0.id) }
    }

    /// One step among the rows a person sees, past the ones left out.
    func move(_ id: String, by step: Int) {
        let rows = shown(MenuBarSections.place(of: id)).map(\.id)
        guard let at = rows.firstIndex(of: id), rows.indices.contains(at + step) else { return }
        drop(id, onto: rows[at + step])
    }

    /// Drops `id` into the place of `target` (a drag inside one group).
    func drop(_ id: String, onto target: String) {
        guard id != target, MenuBarSections.place(of: id) == MenuBarSections.place(of: target),
              let from = choices.firstIndex(where: { $0.id == id }),
              let to = choices.firstIndex(where: { $0.id == target }) else { return }
        let steps = choices.indices.filter { MenuBarSections.place(of: choices[$0].id) == MenuBarSections.place(of: id) }
        guard let a = steps.firstIndex(of: from), let b = steps.firstIndex(of: to) else { return }
        choices = MenuBarSections.moved(choices, id: id, by: b - a)
        persist()
    }

    func restore() {
        choices = MenuBarSections.merged(saved: [], builtIn: MenuBarFeatureSpecs.sections, plugins: plugins)
        persist()
    }

    private func persist() {
        MenuBarSections.save(choices, defaults)
        NotificationCenter.default.post(name: .menuBarSectionsChanged, object: nil)
    }
}

extension Notification.Name {
    static let menuBarSectionsChanged = Notification.Name("menuBarSectionsChanged")
}

/// What Settings needs to know of the selected workspace; set at startup by the app.
struct MenuBarSettingsContext {
    var workspaceName = "this workspace"
    var workspaceAvailable = false
    /// The version the workspace's hz reported; shown only while the workspace is available.
    var backendVersion: String?
    var openWorkspaceSettings: () -> Void = {}
}

struct MenuBarSettingsView: View {
    let preferences: MenuPreferences
    var highlight = false
    var context: MenuBarSettingsContext
    var store = MenuBarSectionStore.shared
    @State private var refresh = 0
    @State private var ring = false
    private let defaults = UserDefaults.standard

    /// This app's version; the harness passes its own, as a plain binary has none.
    var appVersion = Self.bundleVersion
    static let bundleVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""

    /// The footer's line: the app's version, and the workspace's hz version while it is connected.
    static func versionLine(app: String, context: MenuBarSettingsContext) -> String {
        let appPart = app.isEmpty ? "Heinzelmännchen (development build)" : "Heinzelmännchen \(app)"
        guard context.workspaceAvailable else { return "\(appPart) · Workspace offline" }
        guard let workspace = context.backendVersion, !workspace.isEmpty else { return appPart }
        return "\(appPart) · Workspace \(workspace)"
    }

    var body: some View {
        let _ = refresh
        Form {
            Section("Connected workspace") {
                VStack(alignment: .leading, spacing: 4) {
                    Button("Open Workspace Settings…") { context.openWorkspaceSettings() }
                        .disabled(!context.workspaceAvailable)
                    caption(context.workspaceAvailable
                            ? "Open settings for \(context.workspaceName). Menu bar, shortcut and login are set below for this Mac."
                            : "The workspace is offline.")
                }
            }
            Section("Menu bar") {
                if highlight && !MenuBarVisibility.shown {
                    HStack {
                        Label("The Heinzel icon is hidden.", systemImage: "exclamationmark.triangle")
                        Spacer()
                        Button("Show Icon") { MenuBarVisibility.set(true); refresh += 1 }
                    }
                }
                VStack(alignment: .leading, spacing: 2) {
                    Toggle("Show the Heinzel icon in the menu bar", isOn: Binding(
                        get: { MenuBarVisibility.shown },
                        set: { MenuBarVisibility.set($0); refresh += 1 }))
                        .accessibilityIdentifier("menuBarShowToggle")
                    caption("Click the icon for chat and your calendar. Right-click it for workspaces and Settings.")
                }
                // The ring sits outside the row, so this row keeps the same inset as the rows under it.
                .overlay {
                    RoundedRectangle(cornerRadius: 8).strokeBorder(Color.accentColor, lineWidth: 2)
                        .padding(-4)
                        .opacity(highlight && ring ? 1 : 0).allowsHitTesting(false)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Toggle("Show the time left in my meeting beside the icon",
                           isOn: Binding(get: { MenuBarFeatureSpecs.countdown.isOn(defaults) },
                                         set: { defaults.set($0, forKey: MenuBarFeatureSpecs.countdown.preferenceKey ?? ""); refresh += 1 }))
                    caption("For example 38 min, then 9:59 near the end, and the countdown while its window is put away.")
                }
            }
            Section("Window sections") {
                group("Chat column", place: .chat)
                group("Meetings column", place: .meetings)
                group("Plugins column", place: .plugins)
                HStack {
                    caption("What the window shows when you click the icon. Chat is always there.")
                    Spacer()
                    Button("Restore the usual order") { store.restore() }
                }
            }
            Section("Quick chat shortcut") {
                if let shortcut = preferences.shortcut {
                    Text("Saved shortcut: \(shortcut.label)").font(.callout).foregroundStyle(.secondary)
                }
                ShortcutRecorder { preferences.apply($0) }.frame(height: 28)
                HStack {
                    Button("Use ⌥Space") { preferences.apply(.standard) }
                    Button("Turn Shortcut Off") { preferences.apply(nil) }
                }
                caption("Press this anywhere to write to a Heinzel.")
                if !preferences.shortcutMessage.isEmpty {
                    Text(preferences.shortcutMessage).font(.callout).foregroundStyle(.secondary)
                }
            }
            Section("Start") {
                VStack(alignment: .leading, spacing: 2) {
                    Toggle("Start Heinzel when I log in to this Mac", isOn: Binding(
                        get: { preferences.loginStatus == "On" },
                        set: { CloudLoginItem.ownerChose(); preferences.setLogin($0) }))
                    caption("Heinzel then sits in the menu bar without opening a window.")
                }
                if !["On", "Off", ""].contains(preferences.loginStatus) {
                    Text(preferences.loginStatus).font(.callout).foregroundStyle(.secondary)
                }
                if let error = preferences.loginError {
                    Text(error).font(.callout).foregroundStyle(.orange)
                }
            }
        }
        .formStyle(.grouped)
        // The versions stay in view however far the form is scrolled.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                Divider()
                Text(Self.versionLine(app: appVersion, context: context))
                    .font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .trailing)
                    .padding(.horizontal, 20).padding(.vertical, 8)
                    .accessibilityIdentifier("settingsVersion")
            }
            .background(.bar)
        }
        .frame(width: MenuBarSettingsFrame.width)
        .frame(minHeight: MenuBarSettingsFrame.minHeight, maxHeight: .infinity)
        .onReceive(NotificationCenter.default.publisher(for: UserDefaults.didChangeNotification)) { _ in refresh += 1 }
        .onAppear {
            preferences.refreshLogin()
            guard highlight else { return }
            ring = true
            Task {
                try? await Task.sleep(for: .seconds(3))
                ring = false
            }
        }
    }

    private func caption(_ text: String) -> some View {
        Text(text).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func group(_ title: String, place: MenuBarPlace) -> some View {
        let rows = store.shown(place)
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.headline)
            if rows.isEmpty {
                caption(place == .plugins ? "No plugin offers a section yet." : "Nothing here.")
            }
            ForEach(rows, id: \.id) { choice in
                row(choice)
            }
        }
        .padding(.vertical, 2)
    }

    private func row(_ choice: MenuBarSectionChoice) -> some View {
        let name = store.title(choice.id)
        return HStack(spacing: 8) {
            Image(systemName: "line.3.horizontal").foregroundStyle(.secondary).accessibilityHidden(true)
                .draggable(choice.id)
            Toggle(name.title, isOn: Binding(get: { choice.on }, set: { store.setOn(choice.id, $0) }))
            Spacer()
            Text(name.origin.map { "from \($0)" } ?? (choice.id.hasPrefix(MenuBarSections.widgetPrefix) ? "" : "Built in"))
                .font(.callout).foregroundStyle(.secondary).frame(width: 130, alignment: .trailing)
        }
        .dropDestination(for: String.self) { items, _ in
            guard let id = items.first else { return false }
            store.drop(id, onto: choice.id)
            return true
        }
        .contextMenu {
            Button("Move Up") { store.move(choice.id, by: -1) }.keyboardShortcut(.upArrow, modifiers: .option)
            Button("Move Down") { store.move(choice.id, by: 1) }.keyboardShortcut(.downArrow, modifiers: .option)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAction(named: "Move Up") { store.move(choice.id, by: -1) }
        .accessibilityAction(named: "Move Down") { store.move(choice.id, by: 1) }
    }
}

/// One AppKit-owned window, so the Dock menu, the delegate and the menus open it without a living SwiftUI view.
@MainActor
final class MenuBarSettingsWindow {
    static let shared = MenuBarSettingsWindow()
    /// The app's preferences; set at startup. Until then the shared ones.
    var preferences: MenuPreferences?
    /// The selected workspace's name and whether it is online, read when Settings opens.
    var context: () -> MenuBarSettingsContext = { MenuBarSettingsContext() }
    private var window: NSWindow?

    func show(highlight: Bool = false) {
        let view = MenuBarSettingsView(preferences: preferences ?? MenuPreferences(), highlight: highlight,
                                       context: context())
        let host = NSHostingController(rootView: view)
        // The window's size is set here from the screen, not from the form's full height.
        host.sizingOptions = []
        let saved = self.window?.frame
        let window = window ?? NSWindow(contentViewController: host)
        window.contentViewController = host
        window.title = "Heinzel Settings"
        window.styleMask = [.titled, .closable, .resizable]
        window.isReleasedWhenClosed = false
        let content = Self.contentHeight(view)
        let titleBar = window.frameRect(forContentRect: NSRect(x: 0, y: 0, width: 100, height: 100)).height - 100
        let screen = (window.screen ?? NSScreen.main)?.visibleFrame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
        window.setFrame(MenuBarSettingsFrame.frame(content: content, titleBar: titleBar, visible: screen, saved: saved),
                        display: true)
        window.contentMinSize = NSSize(width: MenuBarSettingsFrame.width, height: MenuBarSettingsFrame.minHeight)
        window.contentMaxSize = NSSize(width: MenuBarSettingsFrame.width, height: max(content, MenuBarSettingsFrame.minHeight))
        self.window = window
        if NSApp.activationPolicy() == .prohibited { NSApp.setActivationPolicy(.accessory) }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    /// The form's full height at the window's width: what the window would need to show everything.
    static func contentHeight(_ view: MenuBarSettingsView) -> CGFloat {
        NSHostingView(rootView: view).fittingSize.height
    }
}
#endif

#if os(macOS)
extension MenuBarContextMenu {
    /// A row of the Dock menu: the icon's verb, or Settings. Works with the icon hidden, which is when the Dock icon is.
    @MainActor
    static func dockAction(_ id: String) {
        switch id {
        case "visibility": MenuBarVisibility.set(!MenuBarVisibility.shown)
        case "settings": MenuBarSettingsWindow.shared.show()
        default: break
        }
    }
}
#endif
