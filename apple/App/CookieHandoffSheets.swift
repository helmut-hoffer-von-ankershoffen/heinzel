import SwiftUI

/// The phone's consent for one verified cookie hand-off batch (bead qb6uo). Behind the flag `cookie_handoff`; nothing
/// presents it in Release yet. Keys are pinned on first enable with no code to compare (owner 2026-12-20), so there
/// is no pairing sheet. "Always allow" shows only once the person allowed a batch of this Mac and site before
/// (`CookieHandoff.consent`). TODO(owner): the wording of this sheet.
struct CookieConsentSheet: View {
    let batch: CookieHandoff.Batch
    let offerAlways: Bool
    let answer: (CookieHandoff.Answer) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            // TODO(owner): title, sender line, and the notes that existing sign-ins for the site are replaced and that
            // removal on the Mac does not sign this device out.
            Text("Sign-in for \(batch.site)").font(.headline)
            Text("From \(batch.senderName)").font(.subheadline).foregroundStyle(.secondary)
            Text("\(batch.cookies.count) cookies").font(.footnote)
            HStack {
                Button("Not now", role: .cancel) { answer(.decline) }
                if offerAlways {
                    Button("Always allow") { answer(.allowAlways) }
                }
                Button("Allow") { answer(.allow) }.prominentButtonStyle()
            }
        }
        .padding()
    }
}
