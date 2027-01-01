import Foundation

/// Serializes teardown with an in-flight start and keeps failed teardown retryable.
@MainActor
final class AudioStopFence {
    private var cleanup: Task<Void, Never>?

    func stop(after start: Task<Bool, Never>?,
              captureStop: @escaping @MainActor () async -> Bool,
              finished: @escaping @MainActor (Bool) -> Void) {
        guard cleanup == nil else { return }
        cleanup = Task {
            let started = await start?.value ?? false
            let stopped = started ? await captureStop() : true
            cleanup = nil
            finished(stopped)
        }
    }
}

/// The window of a page that hears system audio, as far as the person can notice it there.
struct SystemAudioWindow: Equatable {
    /// `isVisible`: also true for a window on another Space or in full screen, and for the window WebKit moves the page
    /// to while a video fills the screen. Whether it is covered is never asked: then another Space would count as gone.
    var onScreen = false
    var minimised = false, appHidden = false, locked = false
    /// The window the person works in, of the app they work in.
    var inFront = false

    static let gone = SystemAudioWindow()

    /// Not closed. It may be out of sight.
    var open: Bool { onScreen || minimised || appHidden }
    var attended: Bool { onScreen && !minimised && !appHidden && !locked }
}

/// The person's yes to system audio, one for each workspace and kept across app starts (owner bug 5325r): a page that
/// chose system audio before listens again on start without a click or the app's sheet. A yes to one workspace is none
/// to another. macOS keeps its own permission and asks only when it requires that; when it refuses, the capture fails
/// and the page shows the reason once.
struct SystemAudioConsent {
    /// The yes to the workspace on this Mac; its port changes with every start, so it has a key of its own.
    static let key = "systemAudioAllowed"
    /// The addresses of the workspaces reached over the network that have a yes.
    static let othersKey = "systemAudioAllowedWorkspaces"
    /// What a start needs before the capture: the app's sheet, nothing, or a click first (a start after launch never
    /// shows a sheet on its own).
    enum Step: Equatable { case confirm, capture, awaitClick }
    /// What the page gets. Only this Mac's own page reads samples; a page from another computer gets a coarse picture
    /// of the sound (``CoarseSpectrum``) that no speech or music can be made from again.
    enum Handover: Equatable { case samples, levels }
    struct Question: Equatable { let title, text, yes: String }

    let origin: URL
    let defaults: UserDefaults

    init(origin: URL, defaults: UserDefaults = .standard) {
        self.origin = origin
        self.defaults = defaults
    }

    /// Only the app's own service is ever reached over http, at the loopback address.
    var onThisMac: Bool { origin.scheme == "http" && origin.host() == "127.0.0.1" }

    var handover: Handover { onThisMac ? .samples : .levels }

    static func others(in defaults: UserDefaults = .standard) -> [String] { defaults.stringArray(forKey: othersKey) ?? [] }

    var allowed: Bool {
        onThisMac ? defaults.bool(forKey: Self.key) : Self.others(in: defaults).contains(origin.absoluteString)
    }

    func record() {
        guard !allowed else { return }
        if onThisMac { defaults.set(true, forKey: Self.key) }
        else { defaults.set(Self.others(in: defaults) + [origin.absoluteString], forKey: Self.othersKey) }
    }

    /// Takes the yes back. A capture that runs for this workspace ends with it (``holds``).
    func withdraw() {
        guard allowed else { return }
        if onThisMac { defaults.removeObject(forKey: Self.key) }
        else { defaults.set(Self.others(in: defaults).filter { $0 != origin.absoluteString }, forKey: Self.othersKey) }
    }

    /// A page reached over the network restores only in the window in front, and not after the app ended its capture:
    /// then the person presses again (`needsPress`).
    func step(resume: Bool, window: SystemAudioWindow, needsPress: Bool = false) -> Step {
        guard resume else { return allowed ? .capture : .confirm }
        return allowed && (onThisMac || (window.inFront && window.attended && !needsPress)) ? .capture : .awaitClick
    }

    /// `unsure`: no window at this moment. One that opens, or passes the page to a full screen, has such moments.
    enum Standing: Equatable { case goesOn, unsure, ends }

    /// Whether a running capture may go on: the same document of the selected workspace, in an open window, with its
    /// yes. One reached over the network must also still be confirmed (a refused sign-in or certificate ends it), and
    /// its window in sight: not minimised, hidden with the app or behind the lock.
    func standing(selected: Bool, sameDocument: Bool, window: SystemAudioWindow, confirmed: Bool) -> Standing {
        guard selected, sameDocument, allowed, onThisMac || confirmed else { return .ends }
        if onThisMac ? window.open : window.attended { return .goesOn }
        return window.open || window.locked ? .ends : .unsure
    }

