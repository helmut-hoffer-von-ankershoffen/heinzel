import Foundation

/// Run from the repository root (macOS with Xcode):
/// xcrun swiftc -parse-as-library apple/Shared/SoundscapeRepeat.swift apple/tests/SoundscapeRepeatModeTests.swift -o apple/.build/repeat-mode-tests && apple/.build/repeat-mode-tests
@main struct SoundscapeRepeatModeTests {
    static func main() {
        // Off -> repeat all -> repeat one -> off, like the in-app player (bptdr).
        precondition(SoundscapeRepeat.next(after: "Off") == "Album")
        precondition(SoundscapeRepeat.next(after: "Album") == "Track")
        precondition(SoundscapeRepeat.next(after: "Track") == "Off")
        precondition(SoundscapeRepeat.next(after: "bogus") == "Off")
        var mode = "Off"
        var seen: [String] = []
        for _ in 0..<3 { mode = SoundscapeRepeat.next(after: mode); seen.append(mode) }
        precondition(seen == ["Album", "Track", "Off"])
        precondition(SoundscapeRepeat.symbol("Track") == "repeat.1")
        precondition(SoundscapeRepeat.symbol("Album") == "repeat" && SoundscapeRepeat.symbol("Off") == "repeat")
        precondition(SoundscapeRepeat.isActive("Album") && SoundscapeRepeat.isActive("Track") && !SoundscapeRepeat.isActive("Off"))
        precondition(SoundscapeRepeat.label("Track") == "Repeat one" && SoundscapeRepeat.label("Album") == "Repeat all")
        // The queue honours repeat one (replay the item) as well as repeat all (wrap) and off (stop at the end).
        precondition(SoundscapeRepeat.indexAfterEnd(of: 1, count: 3, mode: "Track") == 1)
        precondition(SoundscapeRepeat.indexAfterEnd(of: 2, count: 3, mode: "Track") == 2)
        precondition(SoundscapeRepeat.indexAfterEnd(of: 1, count: 3, mode: "Off") == 2)
        precondition(SoundscapeRepeat.indexAfterEnd(of: 2, count: 3, mode: "Off") == nil)
        precondition(SoundscapeRepeat.indexAfterEnd(of: 2, count: 3, mode: "Album") == 0)
        precondition(SoundscapeRepeat.indexAfterEnd(of: 0, count: 0, mode: "Album") == nil)
        print("PASS: repeat cycle, symbols, labels and end-of-track queue order")
    }
}
