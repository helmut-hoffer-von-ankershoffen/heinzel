import Foundation
import LocalAuthentication

/// Nobody is asked here: the one question that reaches macOS forbids it a window.
@main struct PersonCheckTests {
    static func main() {
        let sentence = "let “Pip” work by itself in the folder “~/blog”, with all your rights"
        precondition(PersonCheck.start(["Heinzel"]) == .app)
        precondition(PersonCheck.start(["Heinzel", "-NSDocumentRevisionsDebugMode", "YES"]) == .app)
        precondition(PersonCheck.start(["Heinzel", "--ask-person", "60", sentence])
                     == .check(PersonCheck(seconds: 60, sentence: sentence)))
        for wrong in [[], ["60"], ["60", " "], ["0", "x"], ["-1", "x"], ["nan", "x"], ["1e9", "x"], ["60", "x", "y"], ["x", "60"]] {
            precondition(PersonCheck.start(["Heinzel", "--ask-person"] + wrong) == .mistake, "\(wrong)")
        }
        precondition(PersonCheck.word(true, nil) == "yes")
        precondition(PersonCheck.word(false, nil) == "0")
        precondition(PersonCheck.word(false, LAError(.userCancel)) == "-2")
        precondition(PersonCheck.word(true, LAError(.userCancel)) == "-2")
        print("ready")
        fflush(stdout)
        let context = LAContext()
        context.interactionNotAllowed = true
        PersonCheck(seconds: 5, sentence: sentence).run(context)
    }
}
