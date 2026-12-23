import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif

enum InformationControl: Hashable { case version, back }

extension EnvironmentValues {
    @Entry var workspaceInformationVisible: Bool = false
}

/// What Copy all puts on the pasteboard: the details report it, the surface's title line offers it.
struct InformationCopyText: PreferenceKey {
    static let defaultValue: String? = nil
    static func reduce(value: inout String?, nextValue: () -> String?) { value = value ?? nextValue() }
}

/// Keep the heading visible when the directory outgrows the space between the brand and device checks.
/// Space above the start screen's logo and title, below the safe area (status bar, notch, window title bar).
enum WorkspaceStartMetrics {
    /// A phone in portrait gets 24 points, an iPad 48; a short window (phone landscape, the Mac) keeps the old 8.
    /// `controls`: how far an iPad window's own buttons reach down over the logo's corner.
    static func brandTop(regularWidth: Bool, compactHeight: Bool, controls: CGFloat = 0) -> CGFloat {
        let usual: CGFloat = compactHeight ? 8 : regularWidth ? 48 : 24
        return controls > 0 ? max(usual, controls + 8) : usual
    }

    /// Large text, or a phone on its side: pinned, the logo and the checks would leave the list no height at all.
    static func flows(accessibilitySize: Bool, compactHeight: Bool) -> Bool { accessibilitySize || compactHeight }
}

extension EnvironmentValues {
    /// How far an iPad window's close, minimise and full-screen buttons reach into the content; 0 without them.
    @Entry var windowControlsHeight: CGFloat = 0
}

