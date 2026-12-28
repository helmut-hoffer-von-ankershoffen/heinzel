import Foundation

/// hz's answer to one question about a card.
enum HeinzelCardAnswer: Equatable, Sendable {
    case fresh(Data, tag: String?)
    case unchanged
    /// This card is no longer on the device, or never was.
    case gone
    /// Nothing is chosen for this place yet.
    case empty
    /// A button that no longer does the same.
    case changed
    /// hz answered, but knows no such route: it is older than this app, or the feature is off.
    case notYet
    /// The credential or the signature is not taken.
    case refused
    case unreachable

    /// The same meaning for every way the answer came: over the network, or through the app's own page.
    init(status: Int, body: Data, tag: String?) {
        struct Said: Decodable { let error: String? }
        let said = body.count <= 2048 ? (try? JSONDecoder().decode(Said.self, from: body))?.error : nil
        switch status {
        case 200: self = .fresh(body, tag: tag)
        case 304: self = .unchanged
        case 401, 403: self = .refused
        case 404: self = said == "gone" ? .gone : said == "empty" ? .empty : .notYet
        case 409: self = .changed
        default: self = .unreachable
        }
    }

    static func tag(_ value: String?) -> String? {
        guard let value, value.wholeMatch(of: /W\/"[a-f0-9]{64}"/) != nil else { return nil }
        return value
    }
}

/// Reads cards with the widget's own credential, which can do nothing else.
struct HeinzelCardClient: Sendable {
    let credential: WidgetCredential
    /// Tests give their own; the app uses the system's.
    var protocolClasses: [AnyClass]?

    func list() async -> HeinzelCardAnswer { await get("widget-cards", [], most: HeinzelCardReading.maxBytes, tag: nil) }

    func card(_ choice: HeinzelCardStore.Choice, tag: String?) async -> HeinzelCardAnswer {
        await get("widget-card", [Self.query(choice)], most: HeinzelCardReading.maxBytes, tag: tag)
    }

    func picture(_ id: String) async -> HeinzelCardAnswer {
        await get("widget-picture", [URLQueryItem(name: "id", value: id)], most: HeinzelCardPictures.maxBytes, tag: nil, version: false)
    }

    static func query(_ choice: HeinzelCardStore.Choice) -> URLQueryItem {
        switch choice {
        case .card(let id): return URLQueryItem(name: "id", value: id)
        case .place(let place): return URLQueryItem(name: "place", value: String(place))
        }
    }

    private func get(_ name: String, _ query: [URLQueryItem], most: Int, tag: String?, version: Bool = true) async -> HeinzelCardAnswer {
        let query = (version ? [URLQueryItem(name: "version", value: String(HeinzelCardReading.version))] : []) + query
        guard var request = request(name, query) else { return .unreachable }
        if let tag { request.setValue(tag, forHTTPHeaderField: "If-None-Match") }
        return await Self.send(request, most: most, protocolClasses: protocolClasses)
    }

    private func request(_ name: String, _ query: [URLQueryItem] = []) -> URLRequest? {
        guard let parts = URLComponents(string: credential.endpoint), parts.scheme == "https", parts.host?.isEmpty == false,
              parts.user == nil, parts.password == nil, parts.path.isEmpty, parts.query == nil, parts.fragment == nil,
              let origin = parts.url else { return nil }
        var request = URLRequest(url: origin.appending(path: "api/_web/" + name).appending(queryItems: query),
                                 cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.setValue("Bearer " + credential.token, forHTTPHeaderField: "Authorization")
        request.setValue(credential.workspaceID, forHTTPHeaderField: "X-Hz-Workspace-Id")
        return request
    }

    /// A step of the renewal of this very credential (WidgetRenewal).
    func renew(_ body: Data) async -> WidgetRenewal.Answer {
        guard var request = request(WidgetRenewal.route) else { return .unreachable }
        request.httpMethod = "POST"
        request.httpBody = body
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        switch await Self.send(request, most: 4096, protocolClasses: protocolClasses) {
        case .fresh(let data, _): return .yes(data)
        case .unreachable: return .unreachable
        default: return .no
        }
    }

    private final class NoRedirects: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
        func urlSession(_: URLSession, task _: URLSessionTask, willPerformHTTPRedirection _: HTTPURLResponse,
                        newRequest _: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) { completionHandler(nil) }
    }

