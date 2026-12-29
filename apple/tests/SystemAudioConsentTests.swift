import CoreAudio
import Foundation

/// System audio chosen before is restored on the next app start without a click or the app's sheet (bug 5325r), with a
/// yes for each workspace, and what a workspace on another computer gets of the sound. Nothing here opens a tap.
/// Compile with apple/App/SystemAudio.swift:
/// swiftc -parse-as-library apple/App/SystemAudio.swift apple/tests/SystemAudioConsentTests.swift -o apple/.build/system-audio-consent-tests
/// Keeps the yes in memory: macOS writes a test's own preferences to the person's real folder.
final class MemoryDefaults: UserDefaults {
    private var values: [String: Any] = [:]
    override func object(forKey key: String) -> Any? { values[key] }
    override func bool(forKey key: String) -> Bool { values[key] as? Bool ?? false }
    override func stringArray(forKey key: String) -> [String]? { values[key] as? [String] }
    override func set(_ value: Any?, forKey key: String) { values[key] = value }
    override func set(_ value: Bool, forKey key: String) { values[key] = value }
    override func removeObject(forKey key: String) { values[key] = nil }
}

@main
struct SystemAudioConsentTests {
    static func main() {
        let defaults = MemoryDefaults()
        func consent(_ origin: String) -> SystemAudioConsent {
            SystemAudioConsent(origin: URL(string: origin)!, defaults: defaults)
        }
        thisMac(consent)
        otherComputers(consent, defaults)
        questions(consent)
        ends(consent)
        levels()
        print("SystemAudioConsentTests passed")
    }

    static let front = SystemAudioWindow(onScreen: true, inFront: true)
    static let behind = SystemAudioWindow(onScreen: true)

    static func thisMac(_ consent: (String) -> SystemAudioConsent) {
        let first = consent("http://127.0.0.1:8737")
        precondition(!first.allowed, "nothing is allowed before the person says yes")
        precondition(first.step(resume: false, window: front) == .confirm, "a first click shows the app's sheet")
        precondition(first.step(resume: true, window: front) == .awaitClick, "a start never shows a sheet on its own")
        first.record()
        // A new app start reads the same defaults, at another port: the yes survives the restart.
        let restarted = consent("http://127.0.0.1:50211")
        precondition(restarted.allowed, "the yes is kept across app starts")
        precondition(restarted.step(resume: true, window: behind) == .capture, "a start restores system audio without a click")
        precondition(restarted.step(resume: false, window: front) == .capture, "a later click does not ask again")
        precondition(restarted.handover == .samples)
    }

    static func otherComputers(_ consent: (String) -> SystemAudioConsent, _ defaults: UserDefaults) {
        let studio = consent("https://studio.example"), attic = consent("https://attic.example:8443")
        precondition(!studio.allowed, "the yes to this Mac's workspace is none to another computer's")
        precondition(studio.handover == .levels && attic.handover == .levels, "another computer never gets samples")
        precondition(consent("http://studio.example").handover == .levels, "http alone does not make it this Mac")
        studio.record()
        studio.record()
        precondition(studio.allowed && !attic.allowed, "a yes for one is no yes for another")
        precondition(!consent("https://studio.example:8443").allowed, "another port is another workspace")
        precondition(SystemAudioConsent.others(in: defaults) == ["https://studio.example"])
        precondition(studio.step(resume: true, window: front) == .capture)
        precondition(studio.step(resume: true, window: behind) == .awaitClick, "it starts only in the front window")
        precondition(attic.step(resume: true, window: front) == .awaitClick)
        attic.record()
        studio.withdraw()
        precondition(!studio.allowed && attic.allowed && consent("http://127.0.0.1:1").allowed, "one yes is taken back alone")
        precondition(studio.step(resume: false, window: front) == .confirm, "after that the app asks again")
        consent("http://127.0.0.1:2").withdraw()
        precondition(!consent("http://127.0.0.1:1").allowed && attic.allowed)
        consent("http://127.0.0.1:1").record()
    }

