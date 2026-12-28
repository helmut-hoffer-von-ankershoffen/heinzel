import SwiftUI
import WidgetKit

/// Where the values of a chart lie, apart from the drawing so a test can hold it.
struct HeinzelCardScale: Equatable {
    let low: Double
    let high: Double

    /// Bars and areas stand on zero, so their length says how much; lines and dots may start higher.
    init(_ chart: HeinzelCardChart) {
        let values = chart.series.flatMap { $0.points.compactMap(\.value) } + [chart.goal].compactMap { $0 }
        var low = chart.low ?? values.min() ?? 0, high = chart.high ?? values.max() ?? 1
        if chart.low == nil, [.bars, .area].contains(chart.form) || low > 0 && low < (high - low) { low = min(0, low) }
        if chart.high == nil, [.bars, .area].contains(chart.form) { high = max(0, high) }
        if low >= high { (low, high) = chart.low == nil ? (high - 1, high) : (low, low + 1) }
        (self.low, self.high) = (low, high)
    }

    func share(_ value: Double) -> Double { min(1, max(0, (value - low) / (high - low))) }
}

struct HeinzelCardChartView: View {
    let chart: HeinzelCardChart
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    private var scale: HeinzelCardScale { HeinzelCardScale(chart) }
    private var count: Int { chart.series.map(\.points.count).max() ?? 0 }
    private var empty: Bool { chart.series.allSatisfy { $0.points.allSatisfy { $0.value == nil } } }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            if chart.series.count > 1 { names }
            HStack(alignment: .top, spacing: 4) {
                if chart.axes == .xy { heights }
                plot
            }
            if chart.axes != .none, count > 0 { labels.padding(.leading, chart.axes == .xy ? heightsWidth + 4 : 0) }
        }
        .frame(minHeight: 24, idealHeight: 36, maxHeight: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: Self.spoken(chart, place.look.says)))
    }

    static let usual: [HeinzelCardColour] = [
        ("#a64028", "#dc7453"), ("#2a78a8", "#4a9bd6"), ("#b07c10", "#c4922a"), ("#6a4fa3", "#a07fe0"), ("#1f9a5c", "#38ad7b"),
    ].map { .pair(light: HeinzelCardRGB(hex: $0.0) ?? .black, dark: HeinzelCardRGB(hex: $0.1) ?? .white) }

    private func colour(_ index: Int) -> Color {
        guard place.look.mode == .colour else { return .primary.opacity(max(0.4, 1 - Double(index) * 0.3)) }
        return place.fill(chart.series[index].color ?? style.color ?? (chart.series.count == 1 ? nil : Self.usual[index % Self.usual.count]))
    }

    private var plot: some View {
        GeometryReader { room in
            ZStack(alignment: .topLeading) {
                if empty {
                    Text(verbatim: place.look.says("No values yet")).font(place.font(.note, weight: nil)).foregroundStyle(place.ink(.role(.quiet)))
                        .frame(width: room.size.width, height: room.size.height)
                }
                if scale.low < 0, scale.high > 0 { across(0, room.size).stroke(place.ink(nil).opacity(0.3), lineWidth: 1) }
                ForEach(chart.series.indices, id: \.self) { index in series(index, room.size) }
                if !empty, count <= 40 { gaps(room.size).fill(place.ink(.role(.quiet)).opacity(0.6)) }
                if let goal = chart.goal {
                    across(goal, room.size).stroke(place.ink(.role(.quiet)), style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
                }
            }
        }
    }

    private func height(_ value: Double, _ size: CGSize) -> Double { size.height * (1 - scale.share(value)) }

    private func across(_ value: Double, _ size: CGSize) -> Path {
        Path { path in
            let y = min(size.height - 0.5, max(0.5, height(value, size)))
            path.move(to: CGPoint(x: 0, y: y))
            path.addLine(to: CGPoint(x: size.width, y: y))
        }
    }

    @ViewBuilder private func series(_ index: Int, _ size: CGSize) -> some View {
        let points = chart.series[index].points, colour = colour(index)
        switch chart.form {
        case .bars:
            // A marked bar stands out by its strength, so it does without colours too.
            bars(points, index, size) { chart.mark == nil || chart.mark == $0 }.fill(colour).widgetAccentable()
            if chart.mark != nil { bars(points, index, size) { chart.mark != $0 }.fill(colour.opacity(0.5)).widgetAccentable() }
        case .line, .area:
            if chart.form == .area { runs(points, size, closed: true).fill(colour.opacity(0.22)) }
            runs(points, size, closed: false).stroke(colour, style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round)).widgetAccentable()
            dots(points, size) { chart.mark == $0 || alone(points, $0) }.fill(colour).widgetAccentable()
        case .dots:
            dots(points, size) { chart.mark != $0 }.fill(colour.opacity(chart.mark == nil ? 1 : 0.55)).widgetAccentable()
            dots(points, size) { chart.mark == $0 }.fill(colour).widgetAccentable()
        }
    }

    private func bars(_ points: [HeinzelCardSeries.Point], _ index: Int, _ size: CGSize, _ shown: (Int) -> Bool) -> Path {
        let slot = size.width / Double(max(1, count)), inner = slot * (count > 40 ? 0.9 : 0.72)
        let width = max(0.5, inner / Double(chart.series.count)), base = height(max(scale.low, min(scale.high, 0)), size)
        return Path { path in
            for (place, point) in points.enumerated() where shown(place) {
                guard let value = point.value else { continue }
                let top = height(value, size), tall = max(abs(top - base), 1.5)
                let x = Double(place) * slot + (slot - inner) / 2 + Double(index) * width
                path.addRoundedRect(in: CGRect(x: x, y: value < 0 ? base : min(base - tall, top), width: width, height: tall),
                                    cornerSize: CGSize(width: min(3, width / 3), height: min(3, width / 3)))
            }
        }
    }

    /// A small mark on the ground where nothing was entered: no value is not a zero and not a mistake of the drawing.
    private func gaps(_ size: CGSize) -> Path {
        let wide = min(8, size.width / Double(max(1, count)) * 0.4)
        return Path { path in
            for index in 0..<count where chart.series.allSatisfy({ index >= $0.points.count || $0.points[index].value == nil }) {
                let middle = chart.form == .bars ? size.width * (Double(index) + 0.5) / Double(count) : x(index, size)
                path.addRoundedRect(in: CGRect(x: middle - wide / 2, y: size.height - 2, width: wide, height: 2), cornerSize: CGSize(width: 1, height: 1))
            }
        }
    }

    private func x(_ index: Int, _ size: CGSize) -> Double {
        // Above its label, as a bar would stand.
        chart.axes == .none ? (count < 2 ? size.width / 2 : 3 + (size.width - 6) * Double(index) / Double(count - 1))
            : size.width * (Double(index) + 0.5) / Double(max(1, count))
    }

    private func alone(_ points: [HeinzelCardSeries.Point], _ index: Int) -> Bool {
        points[index].value != nil && (index == 0 || points[index - 1].value == nil) && (index + 1 == points.count || points[index + 1].value == nil)
    }

    /// Lines between neighbours only: a gap stays a gap.
    private func runs(_ points: [HeinzelCardSeries.Point], _ size: CGSize, closed: Bool) -> Path {
        Path { path in
            var run: [CGPoint] = []
            let base = height(max(scale.low, min(scale.high, 0)), size)
            func end() {
                if run.count > 1 {
                    path.addLines(run)
                    if closed {
                        path.addLine(to: CGPoint(x: run.last!.x, y: base))
                        path.addLine(to: CGPoint(x: run.first!.x, y: base))
                        path.closeSubpath()
                    }
                }
                run = []
            }
            for (index, point) in points.enumerated() {
                if let value = point.value { run.append(CGPoint(x: x(index, size), y: height(value, size))) } else { end() }
            }
            end()
        }
    }

    private func dots(_ points: [HeinzelCardSeries.Point], _ size: CGSize, _ shown: (Int) -> Bool) -> Path {
        let radius = count > 40 ? 1.5 : 3.0
        return Path { path in
            for (index, point) in points.enumerated() where shown(index) {
                guard let value = point.value else { continue }
                path.addEllipse(in: CGRect(x: x(index, size) - radius, y: height(value, size) - radius, width: radius * 2, height: radius * 2))
            }
        }
    }

    // MARK: - Words around it

    private var small: Font { place.font(.small, weight: nil) }

    /// Every label when there is room, else only so many that none is cut.
    private var labels: some View {
        let words = chart.series.max { $0.points.count < $1.points.count }?.points.map(\.label) ?? []
        return ViewThatFits(in: .horizontal) {
            // More than a dozen never fit, and a long chart would build hundreds for nothing.
            ForEach([1, 2, 4].filter { words.count <= 12 * $0 }, id: \.self) { row(words, every: $0) }
            HStack {
                Text(verbatim: words.first ?? "")
                Spacer(minLength: 4)
                Text(verbatim: words.count > 1 ? words.last ?? "" : "")
            }
        }
        .font(small)
        .foregroundStyle(place.ink(.role(.quiet)))
        .lineLimit(1)
    }

    private func row(_ words: [String], every: Int) -> some View {
        HeinzelCardLabels(every: every, count: words.count) {
            ForEach(words.indices.filter { $0 % every == 0 }, id: \.self) { Text(verbatim: words[$0]).fixedSize() }
        }
    }

    private var heightsWidth: Double { place.points(.small) * 2.4 }

    private var heights: some View {
        VStack(alignment: .trailing) {
            Text(verbatim: HeinzelCardNumber.short(scale.high, locale: place.look.says.locale))
            Spacer(minLength: 0)
            Text(verbatim: HeinzelCardNumber.short(scale.low, locale: place.look.says.locale))
        }
        .font(small)
        .minimumScaleFactor(0.6)
        .foregroundStyle(place.ink(.role(.quiet)))
        .lineLimit(1)
        .frame(width: heightsWidth, alignment: .trailing)
    }

    private var names: some View {
        HStack(spacing: 8) {
            ForEach(chart.series.indices.prefix(4), id: \.self) { index in
                HStack(spacing: 3) {
                    Circle().fill(colour(index)).frame(width: 6, height: 6)
                    Text(verbatim: chart.series[index].name).lineLimit(1).minimumScaleFactor(0.85)
                }
            }
        }
        .font(small)
        .foregroundStyle(place.ink(nil))
    }

    /// What VoiceOver says: each value of a short chart, else its span and its last value.
    nonisolated static func spoken(_ chart: HeinzelCardChart, _ says: HeinzelCardLanguage) -> String {
        chart.series.map { series in
            let known = series.points.filter { $0.value != nil }
            let name = series.name.isEmpty ? says("Chart") : series.name
            func said(_ value: Double?) -> String { HeinzelCardNumber.written(value, digits: nil, locale: says.locale) }
            guard let last = known.last else { return name + ": " + says("no values") }
            if series.points.count <= 10 {
                return name + ": " + series.points.map { $0.label + " " + ($0.value == nil ? says("no value") : said($0.value)) }.joined(separator: ", ")
            }
            let values = known.compactMap(\.value)
            return name + ": " + says("%@ values from %@ to %@, last %@", "\(known.count)", said(values.min()), said(values.max()), last.label + " " + said(last.value))
        }.joined(separator: ". ")
    }
}

