import SwiftUI

/// The room the system leaves around a widget.
struct CardMargins {
    let top, leading, bottom, trailing: CGFloat
}

/// Everything outside the card that changes how it is drawn. Given by hand, so a small test program draws the same
/// views as the widget does.
struct HeinzelCardLook {
    /// The Home Screen in full colour, tinted or clear, and the Lock Screen.
    enum Mode { case colour, tinted, vibrant }

    var size = HeinzelCardSize.small
    var mode = Mode.colour
    var dark = false
    /// Private parts are left out: the Lock Screen, a dimmed screen and every place where others can read along.
    var hidesPrivate = false
    /// The time this entry stands for.
    var now = Date.now
    /// The card's own language, for the app's few words on it.
    var says = HeinzelCardLanguage.en
    /// The person's letter size, 1 is the usual one.
    var letters = 1.0
    var pictures: [String: Image] = [:]
    /// For a picture of the widget: what the system moves by itself is drawn as it stands at `now`.
    var still = false
    /// The room between a card and the widget's edges.
    var margins = CardMargins(top: 16, leading: 16, bottom: 16, trailing: 16)
    /// Makes a part a real button or a real link; without it the part is only drawn.
    var press: ((HeinzelCardButton, AnyView) -> AnyView)?
    var link: ((HeinzelCardTarget, AnyView) -> AnyView)?

    /// The size of the letters of a role, in points at the usual letter size. hz reckons with the same numbers.
    static func points(_ role: HeinzelCardRole, in size: HeinzelCardSize) -> Double {
        switch (role, size.onLockScreen) {
        case (.hero, false): return 40
        case (.title, false): return 20
        case (.body, false): return 15
        case (.note, false): return 13
        case (.small, false): return 11
        case (.hero, true): return 26
        case (.title, true): return 16
        case (.body, true): return 13
        case (.note, true), (.small, true): return 12
        }
    }
}

/// What a part knows of the place it stands in.
struct HeinzelCardPlace {
    var look: HeinzelCardLook
    /// The colours that may lie behind it, the one directly behind last.
    var grounds: [HeinzelCardRGB]
    var tint: HeinzelCardColour?
    var axis = Axis.vertical
    /// Letters and gaps are drawn at this share when the whole face would not fit otherwise.
    var scale = 1.0
    /// Inside a button or a link nothing else can be tapped.
    var tappable = true
    /// Inside a row of a list.
    var inList = false
    /// Nothing of the card stands below this part, so a list may count its rest in the app's own line, so far below.
    var foot: Double?
    /// The whole face, not a part in it.
    var whole = false

    /// The colour a part asks for. "accent" is the card's own accent, and ink on a ground of the other kind is the
    /// other ink, not a grey in between.
    func rgb(_ colour: HeinzelCardColour?, usual: HeinzelCardColour.Role) -> HeinzelCardRGB {
        let asked = colour ?? .role(usual), chosen = asked == .role(.accent) ? tint ?? asked : asked
        let rgb = chosen.rgb(dark: look.dark)
        guard chosen == .role(.ink), let behind = grounds.last else { return rgb }
        let other = chosen.rgb(dark: !look.dark)
        return other.contrast(to: behind) > rgb.contrast(to: behind) ? other : rgb
    }

    /// A colour as it is drawn for words or thin lines: readable on what lies behind.
    func ink(_ colour: HeinzelCardColour?, dim: Double = 0, large: Bool = false) -> Color {
        guard look.mode == .colour else { return .primary.opacity(faint(colour) ? 0.75 : 1) }
        var rgb = rgb(colour, usual: .ink)
        if dim > 0, let behind = grounds.last { rgb = rgb.mixed(with: behind, dim) }
        return Color(rgb.readable(on: grounds, ratio: large ? 3 : 4.5))
    }