    static func questions(_ consent: (String) -> SystemAudioConsent) {
        let studio = consent("https://studio.example:8443")
        let named = studio.question(name: "Stu\ndio\u{202E}")
        precondition(named.title.contains("“Studio” (studio.example:8443)"), named.title)
        precondition(studio.question(name: nil).title.contains("studio.example:8443"))
        precondition(studio.question(name: String(repeating: "x", count: 500)).title.count < 160)
        // The address of the hz on this Mac itself may be asked about too: nothing may call it another computer.
        let words = named.title + named.text
        precondition(words.contains("over the network") && !words.contains("another computer"), words)
        precondition(words.contains("minimise") && words.contains("lock the screen"), "the question says when it ends")
        precondition(consent("http://127.0.0.1:1").question(name: "Studio").title.contains("this Mac"))
    }

    static func ends(_ consent: (String) -> SystemAudioConsent) {
        typealias Window = SystemAudioWindow
        let attic = consent("https://attic.example:8443"), mac = consent("http://127.0.0.1:1")
        for workspace in [attic, mac] {
            precondition(workspace.standing(selected: true, sameDocument: true, window: front, confirmed: true) == .goesOn)
            precondition(workspace.standing(selected: false, sameDocument: true, window: front, confirmed: true) == .ends, "another workspace")
            precondition(workspace.standing(selected: true, sameDocument: false, window: front, confirmed: true) == .ends, "another page")
            // Another app in front, another Space, and full screen of the window or of a video: still on screen.
            precondition(workspace.standing(selected: true, sameDocument: true, window: behind, confirmed: true) == .goesOn)
            // Closed, or for a moment between two windows on the way into a full screen: a second look decides.
            precondition(workspace.standing(selected: true, sameDocument: true, window: .gone, confirmed: true) == .unsure)
            precondition(workspace.step(resume: false, window: front, needsPress: true) == .capture, "a press starts it again")
        }
        precondition(attic.standing(selected: true, sameDocument: true, window: front, confirmed: false) == .ends)
        precondition(mac.standing(selected: true, sameDocument: true, window: front, confirmed: false) == .goesOn)
        for (name, window) in [("minimised", Window(minimised: true)), ("minimised, still drawn", Window(onScreen: true, minimised: true)),
                               ("hidden", Window(appHidden: true)), ("locked", Window(onScreen: true, locked: true, inFront: true)),
                               ("locked in a full screen", Window(locked: true))] {
            precondition(attic.standing(selected: true, sameDocument: true, window: window, confirmed: true) == .ends, name)
            precondition(attic.step(resume: true, window: window) == .awaitClick, name)
        }
        for window in [Window(minimised: true), Window(appHidden: true), Window(onScreen: true, locked: true)] {
            precondition(mac.standing(selected: true, sameDocument: true, window: window, confirmed: true) == .goesOn)
        }
        precondition(attic.step(resume: true, window: front) == .capture)
        precondition(attic.step(resume: true, window: front, needsPress: true) == .awaitClick, "after an end only a press starts it")
        precondition(mac.step(resume: true, window: front, needsPress: true) == .capture)
        attic.withdraw()
        precondition(attic.standing(selected: true, sameDocument: true, window: front, confirmed: true) == .ends, "a yes taken back")
    }

    // MARK: what another computer gets

    static let rate = 48_000.0

    static func tone(_ frequency: Double, amplitude: Double, seconds: Double) -> [Float] {
        (0..<Int(seconds * rate)).map { Float(amplitude * sin(2 * .pi * frequency * Double($0) / rate)) }
    }

    /// Feeds the tap's own callback path in buffers of 512 and returns every picture the page could have read.
    static func pictures(_ sound: [Float]) -> [[Int]] {
        let tap = TapLevels(rate: rate)
        var seen: [[Int]] = []
        for start in stride(from: 0, to: sound.count, by: 512) {
            sound[start..<min(start + 512, sound.count)].withUnsafeBytes { bytes in
                var list = AudioBufferList(mNumberBuffers: 1, mBuffers: AudioBuffer(
                    mNumberChannels: 1, mDataByteSize: UInt32(bytes.count), mData: UnsafeMutableRawPointer(mutating: bytes.baseAddress)))
                withUnsafePointer(to: &list) { tap.append($0) }
            }
            // The page reads as often as it can; it gets the numbers of the sound's own pace.
            for _ in 0..<3 { seen.append(tap.levels()) }
        }
        precondition(tap.hasReceivedSamples == !sound.isEmpty)
        precondition(tap.page() is [Int], "never samples")
        return seen
    }