struct WorkspaceStartLayout<Brand: View, Heading: View, Rows: View, Footer: View>: View {
    @ViewBuilder var brand: () -> Brand
    @ViewBuilder var heading: () -> Heading
    @ViewBuilder var rows: () -> Rows
    @ViewBuilder var footer: () -> Footer
    @State private var contentHeight: CGFloat?
    #if os(iOS)
    @Environment(\.horizontalSizeClass) private var widthClass
    @Environment(\.verticalSizeClass) private var heightClass
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.windowControlsHeight) private var windowControlsHeight
    private var flows: Bool {
        WorkspaceStartMetrics.flows(accessibilitySize: typeSize.isAccessibilitySize, compactHeight: heightClass == .compact)
    }
    private var brandTop: CGFloat {
        WorkspaceStartMetrics.brandTop(regularWidth: widthClass == .regular, compactHeight: heightClass == .compact,
                                       controls: windowControlsHeight)
    }
    #else
    private let brandTop = WorkspaceStartMetrics.brandTop(regularWidth: true, compactHeight: true)
    #endif

    var body: some View {
        #if os(iOS)
        // The whole page pulls to refresh: the rows alone do not bounce while they fit, and may be empty.
        ScrollView {
            if flows { flowingPage } else { page.containerRelativeFrame(.vertical) }
        }
        .scrollBounceBehavior(.always, axes: .vertical)
        #else
        // Pinned while the rows keep a usable height; with large text in a small window everything scrolls instead.
        ViewThatFits(in: .vertical) {
            page
            ScrollView { flowingPage }
        }
        #endif
    }

    /// The logo and its line stay moderate at the largest text sizes: what a person came for is below them.
    private var brandBlock: some View {
        brand().dynamicTypeSize(...DynamicTypeSize.accessibility1)
            .frame(maxWidth: 440).padding(.horizontal, 16).padding(.top, brandTop).padding(.bottom, 8)
    }

    #if os(macOS)
    /// About two rows: less room than this for a longer directory would only show a slit of it.
    private var usableRowsHeight: CGFloat { min(contentHeight ?? 120, 120) }
    #endif

    private var flowingPage: some View {
        VStack(spacing: 0) {
            brandBlock
            VStack(alignment: .leading, spacing: 6) {
                heading().fixedSize(horizontal: false, vertical: true)
                rows()
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
            }
            .frame(maxWidth: 440).padding(.horizontal, 16)
            footer().frame(maxWidth: .infinity, alignment: .center)
        }
        .frame(maxWidth: .infinity)
    }

    private var page: some View {
        VStack(spacing: 0) {
            brandBlock
            VStack(alignment: .leading, spacing: 6) {
                heading().fixedSize(horizontal: false, vertical: true)
                ScrollView {
                    rows()
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { contentHeight = $0 }
                }
                #if os(macOS)
                .frame(minHeight: usableRowsHeight, idealHeight: usableRowsHeight, maxHeight: contentHeight)
                #else
                .frame(maxHeight: contentHeight)
                #endif
                .scrollBounceBehavior(.basedOnSize)
            }
            .frame(maxWidth: 440).padding(.horizontal, 16)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            footer().frame(maxWidth: .infinity, alignment: .center)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct WorkspaceInformationButton: View {
    let version: String?
    let open: () -> Void
    let keyboard: FocusState<InformationControl?>.Binding
    let accessibility: AccessibilityFocusState<InformationControl?>.Binding

    var body: some View {
        Button(action: open) {
            HStack(alignment: .center, spacing: 6) {
                Text(version.map { "v" + $0 } ?? "Version unknown").monospacedDigit()
                Image(systemName: "info.circle")
            }
            .font(.footnote)
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Diagnostics")
        .accessibilityValue(version.map { "App version " + $0 } ?? "App version unknown")
        .help("Diagnostics")
        .focused(keyboard, equals: .version)
        .accessibilityFocused(accessibility, equals: .version)
    }
}

/// Keep the directory mounted so Back preserves its scroll position, selection and sheet height.
struct WorkspaceInformationSurface<Directory: View, Details: View>: View {
    let version: String?
    let background: Color
    @ViewBuilder var directory: (WorkspaceInformationButton) -> Directory
    @ViewBuilder var details: () -> Details
    @State private var showsInformation = false
    @State private var copyText: String?
    @State private var copiedAll = false
    @FocusState private var keyboard: InformationControl?
    @AccessibilityFocusState private var accessibility: InformationControl?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        directory(WorkspaceInformationButton(version: version, open: { turn(true) },
                                             keyboard: $keyboard, accessibility: $accessibility))
            .modifier(InformationFaceRotation(degrees: showsInformation ? -180 : 0))
            .disabled(showsInformation)
            .allowsHitTesting(!showsInformation)
            .accessibilityHidden(showsInformation)
            .overlay {
                VStack(spacing: 0) {
                    titleLine
                        .frame(maxWidth: 920)
                        .padding(.horizontal, 8)
                        #if !os(macOS)
                        .padding(.top, 16) // clear the sheet grabber; the workspace face starts 16pt in too
                        #endif
                        .frame(maxWidth: .infinity)
                    ScrollView {
                        details().environment(\.workspaceInformationVisible, showsInformation)
                            .frame(maxWidth: 920, alignment: .leading)
                            .padding(.horizontal, 16).padding(.bottom, 16)
                            .frame(maxWidth: .infinity)
                    }
                }
                .onPreferenceChange(InformationCopyText.self) { copyText = $0 }
                .background(background)
                .modifier(InformationFaceRotation(degrees: showsInformation ? 0 : 180))
                .disabled(!showsInformation)
                .allowsHitTesting(showsInformation)
                .accessibilityHidden(!showsInformation)
                .accessibilityAction(.escape) { turn(false) }
            }
    }

    /// One inline title line, as a compact navigation bar: Back, the title and Copy all.
    private var titleLine: some View {
        ZStack {
            Text("Diagnostics").font(.headline).accessibilityAddTraits(.isHeader)
            HStack(spacing: 8) {
                Button { turn(false) } label: {
                    Image(systemName: "chevron.backward")
                        .frame(width: 44, height: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Back to workspaces")
                .help("Back to workspaces")
                .keyboardShortcut(showsInformation ? .cancelAction : nil)
                .focused($keyboard, equals: .back)
                .accessibilityFocused($accessibility, equals: .back)
                Spacer(minLength: 0)
                if let copyText {
                    Button { copy(copyText) } label: {
                        Label("Copy all", systemImage: copiedAll ? "checkmark" : "doc.on.doc")
                            .font(.subheadline).frame(minHeight: 44).padding(.horizontal, 8)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.tint)
                    #if os(macOS)
                    .keyboardShortcut("c", modifiers: [.command, .shift])
                    #endif
                }
            }
        }
    }

    private func copy(_ text: String) {
        InformationPasteboard.copy(text)
        copiedAll = true
        AccessibilityNotification.Announcement("Diagnostics copied").post()
        Task {
            try? await Task.sleep(for: .seconds(1.5))
            copiedAll = false
        }
    }

    private func turn(_ show: Bool) {
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.24), completionCriteria: .removed) {
            showsInformation = show
        } completion: {
            guard showsInformation == show else { return }
            keyboard = show ? .back : .version
            accessibility = show ? .back : .version
        }
    }
}

private struct InformationFaceRotation: AnimatableModifier {
    nonisolated var degrees: Double
    nonisolated var animatableData: Double {
        get { degrees }
        set { degrees = newValue }
    }
    func body(content: Content) -> some View {
        content.rotation3DEffect(.degrees(degrees), axis: (x: 0, y: 1, z: 0), perspective: 0.45)
            .opacity(abs(degrees) < 90 ? 1 : 0)
    }
}

// MARK: - Information as a property list

/// One fact on the Information screen. The list renders it and Copy all serialises the same rows, so the two
/// cannot drift. `display` nil shows an em dash; `full` is what Copy and VoiceOver use when it differs.
struct InformationRow: Identifiable {
    enum State: Equatable { case ok, attention, failed, off, optional, checking }
    enum Kind { case plain, technical, status(State, detail: String?) }

    let label: String
    let display: String?
    var full: String? = nil
    var kind: Kind = .plain
    var id: String { label }
    var copied: String? { full ?? display }

    static func plain(_ label: String, _ value: String?) -> Self { Self(label: label, display: value) }

    static func technical(_ label: String, _ value: String?, display: String? = nil) -> Self {
        Self(label: label, display: display ?? value, full: value, kind: .technical)
    }

    static func status(_ label: String, _ state: State, _ short: String, detail: String? = nil) -> Self {
        Self(label: label, display: short, kind: .status(state, detail: detail == short ? nil : detail))
    }
}

struct InformationSection: Identifiable {
    let title: String
    var rows: [InformationRow]
    /// Collapsed by default below the rows, included in Copy all.
    var details: [InformationRow] = []
    var detailsTitle = "Service details"
    var placeholder: String? = nil
    var link: (title: String, url: URL)? = nil
    var id: String { title }
}

enum InformationText {
    static func revision(_ value: String?) -> String? { value.map { String($0.prefix(7)) } }

    /// The bundle location without the home folder; on iPhone and iPad only the last two parts mean anything.
    static func location(_ path: String, home: String, mobile: Bool) -> String {
        if mobile {
            let parts = path.split(separator: "/")
            return parts.suffix(2).joined(separator: "/")
        }
        let trimmedHome = home.hasSuffix("/") ? String(home.dropLast()) : home
        if !trimmedHome.isEmpty, path == trimmedHome || path.hasPrefix(trimmedHome + "/") {
            return "~" + path.dropFirst(trimmedHome.count)
        }
        return path
    }

    static func operatingSystem(_ name: String, _ version: OperatingSystemVersion, build: String?) -> String {
        let number = version.patchVersion == 0 ? "\(version.majorVersion).\(version.minorVersion)"
            : "\(version.majorVersion).\(version.minorVersion).\(version.patchVersion)"
        return name + " " + number + (build.map { " (" + $0 + ")" } ?? "")
    }

    /// The build in `ProcessInfo.operatingSystemVersionString` ("Version 27.0 (Build 25A123)").
    static func build(in description: String) -> String? {
        description.firstMatch(of: /Build ([A-Za-z0-9]+)/).map { String($0.1) }
    }

    static func date(_ value: Date?) -> String? { value?.formatted(date: .abbreviated, time: .shortened) }

    static func stateWord(_ state: InformationRow.State) -> String {
        switch state {
        case .ok: "Passed"
        case .attention: "Needs attention"
        case .failed: "Failed"
        case .off: "Off"
        case .optional: "Optional"
        case .checking: "Checking"
        }
    }

    /// Plain text with every value in full, one `Label: value` line per row, sections as `## Title`.
    static func copyAll(_ sections: [InformationSection]) -> String {
        sections.map { section in
            var lines = ["## " + section.title]
            if let placeholder = section.placeholder { lines.append(placeholder) }
            for row in section.rows + section.details {
                let value = row.copied ?? "Not available"
                if case .status(_, let detail) = row.kind, let detail {
                    lines.append(row.label + ": " + value + " - " + detail)
                } else {
                    lines.append(row.label + ": " + value)
                }
            }
            if let link = section.link { lines.append(link.title + ": " + link.url.absoluteString) }
            return lines.joined(separator: "\n")
        }.joined(separator: "\n\n")
    }
}

enum InformationPasteboard {
    @MainActor static func copy(_ text: String) {
        #if os(macOS)
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        #else
        UIPasteboard.general.string = text
        #endif
    }
}

struct InformationPalette {
    var ink: Color = .primary
    var muted: Color = .secondary
    var accent: Color = .accentColor
    var ok: Color = .green
    var attention: Color = .orange
    var failed: Color = .red
    var rule: Color = .secondary.opacity(0.2)
    var panel: Color = .white.opacity(0.63)
}

/// Cards of label/value rows: one column on iPhone, two side by side from 700 pt, label above value at
/// accessibility sizes. Nothing smaller than `.subheadline`.
struct InformationList: View {
    /// The space above every section header, the first one under the title line included.
    static let sectionSpacing: CGFloat = 16

    let sections: [InformationSection]
    var palette = InformationPalette()
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let half = (sections.count + 1) / 2
        let left = Array(sections.prefix(half)), right = Array(sections.dropFirst(half))
        VStack(alignment: .leading, spacing: 12) {
            if typeSize.isAccessibilitySize {
                column(sections)
            } else {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .top, spacing: 20) {
                        column(left).frame(width: 450)
                        column(right).frame(width: 450)
                    }
                    column(sections)
                }
            }
            Text("Copy all includes your IP address and file paths.")
                .font(.subheadline).foregroundStyle(palette.muted)
        }
        .padding(.top, Self.sectionSpacing)
    }

    private func column(_ sections: [InformationSection]) -> some View {
        VStack(alignment: .leading, spacing: Self.sectionSpacing) {
            ForEach(sections) { section in card(section) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func card(_ section: InformationSection) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(section.title).font(.headline).foregroundStyle(palette.ink).accessibilityAddTraits(.isHeader)
            VStack(alignment: .leading, spacing: 0) {
                if let placeholder = section.placeholder {
                    Text(placeholder).font(.subheadline).foregroundStyle(palette.muted)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                }
                rows(section.rows)
                if !section.details.isEmpty {
                    Divider().overlay(palette.rule)
                    DisclosureGroup(section.detailsTitle) { rows(section.details) }
                        .font(.subheadline).foregroundStyle(palette.ink).tint(palette.accent)
                        .padding(.vertical, 10)
                }
                if let link = section.link {
                    Divider().overlay(palette.rule)
                    Link(link.title, destination: link.url).font(.body)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                }
            }
            .padding(.horizontal, 16).padding(.vertical, 6)
            .background(palette.panel, in: RoundedRectangle(cornerRadius: 16))
            .overlay { RoundedRectangle(cornerRadius: 16).strokeBorder(palette.rule).allowsHitTesting(false) }
        }
    }

    @ViewBuilder private func rows(_ rows: [InformationRow]) -> some View {
        if typeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(rows.enumerated()), id: \.offset) { index, row in
                    if index > 0 { Divider().overlay(palette.rule) }
                    InformationRowView(row: row, palette: palette, stacked: true)
                }
            }
        } else {
            Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 16, verticalSpacing: 0) {
                ForEach(Array(rows.enumerated()), id: \.offset) { index, row in
                    if index > 0 { Divider().overlay(palette.rule) }
                    InformationRowView(row: row, palette: palette, stacked: false)
                }
            }
        }
    }
}

