// heinzel-mind: small questions about a text, answered by the model that macOS brings along (ADR 0235).
//
// One JSON object a line comes in through standard input, one a line goes out, matched by `id`:
//
//   state                          is the model of Apple Intelligence there, which one, which languages
//   ask  how, text, shape, most    ask that model once; with a shape the answer is JSON of exactly that shape
//   cancel  of                     stop working on that id
//
// The model is only ever the one on this Mac: the class for Apple's servers is not named here, and a test keeps it so.
// Nothing is fetched, no file is written, and nothing of a text goes to standard error. It ends when its input ends.
import Foundation
import FoundationModels

// MARK: - What comes in and goes out

indirect enum Shape: Decodable, Sendable {
    case text
    case choice([String])
    case whole(Int?, Int?)
    case number(Double?, Double?)
    case yes
    case list(Shape, Int?, Int?)
    case object([Field])

    struct Field: Decodable, Sendable {
        let name: String
        let about: String?
        let shape: Shape
        let optional: Bool?
    }

    enum Key: String, CodingKey { case kind, of, least, most, fields }

    init(from decoder: any Decoder) throws {
        let box = try decoder.container(keyedBy: Key.self)
        switch try box.decode(String.self, forKey: .kind) {
        case "text": self = .text
        case "choice": self = .choice(try box.decode([String].self, forKey: .of))
        case "whole":
            self = .whole(try box.decodeIfPresent(Int.self, forKey: .least), try box.decodeIfPresent(Int.self, forKey: .most))
        case "number":
            self = .number(
                try box.decodeIfPresent(Double.self, forKey: .least), try box.decodeIfPresent(Double.self, forKey: .most))
        case "yes": self = .yes
        case "list":
            self = .list(
                try box.decode(Shape.self, forKey: .of), try box.decodeIfPresent(Int.self, forKey: .least),
                try box.decodeIfPresent(Int.self, forKey: .most))
        case "object": self = .object(try box.decode([Field].self, forKey: .fields))
        default: throw Problem(word: "shape")
        }
    }
}

struct Asked: Decodable, Sendable {
    let id: Int
    let op: String
    var how: String?
    var text: String?
    var shape: Shape?
    var most: Int?
    var of: Int?
}

struct Said: Encodable, Sendable {
    let id: Int
    var problem = ""
    var text: String?
    var languages: [String]?
    var model: String?
    var letters: Int?
    var tokensIn: Int?
    var tokensOut: Int?
}

struct Problem: Error { let word: String }

/// One line at a time, whoever writes it.
actor Out {
    private let encoder = JSONEncoder()

    func say(_ said: Said) {
        guard var line = try? encoder.encode(said) else { return }
        line.append(0x0A)
        try? FileHandle.standardOutput.write(contentsOf: line)
    }
}

// MARK: - The model of Apple Intelligence

@available(macOS 26, *)
func built(_ shape: Shape, _ name: String) -> DynamicGenerationSchema {
    switch shape {
    case .text: return DynamicGenerationSchema(type: String.self)
    case .choice(let words): return DynamicGenerationSchema(name: name, anyOf: words)
    case .whole(let least, let most):
        var guides: [GenerationGuide<Int>] = []
        if let least { guides.append(.minimum(least)) }
        if let most { guides.append(.maximum(most)) }
        return DynamicGenerationSchema(type: Int.self, guides: guides)
    case .number(let least, let most):
        var guides: [GenerationGuide<Double>] = []
        if let least { guides.append(.minimum(least)) }
        if let most { guides.append(.maximum(most)) }
        return DynamicGenerationSchema(type: Double.self, guides: guides)
    case .yes: return DynamicGenerationSchema(type: Bool.self)
    case .list(let item, let least, let most):
        return DynamicGenerationSchema(arrayOf: built(item, name + "Item"), minimumElements: least, maximumElements: most)
    case .object(let fields):
        return DynamicGenerationSchema(
            name: name,
            properties: fields.map {
                DynamicGenerationSchema.Property(
                    name: $0.name, description: $0.about, schema: built($0.shape, name + "_" + $0.name),
                    isOptional: $0.optional ?? false)
            })
    }
}

