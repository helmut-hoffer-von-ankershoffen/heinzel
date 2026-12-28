#if os(macOS)
import Foundation

/// The commands of the bridge's place `tabs` (ADR 0162): their exact arguments, limits and refusals, the same as
/// `desktop/src/browser-agent.js` has, which hz's own models were written for.
///
/// This app opens, reads and scrolls. Clicking, typing and keys are checked like the others and then refused in words.
/// New after 0.9.98: no published hz registers a token for this place with the Mac app (`--tabs-bridge-token-stdin`).
enum BrowserAgentCommands {
    static let perMinute = 240
    static let navigationsPerMinute = 20
    static let input: Set = ["describe", "click", "type", "key", "confirm"]
    static let navigations: Set = ["open", "navigate"]

    enum Refusal {
        static let paused = BrowserAgentError(code: "paused", message: "The person took over this tab.")
        static let stopped = BrowserAgentError(code: "stopped", message: "The person stopped this agent's use of the browser.")
        static let stale = BrowserAgentError(code: "stale_ref", message: "The page changed, read it again.")
        static let address = BrowserAgentError(code: "refused_url", message: "Only public HTTPS addresses can be opened.")
        static let silent = BrowserAgentError(code: "timeout", message: "The page did not answer. Try again in a moment.")
        static let blank = BrowserAgentError(code: "failed", message: "This tab has no page yet. Navigate it to an address first.")
        static let unopened = BrowserAgentError(
            code: "failed", message: "This page could not be opened, so there is nothing to read. Navigate to another address.")
        static let unknownTab = BrowserAgentError(code: "unknown_tab", message: "Unknown tab.")
        static let window = BrowserAgentError(code: "failed", message: "The built-in browser needs an open app window.")
        static let failed = BrowserAgentError(code: "failed", message: "The browser could not do that.")
        static let agent = BrowserAgentError(code: "invalid", message: "Invalid agent.")
        static let command = BrowserAgentError(code: "invalid", message: "Invalid browser command.")
        static let busy = BrowserAgentError(code: "rate", message: "Too many browser calls at once.")
        static let input = BrowserAgentError(
            code: "failed",
            message: "The Heinzel app cannot click or type for agents yet; the person can do it in the browser panel.")
    }

    // MARK: what a frame may hold

    private typealias Check = @Sendable (Any) -> Bool

    /// A whole number as JSON has it: `3` and `3.0`, never `true`.
    private static func whole(_ low: Int, _ high: Int) -> Check {
        { value in
            guard let number = number(value) else { return false }
            return number.rounded() == number && number >= Double(low) && number <= Double(high)
        }
    }