/// Puts each label under the middle of its place; asks for so much width that none touches the next.
struct HeinzelCardLabels: Layout {
    let every: Int
    let count: Int

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache _: inout ()) -> CGSize {
        let sizes = subviews.map { $0.sizeThatFits(.unspecified) }
        let need = (sizes.map(\.width).max() ?? 0) + 4
        let least = need * Double(count) / Double(every)
        return CGSize(width: max(least, proposal.width ?? least), height: sizes.map(\.height).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal _: ProposedViewSize, subviews: Subviews, cache _: inout ()) {
        for (index, label) in subviews.enumerated() {
            let size = label.sizeThatFits(.unspecified)
            let middle = bounds.width * (Double(index * every) + 0.5) / Double(max(1, count))
            let x = min(bounds.width - size.width, max(0, middle - size.width / 2))
            label.place(at: CGPoint(x: bounds.minX + x, y: bounds.minY), proposal: .unspecified)
        }
    }
}

/// Small squares, one for each day, from faint to full; no value is an empty one.
struct HeinzelCardDays: View {
    let values: [Double?]
    let columns: Int?
    let rows: Int?
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace

    var body: some View {
        GeometryReader { room in
            let grid = Self.grid(values.count, columns: columns, rows: rows)
            let slot = min(room.size.width / Double(grid.columns), room.size.height / Double(grid.rows)), side = slot * 0.82
            ZStack(alignment: .topLeading) {
                ForEach(0..<6, id: \.self) { step in
                    squares(step, grid, slot: slot, side: side)
                        .fill(step == 0 ? place.ink(nil).opacity(0.1) : place.fill(style.color, usual: .good).opacity(Self.strength[step]))
                }
            }
            .widgetAccentable()
        }
        .frame(minHeight: 20, idealHeight: 60)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: place.look.says("%@ of %@ days", "\(values.count { ($0 ?? 0) > 0 })", "\(values.count { $0 != nil })")))
    }

    private static let strength = [0.0, 0.18, 0.4, 0.6, 0.8, 1]

    /// 0 for no value, 1 for a day with nothing, 2 to 5 for the four strengths.
    static func step(_ value: Double?) -> Int {
        guard let value else { return 0 }
        return value <= 0 ? 1 : min(5, 2 + Int(value * 4))
    }

    static func grid(_ count: Int, columns: Int?, rows: Int?) -> (columns: Int, rows: Int) {
        let count = max(1, count)
        if let rows { return ((count + rows - 1) / rows, rows) }
        let columns = columns ?? 7
        return (columns, (count + columns - 1) / columns)
    }

    private func squares(_ step: Int, _ grid: (columns: Int, rows: Int), slot: Double, side: Double) -> Path {
        Path { path in
            for (index, value) in values.enumerated() where Self.step(value) == step {
                // With `rows` the days run down first, as in a year of weeks.
                let column = rows == nil ? index % grid.columns : index / grid.rows
                let row = rows == nil ? index / grid.columns : index % grid.rows
                path.addRoundedRect(in: CGRect(x: Double(column) * slot, y: Double(row) * slot, width: side, height: side),
                                    cornerSize: CGSize(width: side * 0.22, height: side * 0.22))
            }
        }
    }
}
