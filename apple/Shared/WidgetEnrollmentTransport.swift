import CryptoKit
import Foundation
import WebKit

enum WidgetEnrollmentResponse {
    case ok(Data)
    case unauthorized
    case conflict
    case unsupported
    case unavailable
}

/// Private to the installed app, never in the app group or iCloud. A backup restored to a second phone
/// must not let it rotate the first phone's widget credential. The shared sign-in never leaves WebKit.
@MainActor enum WidgetInstallation {
    static func identifier(for origin: URL, root: URL = .applicationSupportDirectory) -> String? {
        guard origin.scheme == "https", let host = origin.host?.lowercased(), !host.isEmpty else { return nil }
        let name = SHA256.hash(data: Data("https://\(host):\(origin.port ?? 443)".utf8))
            .map { String(format: "%02x", $0) }.joined()
        var folder = root.appendingPathComponent("WidgetInstallations", isDirectory: true)
        let file = folder.appendingPathComponent(name)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            var attributes = URLResourceValues()
            attributes.isExcludedFromBackup = true
            try folder.setResourceValues(attributes)
            if !FileManager.default.fileExists(atPath: file.path) {
                let fresh = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
                #if os(iOS)
                try Data(fresh.utf8).write(to: file, options: [.withoutOverwriting, .completeFileProtectionUntilFirstUserAuthentication])
                #else
                try Data(fresh.utf8).write(to: file, options: .withoutOverwriting)
                #endif
            }
            let value = try String(contentsOf: file, encoding: .utf8)
            return value.wholeMatch(of: /[a-f0-9]{32}/) == nil ? nil : value
        } catch { return nil }
    }
}

/// Executes only fixed routes in WebKit. Neither device bearer crosses the native bridge.
@MainActor enum WidgetEnrollmentTransport {
    enum Operation { case negotiate, mutate }

    static let script = """
        if (location.origin !== new URL(origin).origin) return {state: 'unavailable'};
        const paired = localStorage.getItem('hz.device');
        const cloud = paired === null;
        const device = cloud ? sessionStorage.getItem('hz.token') : paired;
        if (typeof device !== 'string' || !/^hzd_[A-Za-z0-9_-]{32,128}$/.test(device)) return {state: 'unauthorized'};
        if (cloud && (typeof installation !== 'string' || !/^[a-f0-9]{32}$/.test(installation))) return {state: 'unavailable'};
        const current = () => location.origin === new URL(origin).origin && localStorage.getItem('hz.device') === paired &&
            (!cloud || sessionStorage.getItem('hz.token') === device);
        const hash = async text => {
            const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
            return Array.from(new Uint8Array(digest), value => value.toString(16).padStart(2, '0')).join('');
        };
        const lane = cloud ? 'heinzel-widget-cloud-v1|' + location.origin + '|' + installation
                           : 'heinzel-widget-pair-v1|' + location.origin;
        const fingerprint = await hash(lane + '|' + device);
        if (!current()) return {state: 'unavailable'};
        if (operation === 'fingerprint') {
            // The cloud sign-in rotates. Its installation can still finish the very same fenced attempt.
            const journal = cloud ? await hash(lane) : fingerprint;
            return current() ? {journal, authorization: fingerprint} : {state: 'unavailable'};
        }
        if (fingerprint !== expectedFingerprint || !['negotiate','mutate'].includes(operation)) return {state: 'unavailable'};
        const target = cloud
            ? (operation === 'negotiate' ? '/api/_web/widget-cloud-fence' : '/api/_web/widget-cloud-fenced-credential')
            : (operation === 'negotiate' ? '/api/_web/widget-fence' : '/api/_web/widget-fenced-credential');
        const headers = {Authorization: `Bearer ${device}`};
        if (cloud) headers['X-Hz-Widget-Installation'] = installation;
        if (operation === 'mutate') headers['Content-Type'] = 'application/json';
        try {
            const expectedOperation = operation === 'mutate' ? JSON.parse(payload).operation : null;
            if (operation === 'mutate' && expectedOperation !== 'issue' && expectedOperation !== 'revoke') return {state: 'unavailable'};
            const response = await fetch(target, {method: 'POST', headers,
                body: operation === 'mutate' ? payload : undefined, credentials: 'omit',
                mode: 'same-origin', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(5000)});
            if (!current()) return {state: 'unavailable'};
            if (response.status === 401 || response.status === 403) return {state: 'unauthorized'};
            if (response.status === 409) return {state: 'conflict'};
            if (operation === 'negotiate' && response.status === 404) return {state: 'unsupported'};
            if (response.status !== 200 || response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json' || !response.body) return {state: 'unavailable'};
            const reader = response.body.getReader();
            const decoder = new TextDecoder('utf-8', {fatal: true});
            let bytes = 0, text = '';
            while (true) {
                const part = await reader.read();
                if (!current()) { await reader.cancel(); return {state: 'unavailable'}; }
                if (part.done) break;
                bytes += part.value.byteLength;
                if (bytes > 4096) { await reader.cancel(); return {state: 'unavailable'}; }
                text += decoder.decode(part.value, {stream: true});
            }
            text += decoder.decode();
            if (!current()) return {state: 'unavailable'};
            const value = JSON.parse(text);
            const hex32 = value => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
            const hex64 = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
            if (!value || !hex32(value.epoch) || !hex32(value.revision) || !hex64(value.workspace_id)) return {state: 'unavailable'};
            if (operation === 'negotiate') {
                if (value.last_attempt != null && !hex32(value.last_attempt)) return {state: 'unavailable'};
                return {state: 'ok', body: JSON.stringify({epoch:value.epoch, revision:value.revision,
                    workspace_id:value.workspace_id, last_attempt:value.last_attempt ?? null})};
            }
            if (!hex32(value.attempt) || value.operation !== expectedOperation) return {state: 'unavailable'};
            if (value.operation === 'revoke' ? value.expires_at !== null :
                typeof value.expires_at !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(?:Z|[+]00:00)$/.test(value.expires_at)) return {state: 'unavailable'};
            return {state: 'ok', body: JSON.stringify({epoch:value.epoch, revision:value.revision,
                workspace_id:value.workspace_id, attempt:value.attempt, operation:value.operation, expires_at:value.expires_at})};
        } catch (_) { return {state: 'unavailable'}; }
        """

