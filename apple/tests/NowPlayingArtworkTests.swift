import Foundation
#if os(iOS) && HEINZEL_APP_INTENTS
@preconcurrency import MediaPlayer
import UIKit
#endif

/// MediaPlayer renders Now Playing artwork on its own queue, never the main actor.
/// Build for the iOS Simulator with HEINZEL_APP_INTENTS and run with `simctl spawn`:
/// a handler that inherits main-actor isolation traps here instead of passing.
@main
struct NowPlayingArtworkTests {
    static func main() {
        #if os(iOS) && HEINZEL_APP_INTENTS
        let image = UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8)).image { context in
            UIColor.systemTeal.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 8, height: 8))
        }
        // Formed on the main actor exactly as the player forms it.
        nonisolated(unsafe) let artwork = MainActor.assumeIsolated { SoundscapePlayback.nowPlayingArtwork(image) }
        let done = DispatchSemaphore(value: 0)
        nonisolated(unsafe) var rendered: UIImage?
        DispatchQueue.global(qos: .userInitiated).async {
            rendered = artwork.image(at: CGSize(width: 4, height: 4))
            done.signal()
        }
        guard done.wait(timeout: .now() + 10) == .success, rendered != nil else {
            print("FAIL: Now Playing artwork was not rendered off the main actor")
            exit(1)
        }
        print("PASS: Now Playing artwork renders off the main actor")
        #else
        print("SKIP: requires the iOS app target condition HEINZEL_APP_INTENTS")
        #endif
    }
}
