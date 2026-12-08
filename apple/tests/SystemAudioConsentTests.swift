import Foundation

/// System audio chosen before is restored on the next app start without a click or the app's sheet (bug 5325r).
/// Compile with apple/App/SystemAudio.swift:
/// swiftc -parse-as-library apple/App/SystemAudio.swift apple/tests/SystemAudioConsentTests.swift -o apple/.build/system-audio-consent-tests
@main
struct SystemAudioConsentTests {
    static func main() {
        let suite = "SystemAudioConsentTests.\(UUID().uuidString)"
        guard let defaults = UserDefaults(suiteName: suite) else { preconditionFailure("no test defaults") }
        defer { defaults.removePersistentDomain(forName: suite) }

        let first = SystemAudioConsent(defaults: defaults)
        precondition(!first.allowed, "nothing is allowed before the person says yes")
        precondition(first.step(resume: false) == .confirm, "a first click shows the app's sheet")
        precondition(first.step(resume: true) == .awaitClick, "a start never shows a sheet on its own")

        first.record()

        // A new app start reads the same defaults: the yes survives the restart.
        let restarted = SystemAudioConsent(defaults: defaults)
        precondition(restarted.allowed, "the yes is kept across app starts")
        precondition(restarted.step(resume: true) == .capture, "a start restores system audio without a click")
        precondition(restarted.step(resume: false) == .capture, "a later click does not ask again")
        print("SystemAudioConsentTests passed")
    }
}
