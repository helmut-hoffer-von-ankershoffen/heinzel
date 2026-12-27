import Foundation

struct HeinzelCardRGB: Equatable, Sendable {
    let red: Double
    let green: Double
    let blue: Double

    static let white = HeinzelCardRGB(1, 1, 1)
    static let black = HeinzelCardRGB(0, 0, 0)

    init(_ red: Double, _ green: Double, _ blue: Double) {
        self.red = red
        self.green = green
        self.blue = blue
    }

    /// `#rrggbb`, nothing else.
    init?(hex: String?) {
        guard let hex, hex.wholeMatch(of: /#[0-9A-Fa-f]{6}/) != nil, let value = UInt32(hex.dropFirst(), radix: 16) else { return nil }
        self.init(Double(value >> 16 & 255) / 255, Double(value >> 8 & 255) / 255, Double(value & 255) / 255)
    }

    /// Relative luminance (WCAG 2).
    var luminance: Double {
        func linear(_ part: Double) -> Double { part <= 0.04045 ? part / 12.92 : pow((part + 0.055) / 1.055, 2.4) }
        return 0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue)
    }

    func contrast(to other: HeinzelCardRGB) -> Double {
        let mine = luminance, theirs = other.luminance
        return (max(mine, theirs) + 0.05) / (min(mine, theirs) + 0.05)
    }

    func mixed(with other: HeinzelCardRGB, _ share: Double) -> HeinzelCardRGB {
        HeinzelCardRGB(red + (other.red - red) * share, green + (other.green - green) * share, blue + (other.blue - blue) * share)
    }

    private func least(on grounds: [HeinzelCardRGB]) -> Double { grounds.map(contrast(to:)).min() ?? .infinity }

    /// This colour, moved towards black or white only as far as it takes to be read on every one of `grounds`. When no
    /// colour can be, the last ground counts: it is the one directly behind.
    func readable(on grounds: [HeinzelCardRGB], ratio: Double) -> HeinzelCardRGB {
        guard let last = grounds.last, least(on: grounds) < ratio else { return self }
        for grounds in [grounds, [last]] {
            for step in 1...20 {
                for end in [HeinzelCardRGB.black, .white] {
                    let moved = mixed(with: end, Double(step) / 20)
                    if moved.least(on: grounds) >= ratio { return moved }
                }
            }
        }
        return HeinzelCardRGB.black.contrast(to: last) > HeinzelCardRGB.white.contrast(to: last) ? .black : .white
    }
}

enum HeinzelCardColour: Equatable, Sendable {
    /// The app's own colours (design/tokens.json), so a card looks at home in light and dark.
    enum Role: String, CaseIterable, Sendable {
        case ink, quiet, accent, good, warn, bad, ground, card
    }

    case role(Role)
    case pair(light: HeinzelCardRGB, dark: HeinzelCardRGB)

    func rgb(dark: Bool) -> HeinzelCardRGB {
        switch self {
        case .pair(let light, let night): return dark ? night : light
        case .role(let role): return dark ? role.colours.dark : role.colours.light
        }
    }
}

extension HeinzelCardColour.Role {
    var colours: (light: HeinzelCardRGB, dark: HeinzelCardRGB) {
        func pair(_ light: String, _ dark: String) -> (HeinzelCardRGB, HeinzelCardRGB) {
            (HeinzelCardRGB(hex: light) ?? .black, HeinzelCardRGB(hex: dark) ?? .white)
        }
        switch self {
        case .ink: return pair("#263b32", "#e9ede5")
        case .quiet: return pair("#56675e", "#b4c3b5")
        case .accent: return pair("#a64028", "#ffb398")
        case .good: return pair("#1f7444", "#7cc39a")
        case .warn: return pair("#8a5c00", "#e0b45f")
        case .bad: return pair("#b4372d", "#e5806f")
        case .ground: return pair("#faf8f3", "#18231e")
        case .card: return pair("#eee8db", "#2b3b31")
        }
    }

    /// What this colour means in words, for a screen without colours and for VoiceOver.
    var meaning: (symbol: String, words: String)? {
        switch self {
        case .good: return ("checkmark.circle.fill", "good")
        case .warn: return ("exclamationmark.circle.fill", "worth a look")
        case .bad: return ("exclamationmark.triangle.fill", "needs attention")
        default: return nil
        }
    }
}

enum HeinzelCardGround: Equatable, Sendable {
    case plain(HeinzelCardColour)
    /// Degrees, clockwise; 0 points up.
    case blend(from: HeinzelCardColour, to: HeinzelCardColour, angle: Double)

    /// The colours words on it must be read on. A blend from black to white could carry no words at all, so its far
    /// end comes closer until one colour can be read on both.
    func colours(dark: Bool) -> [HeinzelCardRGB] {
        switch self {
        case .plain(let colour): return [colour.rgb(dark: dark)]
        case .blend(let from, let to, _):
            let start = from.rgb(dark: dark), end = to.rgb(dark: dark)
            for step in 0...20 {
                let near = end.mixed(with: start, Double(step) / 20)
                let carries = [HeinzelCardRGB.black, .white].contains { $0.contrast(to: start) >= 4.5 && $0.contrast(to: near) >= 4.5 }
                if carries { return [start, near] }
            }
            return [start, start]
        }
    }
}
