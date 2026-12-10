import CryptoKit
import Foundation

/// Signs one background action with the device's Ed25519 action key (ADR 0181). No bearer goes with it: the signature
/// binds the device, method, exact path, time, a one-time nonce and the body's bytes.
struct DeviceActionSigner: Sendable {
    static let context = "heinzel-device-action-v1"
    static let prefix = "/api/_web/device-action/"

    /// The push device id hz knows this key under.
    let device: String
    let signing: Curve25519.Signing.PrivateKey

    /// A signed request goes to https, or to http on this machine only, and to an origin with nothing else in it.
    static func permits(origin: URL) -> Bool {
        guard let parts = URLComponents(url: origin, resolvingAgainstBaseURL: false), let host = parts.host,
              !host.isEmpty, parts.user == nil, parts.password == nil, ["", "/"].contains(parts.path),
              parts.query == nil, parts.fragment == nil else { return false }
        return parts.scheme == "https"
            || (parts.scheme == "http" && ["127.0.0.1", "localhost", "::1", "[::1]"].contains(host))
    }

    /// An ephemeral session that follows no redirect, so a credential only ever reaches the workspace origin.
    static let session: @Sendable (URLRequest) async throws -> (Data, URLResponse) = { request in
        let session = URLSession(configuration: .ephemeral, delegate: NoRedirects(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        return try await session.data(for: request)
    }

    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }

    /// What `action_key` carries in the push registration.
    var publicKey: String { signing.publicKey.rawRepresentation.base64URL }

    static func canonical(device: String, method: String, path: String, timestamp: Int, nonce: String,
                          body: Data) -> Data {
        let digest = SHA256.hash(data: body).map { String(format: "%02x", $0) }.joined()
        return Data([context, device, method.uppercased(), path, String(timestamp), nonce, digest]
            .joined(separator: "\n").utf8)
    }

    /// A fresh 128-bit nonce, 22 base64url characters.
    static func nonce() -> String {
        var generator = SystemRandomNumberGenerator()
        return Data((0..<16).map { _ in UInt8.random(in: .min ... .max, using: &generator) }).base64URL
    }

    func headers(method: String = "POST", path: String, body: Data, now: Date = .now,
                 nonce: String = DeviceActionSigner.nonce()) throws -> [String: String] {
        let timestamp = Int(now.timeIntervalSince1970)
        let signature = try signing.signature(for: Self.canonical(
            device: device, method: method, path: path, timestamp: timestamp, nonce: nonce, body: body))
        return [
            "Heinzel-Device": device, "Heinzel-Timestamp": String(timestamp), "Heinzel-Nonce": nonce,
            "Heinzel-Signature": signature.base64URL,
        ]
    }
}