    /// Follows no redirect and stops reading at `most` bytes, whatever the answer says about its length.
    static func send(_ request: URLRequest, most: Int, protocolClasses: [AnyClass]? = nil) async -> HeinzelCardAnswer {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = protocolClasses
        configuration.urlCache = nil
        configuration.httpShouldSetCookies = false
        configuration.timeoutIntervalForRequest = 6
        configuration.timeoutIntervalForResource = 12
        let session = URLSession(configuration: configuration, delegate: NoRedirects(), delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        do {
            let (bytes, response) = try await session.bytes(for: request)
            guard let response = response as? HTTPURLResponse else { return .unreachable }
            guard response.expectedContentLength <= Int64(most) else { return .unreachable }
            var data = Data()
            for try await byte in bytes {
                guard data.count < most else { return .unreachable }
                data.append(byte)
            }
            return HeinzelCardAnswer(status: response.statusCode, body: data, tag: HeinzelCardAnswer.tag(response.value(forHTTPHeaderField: "ETag")))
        } catch { return .unreachable }
    }
}

/// Takes in hz's answers, whichever way they came, and says how the card stands now.
struct HeinzelCardUpdate {
    enum Outcome: Equatable {
        /// The card as hz just said it, also when a locked device could not keep all of it.
        case current(HeinzelCard)
        case gone, empty, notYet, refused, unreachable
        /// hz answered with something this app cannot show.
        case unfit
    }

    let store: HeinzelCardStore
    /// The workspace hz must name in each answer; nil when only the app's own page could have answered.
    let workspaceID: String?

    /// `ask` asks for the card with the tag of the kept one, `picture` for one picture.
    func card(_ choice: HeinzelCardStore.Choice, now: Date = .now, ask: @Sendable (String?) async -> HeinzelCardAnswer,
              picture: @Sendable (String) async -> HeinzelCardAnswer) async -> Outcome {
        let before = store.card(for: choice, now: now)
        // Without the whole card at hand "unchanged" would leave a gap, so it is asked for in full.
        let answer = await ask(before?.whole == true ? before?.kept.tag : nil)
        let outcome = take(answer, for: choice, now: now)
        if case .current(let card) = outcome {
            for id in card.pictures where store.picture(id) == nil {
                if case .fresh(let data, _) = await picture(id) { try? store.keep(picture: data, id: id, secret: card.hasPrivate) }
            }
        }
        return outcome
    }

    func take(_ answer: HeinzelCardAnswer, for choice: HeinzelCardStore.Choice, now: Date = .now) -> Outcome {
        switch answer {
        case .fresh(let data, let tag):
            // Damaged or of another workspace: the last good card stays.
            guard let card = try? HeinzelCardReading.card(data, now: now) else { return .unfit }
            guard workspaceID == nil || card.workspaceID == workspaceID,
                  (try? store.keep(data, for: choice, tag: tag, seen: now)) != nil else { return .unreachable }
            return .current(card)
        case .unchanged:
            store.confirm(choice, seen: now)
            guard let kept = store.card(for: choice, now: now) else { return .unreachable }
            return .current(kept.card)
        case .gone, .empty:
            store.drop(choice)
            return answer == .gone ? .gone : .empty
        case .notYet: return .notYet
        case .refused: return .refused
        case .changed, .unreachable: return .unreachable
        }
    }

    func take(list answer: HeinzelCardAnswer, now: Date = .now) -> HeinzelCardList? {
        if case .fresh(let data, _) = answer, let list = try? HeinzelCardReading.list(data, now: now),
           workspaceID == nil || list.workspaceID == workspaceID { try? store.keep(list: data, seen: now) }
        return store.list()
    }
}