    /// The app's own question. The name comes from the other computer, so its address always stands beside it.
    func question(name: String?) -> Question {
        guard !onThisMac else {
            return Question(title: "Share system audio with the workspace on this Mac?",
                            text: "This includes sound from other apps. Heinzelmännchen uses it to animate the visualizer while sharing is on. You can take this back in Connection Help.",
                            yes: "Share system audio")
        }
        let address = origin.host(percentEncoded: false).map { host in origin.port.map { "\(host):\($0)" } ?? host } ?? origin.absoluteString
        let hidden = CharacterSet.controlCharacters.union(.newlines).union(.illegalCharacters)
        let plain = String((name ?? "").unicodeScalars.filter { !hidden.contains($0) }.map(Character.init).prefix(60))
            .trimmingCharacters(in: .whitespaces)
        let shown = plain.isEmpty || plain == address ? address : "“\(plain)” (\(address))"
        return Question(title: "Show \(shown) the rhythm of this Mac’s sound?",
                        text: "This workspace is reached over the network. For its visualizer it gets how loud this Mac plays, also from other apps, and a coarse picture of low and high tones. It gets no sound that could be played again. It ends when you minimise or hide the window or lock the screen. The app asks once for each workspace. You can take this back in Connection Help.",
                        yes: "Share levels")
    }
}

/// The picture of the sound for a page from another computer, and all it gets: about 15 times a second the loudness and
/// the bass in 32 steps, and once a second how the last whole second was spread over eight octaves, in 16 steps.
///
/// Speech is told apart by how its spectrum moves from syllable to syllable, several times a second. Here the spectrum
/// is one mean of a whole second, so the order of the sounds within it is gone; what moves faster is loudness alone.
/// That is under 200 bits a second, where the samples are 1.5 million. The rhythm stays visible, and is meant to.
/// The pace is that of the sound, not of the page: reading more often gives the same numbers.
struct CoarseSpectrum {
    static let bands = 8
    static let loudnessSteps = 31.0, shapeSteps = 15.0
    /// The numbers of one picture: loudness, bass, then the bands from low to high.
    static let count = 2 + bands
    static let low = 40.0, high = 12_000.0
    /// 60 dB from the quietest to the loudest step, in loudness and between the bands.
    static let range = 60.0

    private struct Filter {
        var b0 = 0.0, b1 = 0.0, b2 = 0.0, a1 = 0.0, a2 = 0.0, z1 = 0.0, z2 = 0.0, energy = 0.0

        mutating func add(_ x: Double) {
            let y = b0 * x + z1
            z1 = b1 * x - a1 * y + z2
            z2 = b2 * x - a2 * y
            energy += y * y
        }

        static func lowPass(_ frequency: Double, rate: Double) -> Filter {
            let w = 2 * Double.pi * frequency / rate, alpha = sin(w) / 2.0.squareRoot(), a0 = 1 + alpha
            let b = (1 - cos(w)) / 2 / a0
            return Filter(b0: b, b1: 2 * b, b2: b, a1: -2 * cos(w) / a0, a2: (1 - alpha) / a0)
        }

        static func band(_ frequency: Double, quality: Double, rate: Double) -> Filter {
            guard frequency < rate * 0.45 else { return Filter() }
            let w = 2 * Double.pi * frequency / rate, alpha = sin(w) / (2 * quality), a0 = 1 + alpha
            return Filter(b0: alpha / a0, b2: -alpha / a0, a1: -2 * cos(w) / a0, a2: (1 - alpha) / a0)
        }
    }

    private let window: Int, second: Int
    private var inWindow = 0, inSecond = 0
    private var energy = 0.0
    private var bass: Filter
    private var filters: [Filter]
    /// Written in place: the Core Audio callback allocates nothing.
    private var picture = [Int](repeating: 0, count: count)

    init(rate: Double) {
        window = max(1, Int(rate / 15))
        second = max(1, Int(rate))
        bass = .lowPass(160, rate: rate)
        let step = pow(Self.high / Self.low, 1 / Double(Self.bands))
        filters = (0..<Self.bands).map {
            .band(Self.low * pow(step, Double($0) + 0.5), quality: step.squareRoot() / (step - 1), rate: rate)
        }
    }

