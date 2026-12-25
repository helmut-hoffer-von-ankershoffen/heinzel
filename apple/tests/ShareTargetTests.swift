import Foundation

/// xcrun swiftc -parse-as-library apple/Shared/ShareTarget.swift apple/tests/ShareTargetTests.swift -o apple/.build/share-target-tests
@main struct ShareTargetTests {
    static func main() {
        let track = "https://soundcloud.com/latentheinzels/berlin-morning-riemanns"
        precondition(ShareTarget(["title": "Berlin Morning", "url": track])?.url.absoluteString == track)
        precondition(ShareTarget(["title": "x", "url": "https://music.youtube.com/watch?v=AvtStYuO79Y"]) != nil)
        let page = "https://latent-heinzels.com/stay-close-until-we-see-the-light/movie/3/"
        precondition(ShareTarget(["title": "Bounce", "url": page])?.url.absoluteString == page)
        for bad in ["http://soundcloud.com/a", "http://latent-heinzels.com/a", "https://latent-heinzels.com.evil.example/a",
                    "https://a.latent-heinzels.com/a", "https://evil.example/a", "https://soundcloud.com.evil.example/a",
                    "https://user:pw@soundcloud.com/a", "https://soundcloud.com:8443/a", "https://soundcloud.com/a#x",
                    "javascript:alert(1)", "file:///etc/passwd"] {
            precondition(ShareTarget(["title": "x", "url": bad]) == nil, bad)
        }
        precondition(ShareTarget(["title": "x", "url": track, "extra": 1]) == nil)
        precondition(ShareTarget(["url": track]) == nil)
        precondition(ShareTarget("just a string") == nil)
        precondition(ShareTarget(["title": String(repeating: "a", count: 201), "url": track]) == nil)
        print("PASS: only the albums' public HTTPS listening links reach the share sheet")
    }
}
