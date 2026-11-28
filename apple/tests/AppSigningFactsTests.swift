import Foundation

@main struct AppSigningFactsTests {
    static func checks(signed: Bool = true, adHoc: Bool = false, team: String? = "ABCDEFGHIJ",
                       satisfied: Set<String> = [], installed: Date? = nil) -> AppSigningFacts.Checks {
        AppSigningFacts.Checks(signed: { signed }, satisfies: { satisfied.contains($0) }, team: { team },
                               adHoc: { adHoc }, installedAt: { installed })
    }

    static func main() {
        let installed = Date(timeIntervalSince1970: 1_800_000_000)
        let release = AppSigningFacts.read(checks(satisfied: [AppSigningFacts.developerIDRequirement,
                                                              AppSigningFacts.notarizedRequirement], installed: installed))
        precondition(release == AppSigningFacts(distribution: .developerID, team: "ABCDEFGHIJ", notarized: true, installedAt: installed))
        precondition(release.distributionLabel == "Developer ID" && release.notarizedLabel == "Yes")

        let unstapled = AppSigningFacts.read(checks(satisfied: [AppSigningFacts.developerIDRequirement]))
        precondition(unstapled.distribution == .developerID && unstapled.notarized == false && unstapled.installedAt == nil)

        let development = AppSigningFacts.read(checks(satisfied: [AppSigningFacts.developmentRequirement]))
        precondition(development.distribution == .development && development.notarizedLabel == "No")

        let adHoc = AppSigningFacts.read(checks(adHoc: true, team: nil,
                                                satisfied: [AppSigningFacts.notarizedRequirement]))
        precondition(adHoc == AppSigningFacts(distribution: .adHoc, team: nil, notarized: false, installedAt: nil))

        let unsigned = AppSigningFacts.read(checks(signed: false, installed: installed))
        precondition(unsigned.distribution == .unsigned && unsigned.notarizedLabel == "Unknown"
                     && unsigned.installedAt == installed)

        // A malformed team never reaches the screen.
        precondition(AppSigningFacts.read(checks(team: "not a team", satisfied: [AppSigningFacts.developerIDRequirement])).team == nil)

        // The live reader on a bundle that is not code answers "unsigned", not a guess.
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: folder) }
        let live = AppSigningFacts.read(AppSigningFacts.checks(for: folder))
        precondition(live.distribution == .unsigned && live.team == nil)
        // This probe binary carries the linker's ad hoc signature: no team, not notarized.
        let own = AppSigningFacts.read(AppSigningFacts.checks(for: URL(fileURLWithPath: CommandLine.arguments[0])))
        precondition(own.distribution == .adHoc && own.team == nil && own.notarized == false, "\(own)")
        print("PASS: app signing facts come from the signature, never a guess")
    }
}
