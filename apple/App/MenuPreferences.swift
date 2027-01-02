#if os(macOS)
import AppKit
import Carbon
import ServiceManagement
import SwiftUI

/// Persist physical key codes, independent of the current keyboard layout.
struct QuickChatShortcut: Codable, Equatable {
    var key: UInt32 = 49
    var modifiers: UInt32 = UInt32(optionKey)
    var keyName: String? = nil
    static let standard = Self()
    var label: String {
        let flags = modifiers
        return "\(flags & UInt32(controlKey) != 0 ? "⌃" : "")\(flags & UInt32(optionKey) != 0 ? "⌥" : "")\(flags & UInt32(shiftKey) != 0 ? "⇧" : "")\(flags & UInt32(cmdKey) != 0 ? "⌘" : "")\(key == 49 ? "Space" : keyName ?? "Custom key")"
    }
    static let mask = UInt32(cmdKey | optionKey | controlKey | shiftKey)
    func matches(_ other: Self) -> Bool { key == other.key && modifiers == other.modifiers }

    var valid: Bool {
        guard key < 128, !(54...63).contains(key), key != 53,
              modifiers & UInt32(cmdKey | optionKey | controlKey) != 0, modifiers & ~Self.mask == 0 else { return false }
        // Keep ordinary editing, window management and application switching available in every app.
        let standardCommands = [kVK_ANSI_A, kVK_ANSI_C, kVK_ANSI_F, kVK_ANSI_G, kVK_ANSI_H, kVK_ANSI_M, kVK_ANSI_N, kVK_ANSI_O,
                                kVK_ANSI_P, kVK_ANSI_Q, kVK_ANSI_S, kVK_ANSI_V, kVK_ANSI_W, kVK_ANSI_X,
                                kVK_ANSI_Z, kVK_ANSI_Comma, kVK_ANSI_Period, kVK_Tab]
        if modifiers == UInt32(cmdKey | shiftKey), [kVK_ANSI_Z, kVK_ANSI_G].contains(Int(key)) { return false }
        if modifiers == UInt32(cmdKey), standardCommands.contains(Int(key)) { return false }
        return !(key == 48 && modifiers == UInt32(cmdKey | shiftKey))
    }

    init(key: UInt32 = 49, modifiers: UInt32 = UInt32(optionKey), keyName: String? = nil) {
        self.key = key
        self.modifiers = modifiers
        self.keyName = keyName
    }

    init(event: NSEvent) {
        var modifiers: UInt32 = 0
        for (flag, carbon) in [(NSEvent.ModifierFlags.command, cmdKey), (.option, optionKey),
                               (.control, controlKey), (.shift, shiftKey)] where event.modifierFlags.contains(flag) {
            modifiers |= UInt32(carbon)
        }
        // AppKit sets Function on navigation and function keys themselves. For a printable key, Globe/Fn
        // is an additional modifier Carbon cannot register here. Never silently bind the narrower chord.
        if event.modifierFlags.contains(.function), event.specialKey == nil {
            modifiers |= UInt32(kEventKeyModifierFnMask)
        }
        let names = [36: "Return", 48: "Tab", 49: "Space", 51: "Delete", 76: "Enter", 114: "Help", 115: "Home",
                     116: "Page Up", 117: "Forward Delete", 119: "End", 121: "Page Down",
                     123: "←", 124: "→", 125: "↓", 126: "↑"]
        let base = event.characters(byApplyingModifiers: []) ?? ""
        let name: String?
        if let mapped = names[Int(event.keyCode)] { name = mapped }
        else if let value = base.unicodeScalars.first?.value, (0xF704...0xF726).contains(value) {
            name = "F\(value - 0xF704 + 1)"
        } else { name = base.isEmpty ? nil : base.uppercased() }
        self.init(key: UInt32(event.keyCode), modifiers: modifiers, keyName: name)
    }
}

@MainActor
protocol MenuSystemAdapter: AnyObject {
    func unregister() throws
    func register(_ shortcut: QuickChatShortcut, action: @escaping @MainActor () -> Void) throws
    var loginStatus: String { get }
    func setLogin(_ enabled: Bool) throws
}

@MainActor @Observable
final class MenuPreferences {
    private(set) var shortcut: QuickChatShortcut?
    private(set) var shortcutMessage = ""
    private(set) var loginStatus = ""
    private(set) var loginError: String?
    private let defaults: UserDefaults
    private let system: MenuSystemAdapter
    private var action: (@MainActor () -> Void)?
    private var started = false
    private var active: QuickChatShortcut?

