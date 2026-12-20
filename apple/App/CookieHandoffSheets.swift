import SwiftUI

/// The UI hooks of the cookie hand-off (bead qb6uo): the code both screens show before the Mac app and the phone pin
/// each other's key, and the per-batch consent on the phone. Behind the flag `cookie_handoff`; nothing presents them
/// in Release yet. TODO(owner): all copy here is neutral placeholder wording until the owner decides the flow text.
struct CookiePinSheet: View {
    /// The six digits from `CookiePinning.code`, the same on both screens when nobody swapped a key.
    let code: String
    /// The other end's name as this device will pin it.
    let peer: String
    let confirm: () -> Void
    let cancel: () -> Void

    var body: some View {
        VStack(spacing: 16) {
            // TODO(owner): title and explanation of the code comparison.
            Text("Compare this code").font(.headline)
            Text(peer).font(.subheadline).foregroundStyle(.secondary)
            Text(Self.grouped(code))
                .font(.system(size: 40, weight: .semibold, design: .monospaced))
                .accessibilityIdentifier("cookie-pin-code")
            // TODO(owner): wording of what matching means.
            Text("It must match the code on the other device.").font(.footnote).multilineTextAlignment(.center)
            HStack {
                Button("Cancel", role: .cancel, action: cancel)
                Button("Codes match", action: confirm).buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }

    /// "123 456": easier to compare at a glance.
    static func grouped(_ code: String) -> String { String(code.prefix(3)) + " " + String(code.dropFirst(3)) }
}

struct CookieConsentSheet: View {
    let batch: CookieHandoff.Batch
    let allow: () -> Void
    let decline: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // TODO(owner): title, sender line, and the notes that existing sign-ins for the site are replaced and that
            // removal on the Mac does not sign this device out.
            Text("Sign-in for \(batch.site)").font(.headline)
            Text("From \(batch.senderName)").font(.subheadline).foregroundStyle(.secondary)
            Text("\(batch.cookies.count) cookies").font(.footnote)
            HStack {
                Button("Not now", role: .cancel, action: decline)
                Button("Allow", action: allow).buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }
}
