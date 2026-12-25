import Foundation

/// A link the page may hand to the system share sheet: only the albums' public listening pages, over HTTPS, with no
/// credentials, port or fragment. Anything else is refused before any sheet opens.
struct ShareTarget: Equatable {
    static let hosts: Set<String> = ["soundcloud.com", "music.youtube.com", "latent-heinzels.com"]
    let title: String
    let url: URL

    init?(_ body: Any?) {
        guard let body = body as? [String: Any], Set(body.keys) == ["title", "url"],
              let title = body["title"] as? String, title.utf8.count <= 200,
              let text = body["url"] as? String, text.utf8.count <= 512,
              let parts = URLComponents(string: text), parts.scheme == "https",
              let host = parts.host, Self.hosts.contains(host),
              parts.user == nil, parts.password == nil, parts.port == nil, parts.fragment == nil,
              let url = parts.url else { return nil }
        self.title = title
        self.url = url
    }
}