    static func exchange(_ operation: Operation, payload: Data?, in view: WKWebView, endpoint: URL, fingerprint: String,
                         isCurrent: () -> Bool) async -> WidgetEnrollmentResponse {
        guard endpoint.scheme == "https", view.url.map({ sameOrigin($0, endpoint) }) == true,
              isCurrent(), payload.map({ $0.count <= 4096 }) ?? true,
              operation == .negotiate || payload != nil else { return .unavailable }
        let body: String
        if let payload {
            guard let value = String(data: payload, encoding: .utf8) else { return .unavailable }
            body = value
        } else { body = "" }
        let installation = WidgetInstallation.identifier(for: endpoint)
        let value = try? await view.callAsyncJavaScript(script, arguments: [
            "installation": installation ?? "",
            "origin": endpoint.absoluteString, "operation": operation == .negotiate ? "negotiate" : "mutate", "payload": body,
            "expectedFingerprint": fingerprint,
        ], in: nil, contentWorld: .defaultClient)
        guard isCurrent(), view.url.map({ sameOrigin($0, endpoint) }) == true,
              installation == WidgetInstallation.identifier(for: endpoint),
              let result = value as? [String: Any], let state = result["state"] as? String else { return .unavailable }
        switch state {
        case "unauthorized": return .unauthorized
        case "conflict": return .conflict
        case "unsupported": return operation == .negotiate ? .unsupported : .unavailable
        case "ok":
            guard let text = result["body"] as? String, text.utf8.count <= 4096 else { return .unavailable }
            return .ok(Data(text.utf8))
        default: return .unavailable
        }
    }

    struct Pairing {
        let journal: String
        let authorization: String
    }