    /// A colour as it is drawn for a surface: a bar, a shape.
    func fill(_ colour: HeinzelCardColour?, usual: HeinzelCardColour.Role = .accent) -> Color {
        guard look.mode == .colour else { return .primary }
        return Color(surface(colour, usual: usual))
    }

    func surface(_ colour: HeinzelCardColour?, usual: HeinzelCardColour.Role = .accent) -> HeinzelCardRGB {
        rgb(colour ?? tint, usual: usual).readable(on: grounds, ratio: 3)
    }

    private func faint(_ colour: HeinzelCardColour?) -> Bool { colour == .role(.quiet) }

    func font(_ role: HeinzelCardRole, weight: HeinzelCardWeight?, mono: Bool = false) -> Font {
        let usual: Font.Weight = role == .hero || role == .title ? .semibold : .regular
        let chosen: Font.Weight = switch weight {
        case .regular: .regular
        case .medium: .medium
        case .bold: .bold
        case nil: usual
        }
        return .system(size: points(role), weight: chosen, design: mono ? .monospaced : (role == .hero ? .rounded : .default))
    }

    func points(_ role: HeinzelCardRole) -> Double { HeinzelCardLook.points(role, in: look.size) * look.letters * scale }

    func gap(_ gap: Double) -> Double { gap * (scale < 1 ? scale * scale : 1) }

    /// Colours are gone in a tinted or clear Home Screen and on the Lock Screen, so a meaning gets a sign.
    func meaning(_ style: HeinzelCardStyle) -> (symbol: String, words: String)? {
        guard case .role(let role)? = style.color else { return nil }
        return role.meaning
    }
}

extension Color {
    init(_ rgb: HeinzelCardRGB) { self.init(.sRGB, red: rgb.red, green: rgb.green, blue: rgb.blue, opacity: 1) }
}

/// One face of a card. The app's own line below ("from NAME", the age) is not part of it: see `HeinzelCardPage`.
struct HeinzelCardFaceView: View {
    let face: HeinzelCardFace
    let look: HeinzelCardLook
    var foot: Double?

    /// The face as designed; if that is too tall, smaller letters and gaps before anything is cut. Each of these is
    /// built, so a face of many parts gets fewer of them.
    private var scales: [Double] {
        let parts = face.root.all
        switch parts.count {
        case ...20: return [1, 0.9, 0.78]
        case ...45: return [1, 0.8]
        // A list makes room by itself, by showing fewer rows.
        default: return [parts.contains { if case .list = $0.kind { return true } else { return false } } ? 1 : 0.84]
        }
    }

