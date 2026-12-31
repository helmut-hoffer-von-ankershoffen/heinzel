import SwiftUI

/// The phone asks about a single site. There is no default approval or timer.
struct CookieConsentSheet: View {
    let batch: CookieHandoff.Batch
    let offerAlways: Bool
    let answer: (CookieHandoff.Answer) -> Void

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("Use this sign-in?").font(.headline)
                Spacer()
                Button("Not now", role: .cancel) { answer(.decline) }
                    .frame(minHeight: 44)
            }
            .padding(.horizontal)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    Text(verbatim: batch.site).font(.title3.bold())
                    Text("From \(batch.senderName)").font(.subheadline)
                    Text("This can replace your sign-in here. Removing it from the Mac won’t clear this browser.")
                    Button("Allow once") { answer(.allow) }
                    if offerAlways {
                        Text("To ask again, hold this Mac in Workspaces and choose Ask next time.")
                            .font(.footnote).foregroundStyle(.secondary)
                        Button("Always allow this site from this Mac") { answer(.allowAlways) }
                    }
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding()
            }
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
