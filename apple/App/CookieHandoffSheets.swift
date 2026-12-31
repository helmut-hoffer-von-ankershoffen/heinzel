import SwiftUI

/// The phone asks about a single site. There is no default approval or timer.
struct CookieConsentSheet: View {
    let batch: CookieHandoff.Batch
    let offerAlways: Bool
    let answer: (CookieHandoff.Answer) -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Use this sign-in?").font(.headline)
                Text(verbatim: batch.site).font(.title3.bold())
                Text("From \(batch.senderName)").foregroundStyle(.secondary)
                Text("This can replace your sign-in for this site. Signing out on the Mac won’t sign you out here.")
                Button("Allow once") { answer(.allow) }
                if offerAlways {
                    Button("Always allow for this site from this Mac") { answer(.allowAlways) }
                    Text("To ask again, press and hold this Mac in Workspaces and choose Ask next time.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Button("Not now", role: .cancel) { answer(.decline) }
            }
            .buttonStyle(.bordered)
            .frame(maxWidth: .infinity, alignment: .leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding()
        }
    }
}

#if os(iOS)
/// Only revocation is available here. Existing sign-ins are not changed.
struct BrowserPermissionMenu: View {
    let workspace: String

    var body: some View {
        if let pins = CookieKeychainPins.current {
            let grants = CookieDefaultsGrants()
            let sites = CookiePinning.permissions(workspace: workspace, pins: pins, grants: grants)
            if !sites.isEmpty {
                Menu("Ask next time", systemImage: "hand.raised") {
                    ForEach(sites) { permission in
                        Button {
                            permission.revoke(workspace: workspace, pins: pins, grants: grants)
                        } label: {
                            Text(verbatim: permission.site)
                        }
                    }
                }
            }
        }
    }
}
#endif