    var body: some View {
        ViewThatFits(in: .vertical) {
            ForEach(scales, id: \.self) { root($0) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: alignment)
        .clipShape(HeinzelCardEdge(corner: 0, foot: foot))
    }

    private var alignment: Alignment {
        if look.size == .circular { return .center }
        switch face.root.kind {
        case .column(_, _, let align): return Alignment(horizontal: align.horizontal, vertical: .top)
        case .layers(_, let align): return align.both
        case .row, .grid, .list: return .leading
        default: return .center
        }
    }

    private func root(_ scale: Double) -> some View {
        let grounds = Self.grounds(face, look: look)
        return HeinzelCardPart(node: face.root, place: HeinzelCardPlace(look: look, grounds: grounds, tint: Self.tint(face), scale: scale,
                                                                        foot: foot, whole: !look.size.onLockScreen))
    }

    /// On a ground of its own, hz's usual accent would be a stranger: without an accent of the card it is the ink.
    static func tint(_ face: HeinzelCardFace) -> HeinzelCardColour? {
        if let tint = face.tint { return tint }
        switch face.ground {
        case nil, .plain(.role): return nil
        default: return .role(.ink)
        }
    }

    /// A wave behind everything else is the widget's ground: it runs to the edges and behind the app's own line.
    static func wave(_ face: HeinzelCardFace) -> HeinzelCardNode? {
        guard case .layers(let parts, _) = face.root.kind, let first = parts.first, case .wave = first.kind,
              face.root.style.ground == nil, first.style.wide == nil, first.style.tall == nil else { return nil }
        return first
    }

    /// Whether the last thing in the face is a list that may use the app's own line for its rest.
    static func endsInList(_ node: HeinzelCardNode) -> Bool {
        guard node.style.pad == nil, node.style.ground == nil, node.style.wide == nil, node.style.tall == nil, !node.style.isPrivate else { return false }
        switch node.kind {
        case .list: return true
        case .column(let parts, _, _): return parts.last.map(endsInList) ?? false
        default: return false
        }
    }

    static func grounds(_ face: HeinzelCardFace, look: HeinzelCardLook) -> [HeinzelCardRGB] {
        (face.ground ?? .plain(.role(.ground))).colours(dark: look.dark)
    }

    /// The whole widget's ground, up to its edges.
    static func ground(_ face: HeinzelCardFace?, look: HeinzelCardLook) -> AnyShapeStyle {
        HeinzelCardGroundStyle.style(face?.ground ?? .plain(.role(.ground)), look: look)
    }
}

enum HeinzelCardGroundStyle {
    static func style(_ ground: HeinzelCardGround, look: HeinzelCardLook) -> AnyShapeStyle {
        let colours = ground.colours(dark: look.dark).map { Color($0) }
        guard case .blend(_, _, let angle) = ground, colours.count == 2 else { return AnyShapeStyle(colours[0]) }
        let turn = angle * .pi / 180, across = sin(turn) / 2, down = -cos(turn) / 2
        return AnyShapeStyle(LinearGradient(colors: colours, startPoint: UnitPoint(x: 0.5 - across, y: 0.5 - down),
                                            endPoint: UnitPoint(x: 0.5 + across, y: 0.5 + down)))
    }
}

extension HeinzelCardAlign {
    var horizontal: HorizontalAlignment {
        switch self {
        case .start, .topStart, .bottomStart: return .leading
        case .end, .topEnd, .bottomEnd: return .trailing
        case .center, .top, .bottom: return .center
        }
    }

    /// Across a row, `start` is its top.
    var vertical: VerticalAlignment {
        switch self {
        case .start, .top, .topStart, .topEnd: return .top
        case .end, .bottom, .bottomStart, .bottomEnd: return .bottom
        case .center: return .center
        }
    }

    /// Over each other, `start` and `end` are the sides.
    var both: Alignment {
        switch self {
        case .start: return .leading
        case .end: return .trailing
        default: return Alignment(horizontal: horizontal, vertical: vertical)
        }
    }
}

/// One part with what every part may have: size, ground, corners, words for VoiceOver, private.
struct HeinzelCardPart: View {
    let node: HeinzelCardNode
    let place: HeinzelCardPlace

    private var style: HeinzelCardStyle { node.style }
    private var hidden: Bool { node.kind == .hidden || (style.isPrivate && place.look.hidesPrivate) }

    var body: some View {
        if hidden {
            HeinzelCardHidden(place: place).modifier(HeinzelCardBox(style: style, place: place))
        } else if let say = style.say, !isTap {
            drawn.accessibilityElement(children: .ignore).accessibilityLabel(Text(verbatim: say))
        } else {
            drawn
        }
    }

    private var isTap: Bool {
        switch node.kind {
        case .button, .link: return true
        default: return false
        }
    }

    @ViewBuilder private var drawn: some View {
        let framed = HeinzelCardKind(node: node, place: inner)
            .modifier(HeinzelCardBox(style: style, place: place, alignment: alignment, corner: corner))
        if style.isPrivate { framed.privacySensitive() } else { framed }
    }

    private var corner: Double {
        if case .picture = node.kind, !place.look.size.onLockScreen { return 12 }
        return 0
    }

