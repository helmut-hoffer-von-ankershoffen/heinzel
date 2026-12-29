import CryptoKit
import Foundation

/// A push from the device's hz install, sealed for this device alone (ADR 0176): HPKE base mode with
/// DHKEM(X25519, HKDF-SHA256), HKDF-SHA256 and ChaCha20-Poly1305, `info` = "heinzel-push-v1", a zero byte and the
/// device id; the encapsulated key first, then the ciphertext, base64url. The relay and Apple see only this.
enum PushSeal {
    static let suite = HPKE.Ciphersuite.Curve25519_SHA256_ChachaPoly
    static let encapsulatedKeyLength = 32
    static let maxSealed = 3600

    static func info(device: String) -> Data { Data("heinzel-push-v1".utf8) + Data([0]) + Data(device.utf8) }

    static func open(_ sealed: String, key: Curve25519.KeyAgreement.PrivateKey, device: String) throws -> Data {
        guard sealed.utf8.count <= maxSealed, let data = Data(base64URL: sealed),
              data.count > encapsulatedKeyLength else { throw PushError.malformed }
        var recipient = try HPKE.Recipient(
            privateKey: key, ciphersuite: suite, info: info(device: device),
            encapsulatedKey: data.prefix(encapsulatedKeyLength)
        )
        return try recipient.open(data.dropFirst(encapsulatedKeyLength))
    }
}

enum PushError: Error { case malformed, unsupported, stale }

/// How old a push may be: APNs drops it after 12 hours, and a replayed or delayed one older than that is not shown.
let pushMaxAge: TimeInterval = 12 * 3600
/// How far ahead of this device's clock a push may claim to be.
let pushMaxSkew: TimeInterval = 300

/// What hz sent, once opened: a notice to show, or the ids of notices seen elsewhere to remove.
enum PushPayload: Equatable {
    case notice(PushNotice)
    case clear([String])

    private struct Wire: Decodable {
        let v: Int
        let type: String
        let at: Double?
        let id: String?
        let kind: String?
        let title: String?
        let body: String?
        let route: String?
        let heinzel: String?
        let actions: [String]?
        let grant: String?
        let digest: String?
        let direct: Bool?
        let terms: String?
        let ids: [String]?
        let countdown: PushCountdown?
        let sound: Bool?
    }

    static func decode(_ data: Data, now: Date = Date()) throws -> PushPayload {
        guard data.count <= 4096 else { throw PushError.malformed }
        let wire = try JSONDecoder().decode(Wire.self, from: data)
        guard wire.v == 1 else { throw PushError.unsupported }
        guard let at = wire.at else { throw PushError.malformed }
        let age = now.timeIntervalSince1970 - at
        guard age <= pushMaxAge, age >= -pushMaxSkew else { throw PushError.stale }
        switch wire.type {
        case "notice":
            guard let id = wire.id, PushNotice.validID(id), let title = wire.title, !title.isEmpty,
                  let route = wire.route, route.hasPrefix("/"), !route.hasPrefix("//") else { throw PushError.malformed }
            let actions = (wire.actions ?? []).compactMap(PushAction.init(rawValue:))
            return .notice(PushNotice(
                id: id, kind: String((wire.kind ?? "").prefix(32)), title: String(title.prefix(200)),
                body: String((wire.body ?? "").prefix(2000)), route: String(route.prefix(1000)),
                heinzel: wire.heinzel.map { String($0.prefix(100)) }, actions: actions,
                grant: PushGrant(grant: wire.grant, digest: wire.digest, direct: wire.direct, terms: wire.terms,
                                 actions: actions),
                countdown: wire.countdown.flatMap { $0.valid ? $0 : nil }, withSound: wire.sound == true
            ))
        case "clear":
            let ids = (wire.ids ?? []).filter(PushNotice.validID)
            return .clear(Array(ids.prefix(200)))
        default: throw PushError.unsupported
        }
    }
}

enum PushAction: String, Equatable { case reply, decide }

/// The one-use grant a notice carries so the app can act on it in the background (ADR 0181).
struct PushGrant: Equatable {
    /// hz's limit of the terms a notification shows whole.
    static let maxTerms = 1400

    let id: String
    /// What a decision is bound to; nil for a reply.
    let digest: String?
    /// The complete terms, only when Approve may act from the notification. They are shown whole, never cut.
    let terms: String?

    var direct: Bool { terms != nil }

    init(id: String, digest: String? = nil, terms: String? = nil) {
        self.id = id
        self.digest = digest
        self.terms = terms
    }

    /// Nil unless the fields are exactly what the offered action needs; the notification then only opens the app.
    init?(grant: String?, digest: String?, direct: Bool?, terms: String?, actions: [PushAction]) {
        guard let grant, grant.wholeMatch(of: /[A-Za-z0-9_-]{32}/) != nil else { return nil }
        if actions.contains(.reply) {
            self.init(id: grant)
        } else if actions.contains(.decide), let digest, digest.wholeMatch(of: /[0-9a-f]{64}/) != nil {
            let whole = direct == true && terms.map { !$0.isEmpty && $0.utf8.count <= Self.maxTerms } == true
            self.init(id: grant, digest: digest, terms: whole ? terms : nil)
        } else {
            return nil
        }
    }
}