    mutating func add(_ sample: Float) {
        let x = sample.isFinite ? Double(max(-4, min(4, sample))) : 0
        energy += x * x
        bass.add(x)
        for index in filters.indices { filters[index].add(x) }
        inWindow += 1
        inSecond += 1
        if inWindow == window { closeWindow() }
        if inSecond == second { closeSecond() }
    }

    private mutating func closeWindow() {
        picture[0] = Self.loudness(energy / Double(window))
        picture[1] = Self.loudness(bass.energy / Double(window))
        energy = 0
        bass.energy = 0
        inWindow = 0
    }

    private mutating func closeSecond() {
        var strongest = 0.0
        for filter in filters { strongest = max(strongest, filter.energy) }
        let heard = strongest / Double(second) > 1e-7
        for index in filters.indices {
            let below = heard && filters[index].energy > 0 ? 10 * log10(filters[index].energy / strongest) : -Self.range
            picture[2 + index] = Int((max(0, 1 + below / Self.range) * Self.shapeSteps).rounded())
            filters[index].energy = 0
        }
        inSecond = 0
    }

    private static func loudness(_ power: Double) -> Int {
        guard power > 0 else { return 0 }
        return Int((max(0, min(1, 1 + 10 * log10(power) / range)) * loudnessSteps).rounded())
    }

    func copy(to target: UnsafeMutablePointer<Int>) {
        for index in 0..<Self.count { target[index] = picture[index] }
    }
}

#if os(macOS)

import AppKit
import CoreAudio
import Foundation

extension SystemAudioWindow {
    @MainActor static func of(_ window: NSWindow?) -> SystemAudioWindow {
        let session = CGSessionCopyCurrentDictionary() as? [String: Any]
        // Another person's session in front counts as locked: nobody sees this window either.
        let locked = session?["CGSSessionScreenIsLocked"] as? Bool ?? false
            || !(session?[kCGSessionOnConsoleKey as String] as? Bool ?? true)
        guard let window else { return SystemAudioWindow(appHidden: NSApp.isHidden, locked: locked) }
        return SystemAudioWindow(onScreen: window.isVisible, minimised: window.isMiniaturized, appHidden: NSApp.isHidden,
                                 locked: locked, inFront: NSApp.isActive && (window.isKeyWindow || window.isMainWindow))
    }
}

/// A capture as the page's bridge drives it; a test puts one in its place that opens no tap.
@MainActor
protocol SystemAudioCapture: AnyObject {
    var sampleRate: Double { get }
    func confirm(_ question: SystemAudioConsent.Question, in window: NSWindow) async -> Bool
    func start(_ handover: SystemAudioConsent.Handover) async -> Bool
    func read() -> Any?
    func stop()
}

/// Where the tap's callback puts the sound, and what the page then reads of it.
protocol TapOutput: AnyObject, Sendable {
    var hasReceivedSamples: Bool { get }
    func append(_ input: UnsafePointer<AudioBufferList>)
    func page() -> Any
}

/// For a page from another computer. No sample is kept: each goes into the running sums and is gone.
final class TapLevels: TapOutput, @unchecked Sendable {
    private let lock = NSLock()
    private var spectrum: CoarseSpectrum
    private var received = false

    var hasReceivedSamples: Bool { lock.withLock { received } }

    init(rate: Double) { spectrum = CoarseSpectrum(rate: rate) }

    func append(_ input: UnsafePointer<AudioBufferList>) {
        guard input.pointee.mNumberBuffers == 1 else { return }
        let buffer = input.pointee.mBuffers
        let size = Int(buffer.mDataByteSize)
        guard buffer.mNumberChannels == 1, size > 0, size.isMultiple(of: MemoryLayout<Float>.size),
              let data = buffer.mData, lock.try() else { return }
        defer { lock.unlock() }
        received = true
        let samples = data.assumingMemoryBound(to: Float.self)
        for index in 0..<(size / MemoryLayout<Float>.size) { spectrum.add(samples[index]) }
    }

    func levels() -> [Int] {
        [Int](unsafeUninitializedCapacity: CoarseSpectrum.count) { target, count in
            let start = target.baseAddress!
            start.initialize(repeating: 0, count: CoarseSpectrum.count)
            lock.withLock { spectrum.copy(to: start) }
            count = CoarseSpectrum.count
        }
    }

    func page() -> Any { levels() }
}

final class TapSamples: TapOutput, @unchecked Sendable {
    private let lock = NSLock()
    private let capacity: Int
    private let storage: UnsafeMutableRawPointer
    private var offset = 0
    private var buffered = 0
    private var received = false

