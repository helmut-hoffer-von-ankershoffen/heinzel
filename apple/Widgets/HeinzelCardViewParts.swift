import SwiftUI
import WidgetKit

/// The parts that hold no other parts.
struct HeinzelCardLeaf: View {
    let node: HeinzelCardNode
    let place: HeinzelCardPlace

    private var style: HeinzelCardStyle { node.style }

    var body: some View {
        switch node.kind {
        case .text(let words, let role, let lines, let mono):
            HeinzelCardWords(words: words, role: role, lines: lines, mono: mono, style: style, place: place)
        case .clock(let at, let shows, let role): HeinzelCardClock(at: at, shows: shows, role: role, style: style, place: place)
        case .number(let value, let unit, let change, let role, let digits):
            HeinzelCardNumber(value: value, unit: unit, change: change, role: role, digits: digits, style: style, place: place)
        case .icon(let name, let role): icon(name, role)
        case .gauge(let value, let low, let high, let form, let label):
            HeinzelCardGauge(share: value.map { min(1, max(0, ($0 - low) / (high - low))) }, value: value, high: high,
                             form: form, label: label, style: style, place: place)
        case .progress(let from, let until, let ring): progress(from, until, ring)
        case .chart(let chart): HeinzelCardChartView(chart: chart, style: style, place: place)
        case .days(let values, let columns, let rows):
            HeinzelCardDays(values: values, columns: columns, rows: rows, style: style, place: place)
        case .picture(let id, let fill, let words): HeinzelCardPicture(image: place.look.pictures[id], fill: fill, words: words, place: place)
        case .shape(let form): shape(form)
        case .wave(let level):
            HeinzelCardWave(level: level).fill(surface).accessibilityLabel(Text(level, format: .percent.precision(.fractionLength(0))))
        default: EmptyView()
        }
    }

    @ViewBuilder private func icon(_ name: String?, _ role: HeinzelCardRole) -> some View {
        Image(systemName: name ?? "circle.fill")
            .symbolRenderingMode(.monochrome)
            .font(name == nil ? .system(size: place.points(role) * 0.5) : place.font(role, weight: style.weight ?? .medium))
            .foregroundStyle(place.ink(style.color, dim: style.dim, large: true))
            .widgetAccentable()
            .accessibilityHidden(true)
    }

    @ViewBuilder private func progress(_ from: Date, _ until: Date, _ ring: Bool) -> some View {
        if place.look.still {
            let share = max(0, min(1, place.look.now.timeIntervalSince(from) / until.timeIntervalSince(from)))
            HeinzelCardGauge(share: share, value: share, high: 1, form: ring ? .ring : .bar, label: "", style: style, place: place)
        } else {
            HeinzelCardProgress(from: from, until: until, ring: ring, tint: place.fill(style.color), says: place.look.says)
        }
    }

    /// A shape is a surface behind words, not a sign, so it keeps its colour; without colours it is only a shade.
    private var surface: AnyShapeStyle {
        guard place.look.mode == .colour else { return AnyShapeStyle(.primary.opacity(0.18 * (1 - style.dim))) }
        let colour = Color(place.rgb(style.color ?? place.tint, usual: .accent))
        return AnyShapeStyle(colour.opacity(1 - style.dim))
    }

    @ViewBuilder private func shape(_ form: HeinzelCardNode.Shape) -> some View {
        Group {
            switch form {
            case .box: Rectangle().fill(surface)
            case .round: RoundedRectangle(cornerRadius: style.corner ?? 12, style: .continuous).fill(surface)
            case .circle: Circle().fill(surface)
            case .capsule: Capsule().fill(surface)
            }
        }
        .accessibilityHidden(true)
    }
}

