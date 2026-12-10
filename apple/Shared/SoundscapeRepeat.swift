import Foundation

/// The album's repeat modes, shared by the app player, the dock, the widget and the system Now Playing controls:
/// off, then repeat all (the album), then repeat one (the current track), then off again.
enum SoundscapeRepeat {
    static let modes = ["Off", "Album", "Track"]

    /// The next mode in the cycle; anything unknown starts over at Off.
    static func next(after mode: String) -> String {
        switch mode {
        case "Off": "Album"
        case "Album": "Track"
        default: "Off"
        }
    }

    /// The standard SF Symbol: `repeat.1` marks repeat-one, `repeat` both off and repeat-all (shown highlighted).
    static func symbol(_ mode: String) -> String { mode == "Track" ? "repeat.1" : "repeat" }

    static func isActive(_ mode: String) -> Bool { mode == "Album" || mode == "Track" }

    /// Words for VoiceOver and tooltips, never the internal mode names.
    static func label(_ mode: String) -> String {
        switch mode {
        case "Album": "Repeat all"
        case "Track": "Repeat one"
        default: "Repeat off"
        }
    }

    /// What follows a track that played to its end: the same track again (repeat one), the next one, or the first
    /// again after the last (repeat all); nil stops after the last track.
    static func indexAfterEnd(of index: Int, count: Int, mode: String) -> Int? {
        guard count > 0, (0..<count).contains(index) else { return nil }
        if mode == "Track" { return index }
        if index + 1 < count { return index + 1 }
        return mode == "Album" ? 0 : nil
    }
}

/// The album download's state in words, shared by the Sound sheet and the widget; never the journal's phase names.
enum SoundscapeDownload {
    static func status(_ phase: String?) -> String {
        switch phase {
        case "downloading": "Downloading"
        case "paused": "Paused"
        case "cancelled": "Cancelled"
        case "failed": "Failed"
        case "idle", "ready": "Incomplete"
        default: "Download status unknown"
        }
    }
}