    var hasReceivedSamples: Bool { lock.withLock { received } }

    init(rate: Double) {
        capacity = Int(rate / 4) * MemoryLayout<Float>.size
        storage = .allocate(byteCount: capacity, alignment: MemoryLayout<Float>.alignment)
    }

    deinit { storage.deallocate() }

    func append(_ input: UnsafePointer<AudioBufferList>) {
        guard input.pointee.mNumberBuffers == 1 else { return }
        let buffer = input.pointee.mBuffers
        let size = Int(buffer.mDataByteSize)
        guard buffer.mNumberChannels == 1,
              size > 0, size.isMultiple(of: MemoryLayout<Float>.size),
              let data = buffer.mData, lock.try() else { return }
        defer { lock.unlock() }
        received = true
        // The Core Audio callback never waits for a reader or allocates a packet.
        let count = min(size, capacity)
        let start = data.advanced(by: size - count)
        let first = min(count, capacity - offset)
        storage.advanced(by: offset).copyMemory(from: start, byteCount: first)
        storage.copyMemory(from: start.advanced(by: first), byteCount: count - first)
        offset = (offset + count) % capacity
        buffered = min(buffered + count, capacity)
    }

    func drain() -> String {
        let packet = lock.withLock { () -> Data in
            guard buffered > 0 else { return Data() }
            let start = (offset - buffered + capacity) % capacity
            let first = min(buffered, capacity - start)
            var packet = Data(bytes: storage.advanced(by: start), count: first)
            packet.append(storage.assumingMemoryBound(to: UInt8.self), count: buffered - first)
            buffered = 0
            return packet
        }
        return packet.base64EncodedString()
    }

    func page() -> Any { drain() }
}

enum TapHealth {
    // Invalid objects and devices are terminal; other property errors leave health unknown.
    static func isStopped(propertyStatus: OSStatus, running: UInt32) -> Bool {
        propertyStatus == kAudioHardwareBadDeviceError || propertyStatus == kAudioHardwareBadObjectError
            || (propertyStatus == noErr && running == 0)
    }
}

