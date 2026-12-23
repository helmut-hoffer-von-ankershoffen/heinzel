#if os(macOS)
import Foundation
import Security

/// What the running app bundle is: how it was signed, by which team, whether Apple notarized it, and when it was
/// placed where it runs. Each answer comes from the code signature or the file system, never from a release date.
struct AppSigningFacts: Equatable {
    enum Distribution: Equatable { case developerID, development, adHoc, unsigned, unknown }

    let distribution: Distribution
    let team: String?
    let notarized: Bool?
    let installedAt: Date?

    /// The signature checks the facts depend on, injectable so tests use fakes instead of real signatures.
    struct Checks {
        var signed: () -> Bool
        var satisfies: (String) -> Bool
        var team: () -> String?
        var adHoc: () -> Bool
        var installedAt: () -> Date?
    }

    static let developerIDRequirement = "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
        + " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
    /// The team that signs Heinzel's releases, as hz checks it too (`TEAM` in `heads/_desktop_seal.py`).
    static let releaseTeam = "FTG4WSW86A"
    static let releasedRequirement = developerIDRequirement + " and certificate leaf[subject.OU] = \"\(releaseTeam)\""
    static let developmentRequirement = "anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.12] exists"
    static let notarizedRequirement = "notarized"

    static func read(_ checks: Checks) -> Self {
        let installedAt = checks.installedAt()
        guard checks.signed() else { return Self(distribution: .unsigned, team: nil, notarized: nil, installedAt: installedAt) }
        if checks.adHoc() { return Self(distribution: .adHoc, team: nil, notarized: false, installedAt: installedAt) }
        let team = checks.team().flatMap { $0.range(of: #"^[A-Z0-9]{10}$"#, options: .regularExpression) == nil ? nil : $0 }
        if checks.satisfies(developerIDRequirement) {
            return Self(distribution: .developerID, team: team, notarized: checks.satisfies(notarizedRequirement),
                        installedAt: installedAt)
        }
        let distribution: Distribution = checks.satisfies(developmentRequirement) ? .development : .unknown
        return Self(distribution: distribution, team: team, notarized: false, installedAt: installedAt)
    }

    var distributionLabel: String {
        switch distribution {
        case .developerID: "Developer ID"
        case .development: "Apple Development"
        case .adHoc: "Ad hoc (no team)"
        case .unsigned: "Unsigned"
        case .unknown: "Unknown"
        }
    }

    var notarizedLabel: String { notarized.map { $0 ? "Yes" : "No" } ?? "Unknown" }

    /// The live checks against `bundle`'s own static code signature.
    static func checks(for bundle: URL) -> Checks {
        var code: SecStaticCode?
        let created = SecStaticCodeCreateWithPath(bundle as CFURL, [], &code) == errSecSuccess
        let information: [String: Any] = {
            guard created, let code else { return [:] }
            var info: CFDictionary?
            guard SecCodeCopySigningInformation(code, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess
            else { return [:] }
            return info as? [String: Any] ?? [:]
        }()
        return Checks(
            signed: { created && code.map { SecStaticCodeCheckValidity($0, [], nil) == errSecSuccess } == true },
            satisfies: { text in
                var requirement: SecRequirement?
                guard let code, SecRequirementCreateWithString(text as CFString, [], &requirement) == errSecSuccess,
                      let requirement else { return false }
                return SecStaticCodeCheckValidity(code, [], requirement) == errSecSuccess
            },
            team: { information[kSecCodeInfoTeamIdentifier as String] as? String },
            adHoc: {
                guard let flags = information[kSecCodeInfoFlags as String] as? UInt32 else { return false }
                return flags & 0x0002 != 0 // kSecCodeSignatureAdhoc
            },
            installedAt: { try? bundle.resourceValues(forKeys: [.addedToDirectoryDateKey]).addedToDirectoryDate }
        )
    }
}
#endif
