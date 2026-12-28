#if os(macOS)
import Foundation
import LocalAuthentication

/// hz asks for the person themself under this app's name (ADR 0199): its web service starts this program with
/// `--ask-person SECONDS SENTENCE`, and macOS asks for a finger or the login password over that sentence. The program
/// prints one word and ends. It opens no window of its own, and its word counts only for the process that started it.
struct PersonCheck: Equatable {
    static let option = "--ask-person"
    static let longest = 300.0
    let seconds: Double
    let sentence: String

    enum Start: Equatable {
        /// The program is to be the app.
        case app
        case check(PersonCheck)
        /// It names the option and nothing that fits: it ends, for whoever starts it so doesn't want the app.
        case mistake
    }

    static func start(_ arguments: [String]) -> Start {
        guard arguments.dropFirst().first == option else { return .app }
        guard arguments.count == 4, let seconds = Double(arguments[2]), seconds > 0, seconds <= longest,
              !arguments[3].allSatisfy(\.isWhitespace) else { return .mistake }
        return .check(PersonCheck(seconds: seconds, sentence: arguments[3]))
    }

    /// `yes`, or macOS's number for every other end.
    static func word(_ yes: Bool, _ error: Error?) -> String {
        yes && error == nil ? "yes" : String((error as NSError?)?.code ?? 0)
    }

    /// Before anything of the app exists: ends the program when it was started to ask.
    static func runIfAsked(_ arguments: [String] = CommandLine.arguments) {
        switch start(arguments) {
        case .app: return
        case .mistake: exit(2)
        case .check(let check): check.run()
        }
    }

    func run(_ context: LAContext = LAContext()) -> Never {
        nonisolated(unsafe) let context = context
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { context.invalidate() }
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: sentence) { yes, error in
            print(Self.word(yes, error))
            exit(0)
        }
        dispatchMain()
    }
}
#endif