@MainActor
final class SystemAudio: SystemAudioCapture {
    static let available = true
    /// The output route used for ordinary playback. This query never opens an input or a process tap.
    static var defaultPlaybackOutput: AudioDeviceID? {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
            mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var device = AudioDeviceID(kAudioObjectUnknown)
        var size = UInt32(MemoryLayout.size(ofValue: device))
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil,
                                         &size, &device) == noErr, device != kAudioObjectUnknown else { return nil }
        return device
    }

    private var tap = AudioObjectID(kAudioObjectUnknown)
    private var device = AudioObjectID(kAudioObjectUnknown)
    private var io: AudioDeviceIOProcID?
    private var output: (any TapOutput)?
    private weak var consentSheet: NSWindow?
    private(set) var sampleRate = 48_000.0

    /// The question of Connection Help's own test, which hands nothing to a page.
    static let testQuestion = SystemAudioConsent.Question(
        title: "Test system audio?",
        text: "This includes sound from other apps. Heinzelmännchen listens for two seconds and tells you whether sound arrived. No workspace gets it.",
        yes: "Test system audio")

    func confirm(_ question: SystemAudioConsent.Question, in window: NSWindow) async -> Bool {
        guard window.attachedSheet == nil else { return false }
        let alert = NSAlert()
        alert.messageText = question.title
        alert.informativeText = question.text
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: question.yes)
        consentSheet = alert.window
        defer { consentSheet = nil }
        return await alert.beginSheetModal(for: window) == .alertSecondButtonReturn
    }

    func start(_ handover: SystemAudioConsent.Handover) async -> Bool {
        // A second start must not overwrite the resources owned by the first one.
        guard tap == kAudioObjectUnknown, device == kAudioObjectUnknown, io == nil else { return false }
        guard let description = tapDescription(), createTap(description), createDevice(description) else {
            stop()
            return false
        }
        let output: any TapOutput = handover == .samples ? TapSamples(rate: sampleRate) : TapLevels(rate: sampleRate)
        let status = AudioDeviceCreateIOProcIDWithBlock(&io, device, nil) { @Sendable _, input, _, _, _ in
            output.append(input)
        }
        guard status == noErr, let io, AudioDeviceStart(device, io) == noErr else {
            stop()
            return false
        }
        self.output = output
        return true
    }

    var hasReceivedSamples: Bool { output?.hasReceivedSamples ?? false }

    /// What the page gets: samples as text, or the numbers of a ``CoarseSpectrum``.
    func read() -> Any? {
        guard let output else { return nil }
        var address = property(kAudioDevicePropertyDeviceIsRunning)
        var running: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        let status = AudioObjectGetPropertyData(device, &address, 0, nil, &size, &running)
        if TapHealth.isStopped(propertyStatus: status, running: running) {
            stop()
            return nil
        }
        return output.page()
    }

    func stop() {
        if let sheet = consentSheet, let parent = sheet.sheetParent {
            parent.endSheet(sheet, returnCode: .alertFirstButtonReturn)
        }
        if let io {
            AudioDeviceStop(device, io)
            AudioDeviceDestroyIOProcID(device, io)
            self.io = nil
        }
        if device != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(device)
            device = kAudioObjectUnknown
        }
        if tap != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tap)
            tap = kAudioObjectUnknown
        }
        output = nil
    }

    private func tapDescription() -> CATapDescription? {
        #if DEBUG
        // A live test can confine capture to its own sound source. An invalid target fails closed.
        if let value = ProcessInfo.processInfo.environment["HZ_SPIKE_AUDIO_PID"] {
            guard var pid = pid_t(value), pid > 0 else { return nil }
            var address = property(kAudioHardwarePropertyTranslatePIDToProcessObject)
            var process = AudioObjectID(kAudioObjectUnknown)
            var size = UInt32(MemoryLayout<AudioObjectID>.size)
            guard AudioObjectGetPropertyData(
                AudioObjectID(kAudioObjectSystemObject), &address, UInt32(MemoryLayout<pid_t>.size), &pid, &size, &process
            ) == noErr, process != kAudioObjectUnknown else { return nil }
            return CATapDescription(monoMixdownOfProcesses: [process])
        }
        #endif
        return CATapDescription(monoGlobalTapButExcludeProcesses: [])
    }

    private func createTap(_ description: CATapDescription) -> Bool {
        description.name = "Heinzelmännchen System Audio"
        description.isPrivate = true
        description.muteBehavior = .unmuted
        guard AudioHardwareCreateProcessTap(description, &tap) == noErr else { return false }
        var formatAddress = property(kAudioTapPropertyFormat)
        var format = AudioStreamBasicDescription()
        var size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        guard AudioObjectGetPropertyData(tap, &formatAddress, 0, nil, &size, &format) == noErr,
              format.mFormatID == kAudioFormatLinearPCM,
              format.mFormatFlags & kAudioFormatFlagIsFloat != 0,
              format.mFormatFlags & kAudioFormatFlagIsBigEndian == 0,
              format.mBitsPerChannel == 32,
              format.mChannelsPerFrame == 1, format.mBytesPerFrame == MemoryLayout<Float>.size,
              (8_000...192_000).contains(format.mSampleRate) else { return false }
        sampleRate = format.mSampleRate
        return true
    }

    private func createDevice(_ description: CATapDescription) -> Bool {
        let settings: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Heinzelmännchen System Audio",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: description.uuid.uuidString]],
        ]
        return AudioHardwareCreateAggregateDevice(settings as CFDictionary, &device) == noErr
    }

    private func property(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }
}

#elseif canImport(ScreenCaptureKit)

import AudioToolbox
import CoreMedia
import Foundation
@preconcurrency import ScreenCaptureKit

/// Holds at most a fraction of a second of mono PCM. The workspace reads it locally for analysis.
@available(iOS 27.0, *)
private final class AudioSamples: NSObject, SCStreamOutput, @unchecked Sendable {
    private let lock = NSLock()
    private var bytes = Data()
    private var received = false

    var hasReceivedSamples: Bool { lock.withLock { received } }

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, let format = sample.formatDescription,
              let description = CMAudioFormatDescriptionGetStreamBasicDescription(format)?.pointee,
              description.mFormatID == kAudioFormatLinearPCM,
              description.mFormatFlags & kAudioFormatFlagIsFloat != 0,
              description.mChannelsPerFrame == 1, description.mBitsPerChannel == 32,
              description.mSampleRate == 48_000 else { return }
        let frames = CMSampleBufferGetNumSamples(sample)
        guard frames > 0, frames <= 12_000 else { return }
        let count = frames * MemoryLayout<Float>.size
        var packet = Data(count: count)
        let result = packet.withUnsafeMutableBytes { (storage: UnsafeMutableRawBufferPointer) -> OSStatus in
            var audio = AudioBufferList(
                mNumberBuffers: 1,
                mBuffers: AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(count), mData: storage.baseAddress)
            )
            return CMSampleBufferCopyPCMDataIntoAudioBufferList(sample, at: 0, frameCount: Int32(frames), into: &audio)
        }
        guard result == noErr else { return }
        lock.withLock {
            received = true
            bytes.append(packet)
            if bytes.count > 48_000 { bytes.removeFirst(bytes.count - 48_000) }
        }
    }

    func drain() -> String {
        lock.withLock {
            let packet = bytes.base64EncodedString()
            bytes.removeAll(keepingCapacity: true)
            return packet
        }
    }
}