    init(defaults: UserDefaults = .standard, system: MenuSystemAdapter = MacMenuSystemAdapter()) {
        self.defaults = defaults
        self.system = system
        if defaults.bool(forKey: "quickChatShortcutDisabled") {
            shortcut = nil
        } else if let data = defaults.data(forKey: "quickChatShortcut"),
                  let saved = try? JSONDecoder().decode(QuickChatShortcut.self, from: data) {
            shortcut = saved.valid ? saved : nil
        } else {
            shortcut = .standard
        }
    }

    func start(action: @escaping @MainActor () -> Void) {
        guard !started else { return }
        started = true
        self.action = action
        apply(shortcut)
        refreshLogin()
    }

    func apply(_ choice: QuickChatShortcut?) {
        guard choice?.valid != false else {
            shortcutMessage = "Choose a shortcut with Command, Option or Control that leaves standard Mac commands available."
            return
        }
        guard let action else { return }
        do {
            if let choice {
                if active?.matches(choice) != true { try system.register(choice, action: action) }
            } else { try system.unregister() }
            active = choice
            shortcut = choice
            defaults.set(choice == nil, forKey: "quickChatShortcutDisabled")
            defaults.set(choice.flatMap { try? JSONEncoder().encode($0) }, forKey: "quickChatShortcut")
            shortcutMessage = ""
        } catch {
            let preserved = active.map { " \($0.label) is still active." } ?? " Quick Chat has no active shortcut."
            shortcutMessage = "Shortcut unavailable. Choose another combination." + preserved
        }
    }

    func refreshLogin() { loginStatus = system.loginStatus }
    func setLogin(_ enabled: Bool) {
        loginError = nil
        do { try system.setLogin(enabled) }
        catch { loginError = "Could not change launch at login: \(error.localizedDescription)" }
        refreshLogin()
    }
    func stop() {
        do { try system.unregister(); active = nil }
        catch { shortcutMessage = "Could not release shortcut: \(error.localizedDescription)" }
        action = nil
        started = false
    }
}

@MainActor
final class MacMenuSystemAdapter: MenuSystemAdapter {
    private var hotKey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private var action: (@MainActor () -> Void)?

    func unregister() throws {
        if let hotKey {
            let status = UnregisterEventHotKey(hotKey)
            guard status == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
            self.hotKey = nil
        }
        action = nil
        // Once the key is released the choice is off. Keep the handler reference if Carbon needs a later retry.
        if let handler, RemoveEventHandler(handler) == noErr { self.handler = nil }
    }

    private static let signature: OSType = 0x485A5143
    private var registration: UInt32 = 0

    static func usesSystemShortcut(_ shortcut: QuickChatShortcut, hotKeys: [[String: Any]]) -> Bool {
        hotKeys.contains { row in
            guard row[kHISymbolicHotKeyEnabled] as? Bool == true,
                  (row[kHISymbolicHotKeyCode] as? NSNumber)?.uint32Value == shortcut.key,
                  let flags = (row[kHISymbolicHotKeyModifiers] as? NSNumber)?.uint32Value else { return false }
            return flags & QuickChatShortcut.mask == shortcut.modifiers
        }
    }

