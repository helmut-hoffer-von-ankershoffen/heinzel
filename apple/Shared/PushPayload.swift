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
        let ids: [String]?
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
                heinzel: wire.heinzel.map { String($0.prefix(100)) }, actions: actions
            ))
        case "clear":
            let ids = (wire.ids ?? []).filter(PushNotice.validID)
            return .clear(Array(ids.prefix(200)))
        default: throw PushError.unsupported
        }
    }
}

enum PushAction: String, Equatable { case reply, decide }

/// The notification categories and actions the app registers; every action needs unlock and opens the app.
enum PushCategory {
    static let reply = "heinzel.push.reply"
    static let decide = "heinzel.push.decide"
    static let replyAction = "heinzel.push.reply.send"
    static let approveAction = "heinzel.push.decide.approve"
    static let rejectAction = "heinzel.push.decide.reject"
}

struct PushNotice: Equatable {
    let id: String
    let kind: String
    let title: String
    let body: String
    let route: String
    let heinzel: String?
    let actions: [PushAction]

    static func validID(_ id: String) -> Bool {
        !id.isEmpty && id.utf8.count <= 64 && id.unicodeScalars.allSatisfy {
            CharacterSet.alphanumerics.contains($0) || $0 == "-"
        }
    }

    var category: String? {
        if actions.contains(.reply) { return PushCategory.reply }
        if actions.contains(.decide) { return PushCategory.decide }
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