@available(iOS 27.0, *)
@MainActor
final class SystemAudio: NSObject, SCContentSharingPickerObserver, SCStreamDelegate {
    let sampleRate = 48_000.0
    static var available: Bool { SCContentSharingPicker.shared.isAvailable }

    private static var owner: SystemAudio?
    private let picker = SCContentSharingPicker.shared
    private var pending: CheckedContinuation<Bool, Never>?
    private var stream: SCStream?
    private var output: AudioSamples?
    private var revision = 0
    private var pickerTimeout: Task<Void, Never>?
    private var captureStart: Task<Bool, Never>?
    private let stopFence = AudioStopFence()
    private var didStop = false
    private var tearingDown = false
    private var used = false

    func start() async -> Bool {
        guard !used else { return false }
        guard Self.owner == nil else {
            if Self.owner?.tearingDown == true { Self.owner?.stop() }
            return false
        }
        guard !picker.isActive else { return false } // A screenshot picker already owns this selection.
        used = true
        Self.owner = self
        return await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                pending = continuation
                picker.add(self)
                picker.isActive = true
                pickerTimeout = Task { [weak self] in
                    do { try await Task.sleep(for: .seconds(60)) } catch { return }
                    self?.stop()
                }
                picker.present()
            }
        } onCancel: {
            Task { @MainActor in self.stop() }
        }
    }

    func read() -> String? { output?.drain() }
    var hasReceivedSamples: Bool { output?.hasReceivedSamples == true }

    func stop() {
        tearingDown = true
        revision += 1
        finishPicker(false)
        output = nil
        guard let current = stream else {
            releaseOwner()
            return
        }
        stopFence.stop(after: captureStart, captureStop: {
            do { try await current.stopCapture(); return true }
            catch { return self.didStop }
        }, finished: { stopped in
            guard stopped else { return }
            self.stream = nil
            self.captureStart = nil
            self.releaseOwner()
        })
    }

    private func releaseOwner() {
        if Self.owner === self { picker.isActive = false; Self.owner = nil }
    }

    private func finishPicker(_ result: Bool) {
        guard let continuation = pending else { return }
        pending = nil
        pickerTimeout?.cancel()
        pickerTimeout = nil
        picker.remove(self)
        if !result, stream == nil, Self.owner === self {
            picker.isActive = false
            Self.owner = nil
        }
        continuation.resume(returning: result)
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        Task { @MainActor in
            if self.stream == nil { self.finishPicker(false) }
        }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: any Error) {
        Task { @MainActor in
            if self.stream == nil { self.finishPicker(false) }
        }
    }

    nonisolated func contentSharingPicker(
        _ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?
    ) {
        Task { @MainActor in self.startCapture(filter) }
    }

    private func startCapture(_ filter: SCContentFilter) {
        guard pending != nil, self.stream == nil else { return }
        let configuration = SCStreamConfiguration()
        configuration.capturesAudio = true
        configuration.sampleRate = 48_000
        configuration.channelCount = 1
        let samples = AudioSamples()
        let capture = SCStream(filter: filter, configuration: configuration, delegate: self)
        self.stream = capture
        let attempt = revision
        let starting = Task { @MainActor in
            do {
                try capture.addStreamOutput(samples, type: .audio, sampleHandlerQueue: DispatchQueue(label: "team.heinzel.audio"))
                try await capture.startCapture()
                return true
            } catch { return false }
        }
        captureStart = starting
        Task {
            let started = await starting.value
            guard attempt == revision else { return }
            if started {
                output = samples
                finishPicker(true)
            } else { stop() }
        }
    }

    nonisolated func stream(_ stream: SCStream, didStopWithError error: any Error) {
        let stopped = ObjectIdentifier(stream)
        Task { @MainActor in
            if self.stream.map(ObjectIdentifier.init) == stopped { self.didStop = true; stop() }
        }
    }
}

#endif
