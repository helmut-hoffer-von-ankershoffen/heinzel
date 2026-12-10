#if os(macOS)
import AppKit

/// What a Services call or a drop carries, mapped to the one item Send to Heinzel takes.
struct MacSharePayload: Equatable {
    let url: URL?
    let text: String?

    static func read(_ pasteboard: NSPasteboard) -> MacSharePayload {
        let url = (pasteboard.readObjects(forClasses: [NSURL.self]) as? [URL])?.first
        return MacSharePayload(url: url, text: pasteboard.string(forType: .string))
    }

    /// Nil for a file or anything that is neither a web link nor text.
    var item: SharedItem? {
        SharedItem.of(url: url, title: nil, text: text == url?.absoluteString ? nil : text)
    }

    /// Added below what is already written, never over it; the same 4,000 characters hz takes from a share.
    static func compose(draft: String, shared: String) -> String {
        let cut = String(String.UnicodeScalarView(shared.unicodeScalars.prefix(ShareManifest.maxText)))
        let draft = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        return draft.isEmpty ? cut : draft + "\n\n" + cut
    }
}
#endif