    /// Words begin at the left of their room, a picture or a sign stands in its middle.
    private var alignment: Alignment {
        switch node.kind {
        case .text, .number, .clock, .row, .list, .grid, .unknown: return .leading
        case .column(_, _, let align): return Alignment(horizontal: align.horizontal, vertical: .top)
        default: return .center
        }
    }

    private var inner: HeinzelCardPlace {
        var inner = place
        if let ground = style.ground { inner.grounds = ground.colours(dark: place.look.dark) }
        return inner
    }
}

/// Instead of a private part: that something stands here, and nothing of it.
struct HeinzelCardHidden: View {
    let place: HeinzelCardPlace

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: "lock.fill")
            Text(verbatim: place.look.says("Private"))
        }
        .font(place.font(.note, weight: .medium))
        .foregroundStyle(place.ink(.role(.quiet)))
        .lineLimit(1)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: place.look.says("Private. Open Heinzel to see it.")))
    }
}

struct HeinzelCardBox: ViewModifier {
    let style: HeinzelCardStyle
    let place: HeinzelCardPlace
    /// Where the part stands in a room larger than itself.
    var alignment = Alignment.center
    /// The corners when hz says nothing about them.
    var corner = 0.0

    /// Most parts ask for nothing of this, and each frame around a part costs memory a widget has little of.
    private var plain: Bool {
        style.pad == nil && style.wide == nil && style.tall == nil && !style.grow && style.ground == nil && (style.corner ?? corner) == 0
    }

    func body(content: Content) -> some View {
        if plain { content } else { boxed(content) }
    }

    private func boxed(_ content: Content) -> some View {
        content
            .padding(place.gap(style.pad ?? 0))
            .frame(width: style.wide.map { $0 * place.scale }, height: style.tall.map { $0 * place.scale }, alignment: alignment)
            .frame(maxWidth: grows ? .infinity : nil, maxHeight: grows && place.axis == .vertical ? .infinity : nil,
                   alignment: Alignment(horizontal: alignment.horizontal, vertical: .top))
            .background { ground }
            .clipShape(HeinzelCardEdge(corner: style.corner ?? corner, foot: place.foot))
    }

    private var grows: Bool { style.grow && style.wide == nil && style.tall == nil }

    @ViewBuilder private var ground: some View {
        // Without colours, a part on the widget's own ground stands on nothing: a surface would be a box.
        if let ground = style.ground, place.look.mode == .colour || ground != .plain(.role(.ground)) {
            if place.look.mode == .colour {
                Rectangle().fill(HeinzelCardGroundStyle.style(ground, look: place.look))
            } else {
                // Without colours a full surface would swallow the words on it.
                Rectangle().fill(.primary.opacity(0.12))
            }
        }
    }
}

/// Where a part ends; with a foot, the line below it still belongs to it.
struct HeinzelCardEdge: Shape {
    let corner: Double
    let foot: Double?

    func path(in room: CGRect) -> Path {
        var room = room
        if let foot { room.size.height += foot + 16 }
        return Path(roundedRect: room, cornerRadius: corner, style: .continuous)
    }
}

/// The parts that hold parts.
struct HeinzelCardKind: View {
    let node: HeinzelCardNode
    let place: HeinzelCardPlace

    var body: some View {
        switch node.kind {
        case .column(let parts, let gap, let align):
            VStack(alignment: align.horizontal, spacing: place.gap(gap)) { each(parts, along: .vertical) }
        case .row(let parts, let gap, let align):
            HStack(alignment: align.vertical, spacing: place.gap(gap)) { each(parts, along: .horizontal) }
        case .layers(let parts, let align): layers(parts, align)
        case .grid(let parts, let columns, let gap): grid(parts, columns: columns, gap: place.gap(gap))
        case .space(let size):
            if let size {
                Color.clear.frame(width: place.axis == .horizontal ? size : 0, height: place.axis == .vertical ? size : 0)
            } else {
                Spacer(minLength: 0)
            }
        case .rule:
            Rectangle().fill(place.ink(node.style.color).opacity(0.25))
                .frame(width: place.axis == .horizontal ? 1 : nil, height: place.axis == .vertical ? 1 : nil)
                .accessibilityHidden(true)
        case .list(let rows, let more): HeinzelCardRows(rows: rows, more: more, place: place)
        case .button(let button): self.button(button)
        case .link(let to, let parts): link(to, parts)
        case .hidden: HeinzelCardHidden(place: place)
        case .unknown(let other):
            if let other { HeinzelCardWords(words: other, role: .body, lines: 2, mono: false, style: node.style, place: place) }
        default: HeinzelCardLeaf(node: node, place: place)
        }
    }