    private static func number(_ value: Any) -> Double? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID() else { return nil }
        return number.doubleValue
    }

    private static func text(_ low: Int, _ high: Int) -> Check {
        { ($0 as? String).map { (low...high).contains($0.utf16.count) } ?? false }
    }

    private static func one(of words: String...) -> Check { { ($0 as? String).map(words.contains) ?? false } }

    private static func like(_ pattern: String) -> Check {
        { ($0 as? String)?.range(of: "\\A(?:\(pattern))\\z", options: .regularExpression) != nil }
    }

    private static let tab = like("t-[0-9a-f]{8}")
    private static let ref = like("ref_[1-9][0-9]{0,8}")
    private static let place = whole(0, 100_000)
    private static let fingerprint = like("[0-9a-f]{64}")
    private static let modifiers: Check = { value in
        guard let names = value as? [Any], names.count <= 4 else { return false }
        let known = one(of: "alt", "option", "ctrl", "control", "meta", "cmd", "command", "shift")
        return names.allSatisfy { ($0 as? String).map { known($0.lowercased()) } ?? false }
    }

    /// Per command: the keys that must be there, and the ones that may be.
    private static let arguments: [String: (must: [String: Check], may: [String: Check])] = [
        "tabs": ([:], [:]),
        "allow": ([:], [:]),
        "open": ([:], ["url": text(1, 4096)]),
        "close": (["tab": tab], [:]),
        "navigate": (["tab": tab], ["url": text(1, 4096), "to": one(of: "back", "forward", "reload")]),
        "read": (["tab": tab], ["filter": one(of: "all", "interactive"), "ref": ref, "max_chars": whole(1, 1_000_000)]),
        "text": (["tab": tab], ["max_chars": whole(1, 1_000_000)]),
        "screenshot": (["tab": tab], ["scale": { value in number(value).map { $0 >= 0.1 && $0 <= 1 } ?? false }]),
        "scroll": (["tab": tab], [
            "direction": one(of: "up", "down", "left", "right"), "amount": whole(1, 20), "ref": ref, "x": place, "y": place,
        ]),
        "describe": (["tab": tab, "action": one(of: "click", "type", "key")], ["ref": ref, "x": place, "y": place]),
        "click": (["tab": tab, "expect": fingerprint], [
            "ref": ref, "x": place, "y": place, "button": one(of: "left", "middle", "right"), "count": whole(1, 3),
            "modifiers": modifiers,
        ]),
        "type": (["tab": tab, "text": text(1, 10_000), "expect": fingerprint], ["ref": ref]),
        "key": (["tab": tab, "keys": text(1, 40), "expect": fingerprint], [:]),
        "confirm": (["tab": tab, "summary": text(1, 300), "fingerprint": fingerprint, "seconds": whole(1, 120)], [:]),
    ]

    static func checked(_ command: String, _ given: Any?) throws(BrowserAgentError) -> [String: Any] {
        guard let (must, may) = arguments[command], let args = given as? [String: Any],
              must.allSatisfy({ key, fits in args[key].map(fits) ?? false }),
              args.allSatisfy({ key, value in must[key] != nil || may[key]?(value) == true }) else { throw Refusal.command }
        // A target is a ref or a point, never both and never half a point.
        let point = args["x"] != nil || args["y"] != nil, ref = args["ref"] != nil
        if point, ref || args["x"] == nil || args["y"] == nil { throw Refusal.command }
        let action = args["action"] as? String
        let fits = switch command {
        case "navigate": (args["url"] == nil) != (args["to"] == nil)
        case "click": point || ref
        case "describe": action == "click" ? point || ref : action == "key" ? !point && !ref : !point
        default: true
        }
        guard fits else { throw Refusal.command }
        return args
    }

    /// The agent of a frame: exact keys, an id in hz's alphabet and a name fit to be shown on a tab.
    static func agent(_ given: Any?) throws(BrowserAgentError) -> BrowserAgent {
        guard let fields = given as? [String: Any], Set(fields.keys) == ["id", "kind", "name"],
              let id = fields["id"] as? String, like("[A-Za-z0-9_.:-]{1,80}")(id),
              let kind = fields["kind"] as? String, ["heinzel", "external"].contains(kind),
              let name = fields["name"] as? String, name.utf16.count <= 60,
              !name.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7f }) else { throw Refusal.agent }
        let shown = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !shown.isEmpty else { throw Refusal.agent }
        return BrowserAgent(id: id, name: shown, kind: kind)
    }

    static func integer(_ value: Any?) -> Int? { value.flatMap(number).map { Int($0) } }
    static func fraction(_ value: Any?) -> Double? { value.flatMap(number) }
}

/// How often one agent called in the last minute; a refused call does not count.
struct BrowserAgentPace {
    private var calls: [(time: TimeInterval, navigation: Bool)] = []

    mutating func count(_ command: String, now: TimeInterval) throws(BrowserAgentError) {
        let navigation = BrowserAgentCommands.navigations.contains(command)
        calls.removeAll { now - $0.time >= 60 }
        guard calls.count < BrowserAgentCommands.perMinute,
              !navigation || calls.count(where: \.navigation) < BrowserAgentCommands.navigationsPerMinute else {
            let wait = max(1, Int((60 - (now - calls[0].time)).rounded(.up)))
            throw BrowserAgentError(code: "rate", message: "Too many browser calls. Try again in \(wait) seconds.")
        }
        calls.append((now, navigation))
    }

    /// Whether a call of the last minute still counts, also when the agent has no tab any more.
    func counts(at now: TimeInterval) -> Bool { calls.contains { now - $0.time < 60 } }
}
#endif