/// A word for what went wrong; the error's own text could quote what was asked.
@available(macOS 26, *)
func word(for error: any Error) -> String {
    if let problem = error as? Problem { return problem.word }
    if error is CancellationError { return "stopped" }
    if #available(macOS 27, *), let error = error as? LanguageModelError {
        switch error {
        case .contextSizeExceeded: return "too-long"
        case .rateLimited: return "busy"
        case .guardrailViolation, .refusal: return "refused"
        case .unsupportedLanguageOrLocale: return "no-language"
        case .timeout: return "slow"
        case .unsupportedGenerationGuide, .unsupportedCapability: return "shape"
        default: return "failed"
        }
    }
    if let error = error as? LanguageModelSession.GenerationError {
        switch error {
        case .exceededContextWindowSize: return "too-long"
        case .rateLimited, .concurrentRequests: return "busy"
        case .guardrailViolation, .refusal: return "refused"
        case .unsupportedLanguageOrLocale: return "no-language"
        case .assetsUnavailable: return "not-ready"
        case .unsupportedGuide, .decodingFailure: return "shape"
        default: return "failed"
        }
    }
    return "failed"
}

@available(macOS 26, *)
func whyNot() -> String {
    switch SystemLanguageModel.default.availability {
    case .available: return ""
    case .unavailable(.deviceNotEligible): return "not-this-mac"
    case .unavailable(.appleIntelligenceNotEnabled): return "switched-off"
    case .unavailable(.modelNotReady): return "not-ready"
    case .unavailable: return "not-there"
    }
}

@available(macOS 26, *)
func state(_ id: Int) -> Said {
    let model = SystemLanguageModel.default
    var said = Said(id: id, problem: whyNot())
    said.languages = Set(model.supportedLanguages.compactMap { $0.languageCode?.identifier }).sorted()
    if #available(macOS 27, *), said.problem.isEmpty { said.model = model.variant.displayName }
    // A token is three to four letters in German and English (Apple's documentation); room is left for the answer.
    if said.problem.isEmpty { said.letters = (model.contextSize - 1_000) * 3 }
    return said
}

@available(macOS 26, *)
func ask(_ asked: Asked) async throws -> Said {
    let reason = whyNot()
    guard reason.isEmpty else { throw Problem(word: reason) }
    // Plain text may turn any text into another one (Apple: for example a summary of the news); a shape keeps the
    // stricter rules whatever is asked for here.
    let model = SystemLanguageModel(useCase: .general, guardrails: .permissiveContentTransformations)
    let session = LanguageModelSession(model: model, instructions: asked.how ?? "")
    let options = GenerationOptions(samplingMode: .greedy, maximumResponseTokens: asked.most)
    var said = Said(id: asked.id)
    let prompt = asked.text ?? ""
    if let shape = asked.shape {
        let schema = try GenerationSchema(root: built(shape, "Answer"), dependencies: [])
        said.text = try await session.respond(to: prompt, schema: schema, options: options).content.jsonString
    } else {
        said.text = try await session.respond(to: prompt, options: options).content
    }
    if #available(macOS 26.4, *) {
        said.tokensIn = (try? await model.tokenCount(for: (asked.how ?? "") + prompt)) ?? 0
        said.tokensOut = (try? await model.tokenCount(for: said.text ?? "")) ?? 0
    }
    return said
}

// MARK: - One line after the other

func answer(_ asked: Asked) async -> Said {
    do {
        guard #available(macOS 26, *) else { throw Problem(word: "too-old") }
        switch asked.op {
        case "state": return state(asked.id)
        case "ask": return try await ask(asked)
        default: throw Problem(word: "unknown")
        }
    } catch {
        guard #available(macOS 26, *) else { return Said(id: asked.id, problem: (error as? Problem)?.word ?? "failed") }
        return Said(id: asked.id, problem: word(for: error))
    }
}

let out = Out()
var running: [Int: Task<Void, Never>] = [:]
while let line = readLine() {
    guard let asked = try? JSONDecoder().decode(Asked.self, from: Data(line.utf8)) else {
        await out.say(Said(id: -1, problem: "unreadable"))
        continue
    }
    if asked.op == "cancel" {
        running.removeValue(forKey: asked.of ?? -1)?.cancel()
        continue
    }
    if running.count > 64 { running.removeAll() }  // those done long ago; what still runs can then not be stopped
    running[asked.id] = Task.detached { await out.say(await answer(asked)) }
}
exit(0)
