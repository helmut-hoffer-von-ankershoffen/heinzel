#if os(macOS)
import AppKit
import Carbon

@MainActor
private final class FakeMenuSystem: MenuSystemAdapter {
    var calls: [String] = []
    var conflict = false
    var loginStatus = "Off"
    var active: QuickChatShortcut?
    func unregister() throws { calls.append("unregister"); active = nil }
    func register(_ shortcut: QuickChatShortcut, action: @escaping @MainActor () -> Void) throws {
        calls.append("register")
        if conflict { throw NSError(domain: "fixture", code: 1) }
        active = shortcut
    }
    func setLogin(_ enabled: Bool) throws {
        calls.append(enabled ? "login-on" : "login-off")
        loginStatus = enabled ? "Approval required" : "Off"
    }
}

@main
struct MenuPreferencesTests {
    @MainActor static func main() {
        let suite = "MenuPreferencesTests.\(UUID())"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let adapter = FakeMenuSystem()
        let model = MenuPreferences(defaults: defaults, system: adapter)
        precondition(model.shortcut == .standard, "The shipped ⌥Space shortcut stays on by default")
        model.start {}
        model.start {}
        precondition(adapter.calls == ["register"])
        precondition(model.loginStatus == "Off")
        print("PASS default-option-space-single-handler-login-off")

        let alternative = QuickChatShortcut(key: 40, modifiers: 256)
        model.apply(alternative)
        precondition(adapter.calls == ["register", "register"] && adapter.active == alternative)
        precondition(MenuPreferences(defaults: defaults, system: adapter).shortcut == alternative)
        adapter.conflict = true
        model.apply(.standard)
        precondition(model.shortcutMessage.contains("still active") && model.shortcut == alternative)
        precondition(adapter.active == alternative && MenuPreferences(defaults: defaults, system: adapter).shortcut == alternative)
        model.apply(nil)
        precondition(adapter.calls.last == "unregister")
        precondition(MenuPreferences(defaults: defaults, system: adapter).shortcut == nil)
        print("PASS replacement-order-persisted-choice-disable")

        adapter.conflict = true
        model.apply(.standard)
        precondition(model.shortcutMessage.contains("unavailable"))
        precondition(model.shortcut == nil && MenuPreferences(defaults: defaults, system: adapter).shortcut == nil)
        let before = adapter.calls
        model.apply(QuickChatShortcut(key: 49, modifiers: 0))
        model.apply(QuickChatShortcut(key: UInt32(kVK_ANSI_C), modifiers: UInt32(cmdKey)))
        model.apply(QuickChatShortcut(key: UInt32(kVK_ANSI_F), modifiers: UInt32(cmdKey)))
        model.apply(QuickChatShortcut(key: UInt32(kVK_ANSI_G), modifiers: UInt32(cmdKey | shiftKey)))
        model.apply(QuickChatShortcut(key: UInt32(kVK_ANSI_Z), modifiers: UInt32(cmdKey | shiftKey)))
        model.apply(QuickChatShortcut(key: 10, modifiers: UInt32(shiftKey)))
        precondition(adapter.calls == before)
        adapter.conflict = false
        model.apply(.standard)
        precondition(adapter.active == .standard && MenuPreferences(defaults: defaults, system: adapter).shortcut == .standard)
        let systemKey = [kHISymbolicHotKeyCode: 49, kHISymbolicHotKeyModifiers: optionKey, kHISymbolicHotKeyEnabled: true] as [String: Any]
        precondition(MacMenuSystemAdapter.usesSystemShortcut(.standard, hotKeys: [systemKey]))
        precondition(!MacMenuSystemAdapter.usesSystemShortcut(alternative, hotKeys: [systemKey]))
        var disabled = systemKey
        disabled[kHISymbolicHotKeyEnabled] = false
        precondition(!MacMenuSystemAdapter.usesSystemShortcut(.standard, hotKeys: [disabled]))
        let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [.control, .option],
                                     timestamp: 0, windowNumber: 0, context: nil, characters: "k",
                                     charactersIgnoringModifiers: "k", isARepeat: false, keyCode: UInt16(kVK_ANSI_K))!
        let withGlobe = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [.option, .function],
                                         timestamp: 0, windowNumber: 0, context: nil, characters: "k",
                                         charactersIgnoringModifiers: "k", isARepeat: false, keyCode: UInt16(kVK_ANSI_K))!
        precondition(!QuickChatShortcut(event: withGlobe).valid)
        let recorded = QuickChatShortcut(event: event)
        precondition(recorded.valid && recorded.key == UInt32(kVK_ANSI_K) && recorded.modifiers == UInt32(controlKey | optionKey))
        _ = NSApplication.shared
        let recorder = ShortcutRecorder.Recorder { model.apply($0) }
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 180, height: 40),
                              styleMask: .borderless, backing: .buffered, defer: false)
        window.contentView = recorder
        recorder.performClick(nil)
        precondition(recorder.recording && window.firstResponder === recorder)
        precondition(recorder.performKeyEquivalent(with: event) && !recorder.recording)
        precondition(adapter.active == recorded)
        recorder.performClick(nil)
        let escape = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: 0,
                                      context: nil, characters: "\u{1B}", charactersIgnoringModifiers: "\u{1B}",
                                      isARepeat: false, keyCode: UInt16(kVK_Escape))!
        precondition(recorder.performKeyEquivalent(with: escape) && !recorder.recording && adapter.active == recorded)
        precondition(MenuPreferences(defaults: defaults, system: adapter).shortcut == recorded)
        model.stop()
        precondition(adapter.calls.last == "unregister")
        print("PASS conflict-invalid-choice-shutdown")

        model.setLogin(true)
        precondition(model.loginStatus == "Approval required")
        adapter.loginStatus = "Off"
        model.refreshLogin()
        precondition(model.loginStatus == "Off")
        model.setLogin(false)
        precondition(adapter.calls.last == "login-off")
        print("PASS observed-login-approval-revocation-disable")
    }
}
#endif
