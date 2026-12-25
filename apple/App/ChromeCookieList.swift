#if os(macOS)
import Foundation

/// Chrome's profiles and the sites it has cookies for, for hz's dry run (bead k0rwm, ADR 0189).
///
/// macOS 27 keeps every program out of Chrome's folder until the person allows it by name (System Settings, Privacy &
/// Security, Files & Folders). hz's service has no name there; this signed app has. It answers folder names, the names
/// the person gave the profiles, sites and how many cookies each has: never a cookie's name, path or value, and it reads
/// none from Chrome's file. Where there is no list, one word says why, and hz has the sentence for it.
///
/// It looks only after the person pressed Show in this app's own window (`ChromeCookieTaker`): macOS lets this app at
/// Chrome's data, not whoever asks it, so every request needs the grant of that press.
enum ChromeCookieList {
    enum Question: Sendable, Equatable { case profiles, sites(String) }

    struct Profile: Sendable, Equatable {
        let id: String
        let name: String
    }

    enum Answer: Sendable, Equatable {
        case profiles([Profile])
        case sites([String: Int], skipped: Int)
        /// macOS did not let this app at Chrome's data.
        case blocked
        /// macOS has not answered yet: it may be asking the person right now.
        case waiting
        /// No Chrome, or no such profile.
        case missing
        case unreadable

        /// The answer in the form Core's `_app_list` checks.
        var wire: [String: Any] {
            switch self {
            case let .profiles(found):
                ["state": "listed", "profiles": found.map { ["id": $0.id, "name": $0.name] }]
            case let .sites(counts, skipped):
                ["state": "listed", "skipped": skipped,
                 "sites": counts.sorted { $0.key < $1.key }.map { ["site": $0.key, "cookies": $0.value] as [String: Any] }]
            case .blocked: ["state": "blocked"]
            case .waiting: ["state": "waiting"]
            case .missing: ["state": "missing"]
            case .unreadable: ["state": "unreadable"]
            }
        }
    }

    /// Core's limits: a longer list is not read at all, never cut without a word.
    static let maxProfiles = 100
    static let maxSites = 10_000
    static let nameLimit = 80
    static let localStateLimit = 4 << 20

    static func answer(_ question: Question, chrome: URL, rules: ChromeCookieSites, now: Date) -> Answer {
        do {
            switch question {
            case .profiles: return .profiles(try profiles(in: chrome))
            case let .sites(profile):
                guard try profiles(in: chrome).contains(where: { $0.id == profile }) else { return .missing }
                do { return try sites(of: chrome.appending(path: profile), rules: rules, now: now) } catch
                    ChromeCookieImport.Refusal.noDatabase { return .sites([:], skipped: 0) }  // a profile never used
            }
        } catch ChromeCookieImport.Refusal.blocked {
            return .blocked
        } catch ChromeCookieImport.Refusal.noDatabase {
            return .missing
        } catch {
            return .unreadable
        }
    }

    /// The profiles Chrome lists in its `Local State` that have a folder here: Default first, then by number.
    static func profiles(in chrome: URL) throws -> [Profile] {
        let state = chrome.appending(path: "Local State")
        guard let data = try ChromeCookieDatabase.contents(of: state, limit: localStateLimit) else {
            throw ChromeCookieImport.Refusal.noDatabase
        }
        let document = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        let listed = (document?["profile"] as? [String: Any])?["info_cache"] as? [String: Any] ?? [:]
        let found = try listed.compactMap { id, info -> Profile? in
            guard ChromeCookieImport.isProfile(id),
                  try ChromeCookieImport.entry(at: chrome.appending(path: id)).map({ $0.st_mode & S_IFMT }) == S_IFDIR
            else { return nil }
            return Profile(id: id, name: name((info as? [String: Any])?["name"] as? String ?? "") ?? id)
        }
        guard found.count <= maxProfiles else { throw ChromeCookieImport.Refusal.unreadableDatabase }
        return found.sorted { number($0.id) < number($1.id) }
    }

    private static func number(_ id: String) -> Int { Int(id.dropFirst(8)) ?? 0 }

    /// The name the person gave a profile, as Core takes it: one line of at most 80 characters, without the characters a
    /// terminal acts on or that turn the reading direction; nil for none.
    static func name(_ given: String) -> String? {
        let line = given.unicodeScalars.filter {
            switch $0.value {
            case 0..<0x20, 0x7f...0x9f, 0x61c, 0x200e, 0x200f, 0x2028...0x202e, 0x2066...0x2069: false
            default: true
            }
        }
        let trimmed = String(String.UnicodeScalarView(line)).trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : String(String.UnicodeScalarView(trimmed.unicodeScalars.prefix(nameLimit)))
    }

    /// How many cookies an import would bring for each site, and how many it never brings: expired ones, those kept per
    /// embedding site, and those of a host that is no site.
    static func sites(of profile: URL, rules: ChromeCookieSites, now: Date) throws -> Answer {
        var counts: [String: Int] = [:]
        var skipped = 0
        for cookie in try ChromeCookieImport.hosts(profile: profile) {
            guard !cookie.partitioned, cookie.expires.map({ $0 > now.timeIntervalSince1970 }) ?? true,
                  let site = rules.site(of: cookie.host), ChromeCookieImport.isSiteName(site) else {
                skipped += 1
                continue
            }
            counts[site, default: 0] += 1
        }
        guard counts.count <= maxSites else { return .unreadable }
        return .sites(counts, skipped: skipped)
    }
}
#endif
