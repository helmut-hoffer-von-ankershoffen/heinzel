#if os(macOS)
import AppKit
import CoreAudio

/// The two Mac sounds of the countdown, drawn from the prototype's tones so no audio file ships with the app.
enum CountdownTone: String, CaseIterable {
    case chime, ring

    private var notes: [(frequency: Double, start: Double, length: Double)] {
        switch self {
        case .chime: [(880, 0, 0.5)]
        case .ring: [(784, 0, 0.25), (988, 0.28, 0.4)]
        }
    }

    /// 16-bit mono WAV: each note rises for 20 ms and then decays.
    var wave: Data {
        let rate = 22_050.0
        let length = notes.map { $0.start + $0.length }.max()! + 0.05
        var samples = [Double](repeating: 0, count: Int(length * rate))
        for note in notes {
            for index in 0..<Int(note.length * rate) {
                let time = Double(index) / rate
                let level = time < 0.02 ? time / 0.02 : pow(0.007, (time - 0.02) / (note.length - 0.02))
                samples[Int(note.start * rate) + index] += 0.15 * level * sin(2 * .pi * note.frequency * time)
            }
        }
        var data = Data()
        func put<T: FixedWidthInteger>(_ value: T) {
            withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) }
        }
        let bytes = UInt32(samples.count * 2)
        data.append(contentsOf: "RIFF".utf8); put(36 + bytes); data.append(contentsOf: "WAVEfmt ".utf8)
        put(UInt32(16)); put(UInt16(1)); put(UInt16(1)); put(UInt32(rate)); put(UInt32(rate) * 2)
        put(UInt16(2)); put(UInt16(16)); data.append(contentsOf: "data".utf8); put(bytes)
        for sample in samples { put(Int16(max(-1, min(1, sample)) * 32_767)) }
        return data
    }
}

/// Sounds once when the presentation's cue or sound changes; the repeating ring lasts until either changes.
/// Muted, silent, a locked screen and a running call all end it at once.
@MainActor
final class CountdownSounder {
    private let play: @MainActor (CountdownTone) -> Void
    private let every: TimeInterval
    private var key = ""
    private(set) var ringing: Timer?

    init(every: TimeInterval = AttentionPresentation.ringEvery, play: @escaping @MainActor (CountdownTone) -> Void = { CountdownSounder.system($0) }) {
        self.every = every
        self.play = play
    }

    func update(_ presentation: AttentionPresentation?, inCall: Bool = false) {
        let sound = inCall ? .silent : presentation?.macSound ?? .silent
        let next = "\(presentation?.cue ?? "")|\(sound.rawValue)"
        guard next != key else { return }
        key = next
        ringing?.invalidate()
        ringing = nil
        switch sound {
        case .chime: play(.chime)
        case .ringOnce: play(.ring)
        case .ringRepeating:
            play(.ring)
            let timer = Timer(timeInterval: every, repeats: true) { [weak self] _ in
                MainActor.assumeIsolated { self?.play(.ring) }
            }
            RunLoop.main.add(timer, forMode: .common)
            ringing = timer
        case .silent, .nothing, .muted: break
        }
    }

    private static let sounds: [CountdownTone: NSSound] = Dictionary(
        uniqueKeysWithValues: CountdownTone.allCases.compactMap { tone in NSSound(data: tone.wave).map { (tone, $0) } })

    static func system(_ tone: CountdownTone) {
        sounds[tone]?.stop()
        sounds[tone]?.play()
    }
}

/// Whether some app is recording from the default microphone, which is how a call shows without any permission.
enum CountdownCall {
    static func active() -> Bool {
        func read(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32? {
            var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                     mElement: kAudioObjectPropertyElementMain)
            var value: UInt32 = 0
            var size = UInt32(MemoryLayout<UInt32>.size)
            return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value : nil
        }
        guard let input = read(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultInputDevice),
              input != kAudioObjectUnknown else { return false }
        return read(input, kAudioDevicePropertyDeviceIsRunningSomewhere) == 1
    }
}
#endif