private struct InformationRowView: View {
    let row: InformationRow
    let palette: InformationPalette
    let stacked: Bool
    @State private var copied = false

    var body: some View {
        Group {
            if stacked {
                VStack(alignment: .leading, spacing: 2) {
                    label
                    HStack(alignment: .firstTextBaseline) { value; Spacer(minLength: 0); copyButton }
                    detail
                }
                .padding(.vertical, 10)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            } else {
                GridRow {
                    label.frame(maxWidth: 150, alignment: .leading).gridColumnAlignment(.leading)
                    HStack(alignment: .firstTextBaseline, spacing: 4) { value; Spacer(minLength: 0); copyButton }
                        .frame(minHeight: 44)
                }
                if detailText != nil {
                    GridRow { detail.gridCellColumns(2).padding(.bottom, 10) }
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityValue(accessibleValue)
        .accessibilityActions {
            if row.copied != nil, isTechnical { Button("Copy") { copy() } }
        }
        .contextMenu {
            if let full = row.copied { Button("Copy", systemImage: "doc.on.doc") { InformationPasteboard.copy(full) } }
            #if os(macOS)
            if row.label == "Bundle path", let full = row.full {
                Button("Show in Finder", systemImage: "folder") {
                    NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: full)])
                }
            }
            #endif
        }
    }