    private func each(_ parts: [HeinzelCardNode], along axis: Axis) -> some View {
        var inner = place
        inner.axis = axis
        return ForEach(parts.indices, id: \.self) { index in
            HeinzelCardPart(node: parts[index], place: at(index == parts.count - 1 && axis == .vertical ? place.foot : nil, inner))
                // Words come first: a spring takes only what they leave.
                .layoutPriority(parts[index].kind == .space(nil) ? -1 : 0)
        }
    }

    private func at(_ foot: Double?, _ place: HeinzelCardPlace) -> HeinzelCardPlace {
        var place = place
        (place.foot, place.whole) = (foot, false)
        return place
    }

    /// Words over a picture stand on a dark band, since nobody knows the picture's colours; words over a shape are
    /// readable on the shape and on what lies beside it.
    private func layers(_ parts: [HeinzelCardNode], _ align: HeinzelCardAlign) -> some View {
        var places: [(place: HeinzelCardPlace, band: Bool)] = []
        var below = at(nil, place)
        var picture = false
        for part in parts {
            let band = picture && part.hasWords && part.style.ground == nil && part.pictures.isEmpty
            var here = below
            if band { (here.grounds, here.look.dark) = ([HeinzelCardRGB(0.38, 0.38, 0.38)], true) }
            places.append((here, band))
            switch part.kind {
            case .picture: picture = true
            case .shape, .wave:
                below.grounds.append(place.rgb(part.style.color ?? place.tint, usual: .accent))
            default: break
            }
        }
        return ZStack(alignment: align.both) {
            ForEach(parts.indices, id: \.self) { index in
                let part = HeinzelCardPart(node: parts[index], place: places[index].place)
                if index == 0, place.whole, case .wave = parts[index].kind, parts[index].style.wide == nil, parts[index].style.tall == nil {
                    Color.clear  // drawn by the page, up to the widget's edges
                } else if places[index].band {
                    part.padding(.horizontal, 8).padding(.vertical, 4)
                        .background(.black.opacity(0.62), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .environment(\.colorScheme, .dark)
                        .padding(6)
                } else {
                    part
                }
            }
        }
    }

    private func grid(_ parts: [HeinzelCardNode], columns: Int, gap: Double) -> some View {
        var inner = at(nil, place)
        inner.axis = .horizontal
        return VStack(alignment: .leading, spacing: gap) {
            ForEach(Array(stride(from: 0, to: parts.count, by: columns)), id: \.self) { first in
                HStack(alignment: .top, spacing: gap) {
                    ForEach(first..<(first + columns), id: \.self) { index in
                        if index < parts.count {
                            HeinzelCardPart(node: parts[index], place: inner).frame(maxWidth: .infinity, alignment: .leading)
                        } else {
                            Color.clear.frame(maxWidth: .infinity, maxHeight: 0)
                        }
                    }
                }
            }
        }
    }

    private func held(_ parts: [HeinzelCardNode], in place: HeinzelCardPlace) -> some View {
        var inner = at(nil, place)
        (inner.axis, inner.tappable) = (.horizontal, false)
        return HStack(spacing: place.gap(6)) {
            ForEach(parts.indices, id: \.self) { HeinzelCardPart(node: parts[$0], place: inner) }
        }
    }

    @ViewBuilder private func button(_ button: HeinzelCardButton) -> some View {
        if place.tappable, let press = place.look.press, place.look.size != .inline {
            let label = AnyView(buttonFace(button).contentShape(Rectangle()))
            if let say = node.style.say {
                press(button, label).buttonStyle(.plain).accessibilityLabel(Text(verbatim: say))
            } else {
                press(button, label).buttonStyle(.plain)
            }
        } else {
            buttonFace(button)
        }
    }

    /// A button looks like one even when hz gave it no ground.
    @ViewBuilder private func buttonFace(_ button: HeinzelCardButton) -> some View {
        if node.style.ground != nil {
            held(button.parts, in: place).frame(minWidth: 36, minHeight: 32)
        } else {
            let accent = place.surface(nil)
            held(button.parts, in: on(accent))
                .padding(.horizontal, 10)
                .frame(minWidth: 40, minHeight: 32)
                .background(place.look.mode == .colour ? AnyShapeStyle(Color(accent)) : AnyShapeStyle(.primary.opacity(0.16)), in: Capsule())
        }
    }

    /// On a surface of the accent, the accent itself could not be seen.
    private func on(_ ground: HeinzelCardRGB) -> HeinzelCardPlace {
        var inner = place
        (inner.grounds, inner.tint) = ([ground], .role(.ink))
        return inner
    }

    @ViewBuilder private func link(_ to: HeinzelCardTarget, _ parts: [HeinzelCardNode]) -> some View {
        if place.tappable, place.look.size.takesLinks, let link = place.look.link {
            let label = AnyView(held(parts, in: place).contentShape(Rectangle()))
            if let say = node.style.say { link(to, label).accessibilityLabel(Text(verbatim: say)) } else { link(to, label) }
        } else {
            held(parts, in: place)
        }
    }
}

/// Shows as many rows as fit and counts the rest; never half a row.
struct HeinzelCardRows: View {
    let rows: [HeinzelCardNode]
    let more: Int
    let place: HeinzelCardPlace