/// Words are always plain: never Markdown, never a key of the app's own texts.
struct HeinzelCardWords: View {
    let words: String
    let role: HeinzelCardRole
    let lines: Int
    let mono: Bool
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    var body: some View {
        HeinzelCardMeaning(style: style, place: place, role: role) {
            Text(verbatim: words)
                .font(place.font(role, weight: style.weight, mono: mono))
                .lineLimit(lines)
                // The rows of a list keep one size of letters; elsewhere words get a little smaller before they end.
                .minimumScaleFactor(place.inList ? 1 : 0.85)
                .truncationMode(.tail)
                .foregroundStyle(place.ink(style.color, dim: style.dim, large: place.points(role) >= 24))
                .contentTransition(.opacity)
        }
    }
}

/// Puts a sign before what carries its meaning by colour, where there are no colours or the person asked for signs.
struct HeinzelCardMeaning<Content: View>: View {
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace
    let role: HeinzelCardRole
    @ViewBuilder let content: Content
    @Environment(\.accessibilityDifferentiateWithoutColor) private var signs

    var body: some View {
        if let meaning = place.meaning(style) {
            HStack(alignment: .firstTextBaseline, spacing: 3) {
                if place.look.mode != .colour || signs {
                    Image(systemName: meaning.symbol).font(place.font(role == .hero ? .title : .note, weight: .medium)).accessibilityHidden(true)
                }
                content
            }
            .accessibilityElement(children: .combine)
            .accessibilityHint(Text(verbatim: style.say == nil ? place.look.says(meaning.words) : ""))
        } else {
            content
        }
    }
}

struct HeinzelCardClock: View {
    let at: Date
    let shows: HeinzelCardNode.Clock
    let role: HeinzelCardRole
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    var body: some View {
        text
            .font(place.font(role, weight: style.weight))
            .monospacedDigit()
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .fixedSize(horizontal: false, vertical: true)
            .foregroundStyle(place.ink(style.color, dim: style.dim, large: place.points(role) >= 24))
    }

    private var text: Text {
        switch shows {
        case .timer:
            // Down to a time that comes and then still, up from one that is over.
            return at > place.look.now ? Text(timerInterval: place.look.now...at, countsDown: true) : Text(at, style: .timer)
        case .until, .since: return Text(at, style: .relative)
        case .time: return Text(at, format: .dateTime.hour().minute())
        case .date: return Text(at, format: .dateTime.weekday(.abbreviated).day().month(.abbreviated))
        }
    }
}

/// The first of its parts that fits the width, else the last. Each is one line and measured once; `ViewThatFits`
/// measures them for every room it is offered, and a few numbers in nested rows took more memory than a widget has.
struct HeinzelCardFirstFit: Layout {
    func makeCache(subviews: Subviews) -> [CGSize] { subviews.map { $0.sizeThatFits(.unspecified) } }

    func sizeThatFits(proposal: ProposedViewSize, subviews _: Subviews, cache: inout [CGSize]) -> CGSize {
        fitting(proposal.width, cache).map { cache[$0] } ?? .zero
    }

    func placeSubviews(in bounds: CGRect, proposal _: ProposedViewSize, subviews: Subviews, cache: inout [CGSize]) {
        let shown = fitting(bounds.width, cache)
        for index in subviews.indices {
            // The others are placed where no widget reaches.
            let at = index == shown ? bounds.origin : CGPoint(x: bounds.minX, y: bounds.maxY + 10_000)
            subviews[index].place(at: at, proposal: .unspecified)
        }
    }

    func explicitAlignment(of guide: VerticalAlignment, in bounds: CGRect, proposal _: ProposedViewSize, subviews: Subviews, cache: inout [CGSize]) -> CGFloat? {
        fitting(bounds.width, cache).map { bounds.minY + subviews[$0].dimensions(in: .unspecified)[guide] }
    }

    private func fitting(_ width: CGFloat?, _ sizes: [CGSize]) -> Int? {
        guard let width else { return sizes.indices.first }
        return sizes.firstIndex { $0.width <= width + 0.5 } ?? sizes.indices.last
    }
}