/// The notification categories and actions the app registers; every action needs unlock. Those of a notice with a
/// grant act in the background; the others, and Review, open the app.
enum PushCategory {
    static let reply = "heinzel.push.reply"
    static let decide = "heinzel.push.decide"
    static let replyAction = "heinzel.push.reply.send"
    static let approveAction = "heinzel.push.decide.approve"
    static let rejectAction = "heinzel.push.decide.reject"
    static let replyDirect = "heinzel.push.reply.direct"
    static let decideDirect = "heinzel.push.decide.direct"
    static let decideReview = "heinzel.push.decide.review"
    static let reviewAction = "heinzel.push.decide.review.open"
}

/// What a response to a push notification does.
enum PushStep: Equatable {
    case reply(grant: String, text: String, id: String)
    /// A tap on "Not sent": the same reply again, with the same id.
    case retryReply(grant: String, text: String, id: String)
    case decide(grant: String, digest: String, approve: Bool)
    /// The reply goes through the page, as before grants.
    case compose(String)
    case open
    case ignore

    /// `unlocked` is the Mac's session; iOS asks for the unlock itself before it hands the action over.
    static func of(action: String, info: [String: String], text: String?, unlocked: Bool, tap: String,
                   newID: () -> String = { UUID().uuidString.lowercased() }) -> PushStep {
        let grant = info["grant"]
        switch action {
        case PushCategory.replyAction:
            guard let text = text?.trimmingCharacters(in: .whitespacesAndNewlines), !text.isEmpty else { return .ignore }
            guard let grant else { return .compose(text) }
            return .reply(grant: grant, text: text, id: newID())
        case PushCategory.approveAction, PushCategory.rejectAction:
            let approve = action == PushCategory.approveAction
            guard let grant, let digest = info["digest"], unlocked, !approve || info["direct"] == "1" else { return .open }
            return .decide(grant: grant, digest: digest, approve: approve)
        case tap:
            if let grant, let text = info["replyText"], let id = info["replyID"] {
                return .retryReply(grant: grant, text: text, id: id)
            }
            return .open
        case PushCategory.reviewAction: return .open
        default: return .ignore
        }
    }
}

struct PushNotice: Equatable {
    let id: String
    let kind: String
    let title: String
    let body: String
    let route: String
    let heinzel: String?
    let actions: [PushAction]
    var grant: PushGrant? = nil
    var countdown: PushCountdown? = nil
    /// Its person asked for a sound with it (ADR 0043); the relay's push has none.
    var withSound = false

    static func validID(_ id: String) -> Bool {
        !id.isEmpty && id.utf8.count <= 64 && id.unicodeScalars.allSatisfy {
            CharacterSet.alphanumerics.contains($0) || $0 == "-"
        }
    }

    var category: String? {
        if actions.contains(.reply) { return grant == nil ? PushCategory.reply : PushCategory.replyDirect }
        if actions.contains(.decide) {
            guard let grant else { return PushCategory.decide }
            return grant.direct ? PushCategory.decideDirect : PushCategory.decideReview
        }
        return nil
    }

    /// The Heinzel chat a notice belongs to: the `chat` of a `/heinzel?chat=<session>` route.
    var chatSession: String? {
        guard route.hasPrefix("/heinzel?"), let items = URLComponents(string: route)?.queryItems,
              let session = items.first(where: { $0.name == "chat" })?.value, !session.isEmpty else { return nil }
        return session
    }

    /// What the notification shows; `userInfo` carries only what an action needs to reach the page of the workspace
    /// whose key opened it, never another (ADR 0176).
    func userInfo(workspace: String) -> [String: String] {
        var info = ["notice": id, "path": route, "workspace": workspace]
        if let chatSession { info["session"] = chatSession }
        if let heinzel { info["heinzel"] = PushNotice.chatSlug(heinzel) }
        if let grant {
            info["grant"] = grant.id
            if let digest = grant.digest { info["digest"] = digest }
            if grant.direct { info["direct"] = "1" }
        }
        return info
    }

    /// A Heinzel's name as a chat link names it (ADR 0170): lower case, every run of other characters one `-`.
    static func chatSlug(_ name: String) -> String {
        var slug = ""
        var dash = false
        for scalar in name.lowercased().unicodeScalars {
            if ("a"..."z").contains(scalar) || ("0"..."9").contains(scalar) {
                if dash, !slug.isEmpty { slug.append("-") }
                slug.unicodeScalars.append(scalar)
                dash = false
            } else {
                dash = true
            }
        }
        return slug
    }
}