    static func pairedDeviceFingerprint(in view: WKWebView, endpoint: URL, isCurrent: () -> Bool) async -> Pairing? {
        guard endpoint.scheme == "https", view.url.map({ sameOrigin($0, endpoint) }) == true, isCurrent() else { return nil }
        let installation = WidgetInstallation.identifier(for: endpoint)
        let value = try? await view.callAsyncJavaScript(script, arguments: [
            "origin": endpoint.absoluteString, "operation": "fingerprint", "installation": installation ?? "",
        ], in: nil, contentWorld: .defaultClient) as? [String: String]
        guard let journal = value?["journal"], journal.wholeMatch(of: /[a-f0-9]{64}/) != nil,
              let authorization = value?["authorization"], authorization.wholeMatch(of: /[a-f0-9]{64}/) != nil, isCurrent(),
              installation == WidgetInstallation.identifier(for: endpoint),
              view.url.map({ sameOrigin($0, endpoint) }) == true else { return nil }
        return Pairing(journal: journal, authorization: authorization)
    }

    private static func sameOrigin(_ first: URL, _ second: URL) -> Bool {
        guard let a = URLComponents(url: first, resolvingAgainstBaseURL: false),
              let b = URLComponents(url: second, resolvingAgainstBaseURL: false),
              a.scheme == "https", b.scheme == "https", a.user == nil, a.password == nil,
              b.user == nil, b.password == nil, b.path.isEmpty, b.query == nil, b.fragment == nil,
              let host = a.host, !host.isEmpty, let target = b.host, !target.isEmpty else { return false }
        return host.lowercased() == target.lowercased() && (a.port ?? 443) == (b.port ?? 443)
    }
}

enum WidgetEnrollmentOutcome {
    case installed(ActivityCatalog.Activation)
    case pending
    case unauthorized
    case conflict
    case backendUnsupported
    case identityMismatch(ActivityCatalog.ClearResult)
}

/// Explicitly invoked by a current foreground WebView; never runs on a timer.
/// The caller's check must bind view identity, document revision and workspace.
@MainActor struct WidgetEnrollmentCoordinator {
    let enrollment: WidgetFencedEnrollment
    let pairing: WidgetEnrollmentTransport.Pairing?

    /// Resolve only a cancelled reservation bound to the same paired bearer.
    /// Each 409 is followed by a fresh authenticated status before replanning.
    func recover(_ reservation: ActivityCatalog.Enrollment, in view: WKWebView, endpoint: URL, fingerprint: String,
                 isCurrent: @escaping () -> Bool) async -> WidgetEnrollmentOutcome {
        guard let pairing, pairing.journal == fingerprint else { return .pending }
        let current = {
            isCurrent() && reservation.previous.endpoint == endpoint.absoluteString &&
            ActivityCatalog.cancelledRecoveryMatches(url: enrollment.store.catalogURL, expected: reservation, fingerprint: fingerprint)
        }
        guard current() else { return .pending }
        let status = await WidgetEnrollmentTransport.exchange(.negotiate, payload: nil, in: view, endpoint: endpoint,
                                                              fingerprint: pairing.authorization, isCurrent: current)
        guard current() else { return .pending }
        if case .unsupported = status { return .backendUnsupported }
        guard current(), case .ok(let data) = status,
              var plan = ActivityCatalog.planCancelledRecovery(url: enrollment.store.catalogURL, expected: reservation,
                                                               fingerprint: fingerprint, observedStatus: data) else { return .pending }
        let attempt = reservation.id.replacingOccurrences(of: "-", with: "").lowercased()
        func finish() -> WidgetEnrollmentOutcome {
            let result = ActivityCatalog.finishCancelledRecovery(url: enrollment.store.catalogURL, expected: reservation,
                fingerprint: fingerprint, verify: { enrollment.recoveryEvidenceMatches($0) },
                cleanup: { enrollment.store.keychain.deletePending(attempt) && enrollment.store.purgeCredential() })
            return .identityMismatch(result)
        }
        for _ in 0..<3 {
            switch plan {
            case .superseded: return finish()
            case .revoke(let request):
                guard current() else { return .pending }
                let response = await WidgetEnrollmentTransport.exchange(.mutate, payload: request, in: view, endpoint: endpoint,
                                                                        fingerprint: pairing.authorization, isCurrent: current)
                guard current() else { return .pending }
                switch response {
                case .ok(let receipt):
                    guard ActivityCatalog.recordRecoveryReceipt(url: enrollment.store.catalogURL, expected: reservation,
                        fingerprint: fingerprint, request: request, receipt: receipt) else { return .pending }
                    return finish()
                case .conflict:
                    let refreshed = await WidgetEnrollmentTransport.exchange(.negotiate, payload: nil, in: view, endpoint: endpoint,
                                                                             fingerprint: pairing.authorization, isCurrent: current)
                    guard current() else { return .pending }
                    if case .unsupported = refreshed { return .backendUnsupported }
                    guard current(), case .ok(let freshStatus) = refreshed,
                          let next = ActivityCatalog.resolveRecoveryConflict(url: enrollment.store.catalogURL, expected: reservation,
                              fingerprint: fingerprint, failedRequest: request, observedStatus: freshStatus) else { return .pending }
                    plan = next
                case .unauthorized, .unsupported, .unavailable: return .pending
                }
            }
        }
        return .pending
    }