struct HeinzelCardNumber: View {
    let value: Double?
    let unit: String
    let change: HeinzelCardNode.Change?
    let role: HeinzelCardRole
    let digits: Int?
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    var body: some View {
        HeinzelCardMeaning(style: style, place: place, role: role) {
            // A cut number would be a wrong number: it gets smaller, then short ("12K"), never "12...".
            Group {
                if written.count < 4, unit.isEmpty, change == nil {
                    line(written, unit: false).fixedSize()
                } else {
                    HeinzelCardFirstFit {
                        line(written, unit: true)
                        line(written, unit: true, tight: 0.8)
                        line(Self.short(value, locale: place.look.says.locale), unit: false, tight: 0.7)
                    }
                }
            }
            .foregroundStyle(place.ink(style.color, dim: style.dim, large: place.points(role) >= 24))
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: spoken))
    }

    private var written: String { Self.written(value, digits: digits, locale: place.look.says.locale) }

    private func line(_ number: String, unit withUnit: Bool, tight: Double = 1) -> some View {
        var place = place
        place.scale *= tight
        return HStack(alignment: .firstTextBaseline, spacing: 3) {
            Text(verbatim: number)
                // Digits of one width stand under each other in rows; alone, a 1 would seem pushed to the right.
                .font(place.inList ? place.font(role, weight: style.weight).monospacedDigit() : place.font(role, weight: style.weight))
                .contentTransition(value.map { .numericText(value: $0) } ?? .opacity)
                .widgetAccentable()
            if withUnit, !unit.isEmpty {
                Text(verbatim: unit).font(place.font(role == .hero ? .body : .note, weight: style.weight ?? .medium))
            }
            if let change, value != nil {
                Image(systemName: Self.symbol(change)).font(place.font(role == .hero ? .body : .small, weight: .medium))
            }
        }
        .lineLimit(1)
        .fixedSize()
    }

    private var spoken: String {
        let says = place.look.says
        var words = [value == nil ? says("no value") : written, unit]
        if let change, value != nil { words.append(", " + says(change == .same ? "unchanged" : change.rawValue)) }
        return words.filter { !$0.isEmpty }.joined(separator: " ")
    }

    static func symbol(_ change: HeinzelCardNode.Change) -> String {
        switch change {
        case .up: return "arrow.up.right"
        case .down: return "arrow.down.right"
        case .same: return "equal"
        }
    }

    /// In the person's own way to write numbers; no value is a dash and never a zero.
    nonisolated static func written(_ value: Double?, digits: Int?, locale: Locale = .current) -> String {
        guard let value else { return "–" }
        let precision: NumberFormatStyleConfiguration.Precision = digits.map { .fractionLength($0) } ?? .fractionLength(0...2)
        return value.formatted(.number.precision(precision).locale(locale))
    }

    nonisolated static func short(_ value: Double?, locale: Locale = .current) -> String {
        guard let value else { return "–" }
        return value.formatted(.number.notation(.compactName).precision(.significantDigits(1...3)).locale(locale))
    }
}