    func register(_ shortcut: QuickChatShortcut, action: @escaping @MainActor () -> Void) throws {
        var symbolic: Unmanaged<CFArray>?
        let read = CopySymbolicHotKeys(&symbolic)
        guard read == noErr, let rows = symbolic?.takeRetainedValue() as? [[String: Any]],
              !Self.usesSystemShortcut(shortcut, hotKeys: rows) else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(eventHotKeyExistsErr))
        }
        if handler == nil {
            var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            let installed = InstallEventHandler(GetApplicationEventTarget(), { _, event, context in
                guard let context, let event else { return OSStatus(eventNotHandledErr) }
                var key = EventHotKeyID()
                let result = GetEventParameter(event, UInt32(kEventParamDirectObject), UInt32(typeEventHotKeyID),
                                               nil, MemoryLayout<EventHotKeyID>.size, nil, &key)
                guard result == noErr else { return result }
                return MainActor.assumeIsolated {
                    let owner = Unmanaged<MacMenuSystemAdapter>.fromOpaque(context).takeUnretainedValue()
                    guard owner.hotKey != nil, key.signature == MacMenuSystemAdapter.signature, key.id == owner.registration else {
                        return OSStatus(eventNotHandledErr)
                    }
                    if let recorder = NSApp.keyWindow?.firstResponder as? ShortcutRecorder.Recorder, recorder.recording {
                        recorder.finish()
                    } else { owner.action?() }
                    return noErr
                }
            }, 1, &spec, Unmanaged.passUnretained(self).toOpaque(), &handler)
            guard installed == noErr else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(installed)) }
        }
        // Acquire the replacement first. A conflict leaves the previous registration and its action intact.
        var replacement: EventHotKeyRef?
        let next = registration &+ 1
        let status = RegisterEventHotKey(shortcut.key, shortcut.modifiers,
                                         EventHotKeyID(signature: Self.signature, id: next),
                                         GetApplicationEventTarget(), UInt32(kEventHotKeyExclusive), &replacement)
        guard status == noErr, let replacement else { throw NSError(domain: NSOSStatusErrorDomain, code: Int(status)) }
        if let hotKey {
            let release = UnregisterEventHotKey(hotKey)
            guard release == noErr else {
                UnregisterEventHotKey(replacement)
                throw NSError(domain: NSOSStatusErrorDomain, code: Int(release))
            }
        }
        hotKey = replacement
        registration = next
        self.action = action
    }

    var loginStatus: String {
        switch SMAppService.mainApp.status {
        case .enabled: "On"
        case .notRegistered: "Off"
        case .requiresApproval: "Approval required or revoked in System Settings"
        case .notFound: "App registration unavailable"
        @unknown default: "Unknown login status"
        }
    }
    func setLogin(_ enabled: Bool) throws {
        if enabled { try SMAppService.mainApp.register() }
        else { try SMAppService.mainApp.unregister() }
    }
}

struct QuickChatShortcutSettings: View {
    let preferences: MenuPreferences

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(preferences.shortcut?.label ?? "Off").font(.headline)
                    .accessibilityLabel("Quick Chat shortcut, \(preferences.shortcut?.label ?? "off")")
                Spacer()
                ShortcutRecorder { preferences.apply($0) }.fixedSize()
            }
            Text(preferences.shortcutMessage.isEmpty ? "Open Quick Chat from any app." : preferences.shortcutMessage)
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("Restore ⌥Space") { preferences.apply(.standard) }
                Button("Turn Off") { preferences.apply(nil) }.disabled(preferences.shortcut == nil)
            }
            .controlSize(.small)
        }
    }
}

struct ShortcutRecorder: NSViewRepresentable {
    let changed: (QuickChatShortcut) -> Void
    func makeNSView(context: Context) -> Recorder { Recorder(changed: changed) }
    func updateNSView(_ view: Recorder, context: Context) { view.changed = changed }
    final class Recorder: NSButton {
        var changed: (QuickChatShortcut) -> Void
        private(set) var recording = false
        init(changed: @escaping (QuickChatShortcut) -> Void) {
            self.changed = changed
            super.init(frame: .zero)
            title = "Record Shortcut…"
            bezelStyle = .rounded
            target = self
            action = #selector(beginRecording)
            setAccessibilityHelp("Press to record the global Quick Chat shortcut. Escape cancels.")
        }
        required init?(coder: NSCoder) { fatalError("init(coder:) unavailable") }
        override var acceptsFirstResponder: Bool { true }
        @objc private func beginRecording() {
            guard window?.makeFirstResponder(self) == true else { return }
            recording = true
            title = "Press a shortcut…"
        }
        func finish() {
            recording = false
            title = "Record Shortcut…"
        }
        override func resignFirstResponder() -> Bool {
            finish()
            return super.resignFirstResponder()
        }
        override func performKeyEquivalent(with event: NSEvent) -> Bool {
            guard recording, window?.firstResponder === self else { return super.performKeyEquivalent(with: event) }
            keyDown(with: event)
            return true
        }
        override func keyDown(with event: NSEvent) {
            guard recording else { return super.keyDown(with: event) }
            defer { finish() }
            guard event.keyCode != 53 else { return }
            if event.keyCode == 48, event.modifierFlags.intersection([.command, .option, .control]).isEmpty {
                super.keyDown(with: event)
                return
            }
            changed(QuickChatShortcut(event: event))
        }
    }
}
#endif