    static func changes(_ rows: [[Int]]) -> Int { zip(rows, rows.dropFirst()).filter { $0 != $1 }.count }

    static func levels() {
        // Four "syllables" of a quarter second, equally loud, whose tones differ as vowels do: said in two orders.
        let vowels = [300.0, 700.0, 1_500.0, 3_200.0].map { tone($0, amplitude: 0.3, seconds: 0.25) }
        let one = pictures(Array(repeating: vowels[0] + vowels[1] + vowels[2] + vowels[3], count: 4).flatMap { $0 })
        let two = pictures(Array(repeating: vowels[2] + vowels[0] + vowels[3] + vowels[1], count: 4).flatMap { $0 })
        // The spectrum moves with no syllable, and tells the two orders apart by one step at most.
        let shapes = (one.map { Array($0.dropFirst(2)) }, two.map { Array($0.dropFirst(2)) })
        precondition(changes(shapes.0) <= 4 && changes(shapes.1) <= 4, "the spectrum changes at most once a second")
        let apart = zip(shapes.0, shapes.1).flatMap { zip($0, $1).map { abs($0 - $1) } }.max()!
        precondition(apart <= 1, "the order of sounds within a second shows: \(apart) steps")
        precondition(shapes.0.last!.max()! == 15, "the picture is there at all")
        // Loudness: the pace of the sound, however often the page reads.
        var burst: [Float] = []
        for index in 0..<40 { burst += tone(440, amplitude: index % 2 == 0 ? 0.5 : 0.05, seconds: 0.1) }
        let loud = pictures(burst).map { $0[0] }
        let moves = zip(loud, loud.dropFirst()).filter { $0 != $1 }.count
        precondition(moves > 20 && moves <= 60, "at most 15 a second, and the beat shows: \(moves)")
        // What crosses to the page in a second, if every number were new.
        let bits = 15 * 2 * 5 + CoarseSpectrum.bands * 4
        precondition(bits < 200)
        // Silence and nonsense stay quiet; no number leaves its range.
        precondition(pictures([Float](repeating: 0, count: 96_000)).allSatisfy { $0.allSatisfy { $0 == 0 } })
        let wild = pictures([Float](repeating: .nan, count: 48_000) + [Float](repeating: .infinity, count: 48_000)
            + tone(100, amplitude: 1_000, seconds: 2))
        precondition(wild.allSatisfy { $0.count == 10 && $0[0...1].allSatisfy((0...31).contains) && $0[2...].allSatisfy((0...15).contains) })
        // Low and high land where they belong, so the visualizer has something to show.
        let bass = pictures(tone(80, amplitude: 0.3, seconds: 2)).last!, treble = pictures(tone(9_000, amplitude: 0.3, seconds: 2)).last!
        precondition(bass[1] > 20 && treble[1] == 0 && bass[2] > bass[9] && treble[9] > treble[2], "\(bass) \(treble)")
        // A tap at the lowest and highest rate it accepts.
        for rate in [8_000.0, 192_000.0] {
            var spectrum = CoarseSpectrum(rate: rate)
            for index in 0..<Int(rate * 1.1) { spectrum.add(Float(0.3 * sin(2 * .pi * 440 * Double(index) / rate))) }
            let row = [Int](unsafeUninitializedCapacity: CoarseSpectrum.count) { spectrum.copy(to: $0.baseAddress!); $1 = CoarseSpectrum.count }
            precondition(row[0] > 15 && row[2...].max() == 15, "\(rate): \(row)")
        }
        print("levels: \(bits) bits a second at most, samples \(Int(rate) * 32); orders \(apart) step apart")
    }
}