struct HeinzelCardGauge: View {
    let share: Double?
    let value: Double?
    let high: Double
    let form: HeinzelCardNode.GaugeForm
    let label: String
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    var body: some View {
        Group {
            if form == .bar { bar } else { round(from: form == .ring ? 0 : 0.125, length: form == .ring ? 1 : 0.75) }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: label.isEmpty ? place.look.says("Gauge") : label))
        .accessibilityValue(Text(verbatim: spoken))
    }

    private var spoken: String {
        let says = place.look.says
        guard let value else { return says("no value") }
        let reach = says("%@ of %@", HeinzelCardNumber.written(value, digits: nil, locale: says.locale), HeinzelCardNumber.written(high, digits: nil, locale: says.locale))
        return place.meaning(style).map { reach + ", " + says($0.words) } ?? reach
    }

    private var track: Color { place.ink(nil).opacity(0.16) }

    private var bar: some View {
        VStack(alignment: .leading, spacing: 3) {
            if !label.isEmpty {
                Text(verbatim: label).font(place.font(.note, weight: style.weight)).foregroundStyle(place.ink(nil)).lineLimit(1).minimumScaleFactor(0.85)
            }
            GeometryReader { room in
                ZStack(alignment: .leading) {
                    Capsule().fill(track)
                    if let share, share > 0 {
                        Capsule().fill(place.fill(style.color)).frame(width: max(room.size.height, room.size.width * share)).widgetAccentable()
                    }
                }
            }
            .frame(height: place.look.size.onLockScreen ? 6 : 9)
        }
    }

    private func round(from start: Double, length: Double) -> some View {
        GeometryReader { room in
            let side = min(room.size.width, room.size.height), width = max(3, side * 0.11)
            let stroke = StrokeStyle(lineWidth: width, lineCap: .round)
            ZStack {
                Circle().trim(from: start, to: start + length).stroke(track, style: share == nil ? StrokeStyle(lineWidth: width, dash: [width * 0.6]) : stroke)
                if let share, share > 0 {
                    Circle().trim(from: start, to: start + length * share).stroke(place.fill(style.color), style: stroke).widgetAccentable()
                }
            }
            .rotationEffect(.degrees(form == .ring ? -90 : 90))
            .padding(width / 2)
            .overlay {
                if !label.isEmpty || share == nil {
                    Text(verbatim: share == nil && label.isEmpty ? "–" : label)
                        .font(.system(size: min(side * 0.32, place.points(.hero)), weight: .semibold, design: .rounded))
                        .foregroundStyle(place.ink(nil))
                        .lineLimit(1)
                        .minimumScaleFactor(0.4)
                        .frame(width: side * 0.66)
                }
            }
            .frame(width: side, height: side)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(minWidth: 24, idealWidth: 64, minHeight: 24, idealHeight: 64)
    }
}

/// Runs by itself, as the system's own progress does.
struct HeinzelCardProgress: View {
    let from: Date
    let until: Date
    let ring: Bool
    let tint: Color
    let says: HeinzelCardLanguage

    var body: some View {
        let progress = ProgressView(timerInterval: from...until, countsDown: false, label: { EmptyView() }, currentValueLabel: { EmptyView() })
            .tint(tint)
            .accessibilityLabel(Text(verbatim: says("Progress")))
        if ring { progress.progressViewStyle(.circular) } else { progress.progressViewStyle(.linear) }
    }
}

struct HeinzelCardPicture: View {
    let image: Image?
    let fill: Bool
    let words: String
    let place: HeinzelCardPlace

    var body: some View {
        Group {
            if let image {
                if fill {
                    // The picture never decides the room it gets; what is too much is cut at the edges.
                    Color.clear.overlay { kept(image).scaledToFill() }.clipped()
                } else {
                    kept(image).scaledToFit()
                }
            } else {
                ZStack {
                    Rectangle().fill(place.ink(nil).opacity(0.08))
                    Image(systemName: "photo").font(place.font(.title, weight: nil)).foregroundStyle(place.ink(.role(.quiet)))
                }
            }
        }
        .frame(minWidth: 0, idealWidth: 60, maxWidth: .infinity, minHeight: 0, idealHeight: 60, maxHeight: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: words.isEmpty ? place.look.says("Picture") : words))
        .accessibilityAddTraits(.isImage)
    }

    private func kept(_ image: Image) -> some View { image.resizable().widgetAccentedRenderingMode(.fullColor) }
}

/// A level with a wavy top, as water in a glass.
struct HeinzelCardWave: Shape {
    var level: Double

    var animatableData: Double {
        get { level }
        set { level = newValue }
    }

    func path(in rect: CGRect) -> Path {
        guard level > 0 else { return Path() }
        let height = min(6, rect.height * 0.05), top = rect.maxY - rect.height * level
        var path = Path()
        path.move(to: CGPoint(x: rect.minX, y: rect.maxY))
        for step in 0...40 {
            let share = Double(step) / 40
            path.addLine(to: CGPoint(x: rect.minX + rect.width * share, y: top + sin(share * .pi * 3) * height))
        }
        path.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        path.closeSubpath()
        return path
    }
}
