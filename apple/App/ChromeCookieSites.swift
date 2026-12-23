#if os(macOS)
import Foundation

/// Which site a cookie's host belongs to, by the same rules as Core's `_sites.site_of` (bead ei58y, ADR 0173).
///
/// A site is a registrable domain: the public suffix and one label before it. The suffixes come from the Public
/// Suffix List Core ships (`public_suffix_list.dat`, publicsuffix.org, MPL 2.0), with its wildcard and exception
/// rules and its private section, so a grant for `amazonaws.com` never covers `x.s3.amazonaws.com` (another owner),
/// and `co.uk` or `github.io` is nobody's site. The app decides with this list before it writes a cookie, so what it
/// writes is what Core's check of the answer accepts, and a request from something that is not Core gets no wider.
struct ChromeCookieSites: Sendable {
    static let resource = "public_suffix_list"
    static let resourceExtension = "dat"

    let exact: Set<String>
    /// `*.ck` is kept as `ck`: every label below it is a suffix.
    let wildcards: Set<String>
    /// `!www.ck` is kept as `www.ck`: a registrable domain although a wildcard covers it.
    let exceptions: Set<String>

    /// The rules of a Public Suffix List file. Only ASCII forms are kept: hosts are compared in their ASCII form.
    init(list text: String) {
        var exact: Set<String> = [], wildcards: Set<String> = [], exceptions: Set<String> = []
        for line in text.split(whereSeparator: \.isNewline) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            let rule = (trimmed.split(separator: " ", maxSplits: 1).first.map(String.init) ?? "").lowercased()
            guard !rule.isEmpty, !rule.hasPrefix("//") else { continue }
            var name = rule
            enum Target { case exact, wildcard, exception }
            var target = Target.exact
            if name.hasPrefix("!") { target = .exception; name.removeFirst() }
            if name.hasPrefix("*.") { target = .wildcard; name.removeFirst(2) }
            guard let ascii = Self.ascii(name) else { continue }
            switch target {
            case .exact: exact.insert(ascii)
            case .wildcard: wildcards.insert(ascii)
            case .exception: exceptions.insert(ascii)
            }
        }
        self.exact = exact
        self.wildcards = wildcards
        self.exceptions = exceptions
    }

    /// The list in the app bundle; nil when the bundle has none, and then nothing is imported.
    static func bundled(_ bundle: Bundle = .main) -> ChromeCookieSites? {
        guard let url = bundle.url(forResource: resource, withExtension: resourceExtension),
              let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        let rules = ChromeCookieSites(list: text)
        return rules.exact.contains("com") ? rules : nil
    }

    /// How many of the trailing labels are the public suffix (at least one: the list's default rule `*`).
    func publicSuffix(_ labels: [Substring]) -> Int {
        var longest = 1
        for count in 1...labels.count {
            let name = labels.suffix(count).joined(separator: ".")
            if exceptions.contains(name) { return count - 1 }
            if exact.contains(name) { longest = max(longest, count) }
            if count < labels.count, wildcards.contains(name) { longest = max(longest, count + 1) }
        }
        return longest
    }

    /// The registrable domain of a cookie's host, lower case; nil for a host that is no site name. An IPv4 address
    /// and `localhost` are their own sites; a public suffix (`com`, `co.uk`) is none.
    func site(of host: String) -> String? {
        var name = Substring(host.trimmingCharacters(in: .whitespacesAndNewlines).lowercased())
        name = name.drop { $0 == "." }
        while name.last == "." { name.removeLast() }
        guard !name.isEmpty, name.utf8.count <= 253,
              name.allSatisfy({ $0.isASCII && ($0.isLowercase || $0.isNumber || "-._".contains($0)) })
        else { return nil }
        let labels = name.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.allSatisfy({ !$0.isEmpty }) else { return nil }
        if Self.isAddress(labels) { return String(name) }
        let suffix = publicSuffix(labels)
        if suffix >= labels.count { return name == "localhost" ? "localhost" : nil }
        return labels.suffix(suffix + 1).joined(separator: ".")
    }

    /// Whether `host` (a cookie's host, with or without its leading dot) lies in the site `site`.
    func host(_ host: String, isIn site: String) -> Bool {
        self.site(of: host) == site
    }

    /// Four decimal numbers of 0 to 255 without leading zeros: an IPv4 address, its own site.
    static func isAddress(_ labels: [Substring]) -> Bool {
        labels.count == 4 && labels.allSatisfy { label in
            label.utf8.count <= 3 && label.allSatisfy { $0.isASCII && $0.isNumber }
                && (label == "0" || label.first != "0") && (Int(label) ?? 256) <= 255
        }
    }

    /// The ASCII form of a rule: each label that is not ASCII as `xn--` and its Punycode (RFC 3492).
    static func ascii(_ rule: String) -> String? {
        var labels: [String] = []
        for label in rule.split(separator: ".", omittingEmptySubsequences: false) {
            if label.allSatisfy(\.isASCII) {
                labels.append(String(label))
            } else {
                guard let encoded = punycode(String(label).precomposedStringWithCompatibilityMapping) else { return nil }
                labels.append("xn--" + encoded)
            }
        }
        return labels.joined(separator: ".")
    }

    static func punycode(_ label: String) -> String? {
        let base = 36, tmin = 1, tmax = 26, skew = 38, damp = 700
        let digit = { (value: Int) -> Character in
            Character(UnicodeScalar(UInt8(value < 26 ? 97 + value : 22 + value)))
        }
        let points = label.unicodeScalars.map { Int($0.value) }
        var out = String(String.UnicodeScalarView(label.unicodeScalars.filter(\.isASCII)))
        let basic = out.count
        var handled = basic, n = 128, delta = 0, bias = 72
        if basic > 0 { out.append("-") }
        while handled < points.count {
            guard let next = points.filter({ $0 >= n }).min() else { return nil }
            let (step, overflow) = (next - n).multipliedReportingOverflow(by: handled + 1)
            guard !overflow else { return nil }
            delta += step
            n = next
            for point in points {
                if point < n { delta += 1 }
                guard point == n else { continue }
                var q = delta, k = base
                while true {
                    let t = k <= bias ? tmin : (k >= bias + tmax ? tmax : k - bias)
                    if q < t { break }
                    out.append(digit(t + (q - t) % (base - t)))
                    q = (q - t) / (base - t)
                    k += base
                }
                out.append(digit(q))
                var adapted = handled == basic ? delta / damp : delta / 2
                adapted += adapted / (handled + 1)
                var steps = 0
                while adapted > ((base - tmin) * tmax) / 2 {
                    adapted /= base - tmin
                    steps += base
                }
                bias = steps + (base - tmin + 1) * adapted / (adapted + skew)
                delta = 0
                handled += 1
            }
            delta += 1
            n += 1
        }
        return out
    }
}
#endif