    private var most: Int {
        switch place.look.size {
        case .small, .medium: return 7
        case .large, .extraLarge: return 16
        case .rectangular: return 3
        case .circular, .inline: return 1
        }
    }

    var body: some View {
        let shown = min(rows.count, most)
        HeinzelCardRowsLayout(gap: place.gap(6), foot: place.foot) {
            ForEach(0..<shown, id: \.self) { index in
                HeinzelCardPart(node: rows[index], place: inner)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .layoutValue(key: HeinzelCardRowsLayout.Piece.self, value: .row)
            }
            // Every count that may be needed stands ready, and the layout takes the one that is true.
            ForEach(0...shown, id: \.self) { count in
                if rest(count) > 0 {
                    HeinzelCardMore(count: rest(count), form: count == 0 ? .all : .below, place: place)
                        // VoiceOver hears every row, so for it only what is not among them is "more".
                        .accessibilityHidden(count < shown)
                        .layoutValue(key: HeinzelCardRowsLayout.Piece.self, value: .below(count))
                    if count > 0, place.foot != nil {
                        HeinzelCardMore(count: rest(count), form: .foot, place: place)
                            .accessibilityHidden(true)
                            .layoutValue(key: HeinzelCardRowsLayout.Piece.self, value: .foot(count))
                    }
                }
            }
        }
        // For the face around it a list needs little room: it shows fewer rows before the letters get smaller.
        .frame(minHeight: 0, idealHeight: min(48, Double(max(1, shown)) * 20), maxHeight: .infinity, alignment: .top)
        .clipShape(HeinzelCardEdge(corner: 0, foot: place.foot))
    }

    private var inner: HeinzelCardPlace {
        var inner = place
        (inner.inList, inner.foot, inner.whole) = (true, nil, false)
        return inner
    }

