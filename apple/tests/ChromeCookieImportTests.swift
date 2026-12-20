import Foundation

/// The signed app's Chrome import (bead ei58y) on a synthetic Chrome folder the Python test made, with its made-up
/// password: never the person's profile or Keychain. Prints the decrypted wire cookies and the answer for Core as JSON.
@main
struct ChromeCookieImportTests {
    static func main() throws {
        let arguments = CommandLine.arguments
        precondition(arguments.count == 4, "usage: probe CHROME PASSWORD NOW")
        let chrome = URL(filePath: arguments[1])
        let password = Data(arguments[2].utf8)
        let now = Date(timeIntervalSince1970: Double(arguments[3])!)
        let sites = ["example.org", "example.co.uk"]

        // Frames: only the three known fields, a 43-character grant, a profile Chrome names, 1 to 25 sites.
        let grants = ChromeCookieGrants()
        let token = grants.issue(sites: sites, now: now)
        precondition(token.utf8.count == 43)
        let frame: [String: Any] = ["grant": token, "profile": "Default", "sites": sites]
        precondition((try? ChromeCookieImport.request(frame)) != nil)
        for (bad, why) in [
            (frame.merging(["cookies": []]) { $1 }, ChromeCookieImport.Refusal.malformed),
            (frame.merging(["profile": "../Default"]) { $1 }, .badProfile),
            (frame.merging(["sites": ["org"]]) { $1 }, .badSite),
            (frame.merging(["sites": (0...25).map { "s\($0).example" }]) { $1 }, .malformed),
        ] {
            do { _ = try ChromeCookieImport.request(bad); preconditionFailure("accepted \(why)") } catch let error as ChromeCookieImport.Refusal {
                precondition(error == why, "\(error) is not \(why)")
            }
        }

        // No grant of this app's dialog, another site, an ended or old grant: nothing is read, the Keychain not asked.
        var asked = 0
        let source = { () throws -> Data in asked += 1; return password }
        let other = ChromeCookieGrants()
        let refusals: [(ChromeCookieGrants, [String: Any], Date)] = [
            (other, frame, now),
            (grants, frame.merging(["grant": String(repeating: "g", count: 43)]) { $1 }, now),
            (grants, frame.merging(["sites": ["mybank.de"]]) { $1 }, now),
            (grants, frame, now.addingTimeInterval(301)),
        ]
        for (book, request, at) in refusals {
            do {
                _ = try ChromeCookieImport.handle(request, grants: book, chrome: chrome, password: source, now: at) { _, _ in [] }
                preconditionFailure("an import without this app's grant ran")
            } catch ChromeCookieImport.Refusal.notGranted {}
        }
        precondition(asked == 0, "the Keychain is asked only for a granted import")

        // The real Keychain call, for an item that does not exist: a clean refusal, no prompt, no secret.
        do {
            _ = try ChromeCookieImport.keychainPassword(service: "Heinzel Test No Such Item \(UUID())", account: "none")
            preconditionFailure("a missing item was found")
        } catch ChromeCookieImport.Refusal.keychainMissing {}

        // A wrong password decrypts nothing: every cookie is skipped, none written.
        let wrong = try ChromeCookieImport.decrypt(
            profile: chrome.appending(path: "Default"), sites: sites, password: { Data("wrong".utf8) }, now: now
        )
        precondition(wrong.cookies.isEmpty && wrong.skipped.values.reduce(0, +) == 5)

        // The import: decrypt, write (the browser refuses "pref"), answer names only.
        var written: [String: [[String: Any]]] = [:]
        let answer = try ChromeCookieImport.handle(frame, grants: grants, chrome: chrome, password: source, now: now) { site, cookies in
            written[site] = cookies
            return Set(cookies.indices.filter { cookies[$0]["name"] as? String == "pref" })
        }
        precondition(asked == 1, "one Keychain ask per import")
        let text = String(data: try JSONSerialization.data(withJSONObject: answer), encoding: .utf8)!
        precondition(!text.contains("\"value\"") && !text.contains("secret-"), "the answer names cookies, never values")
        grants.end(token)
        precondition(!grants.covers(token, sites: sites, now: now), "an ended grant opens nothing")

        let out = try JSONSerialization.data(withJSONObject: ["written": written, "answer": answer], options: [.sortedKeys])
        print(String(data: out, encoding: .utf8)!)
    }
}