    func begin(expected: ActivityCatalog.Activation, in view: WKWebView, endpoint: URL, fingerprint: String,
               isCurrent: @escaping () -> Bool) async -> WidgetEnrollmentOutcome {
        guard pairing?.journal == fingerprint, isCurrent(), expected.endpoint == endpoint.absoluteString,
              let reservation = enrollment.prepare(expected: expected, pairingFingerprint: fingerprint) else { return .pending }
        return await resume(reservation, in: view, endpoint: endpoint, fingerprint: fingerprint, isCurrent: isCurrent)
    }

    /// Resume only the same persisted operation; conflicts never rebase it.
    func resume(_ reservation: ActivityCatalog.Enrollment, in view: WKWebView, endpoint: URL, fingerprint: String,
                isCurrent: @escaping () -> Bool) async -> WidgetEnrollmentOutcome {
        guard let pairing, pairing.journal == fingerprint else { return .pending }
        let current = {
            isCurrent() && reservation.previous.endpoint == endpoint.absoluteString &&
            ActivityCatalog.enrollmentPairingMatches(url: enrollment.store.catalogURL, expected: reservation, fingerprint: fingerprint) &&
            ActivityCatalog.withEnrollment(url: enrollment.store.catalogURL, expected: reservation, { true }) == true
        }
        guard current(), enrollment.canResume(reservation) else { return .pending }
        if let receipt = ActivityCatalog.savedEnrollmentReceipt(url: enrollment.store.catalogURL, expected: reservation) {
            switch enrollment.complete(receipt, reservation: reservation) {
            case .installed(let activation): return .installed(activation)
            case .identityMismatch(let result): return .identityMismatch(result)
            case .rejected: return .pending
            }
        }
        let status = await WidgetEnrollmentTransport.exchange(.negotiate, payload: nil, in: view, endpoint: endpoint, fingerprint: pairing.authorization, isCurrent: current)
        guard current() else { return .pending }
        switch status {
        case .unauthorized: return .identityMismatch(enrollment.cancel(reservation))
        case .conflict: return .conflict
        case .unsupported: return .backendUnsupported
        case .unavailable: return .pending
        case .ok(let data):
            switch enrollment.bind(data, reservation: reservation) {
            case .identityMismatch(let result): return .identityMismatch(result)
            case .conflict: return .conflict
            case .unavailable: return .pending
            case .ready(let request):
                guard let admission = ActivityCatalog.admitEnrollmentIssue(url: enrollment.store.catalogURL,
                                                                            expected: reservation, request: request) else { return .pending }
                switch admission {
                case .receipt(let receipt):
                    switch enrollment.complete(receipt, reservation: reservation) {
                    case .installed(let activation): return .installed(activation)
                    case .identityMismatch(let result): return .identityMismatch(result)
                    case .rejected: return .pending
                    }
                case .issue(let admitted):
                    let response = await WidgetEnrollmentTransport.exchange(.mutate, payload: admitted, in: view, endpoint: endpoint, fingerprint: pairing.authorization, isCurrent: current)
                    guard current() else { return .pending }
                    switch response {
                    case .unauthorized: return .identityMismatch(enrollment.cancel(reservation))
                    case .conflict: return .conflict
                    case .unsupported, .unavailable: return .pending
                    case .ok(let receipt):
                        switch enrollment.complete(receipt, reservation: reservation) {
                        case .installed(let activation): return .installed(activation)
                        case .identityMismatch(let result): return .identityMismatch(result)
                        case .rejected: return .pending
                        }
                    }
                }
            }
        }
    }
}