    private func rest(_ count: Int) -> Int { rows.count - count + more }
}

/// Builds each row once and leaves out those that do not fit. Trying whole lists one after the other instead
/// would build a list in a list so often that the widget runs out of memory.
struct HeinzelCardRowsLayout: Layout {
    struct Piece: LayoutValueKey {
        enum Value: Equatable { case row, below(Int), foot(Int) }
        static let defaultValue = Value.row
    }

    struct Heights { var width = -1.0, rows: [Double] = [] }

    /// What is shown: so many rows, and how many more there are, below them or in the app's own line.
    private struct Choice { var rows: Int, more: Int?, foot: Bool, height: Double }

    let gap: Double
    let foot: Double?

    func makeCache(subviews _: Subviews) -> Heights { Heights() }

    func updateCache(_ cache: inout Heights, subviews _: Subviews) { cache = Heights() }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Heights) -> CGSize {
        let width = proposal.width.flatMap { $0.isFinite ? $0 : nil } ?? 200, room = proposal.height ?? .infinity
        let choice = choice(width, room, subviews, &cache)
        return CGSize(width: width, height: choice.foot && room.isFinite ? room : choice.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout Heights) {
        let choice = choice(bounds.width, max(bounds.height, proposal.height ?? 0), subviews, &cache)
        var top = bounds.minY, row = 0
        for (index, view) in subviews.enumerated() {
            if view[Piece.self] == .row, row < choice.rows {
                view.place(at: CGPoint(x: bounds.minX, y: top), proposal: ProposedViewSize(width: bounds.width, height: cache.rows[row]))
                top += cache.rows[row] + gap
                row += 1
            } else if index == choice.more {
                let at = choice.foot ? CGPoint(x: bounds.maxX - view.sizeThatFits(.unspecified).width, y: bounds.maxY + (foot ?? 0))
                    : CGPoint(x: bounds.minX, y: top)
                view.place(at: at, proposal: .unspecified)
            } else {
                view.place(at: CGPoint(x: bounds.minX, y: bounds.maxY + 10_000), proposal: ProposedViewSize(width: bounds.width, height: nil))
            }
        }
    }

    private func choice(_ width: Double, _ room: Double, _ subviews: Subviews, _ cache: inout Heights) -> Choice {
        let rows = subviews.filter { $0[Piece.self] == .row }
        if cache.width != width || cache.rows.count != rows.count {
            cache = Heights(width: width, rows: rows.map { $0.sizeThatFits(ProposedViewSize(width: width, height: nil)).height })
        }
        func find(_ piece: Piece.Value) -> Int? { subviews.firstIndex { $0[Piece.self] == piece } }
        for count in stride(from: rows.count, through: 1, by: -1) {
            let height = cache.rows[..<count].reduce(0, +) + gap * Double(count - 1)
            guard height <= room + 0.5 else { continue }
            guard let below = find(.below(count)) else { return Choice(rows: count, more: nil, foot: false, height: height) }
            let all = height + gap + subviews[below].sizeThatFits(.unspecified).height
            if all <= room + 0.5 { return Choice(rows: count, more: below, foot: false, height: all) }
            // Rather one row more and the count in the app's own line than a line only for the count.
            if let foot = find(.foot(count)) { return Choice(rows: count, more: foot, foot: true, height: height) }
        }
        let none = find(.below(0))
        return Choice(rows: 0, more: none, foot: false, height: none.map { subviews[$0].sizeThatFits(.unspecified).height } ?? 0)
    }
}

struct HeinzelCardMore: View {
    /// Below the rows, in the app's own line, or alone when none of them fits.
    enum Form { case below, foot, all }

    let count: Int
    let form: Form
    let place: HeinzelCardPlace

    var body: some View {
        Text(verbatim: place.look.says(form == .all ? "%@ in all" : "and %@ more", "\(count)"))
            .font(form == .foot ? .system(size: HeinzelCardFooter.letters(place.look.size)) : place.font(.note, weight: nil))
            .foregroundStyle(place.ink(.role(.quiet)))
            .lineLimit(1)
    }
}
