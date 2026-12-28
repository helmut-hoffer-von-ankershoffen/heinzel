// heinzel-hearing: turns recorded speech into words with the recognition macOS brings along (ADR 0230).
//
//   languages            print which languages this Mac can turn into words now, and which Apple offers, as JSON
//   hear LANGUAGE...     read base64 of 16 kHz, 16-bit, one-channel sound from standard input; print what each of the
//                        languages makes of it, as JSON
//   fetch LANGUAGE       have macOS get one language from Apple: only after the person pressed a button for it. A line
//                        of JSON for each step of the way; SIGTERM stops it
//
// It never opens a microphone, never asks for a permission and never writes a file. Nothing
// it heard goes to standard error. hz starts it for one recording, and it ends with it.
import AVFoundation
import Foundation
import NaturalLanguage
import Speech

struct Heard: Encodable, Sendable {
    let language: String
    let text: String
    /// How certain the recognition is, 0 to 1, over all words.
    let sure: Double
    /// How much the words read like this language and not like the others that were tried, 0 to 1.
    let reads: Double
}

struct Said: Encodable {
    var problem = ""
    var languages: [String] = []
    /// What Apple offers for this Mac, there or not.
    var offered: [String] = []
    /// How much of a language has arrived, 0 to 1.
    var part: Double?
    var heard: [Heard] = []
}

struct Problem: Error { let word: String }

func tell(_ said: Said) {
    let data = (try? JSONEncoder().encode(said)) ?? Data(#"{"problem":"failed"}"#.utf8)
    FileHandle.standardOutput.write(data + Data("\n".utf8))
}

func say(_ said: Said) -> Never {
    tell(said)
    exit(0)
}

/// The recording from standard input.
func recording() throws -> AVAudioPCMBuffer {
    guard let raw = Data(base64Encoded: FileHandle.standardInput.readDataToEndOfFile()), raw.count >= 2,
        let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true),
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(raw.count / 2)),
        let samples = buffer.int16ChannelData
    else { throw Problem(word: "no-sound") }
    buffer.frameLength = AVAudioFrameCount(raw.count / 2)
    _ = raw.copyBytes(to: UnsafeMutableBufferPointer(start: samples[0], count: raw.count / 2))
    return buffer
}

/// The recording as the recognition wants it.
func converted(_ sound: AVAudioPCMBuffer, to format: AVAudioFormat) throws -> AVAudioPCMBuffer {
    if sound.format == format { return sound }
    let frames = Double(sound.frameLength) * format.sampleRate / sound.format.sampleRate
    guard let converter = AVAudioConverter(from: sound.format, to: format),
        let result = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames) + 1_024)
    else { throw Problem(word: "failed") }
    var given = false
    var failure: NSError?
    converter.convert(to: result, error: &failure) { _, status in
        status.pointee = given ? .endOfStream : .haveData
        defer { given = true }
        return given ? nil : sound
    }
    if failure != nil { throw Problem(word: "failed") }
    return result
}

func reads(_ text: String, like language: String, among languages: [String]) -> Double {
    let recognizer = NLLanguageRecognizer()
    let known = languages.map { NLLanguage(rawValue: String($0.prefix(2))) }
    recognizer.languageConstraints = known
    recognizer.processString(text)
    return recognizer.languageHypotheses(withMaximum: known.count)[NLLanguage(rawValue: String(language.prefix(2)))] ?? 0
}

@available(macOS 26, *)
func installed() async -> [String] {
    guard SpeechTranscriber.isAvailable else { return [] }
    return await SpeechTranscriber.installedLocales.map { $0.identifier(.bcp47) }.sorted()
}

@available(macOS 26, *)
func offered() async -> [String] {
    guard SpeechTranscriber.isAvailable else { return [] }
    return await SpeechTranscriber.supportedLocales.map { $0.identifier(.bcp47) }.sorted()
}

/// The download is the system's own; this only asks for it, says how far it is, and calls it off.
@available(macOS 26, *)
func fetch(_ language: String) async throws {
    let transcriber = SpeechTranscriber(locale: Locale(identifier: language), preset: .transcription)
    guard let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) else { return }
    let progress = request.progress
    signal(SIGTERM, SIG_IGN)
    let stop = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .global())
    stop.setEventHandler {
        progress.cancel()
        exit(1)
    }
    stop.resume()
    let steps = Task {
        while !Task.isCancelled {
            tell(Said(part: min(max(progress.fractionCompleted, 0), 1)))
            try await Task.sleep(for: .milliseconds(500))
        }
    }
    defer { steps.cancel() }
    try await request.downloadAndInstall()
}

@available(macOS 26, *)
func hear(_ sound: AVAudioPCMBuffer, in language: String, among languages: [String]) async throws -> Heard {
    let transcriber = SpeechTranscriber(
        locale: Locale(identifier: language), transcriptionOptions: [], reportingOptions: [],
        attributeOptions: [.transcriptionConfidence])
    guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
        throw Problem(word: "no-language")
    }
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    let (inputs, feed) = AsyncStream.makeStream(of: AnalyzerInput.self)
    feed.yield(AnalyzerInput(buffer: try converted(sound, to: format)))
    feed.finish()
    let words = Task {
        var text = ""
        var sum = 0.0
        var weight = 0.0
        for try await result in transcriber.results {
            text += String(result.text.characters)
            for run in result.text.runs {
                guard let sure = run.transcriptionConfidence else { continue }
                let length = Double(result.text[run.range].characters.count)
                sum += sure * length
                weight += length
            }
        }
        return (text, weight > 0 ? sum / weight : 0)
    }
    if let end = try await analyzer.analyzeSequence(inputs) {
        try await analyzer.finalizeAndFinish(through: end)
    } else {
        await analyzer.cancelAndFinishNow()
    }
    let (said, sure) = try await words.value
    let text = said.trimmingCharacters(in: .whitespacesAndNewlines)
    return Heard(language: language, text: text, sure: sure, reads: reads(text, like: language, among: languages))
}

let given = Array(CommandLine.arguments.dropFirst())
guard #available(macOS 26, *) else { say(Said(problem: "too-old")) }
switch given.first {
case "languages":
    say(Said(languages: await installed(), offered: await offered()))
case "hear" where given.count > 1:
    let languages = Array(given.dropFirst())
    do {
        let sound = try recording()
        let there = await installed()
        guard languages.allSatisfy(there.contains) else { throw Problem(word: "no-language") }
        // Side by side: nobody has to say which language they speak.
        nonisolated(unsafe) let shared = sound
        let heard = try await withThrowingTaskGroup(of: Heard.self) { group in
            for language in languages {
                group.addTask { try await hear(shared, in: language, among: languages) }
            }
            return try await group.reduce(into: [Heard]()) { $0.append($1) }
        }
        say(Said(heard: heard))
    } catch let problem as Problem {
        say(Said(problem: problem.word))
    } catch {
        say(Said(problem: "failed"))
    }
case "fetch" where given.count == 2:
    do {
        guard await offered().contains(given[1]) else { throw Problem(word: "no-language") }
        try await fetch(given[1])
        say(Said(problem: await installed().contains(given[1]) ? "" : "failed", part: 1))
    } catch {
        say(Said(problem: "failed"))
    }
default:
    say(Said(problem: "unknown"))
}