/// A step of the meeting countdown sent as a push (ADR 0176). The phone may have scheduled the same step itself.
struct PushCountdown: Decodable, Equatable, Sendable {
    enum Sound: String, Decodable, Sendable { case standard, tap }
    let object: String
    let offset: Int
    /// When the step alerts, in epoch seconds.
    let due: Int
    let sound: Sound
    /// The last minute before a meeting nobody reacted to: it may break through a Focus.
    var urgent: Bool? = nil

    /// A push this late no longer rings: its line is out of date.
    static let late: TimeInterval = 90

    var valid: Bool { PushNotice.validID(object) && (-60...60).contains(offset) }

    /// The identifier of the step's own scheduled notification.
    var identifier: String { "heinzel.attention.\(object).\(offset)" }

    /// Whether this push may ring: it is on time and nothing else rings this step. Claims the step.
    func rings(_ claims: (any CountdownClaimStore)?, now: Date = Date()) -> Bool {
        guard now.timeIntervalSince1970 - TimeInterval(due) <= Self.late, let claims else { return false }
        // The phone scheduled this step of the next start while the meeting before it still ran.
        if CountdownClaims.holds(identifier + ".next", due: due, in: claims) { return false }
        return CountdownClaims.claim(identifier, due: due, by: .push, in: claims)
    }
}

/// Values the app and its notification extension share. `add` is atomic: false when the key is already there.
protocol CountdownClaimStore: Sendable {
    func add(_ key: String, _ value: String) -> Bool
    func value(_ key: String) -> String?
    func set(_ key: String, _ value: String)
    func remove(_ key: String)
    func keys() -> [String]
}

/// Who rings each countdown step on this phone, so a scheduled notification and a push never both do: the first to
/// claim a step's identifier at its time rings it. When the store can't say, a push stays silent.
enum CountdownClaims {
    enum Owner: String { case local, push }

    /// A time this close is the same alert; further apart, the target moved and the step alerts anew.
    static let same = 30

    static func claim(_ identifier: String, due: Int, by owner: Owner, in store: any CountdownClaimStore) -> Bool {
        let value = "\(due)|\(owner.rawValue)"
        if store.add(identifier, value) { return true }
        guard let held = read(store.value(identifier)) else { return false }
        if abs(held.due - due) > same {
            store.set(identifier, value)
            return true
        }
        // The app schedules its own step again on every refresh; a second push of one step never rings.
        return owner == .local && held.owner == .local
    }

    /// Whether a step is claimed for this time already.
    static func holds(_ identifier: String, due: Int, in store: any CountdownClaimStore) -> Bool {
        read(store.value(identifier)).map { abs($0.due - due) <= same } ?? false
    }

    /// Give up the app's claim on a notification removed before it rang.
    static func release(_ identifier: String, in store: any CountdownClaimStore, now: Date) {
        guard let held = read(store.value(identifier)), held.owner == .local,
              TimeInterval(held.due) > now.timeIntervalSince1970 else { return }
        store.remove(identifier)
    }

    /// Forget the claims of steps long past.
    static func prune(_ store: any CountdownClaimStore, now: Date) {
        for key in store.keys() {
            guard let held = read(store.value(key)),
                  TimeInterval(held.due) < now.timeIntervalSince1970 - 86400 else { continue }
            store.remove(key)
        }
    }

    private static func read(_ value: String?) -> (due: Int, owner: Owner)? {
        let parts = value?.split(separator: "|") ?? []
        guard parts.count == 2, let due = Int(parts[0]), let owner = Owner(rawValue: String(parts[1])) else { return nil }
        return (due, owner)
    }
}

/// The v1 `compose` envelope (ADR 0170) that sends an inline reply into its chat once the page is ready.
enum PushReply {
    static let maxText = 4000

    static func envelope(id: UUID, userInfo: [AnyHashable: Any], text: String) -> [String: Any]? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        // The page names a Heinzel by its chat's id or its slug; the id is exact, so it comes first.
        let target = (userInfo["session"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? userInfo["heinzel"] as? String
        guard !trimmed.isEmpty, trimmed.count <= maxText, let target, !target.isEmpty else { return nil }
        return ["v": 1, "id": id.uuidString.lowercased(), "action": "compose", "args": ["heinzel": target, "text": trimmed]]
    }
}

extension Data {
    init?(base64URL text: String) {
        guard text.allSatisfy({ $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }) else {
            return nil
        }
        var base64 = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        base64 += String(repeating: "=", count: (4 - base64.count % 4) % 4)
        self.init(base64Encoded: base64)
    }

    var base64URL: String {
        base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}

/// Replies waiting for the page of the workspace whose notice they answer; a page of another workspace gets nothing.
struct PushReplyQueue {
    private var waiting: [(scope: String, envelope: [String: Any])] = []

    mutating func put(scope: String, envelope: [String: Any]) {
        waiting.removeAll { $0.scope == scope }
        waiting.append((scope, envelope))
    }

    mutating func take(scope: String) -> [String: Any]? {
        guard let index = waiting.firstIndex(where: { $0.scope == scope }) else { return nil }
        return waiting.remove(at: index).envelope
    }
}