    private var isTechnical: Bool { if case .technical = row.kind { true } else { false } }

    private var detailText: String? { if case .status(_, let detail) = row.kind { detail } else { nil } }

    private var accessibleValue: String {
        guard let display = row.display else { return "Not available" }
        if row.label == "Revision" { return display }
        return [display, detailText].compactMap { $0 }.joined(separator: ", ")
    }

    private var label: some View {
        Text(row.label).font(.subheadline).foregroundStyle(palette.muted)
            .lineLimit(stacked ? nil : 2).fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private var value: some View {
        if let display = row.display {
            switch row.kind {
            case .plain:
                Text(verbatim: display).font(.body.monospacedDigit()).foregroundStyle(palette.ink)
                    .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            case .technical:
                Text(verbatim: display).font(.callout.monospaced()).foregroundStyle(palette.ink)
                    .lineLimit(stacked ? nil : 1).truncationMode(.middle).textSelection(.enabled)
            case .status(let state, _):
                if state == .checking {
                    HStack(spacing: 6) {
                        ProgressView().controlSize(.small)
                        Text(verbatim: display).font(.body).foregroundStyle(palette.muted)
                    }
                } else {
                    Label { Text(verbatim: display).foregroundStyle(palette.ink) } icon: {
                        Image(systemName: symbol(state)).foregroundStyle(color(state))
                    }
                    .font(.body)
                }
            }
        } else {
            Text(verbatim: "—").font(.body).foregroundStyle(palette.muted)
        }
    }

    @ViewBuilder private var detail: some View {
        if let detailText {
            Text(verbatim: detailText).font(.subheadline).foregroundStyle(palette.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var copyButton: some View {
        if isTechnical, row.copied != nil {
            Button(action: copy) {
                Image(systemName: copied ? "checkmark" : "doc.on.doc").foregroundStyle(palette.accent)
                    .frame(width: 44, height: 44).contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHidden(true)
            .help("Copy " + row.label)
        }
    }

    private func copy() {
        guard let full = row.copied else { return }
        InformationPasteboard.copy(full)
        copied = true
        AccessibilityNotification.Announcement("Copied").post()
        Task {
            try? await Task.sleep(for: .seconds(1.5))
            copied = false
        }
    }

    private func symbol(_ state: InformationRow.State) -> String {
        switch state {
        case .ok: "checkmark.circle.fill"
        case .attention: "exclamationmark.circle.fill"
        case .failed: "xmark.circle.fill"
        case .off: "minus.circle.fill"
        case .optional: "info.circle"
        case .checking: "circle.dotted"
        }
    }

    private func color(_ state: InformationRow.State) -> Color {
        switch state {
        case .ok: palette.ok
        case .attention: palette.attention
        case .failed: palette.failed
        default: palette.muted
        }
    }
}

/// A device check as Information shows it: its state and the sentence the indicators already use.
struct InformationCheck: Equatable {
    let state: InformationRow.State
    let detail: String

    static let checking = Self(state: .checking, detail: "Checking")
}

/// Under a page that stays while its workspace is out of reach.
struct WorkspaceOfflineBar: View {
    let notice: String
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            Label(notice, systemImage: "wifi.slash")
                .font(.footnote.weight(.medium))
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 16)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .background(.bar)
        // The page above keeps its room.
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
        .accessibilityHint("Opens Workspace Connection")
        .onAppear { AccessibilityNotification.Announcement(notice).post() }
    }
}
