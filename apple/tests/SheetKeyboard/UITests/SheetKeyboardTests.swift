import XCTest

/// On a simulator only: no other place has the software keyboard, the turned iPad and a sheet at once. See README.md.
@MainActor final class SheetKeyboardTests: XCTestCase {
    private let app = XCUIApplication(), device = XCUIDevice.shared

    override func setUp() async throws { continueAfterFailure = false }
    override func tearDown() async throws { device.orientation = .portrait }

    /// Started upright, turned, typed, stopped typing; then the sheet.
    private func open(_ sheet: String, typing: Bool = false, _ environment: [String: String] = [:]) {
        app.terminate()
        device.orientation = .portrait
        app.launchEnvironment = environment
        app.launch()
        device.orientation = .landscapeRight
        let field = app.textFields["Message"]
        XCTAssert(field.waitForExistence(timeout: 20))
        field.tap()
        let keyboard = app.keyboards.firstMatch
        XCTAssert(keyboard.waitForExistence(timeout: 10) && keyboard.frame.height > 150,
                  "no software keyboard on this simulator: README.md says how to get it back")
        if !typing {
            app.buttons["Stop typing"].tap()
            XCTAssert(keyboard.waitForNonExistence(timeout: 10))
        }
        // By its place: over the keyboard XCUITest would first try to scroll to it.
        app.buttons["Open \(sheet)"].coordinate(withNormalizedOffset: .init(dx: 0.5, dy: 0.5)).tap()
        XCTAssert(app.staticTexts["kept"].waitForExistence(timeout: 10))
        Thread.sleep(forTimeInterval: 1)  // the sheet has arrived
    }

    /// The home indicator's strip at most.
    private func keepsNothing(_ what: String) {
        let kept = Int(app.staticTexts["kept"].label) ?? -1
        XCTAssert((0...40).contains(kept), "\(what): room for a keyboard that is gone, \(kept) points")
    }

    func testTheFooterStaysAtTheEndOfTheSheet() {
        for sheet in ["small", "medium", "large", "navigation"] {
            open(sheet)
            keepsNothing(sheet)
            guard sheet == "small" else { continue }
            let list = app.staticTexts["List"].frame, footer = app.staticTexts["Footer"].frame
            XCTAssert(footer.minY > list.maxY, "the footer \(footer) stands over the list \(list)")
            XCTAssert(app.windows.firstMatch.frame.maxY - footer.maxY < 60, "the footer \(footer) hangs in the sheet")
        }
    }

    func testAlsoAfterAWebFieldWhileTypingAndTurnedWithTheSheetOpen() {
        open("small", ["WEB": "1"])
        keepsNothing("after a web field")
        open("small", typing: true)
        keepsNothing("while typing")
        for turned in [UIDeviceOrientation.portrait, .landscapeRight] {
            device.orientation = turned
            Thread.sleep(forTimeInterval: 2)
            keepsNothing("turned with the sheet open")
        }
    }

    /// Room for a keyboard that shows, none for one that is gone.
    func testASheetWithAFieldMakesRoomOnlyWhileItsKeyboardShows() {
        open("typed")
        keepsNothing("before searching")
        for round in ["first", "second"] {
            app.textFields["Search"].tap()
            let keyboard = app.keyboards.firstMatch
            XCTAssert(keyboard.waitForExistence(timeout: 10) && keyboard.frame.height > 150, "no software keyboard, see README.md")
            Thread.sleep(forTimeInterval: 1)
            let footer = app.staticTexts["Footer"].frame
            XCTAssert(footer.maxY <= keyboard.frame.minY + 1, "\(round) time: the keyboard \(keyboard.frame) covers the footer \(footer)")
            XCTAssert(footer.minY > app.textFields["Search"].frame.maxY, "\(round) time: the footer \(footer) covers the field")
            app.buttons["Stop searching"].tap()
            XCTAssert(keyboard.waitForNonExistence(timeout: 10))
            Thread.sleep(forTimeInterval: 1)
            keepsNothing("after searching, \(round) time")
        }
    }

    /// Turned upright three times while typing in the page's own field: how far it then stands above the keyboard.
    private func turnedWhileTyping(_ environment: [String: String]) -> [CGFloat] {
        app.terminate()
        device.orientation = .portrait
        app.launchEnvironment = environment
        app.launch()
        let field = app.textViews["Message"], keyboard = app.keyboards.firstMatch
        XCTAssert(field.waitForExistence(timeout: 20))
        func above() -> CGFloat {
            Thread.sleep(forTimeInterval: 2)
            XCTAssert(keyboard.exists && keyboard.frame.height > 150, "no software keyboard, see README.md")
            return keyboard.frame.minY - field.frame.maxY
        }
        field.tap()
        XCTAssert(keyboard.waitForExistence(timeout: 10))
        let before = above()
        return (1...3).map { _ in
            device.orientation = .landscapeRight
            Thread.sleep(forTimeInterval: 2)
            device.orientation = .portrait
            return above() - before
        }
    }

    func testThePageStaysAboveTheKeyboardWhenTurnedWhileTyping() {
        for moved in turnedWhileTyping(["CHAT": "1"]) { XCTAssertEqual(moved, 0, accuracy: 1) }
    }

    /// Not our code: what WebKit does by itself. Once this fails, `PageEnd` has done its work and can go.
    func testWebKitAloneStillMovesThePageAway() throws {
        try XCTSkipUnless(UIDevice.current.userInterfaceIdiom == .phone, "never seen on an iPad")
        let moved = turnedWhileTyping(["CHAT": "1", "PLAIN": "1"])
        XCTAssert(moved.contains { $0 > 10 }, "WebKit leaves the page where it is now (\(moved)): remove PageEnd")
    }

    /// Not our code: what SwiftUI does by itself. Once this fails, `makesNoRoomForKeyboard` has done its work and can go.
    func testSwiftUIAloneStillKeepsTheRoom() throws {
        try XCTSkipUnless(UIDevice.current.userInterfaceIdiom == .pad, "never seen on an iPhone")
        open("small", ["PLAIN": "1"])
        let kept = Int(app.staticTexts["kept"].label) ?? -1
        XCTAssert(kept > 200, "SwiftUI gives the room back now (\(kept) points kept): remove makesNoRoomForKeyboard")
    }
}
