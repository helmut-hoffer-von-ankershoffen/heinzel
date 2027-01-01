import AppIntents
import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif
import WidgetKit

@main
struct HeinzelWidgets: WidgetBundle {
    var body: some Widget {
        // The order of the widget gallery: the chats first.
        HeinzelRosterWidget()
        WritePromptWidget()
        PinnedHeinzelWidget()
        ActivityWidget()
        HeinzelCardWidget()
        HeinzelChooserWidget()
        #if os(iOS)
        MusicChatWidget()
        #endif
        SoundscapeWidget()
        WorkspaceWidget()
        #if os(iOS)
        ConnectionHelpWidget()
        MeetingLiveActivity()
        WorkLiveActivity()
        #endif
    }
}

private struct WritePromptWidget: Widget {
    private var families: [WidgetFamily] {
        #if os(macOS)
        [.systemSmall, .systemMedium]
        #else
        [.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular]
        #endif
    }

    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: ActivityWidgetData.writeKind, intent: SelectHeinzelIntent.self,
                               provider: WritePromptProvider()) { entry in
            WritePromptWidgetView(entry: entry)
        }
        .configurationDisplayName("Write to a Heinzel")
        .description("See what your Heinzel needs, read the chat, or write a message.")
        .supportedFamilies(families)
    }
}

/// Keep the same widget kind and default for existing widgets. WidgetKit stores an explicit choice per instance.
private struct WritePromptProvider: AppIntentTimelineProvider {
    func placeholder(in context: Context) -> ActivityEntry { ActivityProvider().placeholder(in: context) }

    func snapshot(for configuration: SelectHeinzelIntent, in context: Context) async -> ActivityEntry {
        ActivityProvider().snapshot(in: context).addressed(to: configuration.heinzel?.id)
    }

    func timeline(for configuration: SelectHeinzelIntent, in context: Context) async -> Timeline<ActivityEntry> {
        let access: WidgetTimelineAccess = context.isPreview ? .hidden : await WidgetTimelineRefresh.shared.refreshIfConfigured()
        let timeline = await ActivityProvider().timeline(access: access)
        var entries = timeline.entries.map { $0.addressed(to: configuration.heinzel?.id) }
        if let first = entries.first, let wake = first.writeWake,
           let next = entries.dropFirst().first, wake < next.date {
            entries.insert(ActivityEntry(date: wake, activity: first.activity, fresh: first.fresh,
                                         writeChoice: first.writeChoice, writeRecipient: first.writeRecipient), at: 1)
        }
        return Timeline(entries: entries, policy: timeline.policy)
    }
}

/// The glance and both actions belong to the same conversation.
private struct WritePromptWidgetView: View {
    let entry: ActivityEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.redactionReasons) private var redaction

    @Environment(\.widgetRenderingMode) private var mode
    @Environment(\.isLuminanceReduced) private var dimmed
    @Environment(\.showsWidgetContainerBackground) private var hasGround

    @Environment(\.dynamicTypeSize) private var typeSize

    private var known: Bool { !entry.loading && redaction.isEmpty && !dimmed && mode != .vibrant && hasGround }
    private var small: Bool { family == .systemSmall }
    private var destination: URL {
        if let item = entry.writeTarget { return address(item) ?? NativeRoute.workspaces.url }
        return entry.writeChoice == nil ? NativeRoute.writePrompt.url : NativeRoute.workspaces.url
    }

    private func address(_ item: WidgetHeinzel) -> URL? {
        entry.activity?.workspaceScope.flatMap { NativeRoute.writeLink(workspace: $0, id: item.id) }
    }

    var body: some View {
        content.widgetURL(destination)
    }

    @ViewBuilder private var content: some View {
        #if os(iOS)
        switch family {
        case .accessoryCircular:
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: "square.and.pencil").font(.title2).widgetAccentable()
            }
            .accessibilityLabel(String(localized: "Write to a Heinzel"))
            .containerBackground(for: .widget) { Color.clear }
        case .accessoryRectangular:
            HStack(spacing: 8) {
                Image(systemName: "square.and.pencil").font(.title3).widgetAccentable()
                VStack(alignment: .leading, spacing: 1) {
                    Text("Write to").font(.caption)
                    Text("a Heinzel").font(.headline).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(String(localized: "Write to a Heinzel"))
            .containerBackground(for: .widget) { Color.clear }
        default: homeCard.paperWidget()
        }
        #else
        homeCard.paperWidget()
        #endif
    }

    @ViewBuilder private var homeCard: some View {
        if known, let item = entry.writeTarget, let write = address(item) {
            card(item, write: write)
        } else if known, destination == NativeRoute.workspaces.url {
            WidgetLauncher(title: "Heinzel unavailable", detail: "Check Workspaces or edit this widget.", symbol: "person.crop.circle.badge.questionmark")
                .accessibilityLabel(String(localized: "Heinzel unavailable. Open Workspaces."))
        } else {
            WidgetLauncher(title: "Write to a Heinzel", detail: "Open the message composer.", symbol: "square.and.pencil")
                .accessibilityLabel(String(localized: "Write to a Heinzel"))
        }
    }

    private func card(_ item: WidgetHeinzel, write: URL) -> some View {
        let others = small || entry.writeChoice != nil ? [] : (entry.activity?.roster ?? []).filter {
            $0.id != item.id && $0.state != "retired" && address($0) != nil
        }
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                if !typeSize.isAccessibilitySize { HeinzelPortrait(item: item, size: small ? 30 : 40) }
                VStack(alignment: .leading, spacing: 0) {
                    Text(item.name).font(small ? .headline : .title3.weight(.semibold))
                        .lineLimit(1).minimumScaleFactor(0.82)
                    if !others.isEmpty { AsOf(entry: entry) }
                }
                .accessibilityHidden(true)
                Spacer(minLength: 0)
                if !others.isEmpty {
                    actions(item, write: write, expand: false)
                } else if !small {
                    AsOf(entry: entry).accessibilityHidden(true)
                }
            }
            if small, let time = AsOf.time(entry) {
                Text("as of \(time)").font(.caption2).quiet().lineLimit(1).accessibilityHidden(true)
            }
            if let wake = entry.writeWake, !item.waits(at: entry.date) {
                Label(WidgetHeinzel.scheduleText(wake, now: entry.date), systemImage: "alarm")
                    .font(.subheadline).lineLimit(small ? 2 : 1).accessibilityHidden(true)
            } else {
                HeinzelLine(item: item, now: entry.date, lines: small && !typeSize.isAccessibilitySize ? 2 : 3)
                    .font(small ? .footnote : .subheadline).accessibilityHidden(true)
            }
            Spacer(minLength: 0)
            if others.isEmpty {
                actions(item, write: write, expand: true)
                    .layoutPriority(1)
            } else {
                HStack(spacing: 4) {
                    if typeSize.isAccessibilitySize {
                        Image(systemName: "square.and.pencil").font(.caption).quiet().accessibilityHidden(true)
                    } else {
                        Text("Write to").font(.caption.weight(.medium)).lineLimit(1).fixedSize().quiet()
                    }
                    ForEach(others.prefix(5)) { other in
                        if let url = address(other) {
                            Link(destination: url) {
                                VStack(spacing: 0) {
                                    if !typeSize.isAccessibilitySize { HeinzelPortrait(item: other, size: 23) }
                                    Text(other.name).font(.caption2).lineLimit(typeSize.isAccessibilitySize ? 2 : 1)
                                }
                                .frame(maxWidth: .infinity, minHeight: 40)
                                .contentShape(Rectangle())
                            }
                            .accessibilityLabel(String(localized: "Write to \(other.name)"))
                        }
                    }
                }
                .layoutPriority(1)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .privacySensitive()
        .accessibilityElement(children: .contain)
    }

    private func actions(_ item: WidgetHeinzel, write: URL, expand: Bool) -> some View {
        let reply = item.recentQuestion(at: entry.date) != nil
        let summary: String
        if let wake = entry.writeWake, !item.waits(at: entry.date) {
            summary = WidgetHeinzel.scheduleText(wake, now: entry.date)
        } else {
            summary = HeinzelLine(item: item, now: entry.date, lines: 1).detail.words
        }
        let value = AsOf.time(entry).map { String(localized: "As of \($0). \(summary)") } ?? summary
        return HStack(spacing: small ? 4 : 6) {
            action("Read", icon: "text.bubble", url: entry.chat(item), primary: false, expand: expand)
                .accessibilityLabel(String(localized: "Read conversation with \(item.name)"))
                .accessibilityValue(value)
            action(reply ? "Reply" : "Write", icon: "square.and.pencil", url: write, primary: true, expand: expand)
                .accessibilityLabel(reply ? String(localized: "Reply to \(item.name)") : String(localized: "Write to \(item.name)"))
        }
    }

    private func action(_ title: LocalizedStringKey, icon: String, url: URL, primary: Bool,
                        expand: Bool) -> some View {
        Link(destination: url) {
            ViewThatFits(in: .horizontal) {
                if !small { Label(title, systemImage: icon).fixedSize() }
                Text(title).fixedSize()
                Image(systemName: icon)
            }
            .font(.footnote.weight(.semibold))
            .padding(.horizontal, small ? 4 : 8)
            .frame(maxWidth: expand ? .infinity : nil, minHeight: 34)
            .background(.primary.opacity(primary ? 0.12 : 0.06), in: Capsule())
            .contentShape(Rectangle())
            .calling(primary)
        }
    }
}

/// Launchers explain the action instead of repeating the app's name and logo.
private struct WidgetLauncher: View {
    let title: LocalizedStringKey
    let detail: LocalizedStringKey
    let symbol: String

    var body: some View {
        ViewThatFits(in: .vertical) {
            content(showDetail: true)
            content(showDetail: false)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    private func content(showDetail: Bool) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Image(systemName: symbol)
                .font(.title2)
                .widgetAccentable()
                .accessibilityHidden(true)
            Text(title).font(.headline).widgetAccentable()
            if showDetail {
                Text(detail).font(.subheadline)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

private struct ShortcutEntry: TimelineEntry {
    let date: Date
}

private struct ShortcutProvider: TimelineProvider {
    func placeholder(in _: Context) -> ShortcutEntry { ShortcutEntry(date: .now) }

    func getSnapshot(in _: Context, completion: @escaping (ShortcutEntry) -> Void) {
        completion(ShortcutEntry(date: .now))
    }

    func getTimeline(in _: Context, completion: @escaping (Timeline<ShortcutEntry>) -> Void) {
        // These widgets are launchers. Their artwork never depends on a workspace connection.
        completion(Timeline(entries: [ShortcutEntry(date: .now)], policy: .never))
    }
}

private let workspaceSymbol = "point.3.connected.trianglepath.dotted"
private let helpSymbol = "questionmark.circle"

private struct WorkspaceWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "HeinzelWorkspace", provider: ShortcutProvider()) { _ in
            WorkspaceWidgetView()
                .widgetURL(NativeRoute.workspace.url)
        }
        .configurationDisplayName("Workspace")
        .description("Open your Heinzel workspace from your Home Screen or Lock Screen.")
        .supportedFamilies(families)
    }

    private var families: [WidgetFamily] {
        #if os(macOS)
        [.systemSmall, .systemMedium]
        #else
        [.systemSmall, .systemMedium, .accessoryCircular, .accessoryInline]
        #endif
    }
}

private struct WorkspaceWidgetView: View {
    @Environment(\.widgetFamily) private var family

    var body: some View {
        #if os(macOS)
        homeWidget.paperWidget()
        #else
        switch family {
        case .accessoryCircular:
            ZStack {
                AccessoryWidgetBackground()
                CrewMark(width: 44, height: 44)
                    .widgetAccentable()
            }
            .accessibilityLabel("Open Heinzel workspace")
            .containerBackground(for: .widget) { Color.clear }
        case .accessoryInline:
            Label("Heinzel workspace", systemImage: workspaceSymbol)
                .containerBackground(for: .widget) { Color.clear }
        default:
            homeWidget
                .paperWidget()
        }
        #endif
    }

    @ViewBuilder
    private var homeWidget: some View {
        if family == .systemMedium {
            VStack(spacing: 8) {
                action("Open workspace", symbol: workspaceSymbol, route: .workspace)
                action("Connection help", symbol: helpSymbol, route: .connectionHelp)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        } else {
            WidgetLauncher(title: "Open workspace", detail: "Your Heinzels and conversations", symbol: workspaceSymbol)
        }
    }

    private func action(_ name: LocalizedStringKey, symbol: String, route: NativeRoute) -> some View {
        Link(destination: route.url) {
            HStack(spacing: 10) {
                Image(systemName: symbol).accessibilityHidden(true)
                Text(name)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.caption).accessibilityHidden(true)
            }
            .font(.headline)
            .lineLimit(2)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .padding(.horizontal, 12)
            .background(.primary.opacity(0.08), in: RoundedRectangle(cornerRadius: 10))
        }
    }
}

#if os(iOS)
private struct ConnectionHelpWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "HeinzelConnectionHelp", provider: ShortcutProvider()) { _ in
            VStack(alignment: .leading, spacing: 3) {
                Label("Heinzel", systemImage: helpSymbol)
                    .font(.headline)
                    .widgetAccentable()
                Text("Connection Help")
                    .font(.caption)
            }
            .lineLimit(1)
            .minimumScaleFactor(0.75)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .widgetURL(NativeRoute.connectionHelp.url)
            .containerBackground(for: .widget) { Color.clear }
        }
        .configurationDisplayName("Connection Help")
        .description("Open Heinzel’s connection checks and help from your Lock Screen.")
        .supportedFamilies([.accessoryRectangular])
    }
}

#endif

private struct ActivityEntry: TimelineEntry {
    let date: Date
    let activity: ActivityWidgetData?
    var fresh = true
    var loading = false
    /// No workspace credential is installed for the widgets, so there is nothing to show until sign-in.
    var signedOut = false

    var writeChoice: String?
    var writeRecipient: WidgetHeinzel?

    var writeTarget: WidgetHeinzel? {
        writeChoice == nil ? WidgetChatPanel.correspondent(activity?.roster ?? []) : writeRecipient
    }

    var writeWake: Date? {
        guard fresh, let timestamp = writeTarget?.nextWake else { return nil }
        let wake = Date(timeIntervalSince1970: timestamp)
        return wake > date ? wake : nil
    }

    func addressed(to choice: String?) -> Self {
        var entry = self
        entry.writeChoice = choice
        entry.writeRecipient = nil
        guard let choice, let activity, let scope = activity.workspaceScope, choice.hasPrefix(scope + "/") else { return entry }
        let id = String(choice.dropFirst(scope.count + 1))
        guard NativeRoute.writeLink(workspace: scope, id: id) != nil else { return entry }
        let item = activity.roster.first { $0.id == id } ?? activity.generation.flatMap {
            ActivityWidgetData.find(scope: scope, generation: $0, id: id)?.widgetHeinzel
        }
        if let item, item.state != "retired" { entry.writeRecipient = item }
        return entry
    }

    var waiting: [WidgetHeinzel] { (activity?.roster ?? []).filter { $0.waits(at: date) } }
    var waitingCount: Int {
        let known = waiting
        // The workspace counts Heinzels with open asks. A chat question or a stuck Heinzel can need help separately.
        let otherReasons = known.filter { $0.asks == 0 }.count
        return max(known.count, (activity?.waiting ?? 0) + otherReasons)
    }
    var hasCompleteRoster: Bool {
        guard let activity, let roster = activity.heinzels else { return false }
        // An older snapshot caps the projection at 40 and carries no total.
        return activity.rosterCount.map { roster.count >= $0 } ?? (roster.count < 40)
    }

    var knowsChatQuestions: Bool {
        hasCompleteRoster && activity?.roster.allSatisfy { $0.question != nil } == true
    }

    func chat(_ item: WidgetHeinzel?) -> URL {
        guard let item, let scope = activity?.workspaceScope,
              let link = NativeRoute.chatLink(workspace: scope, id: item.id) else { return NativeRoute.chooseHeinzel.url }
        return link
    }
}

private struct ActivityTimelinePlan: Sendable {
    let entries: [ActivityEntry]
    let refreshAt: Date?
    var policy: TimelineReloadPolicy { refreshAt.map { .after($0) } ?? .never }
}

private struct ActivityProvider: TimelineProvider, Sendable {
    func placeholder(in _: Context) -> ActivityEntry {
        ActivityEntry(date: .now, activity: nil, fresh: false, loading: true)
    }

    func getSnapshot(in context: Context, completion: @escaping (ActivityEntry) -> Void) {
        completion(snapshot(in: context))
    }

    func snapshot(in context: Context) -> ActivityEntry {
        let date = Date.now
        if context.isPreview {
            var example = ActivityWidgetData(awake: 2, waiting: 1, updatedAt: date, heinzels: previewHeinzels(at: date))
            example.workspaceScope = String(repeating: "0", count: 64)
            return ActivityEntry(date: date, activity: example)
        }
        if WidgetCredentialStore.enrollmentEnabled { return placeholder(in: context) }
        return current(at: date)
    }

    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<ActivityEntry>) -> Void) {
        let isPreview = context.isPreview
        Task { @MainActor in
            let access: WidgetTimelineAccess = isPreview ? .hidden : await WidgetTimelineRefresh.shared.refreshIfConfigured()
            let plan = timeline(access: access)
            completion(Timeline(entries: plan.entries, policy: plan.policy))
        }
    }

    @MainActor func timeline(access: WidgetTimelineAccess,
                             read: () -> ActivityWidgetData? = ActivityWidgetData.read) -> ActivityTimelinePlan {
        let observed = WidgetTimelineRefresh.shared.snapshot(access: access, read: read)
        let date = Date.now
        let snapshot = access.mayDisplay(at: date) ? observed : nil
        var signedOut = false
        if case .hidden = access { signedOut = true }
        let entry = ActivityEntry(date: date, activity: snapshot, fresh: snapshot.map { $0.expiresAt > date } == true,
                                  signedOut: signedOut)
        var entries = [entry]
        if let activity = entry.activity, activity.expiresAt > entry.date {
            // From then on with its time, until it is a day old.
            entries.append(ActivityEntry(date: activity.expiresAt, activity: activity, fresh: false))
        }
        if let expiry = access.ends(snapshot), expiry > date, !entries.contains(where: { $0.date == expiry }) {
            entries.append(ActivityEntry(date: expiry, activity: nil, fresh: false))
            entries.sort { $0.date < $1.date }
        }
        return ActivityTimelinePlan(entries: entries,
                                    refreshAt: access.refreshEnabled ? date.addingTimeInterval(WidgetTimelineRefresh.retryInterval) : nil)
    }

    func current(at date: Date, read: () -> ActivityWidgetData? = ActivityWidgetData.read) -> ActivityEntry {
        let snapshot = read()?.shown(at: date)
        let fresh = snapshot.map { $0.expiresAt > date } == true
        return ActivityEntry(date: date, activity: snapshot, fresh: fresh)
    }
}

private struct ActivityWidget: Widget {
    private var families: [WidgetFamily] {
        #if os(macOS)
        [.systemSmall, .systemMedium]
        #else
        [.systemSmall, .systemMedium, .accessoryCircular, .accessoryRectangular, .accessoryInline]
        #endif
    }

    var body: some WidgetConfiguration {
        StaticConfiguration(kind: ActivityWidgetData.kind, provider: ActivityProvider()) { entry in
            ActivityWidgetView(entry: entry)
        }
        .configurationDisplayName("Who Needs You")
        .description("The Heinzel that waits for you, with its question. Tap to be in its chat.")
        .supportedFamilies(families)
    }
}

private struct ActivityWidgetView: View {
    let entry: ActivityEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        #if os(iOS)
        switch family {
        case .accessoryCircular, .accessoryRectangular, .accessoryInline: WaitingOnLockScreen(entry: entry)
        default: AttentionCard(entry: entry).paperWidget()
        }
        #else
        AttentionCard(entry: entry).paperWidget()
        #endif
    }
}

/// The card's two inks beside the text: what calls for the person, and what stands back but stays readable.
private enum PaperInk {
    static let call = Color(red: 0.70, green: 0.28, blue: 0.13)
    static let callDark = Color(red: 0.97, green: 0.62, blue: 0.42)
}

private struct Calling: ViewModifier {
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.widgetRenderingMode) private var renderingMode
    func body(content: Content) -> some View {
        content.foregroundStyle(renderingMode != .fullColor ? Color.primary : colorScheme == .dark ? PaperInk.callDark : PaperInk.call)
            .widgetAccentable()
    }
}

private extension View {
    func quiet() -> some View { opacity(0.72) }
    @ViewBuilder func calling(_ enabled: Bool = true) -> some View {
        if enabled { modifier(Calling()) } else { self }
    }
}

/// The time of a state that is not of now. A fresh one needs no word.
private struct AsOf: View {
    let entry: ActivityEntry

    static func text(_ date: Date, now: Date) -> String {
        Calendar.current.isDate(date, inSameDayAs: now) ? date.formatted(date: .omitted, time: .shortened)
            : date.formatted(.dateTime.weekday(.abbreviated).hour().minute())
    }

    /// Only the time, for a place with no room for more; nil while the state is of now.
    static func time(_ entry: ActivityEntry) -> String? {
        guard !entry.fresh, let updatedAt = entry.activity?.updatedAt else { return nil }
        return text(updatedAt, now: entry.date)
    }

    var body: some View {
        if let time = Self.time(entry) {
            Text("as of \(time)")
                .font(.caption)
                .quiet()
                .lineLimit(1)
                .accessibilityHint("hz could not be asked since. Open the app for the latest.")
        }
    }
}

/// When something was said, as the clock or the day. "5 minutes ago" would be wrong soon: iOS draws a card again only
/// every quarter of an hour, or later.
private struct SaidAt: View {
    let item: WidgetHeinzel
    let now: Date

    static func text(_ date: Date, now: Date) -> String {
        let calendar = Calendar.current
        if calendar.isDate(date, inSameDayAs: now) { return date.formatted(date: .omitted, time: .shortened) }
        let days = calendar.dateComponents([.day], from: calendar.startOfDay(for: date), to: calendar.startOfDay(for: now)).day ?? 0
        if days == 1 { return String(localized: "Yesterday") }
        return days < 7 ? date.formatted(.dateTime.weekday(.wide)) : date.formatted(.dateTime.day().month(.abbreviated))
    }

    var body: some View {
        if let saidAt = item.saidAt, item.says?.isEmpty == false {
            Text(Self.text(min(Date(timeIntervalSince1970: saidAt), now), now: now)).font(.caption).quiet().lineLimit(1)
        }
    }
}

/// What a card says of one Heinzel: what it wants, what it asked, what it does, or what it said last.
private struct HeinzelLine: View {
    let item: WidgetHeinzel
    let now: Date
    let lines: Int
    /// False on a locked screen: then only the state, never a word of the chat.
    var words = true
    var showsSymbol = true

    private var busy: Bool { item.widgetPriority < 2 || item.state == "retired" || item.activity == "paused" }

    var detail: (symbol: String?, words: String, calls: Bool) {
        if words, item.state != "retired", let wants = item.wants, !wants.isEmpty {
            return ("bell.badge.fill", wants, true)
        }
        if item.waits(at: now) {
            if item.troubled { return ("exclamationmark.triangle.fill", item.activity == "stuck" ? "Stuck. Tap to help." : "Has too much to do", true) }
            return ("bell.badge.fill", words ? item.recentQuestion(at: now) ?? "Waits for you" : "Waits for you", true)
        }
        if busy { return (item.activity == "working" ? "hammer.fill" : "pause.circle", working, false) }
        return (nil, (words ? item.line : nil) ?? (item.activity == "idle" ? "Ready" : item.status), false)
    }

    var body: some View {
        let detail = detail
        return Group {
            if let symbol = detail.symbol { mark(symbol, detail.words).calling(detail.calls) }
            else { Text(detail.words).quiet() }
        }
        .lineLimit(lines)
        .multilineTextAlignment(.leading)
        .privacySensitive()
    }

    private var working: String {
        guard words, item.activity == "working", item.saidBy == "you", let says = item.says, !says.isEmpty else { return item.status }
        return "At work: \(says)"
    }

    private func mark(_ symbol: String, _ text: String) -> Text {
        showsSymbol ? Text("\(Image(systemName: symbol)) \(text)") : Text(text)
    }
}

/// One Heinzel in a list.
private struct HeinzelRow: View {
    let item: WidgetHeinzel
    let entry: ActivityEntry
    var lines = 1
    var face: CGFloat = 34

    @Environment(\.showsWidgetContainerBackground) private var background

    private var destination: URL? {
        entry.activity?.workspaceScope.flatMap { NativeRoute.chatLink(workspace: $0, id: item.id) }
    }

    var body: some View {
        Link(destination: destination ?? NativeRoute.chooseHeinzel.url) {
            HStack(alignment: lines > 1 ? .top : .center, spacing: 10) {
                HeinzelPortrait(item: item, size: face)
                VStack(alignment: .leading, spacing: 1) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text(item.name).font(.subheadline.weight(.semibold)).lineLimit(1)
                        Spacer(minLength: 0)
                        if background, !item.waits(at: entry.date) { SaidAt(item: item, now: entry.date).layoutPriority(1) }
                    }
                    HeinzelLine(item: item, now: entry.date, lines: lines, words: background).font(.footnote)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(WidgetChatPanel.accessibilityLabel(item, fresh: entry.fresh, includeWords: background, now: entry.date))
            .accessibilityHint(destination == nil ? "Opens the Heinzel picker" : "Opens this Heinzel’s chat")
        }
        .privacySensitive()
    }
}

/// One Heinzel on a card of its own, small or medium.
private struct OneHeinzelCard: View {
    let item: WidgetHeinzel
    let entry: ActivityEntry
    /// How many more there are, on a card that shows the first of several.
    var others = 0
    var wake: Date?
    @Environment(\.widgetFamily) private var family
    @Environment(\.showsWidgetContainerBackground) private var background

    private var small: Bool { family == .systemSmall }
    private var large: Bool { family == .systemLarge || family == .systemExtraLarge }
    private var destination: URL? {
        entry.activity?.workspaceScope.flatMap { NativeRoute.chatLink(workspace: $0, id: item.id) }
    }

    var body: some View {
        // StandBy and a locked iPad take the background away: anybody near can read it there.
        if background { card } else { bare }
    }

    private var card: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .center, spacing: 10) {
                HeinzelPortrait(item: item, size: small ? 38 : large ? 88 : 48)
                VStack(alignment: .leading, spacing: 0) {
                    Text(item.name).font(small ? .subheadline.weight(.semibold) : large ? .title2.weight(.semibold) : .headline)
                        .lineLimit(small ? 2 : 1).minimumScaleFactor(0.85)
                    if let wake {
                        Text(WidgetHeinzel.scheduleText(wake, now: entry.date)).font(.caption).quiet().lineLimit(1)
                    } else if !item.waits(at: entry.date) {
                        SaidAt(item: item, now: entry.date)
                    }
                }
                Spacer(minLength: 0)
            }
            if large {
                // As in the chat: what was said before stands above, quieter, and the latest nearest to "Write".
                ViewThatFits(in: .vertical) {
                    ForEach([3, 2, 1, 0], id: \.self) { count in talk(count) }
                }
                .frame(maxHeight: .infinity, alignment: .topLeading)
            } else {
                HeinzelLine(item: item, now: entry.date, lines: small ? 4 : 3)
                    .font(small ? .footnote : .subheadline)
                    .frame(maxHeight: .infinity, alignment: .topLeading)
            }
            HStack(alignment: .lastTextBaseline, spacing: 8) {
                if others > 0 { Text("+\(others) more").font(.caption.weight(.semibold)).quiet() }
                Spacer(minLength: 0)
                AsOf(entry: entry)
                if !small, let scope = entry.activity?.workspaceScope,
                   let write = NativeRoute.writeLink(workspace: scope, id: item.id) {
                    Link(destination: write) {
                        Label("Write", systemImage: "square.and.pencil").font(.footnote.weight(.semibold))
                            .padding(.horizontal, 12).padding(.vertical, 6)
                            .background(.primary.opacity(0.09), in: Capsule())
                    }
                    .accessibilityLabel("Write to \(item.name)")
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .privacySensitive()
        .widgetURL(destination ?? NativeRoute.chooseHeinzel.url)
    }

    private func talk(_ count: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array((item.talk ?? []).suffix(count).enumerated()), id: \.offset) { _, said in
                Text(said.by == "you" ? "You: \(said.words)" : said.words).font(.subheadline).lineLimit(3).quiet()
            }
            HeinzelLine(item: item, now: entry.date, lines: 6).font(.title3).padding(.top, 4)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.top, 6)
    }

    private var bare: some View {
        VStack(alignment: .leading, spacing: 8) {
            HeinzelPortrait(item: item, size: 60)
            Text(item.name).font(.title3.weight(.semibold)).lineLimit(2).minimumScaleFactor(0.8)
            HeinzelLine(item: item, now: entry.date, lines: 1, words: false).font(.headline)
            AsOf(entry: entry)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .privacySensitive()
        .widgetURL(destination ?? NativeRoute.chooseHeinzel.url)
    }
}

/// A card with nothing to show says what it is for and what a tap does.
private struct EmptyCard: View {
    enum Reason { case nobody, unknown, locked, loading }
    let reason: Reason
    @Environment(\.widgetFamily) private var family

    static func reason(_ entry: ActivityEntry, redacted: Bool) -> Reason? {
        if redacted { return .locked }
        if entry.loading { return .loading }
        guard let snapshot = entry.activity else { return .unknown }
        return snapshot.roster.isEmpty ? snapshot.heinzels == nil ? .unknown : .nobody : nil
    }

    private var words: (title: LocalizedStringKey, detail: LocalizedStringKey?) {
        switch reason {
        case .nobody: ("No Heinzel yet", "Tap to make your first one.")
        case .unknown: ("Who needs you?", "Open Heinzel once, then you see it here.")
        case .locked: ("Your Heinzels", "Unlock to see who needs you.")
        case .loading: ("Your Heinzels", nil)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            CrewMark(width: 52, height: 52)
            Spacer(minLength: 0)
            Text(words.title).font(.headline)
            if let detail = words.detail { Text(detail).font(.footnote).quiet().fixedSize(horizontal: false, vertical: true) }
        }
        .frame(maxWidth: .infinity, maxHeight: family == .systemLarge || family == .systemExtraLarge ? 150 : .infinity, alignment: .topLeading)
        .frame(maxHeight: .infinity, alignment: .topLeading)
        .accessibilityElement(children: .combine)
        // Fixed words and hz's own mark only: nothing here is private.
        .unredacted()
        .widgetURL(reason == .nobody || reason == .unknown ? NativeRoute.workspace.url : NativeRoute.chooseHeinzel.url)
    }
}

/// The first answer to give. The list of every Heinzel has its own widget.
private struct AttentionCard: View {
    let entry: ActivityEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.redactionReasons) private var redaction
    @Environment(\.showsWidgetContainerBackground) private var background
    @Environment(\.widgetRenderingMode) private var mode
    @Environment(\.isLuminanceReduced) private var dimmed

    private var compact: Bool { family == .systemSmall }
    private var focus: WidgetHeinzel? {
        if entry.waitingCount > 0 { return entry.waiting.first }
        return entry.activity?.roster.first { $0.state != "retired" && $0.activity == "working" }
    }
    private var heading: String {
        if entry.waitingCount == 1 { return "Needs you" }
        if entry.waitingCount > 1 { return "\(entry.waitingCount) waiting" }
        return entry.knowsChatQuestions ? "Nobody waiting" : "No open asks"
    }

    var body: some View {
        if let reason = EmptyCard.reason(entry, redacted: !redaction.isEmpty || dimmed),
           reason == .loading || reason == .locked || entry.waitingCount == 0 {
            EmptyCard(reason: reason)
        } else {
            VStack(alignment: .leading, spacing: 5) {
                if !compact || focus == nil {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Label(heading, systemImage: entry.waitingCount > 0 ? "bell.badge.fill" : "checkmark.circle")
                            .font(.subheadline.weight(.semibold)).lineLimit(1).widgetAccentable()
                        Spacer(minLength: 0)
                        if !compact { AsOf(entry: entry) }
                    }
                }
                if let item = focus {
                    if compact {
                        HStack(spacing: 7) {
                            HeinzelPortrait(item: item, size: 33)
                            VStack(alignment: .leading, spacing: 0) {
                                Text(item.name).font(.headline).lineLimit(1)
                                Text(heading).font(.caption).lineLimit(1).quiet()
                            }
                        }
                        focusLine(item)
                    } else {
                        HStack(spacing: 12) {
                            HeinzelPortrait(item: item, size: 60)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(item.name).font(.title3.weight(.semibold)).lineLimit(1)
                                focusLine(item)
                            }
                        }
                    }
                } else {
                    HStack(spacing: 10) {
                        CrewMark(width: compact ? 40 : 54, height: compact ? 40 : 54)
                        if !compact { Text("Open chats").font(.headline) }
                    }
                }
                Spacer(minLength: 0)
                if compact {
                    AsOf(entry: entry)
                } else {
                    HStack(spacing: 6) {
                        if let next = entry.waiting.dropFirst().first {
                            let destination = entry.chat(next)
                            Link(destination: destination) {
                                Text("Also waiting · \(next.name)").font(.footnote.weight(.semibold)).lineLimit(1)
                                    .frame(minHeight: 32, alignment: .leading).contentShape(Rectangle())
                            }
                            .accessibilityLabel(destination == NativeRoute.chooseHeinzel.url ? "Open the Heinzel picker" : "Open chat with \(next.name), also waiting")
                        }
                        Spacer(minLength: 0)
                        if background, mode == .fullColor, !dimmed, let scope = entry.activity?.workspaceScope,
                           let name = ActivityWidgetData.workspaceName(for: scope) {
                            Text(name).font(.caption).quiet().lineLimit(1)
                        }
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .privacySensitive()
            .widgetURL(entry.chat(focus))
        }
    }

    private func focusLine(_ item: WidgetHeinzel) -> some View {
        HeinzelLine(item: item, now: entry.date, lines: compact ? 3 : 2, words: background, showsSymbol: false)
            .font(compact ? .footnote : .subheadline)
    }
}

#if os(iOS)
/// The Lock Screen: how many wait and their names, never a word of a chat (ADR 0194).
private struct WaitingOnLockScreen: View {
    let entry: ActivityEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.redactionReasons) private var redaction

    @Environment(\.isLuminanceReduced) private var dimmed

    private var locked: Bool { dimmed || redaction.contains(.privacy) }
    private var privateContent: Bool { !dimmed && redaction.isEmpty && !entry.loading }
    private var waiting: [WidgetHeinzel] { privateContent ? entry.waiting : [] }
    private var count: Int { privateContent ? entry.waitingCount : 0 }
    private var known: Bool { privateContent && entry.knowsChatQuestions }
    private var symbol: String { count > 0 ? "bell.badge.fill" : known ? "checkmark.circle" : "bubble.left.and.bubble.right" }
    private var sentence: String {
        if !privateContent { return locked ? "Unlock for chats" : "Your Heinzels" }
        if let summary = ActivityWidgetData.waitingSummary(waiting.map(\.name), atLeast: count) { return summary }
        return known ? "Nobody waits for you" : entry.activity == nil ? "Open Heinzel once" : "No open asks"
    }

    private var spoken: String {
        guard privateContent else { return sentence }
        var label = sentence
        if count > 1, let first = waiting.first { label += ". Open chat with \(first.name)" }
        if let time = AsOf.time(entry) { label += ", as of \(time)" }
        return label
    }

    var body: some View {
        Group {
            if privateContent {
                content.privacySensitive()
            } else {
                // Only fixed words and an SF Symbol are ever passed into this public fallback.
                LockChatFallback(family: family, locked: locked).unredacted()
            }
        }
        .widgetURL(privateContent ? entry.chat(waiting.first) : NativeRoute.chooseHeinzel.url)
        .containerBackground(for: .widget) { Color.clear }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    @ViewBuilder private var content: some View {
        switch family {
        case .accessoryInline:
            let time = privateContent ? AsOf.time(entry) : nil
            Label(time.map { "\($0) · \(sentence)" } ?? sentence, systemImage: symbol).privacySensitive()
        case .accessoryCircular:
            ZStack {
                AccessoryWidgetBackground()
                VStack(spacing: -1) {
                    Image(systemName: symbol).font(count > 0 ? .caption : .title2)
                    if count > 0 {
                        Text("\(count)").font(.title2.weight(.semibold)).monospacedDigit()
                    }
                    if privateContent, let time = AsOf.time(entry) {
                        Text(time).font(.caption2).lineLimit(1).minimumScaleFactor(0.6).padding(.horizontal, 8)
                    }
                }
                .widgetAccentable()
            }
            .privacySensitive()
        default:
            HStack(spacing: 8) {
                Image(systemName: symbol).font(.title3).widgetAccentable().accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text(waiting.first?.name ?? sentence).font(.headline).lineLimit(1)
                    if let first = waiting.first {
                        Text(count > 1 ? "\(count) waiting" : first.troubled ? "Needs help" : "Needs your attention")
                            .font(.caption).lineLimit(1)
                    }
                    if privateContent { AsOf(entry: entry) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .privacySensitive()
        }
    }
}

private struct LockChatFallback: View {
    let family: WidgetFamily
    let locked: Bool

    var body: some View {
        let title = locked ? "Unlock for chats" : "Your Heinzels"
        let symbol = locked ? "lock.fill" : "bubble.left.and.bubble.right"
        switch family {
        case .accessoryCircular:
            ZStack {
                AccessoryWidgetBackground()
                Image(systemName: symbol).font(.title2)
            }
        case .accessoryInline:
            Label(title, systemImage: symbol)
        default:
            Label(title, systemImage: symbol).font(.headline).lineLimit(2)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
#endif

struct HeinzelChoice: AppEntity {
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Heinzel"
    static let defaultQuery = HeinzelChoiceQuery()

    let id: String
    let name: String

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(name)")
    }
}

struct HeinzelChoiceQuery: EntityStringQuery {
    @MainActor private func permittedSnapshot() async -> ActivityWidgetData? {
        let access = await WidgetTimelineRefresh.shared.refreshIfConfigured()
        return WidgetTimelineRefresh.shared.snapshot(access: access)
    }

    func entities(for identifiers: [String]) async throws -> [HeinzelChoice] {
        let snapshot = await permittedSnapshot()
        return identifiers.prefix(50).compactMap { identifier in
            let parts = identifier.split(separator: "/", omittingEmptySubsequences: false)
            guard parts.count == 2, NativeRoute.writeLink(workspace: String(parts[0]), id: String(parts[1])) != nil else { return nil }
            let scope = String(parts[0])
            guard snapshot?.workspaceScope == scope, let generation = snapshot?.generation else {
                return HeinzelChoice(id: identifier, name: String(localized: "Another workspace"))
            }
            // Keep the configured identity even if its catalog row disappears. A nil selection follows the last chat.
            let name = ActivityWidgetData.find(scope: scope, generation: generation, id: String(parts[1]))?.name
            return HeinzelChoice(id: identifier, name: name ?? String(localized: "Heinzel unavailable"))
        }
    }

    func suggestedEntities() async throws -> [HeinzelChoice] {
        guard let snapshot = await permittedSnapshot(), let scope = snapshot.workspaceScope, let generation = snapshot.generation else { return [] }
        return ActivityWidgetData.search(scope: scope, generation: generation).filter { $0.state != "retired" }.map { HeinzelChoice(id: scope + "/" + $0.id, name: $0.name) }
    }

    func entities(matching string: String) async throws -> [HeinzelChoice] {
        guard let snapshot = await permittedSnapshot(), let scope = snapshot.workspaceScope, let generation = snapshot.generation else { return [] }
        return ActivityWidgetData.search(scope: scope, generation: generation, query: string).filter { $0.state != "retired" }.map { HeinzelChoice(id: scope + "/" + $0.id, name: $0.name) }
    }
}

struct SelectHeinzelIntent: WidgetConfigurationIntent {
    static let title: LocalizedStringResource = "Choose a Heinzel"

    @Parameter(title: "Heinzel")
    var heinzel: HeinzelChoice?
}

private struct PinnedHeinzelEntry: TimelineEntry, Sendable {
    let date: Date
    let heinzel: WidgetHeinzel?
    let fresh: Bool
    let workspaceScope: String?
    let updatedAt: Date?
    let configured: Bool
    var otherWorkspace: String?
    var loading = false
    /// The state without a Heinzel in it: hz answered, and there is none yet.
    var nobody: ActivityWidgetData?

    var nextWake: Date? {
        guard fresh, let timestamp = heinzel?.nextWake else { return nil }
        let wake = Date(timeIntervalSince1970: timestamp)
        return wake > date ? wake : nil
    }
}

private struct PinnedTimelinePlan: Sendable {
    let entries: [PinnedHeinzelEntry]
    let refreshAt: Date?
}

private struct PinnedHeinzelProvider: AppIntentTimelineProvider, Sendable {
    func placeholder(in _: Context) -> PinnedHeinzelEntry {
        PinnedHeinzelEntry(date: .now, heinzel: nil, fresh: false, workspaceScope: nil,
                           updatedAt: nil, configured: false, loading: true)
    }

    func snapshot(for configuration: SelectHeinzelIntent, in context: Context) async -> PinnedHeinzelEntry {
        let date = Date.now
        if context.isPreview {
            return PinnedHeinzelEntry(date: date, heinzel: previewHeinzels(at: date).first, fresh: true,
                                      workspaceScope: nil, updatedAt: date, configured: true)
        }
        let snapshot = WidgetCredentialStore.enrollmentEnabled ? nil : ActivityWidgetData.read()?.shown(at: date)
        return entry(for: configuration, from: snapshot, at: date)
    }

    func timeline(for configuration: SelectHeinzelIntent, in context: Context) async -> Timeline<PinnedHeinzelEntry> {
        let access: WidgetTimelineAccess = context.isPreview ? .hidden : await WidgetTimelineRefresh.shared.refreshIfConfigured()
        let identifier = configuration.heinzel?.id
        let configured = configuration.heinzel != nil
        let plan = await MainActor.run { timelinePlan(identifier: identifier, configured: configured, access: access) }
        let policy: TimelineReloadPolicy = plan.refreshAt.map { .after($0) } ?? .never
        return Timeline(entries: plan.entries, policy: policy)
    }

    @MainActor func timelinePlan(identifier: String?, configured: Bool, access: WidgetTimelineAccess,
                                 read: () -> ActivityWidgetData? = ActivityWidgetData.read) -> PinnedTimelinePlan {
        let observed = WidgetTimelineRefresh.shared.snapshot(access: access, read: read)
        let date = Date.now
        let snapshot = access.mayDisplay(at: date) ? observed : nil
        let current = entry(identifier: identifier, configured: configured, from: snapshot, at: date)
        if let scope = snapshot?.workspaceScope, let identifier,
           identifier.hasPrefix(scope + "/") {
            ActivityWidgetData.requestDetails(for: String(identifier.dropFirst(scope.count + 1)), scope: scope)
        }
        var entries = [current]
        if let expiry = current.updatedAt?.addingTimeInterval(ActivityWidgetData.freshness), expiry > date, current.heinzel != nil {
            if let wake = current.nextWake, wake < expiry, access.mayDisplay(at: wake) {
                entries.append(entry(identifier: identifier, configured: configured, from: snapshot, at: wake))
            }
            entries.append(entry(identifier: identifier, configured: configured, from: snapshot, at: expiry))
        }
        if let expiry = access.ends(snapshot), expiry > date, !entries.contains(where: { $0.date == expiry }) {
            entries.append(entry(identifier: identifier, configured: configured, from: nil, at: expiry))
            entries.sort { $0.date < $1.date }
        }
        return PinnedTimelinePlan(entries: entries,
                                  refreshAt: access.refreshEnabled ? date.addingTimeInterval(WidgetTimelineRefresh.retryInterval) : nil)
    }

    private func entry(for configuration: SelectHeinzelIntent, from snapshot: ActivityWidgetData?, at date: Date) -> PinnedHeinzelEntry {
        entry(identifier: configuration.heinzel?.id, configured: configuration.heinzel != nil, from: snapshot, at: date)
    }

    /// Nobody chosen yet: the Heinzel that needs the person most, so that a new card shows something at once.
    private func entry(identifier: String?, configured: Bool, from snapshot: ActivityWidgetData?, at date: Date) -> PinnedHeinzelEntry {
        let scope = snapshot?.workspaceScope
        if !configured, let snapshot {
            let first = WidgetChatPanel.prioritized(snapshot.roster, now: date).first
            return PinnedHeinzelEntry(date: date, heinzel: first, fresh: snapshot.expiresAt > date, workspaceScope: scope,
                                      updatedAt: snapshot.updatedAt, configured: false,
                                      nobody: first == nil ? snapshot : nil)
        }
        var selectedID: String?
        let item = scope.flatMap { scope -> WidgetHeinzel? in
            guard let identifier, identifier.hasPrefix(scope + "/") else { return nil }
            let id = String(identifier.dropFirst(scope.count + 1))
            selectedID = id
            if let rich = snapshot?.roster.first(where: { $0.id == id }) { return rich }
            guard let generation = snapshot?.generation, let entry = ActivityWidgetData.find(scope: scope, generation: generation, id: id) else { return nil }
            return entry.widgetHeinzel
        }
        let updatedAt = selectedID.flatMap { id in snapshot?.observationTime(for: id) }
        return PinnedHeinzelEntry(date: date, heinzel: item, fresh: updatedAt.map { $0.addingTimeInterval(ActivityWidgetData.freshness) > date } == true,
                                  workspaceScope: scope, updatedAt: updatedAt,
                                  configured: configured, otherWorkspace: ActivityWidgetData.otherWorkspace(identifier, current: scope))
    }
}

private struct PinnedHeinzelWidget: Widget {
    var body: some WidgetConfiguration {
        AppIntentConfiguration(kind: ActivityWidgetData.pinnedKind, intent: SelectHeinzelIntent.self,
                               provider: PinnedHeinzelProvider()) { entry in
            PinnedHeinzelView(entry: entry).paperWidget()
        }
        .configurationDisplayName("One Heinzel")
        .description("The Heinzel you choose: what it wants, does or said last. Tap to be in its chat.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

private struct PinnedHeinzelView: View {
    let entry: PinnedHeinzelEntry
    @Environment(\.redactionReasons) private var redaction
    @Environment(\.widgetRenderingMode) private var mode
    @Environment(\.isLuminanceReduced) private var dimmed
    @Environment(\.showsWidgetContainerBackground) private var hasGround

    /// The same card as everywhere, for the one Heinzel.
    private var one: ActivityEntry {
        var activity = entry.heinzel.map { ActivityWidgetData(awake: 0, waiting: 0, updatedAt: entry.updatedAt ?? entry.date, heinzels: [$0]) }
        activity?.workspaceScope = entry.workspaceScope
        return ActivityEntry(date: entry.date, activity: activity ?? entry.nobody, fresh: entry.fresh, loading: entry.loading)
    }

    var body: some View {
        if let reason = EmptyCard.reason(one, redacted: !redaction.isEmpty || dimmed) {
            if let source = entry.otherWorkspace {
                let hideName = !redaction.isEmpty || mode == .vibrant || dimmed || (mode == .fullColor && !hasGround)
                if !hideName, let name = ActivityWidgetData.workspaceName(for: source) {
                    WidgetLauncher(title: "On \(name)", detail: "Open Workspaces", symbol: workspaceSymbol)
                        .privacySensitive()
                        .widgetURL(NativeRoute.workspaces.url)
                } else {
                    // Fixed words only. A tap still opens the picker when the name is private.
                    WidgetLauncher(title: "Another workspace", detail: "Open Workspaces", symbol: workspaceSymbol)
                        .unredacted()
                        .widgetURL(NativeRoute.workspaces.url)
                }
            } else if entry.configured, reason == .nobody || reason == .unknown, entry.workspaceScope != nil {
                WidgetLauncher(title: "Not here any more", detail: "Hold this card to choose another Heinzel.",
                               symbol: "person.crop.circle.badge.questionmark")
                    .widgetURL(NativeRoute.chooseHeinzel.url)
            } else {
                EmptyCard(reason: reason)
            }
        } else if let item = entry.heinzel {
            OneHeinzelCard(item: item, entry: one, wake: entry.nextWake)
        }
    }
}

private struct HeinzelStatus: View {
    let item: WidgetHeinzel
    let font: Font

    private var symbol: String { Self.symbol(item) }

    static func symbol(_ item: WidgetHeinzel) -> String {
        if item.state == "retired" { return "archivebox" }
        if item.state == "proposed", item.activity == nil || item.activity == "idle" { return "sparkle" }
        switch item.activity {
        case "working": return "bolt.fill"
        case "waiting_for_you": return "bell.badge"
        case "waiting_on_others": return "hourglass"
        case "proud": return "checkmark.circle"
        case "asleep": return "moon.zzz"
        case "paused": return "pause.circle"
        case "overloaded", "stuck": return "exclamationmark.circle"
        default: return "circle"
        }
    }

    var body: some View {
        Label {
            Text(item.status)
        } icon: {
            Image(systemName: symbol).accessibilityHidden(true)
        }
        .font(font)
    }
}

private struct HeinzelChooserWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: ActivityWidgetData.chooserKind, provider: ActivityProvider()) { entry in
            HeinzelChooserView(entry: entry)
                .widgetURL(NativeRoute.chooseHeinzel.url)
                .paperWidget()
        }
        .configurationDisplayName("Heinzel Picker")
        .description("Choose which Heinzel to chat with each time you tap.")
        .supportedFamilies([.systemSmall])
    }
}

private struct HeinzelChooserView: View {
    let entry: ActivityEntry
    @Environment(\.redactionReasons) private var redaction

    private var faces: [WidgetHeinzel] {
        guard !entry.loading, redaction.isEmpty else { return [] }
        return Array((entry.activity?.roster ?? []).filter { $0.state != "retired" }.prefix(4))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if faces.count > 1 {
                LazyVGrid(columns: Array(repeating: GridItem(.fixed(46), spacing: 8), count: 2), alignment: .leading, spacing: 4) {
                    ForEach(faces) { HeinzelPortrait(item: $0, size: 44) }
                }
                .privacySensitive()
            } else {
                CrewMark(width: 72, height: 72)
            }
            Spacer(minLength: 0)
            if faces.count > 1 { AsOf(entry: entry) }
            HStack(spacing: 4) {
                Text("Talk to…").font(.headline)
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.footnote.weight(.semibold)).quiet()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Choose a Heinzel to talk to")
    }
}

private struct HeinzelRosterWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: ActivityWidgetData.rosterKind, provider: ActivityProvider()) { entry in
            HeinzelRosterView(entry: entry).paperWidget()
        }
        .configurationDisplayName("Your Heinzels")
        .description("Who waits for you and for what, who is at work, and what each said last. Tap one to be in its chat.")
        .supportedFamilies([.systemSmall, .systemMedium, .systemLarge, .systemExtraLarge])
    }
}

private struct HeinzelRosterView: View {
    let entry: ActivityEntry
    @Environment(\.widgetFamily) private var family
    @Environment(\.redactionReasons) private var redaction

    @Environment(\.isLuminanceReduced) private var dimmed

    // Who waits comes first; the server's order stays within each group, so rows do not shuffle.
    private var items: [WidgetHeinzel] { WidgetChatPanel.prioritized(entry.activity?.roster ?? [], now: entry.date) }
    private var all: Int { max(items.count, entry.activity?.rosterCount ?? 0) }

    var body: some View {
        if let reason = EmptyCard.reason(entry, redacted: !redaction.isEmpty || dimmed) {
            EmptyCard(reason: reason)
        } else if family == .systemSmall || items.count == 1 {
            OneHeinzelCard(item: items[0], entry: entry, others: all - 1)
        } else {
            list
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .widgetURL(NativeRoute.chooseHeinzel.url)
                .accessibilityElement(children: .contain)
                .accessibilityLabel("Heinzels")
        }
    }

    @ViewBuilder private var list: some View {
        switch family {
        case .systemMedium:
            ViewThatFits(in: .vertical) {
                rows(3, lines: 2, spacing: 4)
                rows(3, lines: 1, spacing: 4)
                rows(2, lines: 2, spacing: 4)
                rows(2, lines: 1, spacing: 6)
                rows(1, lines: 1, spacing: 6)
            }
        case .systemExtraLarge:
            VStack(alignment: .leading, spacing: 10) {
                headline
                ViewThatFits(in: .vertical) {
                    columns(5, lines: 2)
                    columns(6, lines: 1)
                    columns(5, lines: 1, waiting: 2)
                    columns(5, lines: 1)
                    columns(4, lines: 1)
                    columns(3, lines: 1)
                    columns(1, lines: 1)
                }
            }
        default:
            VStack(alignment: .leading, spacing: 10) {
                headline
                ViewThatFits(in: .vertical) {
                    rows(6, lines: 2, spacing: 8)
                    rows(5, lines: 2, spacing: 8)
                    rows(4, lines: 2, spacing: 8)
                    rows(4, lines: 1, spacing: 8)
                    rows(2, lines: 1, spacing: 8)
                    rows(1, lines: 1, spacing: 8)
                }
            }
        }
    }

    private var headline: some View {
        HStack(spacing: 8) {
            Text(summary).font(.headline).lineLimit(1).widgetAccentable()
            Spacer(minLength: 0)
            Link(destination: NativeRoute.writePrompt.url) {
                Label("Write", systemImage: "square.and.pencil").font(.footnote.weight(.semibold))
                    .padding(.horizontal, 12).padding(.vertical, 6)
                    .background(.primary.opacity(0.09), in: Capsule())
            }
            .accessibilityLabel("Write to a Heinzel")
        }
    }

    private var summary: String {
        if let summary = ActivityWidgetData.waitingSummary(entry.waiting.map(\.name), atLeast: entry.waitingCount) { return summary }
        let working = items.filter { $0.state != "retired" && $0.activity == "working" }
        guard let first = working.first else { return "Your Heinzels" }
        return working.count == 1 ? "\(first.name) is at work" : "\(working.count) are at work"
    }

    private func rows(_ count: Int, lines: Int, spacing: CGFloat) -> some View {
        VStack(alignment: .leading, spacing: spacing) {
            ForEach(items.prefix(count)) { HeinzelRow(item: $0, entry: entry, lines: lines) }
                .fixedSize(horizontal: false, vertical: true)
            footer(shown: min(count, items.count))
        }
    }

    /// `waiting`: the lines of one that waits, so that its question is not cut while there is room.
    private func columns(_ perColumn: Int, lines: Int, waiting: Int? = nil) -> some View {
        let display = WidgetRosterColumns(items: items, totalCount: entry.activity?.rosterCount, rowsPerColumn: perColumn)
        return VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 24) {
                ForEach(display.columns.indices, id: \.self) { column in
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(display.columns[column]) { item in
                            HeinzelRow(item: item, entry: entry, lines: item.waits(at: entry.date) ? waiting ?? lines : lines)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            footer(shown: all - display.remaining)
        }
    }

    @ViewBuilder private func footer(shown: Int) -> some View {
        let more = all - shown
        if more > 0 || !entry.fresh {
            Spacer(minLength: 0)
            HStack(alignment: .lastTextBaseline, spacing: 8) {
                if more > 0 {
                    Link(destination: NativeRoute.chooseHeinzel.url) {
                        Text("View all \(all)").font(.caption.weight(.semibold))
                    }
                    .accessibilityLabel("View all \(all) Heinzels")
                }
                Spacer(minLength: 0)
                AsOf(entry: entry)
            }
            .privacySensitive()
        }
    }
}

private struct CrewMark: View {
    let width: CGFloat
    let height: CGFloat

    var body: some View {
        Image("HeinzelCrew")
            .resizable()
            .widgetAccentedRenderingMode(.fullColor)
            .scaledToFit()
            .frame(width: width, height: height)
            .accessibilityHidden(true)
    }
}

private struct HeinzelPortrait: View {
    let item: WidgetHeinzel
    let size: CGFloat

    var body: some View {
        Group {
            if let image = item.portraitImage {
                // A face is known by its colours: in one tint all of them were the same dark shape.
                image.resizable().widgetAccentedRenderingMode(.fullColor).scaledToFit()
            } else {
                initial
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// Until the app has drawn the face: the first letter on the colour of a cap, the same for this Heinzel each time.
    private var initial: some View {
        let caps: [Color] = [
            Color(red: 0.71, green: 0.33, blue: 0.18), Color(red: 0.12, green: 0.48, blue: 0.44), Color(red: 0.36, green: 0.42, blue: 0.51),
            Color(red: 0.45, green: 0.30, blue: 0.70), Color(red: 0.55, green: 0.38, blue: 0.08), Color(red: 0.16, green: 0.45, blue: 0.20),
        ]
        let cap = caps[item.id.unicodeScalars.reduce(0) { ($0 + Int($1.value)) % caps.count }]
        return ZStack {
            Circle().fill(cap).padding(size * 0.06)
            Text(String(item.name.prefix(1)).uppercased())
                .font(.system(size: size * 0.45, weight: .semibold, design: .rounded))
                .foregroundStyle(.white)
        }
    }
}

private struct PaperWidget: ViewModifier {
    @Environment(\.colorScheme) private var colorScheme
    @Environment(\.widgetRenderingMode) private var renderingMode

    func body(content: Content) -> some View {
        let dark = colorScheme == .dark
        let paper = dark ? Color(red: 0.10, green: 0.15, blue: 0.13) : Color(red: 0.97, green: 0.95, blue: 0.90)
        let ink = dark ? Color(red: 0.96, green: 0.94, blue: 0.88) : Color(red: 0.15, green: 0.23, blue: 0.20)
        return content
            .foregroundStyle(renderingMode == .fullColor ? ink : Color.primary)
            .containerBackground(for: .widget) { paper }
    }
}

private extension View {
    func paperWidget() -> some View { modifier(PaperWidget()) }
}

/// The gallery's example, before anything of the person's own is there.
private func previewHeinzels(at date: Date) -> [WidgetHeinzel] {
    func example(_ id: String, _ name: String, _ activity: String, _ says: String, by: String = "heinzel",
                 minutes: Double, question: Bool = false) -> WidgetHeinzel {
        WidgetHeinzel(id: id, name: name, state: "awake", activity: activity, asks: question ? 1 : 0, lastApproved: nil,
                      nextWake: nil, portrait: nil, says: says, saidBy: by,
                      saidAt: date.addingTimeInterval(-minutes * 60).timeIntervalSince1970, question: question)
    }
    return [
        example("hz-00000000000000000000000000", "Mika", "waiting_for_you", "Shall I book the train at 9:12?", minutes: 4, question: true),
        example("hz-00000000000000000000000001", "Nora", "working", "Find three gifts for a six-year-old", by: "you", minutes: 1),
        example("hz-00000000000000000000000002", "Sam", "idle", "Dinner for eight is planned. The list is in your notes.", minutes: 55),
    ]
}

private struct SoundscapeEntry: TimelineEntry {
    let date: Date
    let state: SoundscapeWidgetState?
    var showingInfo = false
}

private struct SoundscapeProvider: TimelineProvider {
    func placeholder(in _: Context) -> SoundscapeEntry {
        SoundscapeEntry(date: .now, state: nil)
    }

    func getSnapshot(in context: Context, completion: @escaping (SoundscapeEntry) -> Void) {
        completion(current(medium: context.family == .systemMedium))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<SoundscapeEntry>) -> Void) {
        let entry = current(medium: context.family == .systemMedium)
        completion(Timeline(entries: [entry], policy: .after(entry.date.addingTimeInterval(60))))
    }

    private func current(medium: Bool) -> SoundscapeEntry {
        // Capture the face once per fresh entry, rather than reading defaults during rendering.
        SoundscapeEntry(date: .now, state: SoundscapeWidgetState.read(),
                        showingInfo: SoundscapeWidgetFace.isShowingInfo(medium: medium))
    }
}

private struct SoundscapeWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: "HeinzelSoundscape", provider: SoundscapeProvider()) { entry in
            SoundscapeWidgetContainer(entry: entry).paperWidget()
        }
        .contentMarginsDisabled()
        .configurationDisplayName("Soundscape")
        .description("Control Soundscape, choose tracks, watch video and see saved track availability.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

private struct SoundscapeWidgetContainer: View {
    let entry: SoundscapeEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        SoundscapeWidgetView(state: entry.state, family: family, showingInfo: entry.showingInfo)
    }
}

private struct SoundscapeWidgetView: View {
    let state: SoundscapeWidgetState?
    let family: WidgetFamily
    let showingInfo: Bool
    /// The poster file; nil reads the one the app saved for the state.
    var artworkFile: URL? = nil

    private var medium: Bool { family == .systemMedium }
    private var big: Bool { family == .systemLarge || family == .systemExtraLarge }
    @ScaledMetric(relativeTo: .headline) private var largeArtwork: CGFloat = 96
    @Environment(\.dynamicTypeSize) private var typeSize
    private var repeatMode: String {
        guard let mode = state?.repeatMode, ["Off", "Album", "Track"].contains(mode) else { return "—" }
        return mode
    }

    private var title: String {
        state.flatMap { $0.title.isEmpty ? nil : $0.title } ?? "Soundscape"
    }

    private var album: SoundscapeAlbum { state?.album ?? .first }

    private var repeatActive: Bool { SoundscapeRepeat.isActive(repeatMode) }

    private var canControlPlayback: Bool {
        guard let state else { return false }
        return state.playing || state.canPlaySaved || (state.selectedID != nil && state.origin != "none")
    }

    var body: some View {
        Group {
            if showingInfo { information } else if big { bigPlayer } else { player }
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private var player: some View {
        HStack(spacing: medium ? 10 : 0) {
            if medium {
                artworkControl
                    .frame(maxWidth: 104, maxHeight: .infinity)
            }
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 4) {
                    if !medium { artworkControl.frame(width: 44, height: 44) }
                    VStack(alignment: .leading, spacing: 1) {
                        Text(album.title)
                            .font(.caption.weight(.semibold))
                            .lineLimit(2)
                            .minimumScaleFactor(0.75)
                        Text("By \(SoundscapeAlbum.artist)")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if medium { faceControl(showInfo: true) }
                }
                HStack(spacing: 0) {
                    Link(destination: SoundscapeLink.picker) {
                        HStack(spacing: 3) {
                            if state?.selectedID != nil, medium, title.hasSuffix(" (Extended Version)") {
                                VStack(alignment: .leading, spacing: 0) {
                                    Text(String(title.dropLast(" (Extended Version)".count)))
                                        .font(.caption.weight(.semibold)).lineLimit(1)
                                    Text("Extended Version").font(.caption2).lineLimit(1)
                                }
                            } else {
                                Text(state?.selectedID == nil ? "Choose track" : title)
                                    .font(.caption.weight(.semibold)).lineLimit(1)
                            }
                            Image(systemName: "chevron.down").font(.caption2)
                        }
                        .frame(maxWidth: .infinity, minHeight: medium ? 30 : 24, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .accessibilityLabel(state?.selectedID == nil ? "Choose track" : "Choose track: \(title)")
                    if !medium { faceControl(showInfo: true) }
                }
                progressControl
                transport
            }
        }
        .padding(.horizontal, medium ? 8 : 6)
        .padding(.vertical, 4)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    /// The player of the large Music and chat widget: artwork beside the controls above the chats (large), artwork
    /// over the controls in its own column (extra large). The info face stays on the small and medium widget.
    private var bigPlayer: some View {
        Group {
            if family == .systemExtraLarge {
                VStack(alignment: .leading, spacing: 12) {
                    artworkControl.frame(maxWidth: .infinity, maxHeight: .infinity)
                    bigDetails
                }
            } else {
                HStack(alignment: .center, spacing: 14) {
                    // Above 120 pt, or with accessibility text, the art would push the chats out of the widget.
                    if !typeSize.isAccessibilitySize {
                        artworkControl.frame(width: min(largeArtwork, 120), height: min(largeArtwork, 120))
                    }
                    bigDetails
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var bigDetails: some View {
        VStack(alignment: .leading, spacing: 4) {
            // Large stacks the player over the chats, so only the track title fits there.
            if family == .systemExtraLarge {
                Text("\(album.title) · \(SoundscapeAlbum.artist)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Link(destination: SoundscapeLink.picker) {
                HStack(spacing: 4) {
                    Text(state?.selectedID == nil ? "Choose a track" : title)
                        .font(.headline)
                        .lineLimit(family == .systemExtraLarge ? 2 : 1)
                        .multilineTextAlignment(.leading)
                    Image(systemName: "chevron.down").font(.caption2)
                }
                .frame(maxWidth: .infinity, minHeight: family == .systemExtraLarge ? 32 : 24, alignment: .leading)
                .contentShape(Rectangle())
            }
            .accessibilityLabel(state?.selectedID == nil ? "Choose track" : "Choose track: \(title)")
            progressControl
            transport
        }
    }

    private func faceControl(showInfo: Bool) -> some View {
        Button(intent: SetSoundscapeFaceIntent(medium: medium, showInfo: showInfo)) {
            Image(systemName: showInfo ? "info.circle" : "xmark")
                .font(.system(size: 14))
                .frame(width: showInfo && !medium ? 28 : 44, height: showInfo && !medium ? 26 : 44)
                .contentShape(Rectangle())
        }
        .accessibilityLabel(showInfo ? "Track information" : "Back to player")
    }

    private var durationLabel: String {
        guard let duration = state?.duration, duration.isFinite, duration > 0 else {
            return "Duration unknown"
        }
        return time(duration)
    }

    private var transferActive: Bool {
        validCount && !fullySaved && (state?.phase == "downloading" || state?.phase == "paused")
    }

    private var information: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .top, spacing: 0) {
                VStack(alignment: .leading, spacing: 2) {
                    Link(destination: SoundscapeLink.artist) {
                        Text("By Latent Heinzels").underline()
                            .font(.system(size: 10))
                            .frame(maxWidth: .infinity, minHeight: 24, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel("Latent Heinzels band page")
                    Text(title).font(.caption.weight(.semibold)).lineLimit(2)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                faceControl(showInfo: false)
            }
            Text(album.title).font(.system(size: 10)).lineLimit(2)
            HStack(spacing: 4) {
                Text(durationLabel).font(.caption2).monospacedDigit()
                if let id = state?.selectedID, state?.canWatch == true {
                    Button(intent: WatchSoundscapeIntent(trackID: id)) {
                        Label("Watch", systemImage: "video").font(.caption2)
                    }
                    .accessibilityLabel("Watch video: \(title)")
                }
            }
            Spacer(minLength: 0)
            HStack(spacing: 0) {
                downloadSummary
                    .frame(maxWidth: .infinity, alignment: .leading)
                if transferActive {
                    if state?.phase == "paused" {
                        Button(intent: SoundscapeTransferIntent(action: .resume)) {
                            transferIcon("play.fill")
                        }
                        .accessibilityLabel("Resume download")
                    } else {
                        Button(intent: SoundscapeTransferIntent(action: .pause)) {
                            transferIcon("pause.fill")
                        }
                        .accessibilityLabel("Pause download")
                    }
                    Button(intent: SoundscapeTransferIntent(action: .cancel)) {
                        transferIcon("stop.fill")
                    }
                    .accessibilityLabel("Cancel download")
                }
            }
            .frame(minHeight: 44)
        }
        .padding(8)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
    }

    private func transferIcon(_ symbol: String) -> some View {
        Image(systemName: symbol).font(.system(size: 14))
            .frame(width: medium ? 44 : 32, height: 44)
            .contentShape(Rectangle())
    }

    @ViewBuilder private var downloadSummary: some View {
        if fullySaved {
            // "Offline" read as lost connectivity; this is local availability (4rro0).
            Label("Downloaded", systemImage: "arrow.down.circle.fill")
                .font(.system(size: 10))
                .help("Saved on this device, plays without a connection")
                .accessibilityLabel("Downloaded")
                .accessibilityHint("Saved on this device, plays without a connection")
        } else if validCount, let state {
            VStack(alignment: .leading, spacing: 1) {
                Text(downloadStatus)
                Text("\(state.verified)/\(state.total)").monospacedDigit()
                if state.phase == "cancelled" {
                    Text("Saved files kept")
                }
            }
                .font(.system(size: 10))
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Album download: \(state.verified) of \(state.total) files verified, \(downloadStatus)\(state.phase == "cancelled" ? ", saved files kept" : "")")
        } else if state?.phase == "cancelled" {
            Text("Cancelled · Saved files kept. File count unknown.")
                .font(.system(size: 10))
        } else {
            Text("Download status unknown").font(.system(size: 10))
        }
    }

    // The art sits on the card's own background (no panel fill) and keeps its colours when the desktop widget is
    // inactive or accented, where an opaque image was otherwise flattened into a grey square (8n26m). Its corners are
    // concentric with the widget's.
    // A square cover fills its square edge to edge; an upright poster stands whole in it, on the card, without bars
    // (e42gs).
    @ViewBuilder private var artwork: some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let url = artworkFile ?? state?.artworkURL {
                    #if os(macOS)
                    if let image = NSImage(contentsOf: url) {
                        cornered(Image(nsImage: image).resizable().widgetAccentedRenderingMode(.fullColor).scaledToFit(),
                                 upright: image.size.height > image.size.width)
                    } else { artworkPlaceholder }
                    #else
                    if let image = UIImage(contentsOfFile: url.path) {
                        cornered(Image(uiImage: image).resizable().widgetAccentedRenderingMode(.fullColor).scaledToFit(),
                                 upright: image.size.height > image.size.width)
                    } else { artworkPlaceholder }
                    #endif
                } else { artworkPlaceholder }
            }
            .accessibilityHidden(true)
    }

    /// A square follows the card's corners. On an upright poster those would cut into its lettering, so it gets small
    /// corners of its own.
    @ViewBuilder private func cornered(_ art: some View, upright: Bool) -> some View {
        if upright { art.clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous)) }
        else { art.clipShape(ContainerRelativeShape()) }
    }

    /// Large sizes fill the square with a tinted tile; a bare note in a big empty area read as unfinished.
    @ViewBuilder private var artworkPlaceholder: some View {
        if big {
            ZStack {
                Rectangle().fill(.primary.opacity(0.08))
                Image(systemName: "music.note").font(.system(size: 34, weight: .light)).foregroundStyle(.secondary)
            }
        } else {
            Image(systemName: "music.note")
        }
    }

    @ViewBuilder private var artworkControl: some View {
        if let id = state?.selectedID, state?.albumArtwork != true {
            Link(destination: SoundscapeLink.track(id)) { artwork }
                .accessibilityLabel("Open player: \(title)")
        } else {
            Link(destination: SoundscapeLink.picker) { artwork }
                .accessibilityLabel("Choose a track from \(album.title)")
        }
    }

    private var validCount: Bool {
        guard let state else { return false }
        return state.phase != "unavailable" && state.total > 0 && state.verified >= 0 && state.verified <= state.total
    }

    private var fullySaved: Bool {
        validCount && state?.verified == state?.total && state?.phase == "ready"
    }

    private var downloadFraction: Double? {
        guard let state, state.phase == "downloading", state.verified < state.total,
              let fraction = state.downloadFraction, fraction.isFinite, (0...1).contains(fraction) else { return nil }
        return fraction
    }

    @ViewBuilder private var elapsed: some View {
        if let state, let position = state.position, position.isFinite, position >= 0, state.selectedID != nil {
            if state.advancing, let origin = state.playbackOrigin, let duration = state.duration, duration > 0 {
                Text(timerInterval: origin...origin.addingTimeInterval(duration), countsDown: false)
                    .frame(maxWidth: 45, alignment: .leading)
            } else {
                Text(time(position))
            }
        } else {
            Text("—")
        }
    }

    private func time(_ seconds: Double) -> String {
        let bounded = Int(min(max(seconds, 0), 2_678_400))
        return "\(bounded / 60):\(String(format: "%02d", bounded % 60))"
    }

    private func positionBar(seconds: Double, duration: Double) -> some View {
        let fraction = min(max(seconds / duration, 0), 1)
        return GeometryReader { geometry in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.accentColor).frame(width: geometry.size.width * fraction)
            }
        }
        .accessibilityLabel("Track playback progress")
        .accessibilityValue(Text(fraction, format: .percent.precision(.fractionLength(0))))
    }

    // A widget is not re-rendered while it plays: only the system's timer views move, so the advancing bar is a
    // ProgressView over the track's interval. A paused or ended track needs no timer and keeps the static bar.
    @ViewBuilder private var playbackProgress: some View {
        if let state, state.selectedID != nil, let position = state.position, let duration = state.duration, duration > 0 {
            let running = state.advancing ? state.playbackOrigin.map { $0...$0.addingTimeInterval(duration) } : nil
            Group {
                if let running, running.upperBound > .now {
                    ProgressView(timerInterval: running, countsDown: false,
                                 label: { EmptyView() }, currentValueLabel: { EmptyView() })
                        .progressViewStyle(.linear)
                        .labelsHidden()
                        .tint(.accentColor)
                        .accessibilityLabel("Track playback progress")
                } else {
                    positionBar(seconds: running == nil ? position : duration, duration: duration)
                }
            }
            .frame(height: 4)
            .clipShape(Capsule())
        }
    }

    private var timeline: some View {
        VStack(spacing: 2) {
            ZStack(alignment: .bottomLeading) {
                Capsule().fill(.primary.opacity(0.12))
                    .frame(height: 4)
                    .overlay { playbackProgress }
                    .frame(maxHeight: .infinity, alignment: .top)
                if let downloadFraction {
                    GeometryReader { geometry in
                        Capsule().fill(.yellow)
                            .frame(width: geometry.size.width * downloadFraction, height: 2)
                            .frame(maxHeight: .infinity, alignment: .bottom)
                    }
                    .padding(.horizontal, 3)
                }
            }
            .frame(height: 6)
            HStack(spacing: 2) {
                elapsed
                Spacer(minLength: 0)
                if let downloadFraction {
                    Text(downloadFraction, format: .percent.precision(.fractionLength(0)))
                        .accessibilityLabel("Downloading album")
                        .accessibilityValue(Text(downloadFraction, format: .percent))
                }
                Spacer(minLength: 0)
                Text(state?.duration.map(time) ?? "—")
            }
            .font(.caption2)
            .monospacedDigit()
        }
        .frame(maxWidth: .infinity, minHeight: 27)
        .contentShape(Rectangle())
    }

    @ViewBuilder private var progressControl: some View {
        if let id = state?.selectedID {
            Link(destination: SoundscapeLink.track(id)) { timeline }
                .accessibilityLabel("Open track position: \(title)")
                .accessibilityHint("Opens the player to adjust playback position")
                .accessibilityValue(progressDescription)
        } else {
            Link(destination: SoundscapeLink.picker) { timeline }
                .accessibilityLabel("Choose a track")
        }
    }

    private var progressDescription: String {
        let progress = state?.position.map { "\(time($0)) of \(durationLabel)" } ?? "Playback time unavailable"
        guard let downloadFraction else { return progress }
        return "\(progress), downloading album \(downloadFraction.formatted(.percent))"
    }

    private var downloadStatus: String { SoundscapeDownload.status(state?.phase) }

    private var transport: some View {
        HStack(spacing: 0) {
            Button(intent: PreviousSoundscapeIntent()) {
                Image(systemName: "backward.end.fill").font(.system(size: 14))
                    .frame(minWidth: 0, maxWidth: .infinity)
                    .frame(height: 44)
                    .contentShape(Rectangle())
            }
            .disabled(state?.canPrevious != true)
            .accessibilityLabel("Previous track")
            Button(intent: ToggleSoundscapeIntent()) {
                Image(systemName: state?.playing == true ? "pause.fill" : "play.fill")
                    .font(.system(size: 23, weight: .semibold))
                    .frame(height: 44)
                    .frame(minWidth: 0, maxWidth: .infinity)
                    .background(.primary.opacity(0.08), in: Capsule())
                    .frame(height: 44)
                    .contentShape(Rectangle())
            }
            .disabled(!canControlPlayback)
            .accessibilityLabel(state?.playing == true ? "Pause Soundscape" : "Play Soundscape")
            Button(intent: NextSoundscapeIntent()) {
                Image(systemName: "forward.end.fill").font(.system(size: 14))
                    .frame(minWidth: 0, maxWidth: .infinity)
                    .frame(height: 44)
                    .contentShape(Rectangle())
            }
            .disabled(state?.canNext != true)
            .accessibilityLabel("Next track")
            repeatControl
        }
        .disabled(state == nil)
    }

    private var repeatControl: some View {
        Button(intent: RepeatSoundscapeIntent()) {
            Image(systemName: SoundscapeRepeat.symbol(repeatMode))
                .foregroundStyle(repeatActive ? Color.accentColor : Color.primary)
                .font(.system(size: 14, weight: repeatActive ? .bold : .regular))
                .frame(minWidth: 0, maxWidth: .infinity)
                .frame(height: 44)
                .contentShape(Rectangle())
        }
        .disabled(!canControlPlayback)
        .accessibilityLabel("Repeat")
        .accessibilityValue(repeatMode == "—" ? "Unavailable" : SoundscapeRepeat.label(repeatMode))
        .accessibilityHint("Cycles off, repeat all, repeat one")
    }
}

private struct MusicChatEntry: TimelineEntry {
    let date: Date
    let chat: ActivityEntry
    let music: SoundscapeWidgetState?
}

/// The status timeline unchanged (credential store, fencing, expiry, no extra fetch) plus the player state file
/// the Soundscape widget already reads.
private struct MusicChatProvider: TimelineProvider {
    private let activity = ActivityProvider()

    func placeholder(in context: Context) -> MusicChatEntry {
        let chat = activity.placeholder(in: context)
        return MusicChatEntry(date: chat.date, chat: chat, music: nil)
    }

    func getSnapshot(in context: Context, completion: @escaping (MusicChatEntry) -> Void) {
        activity.getSnapshot(in: context) { chat in
            completion(MusicChatEntry(date: chat.date, chat: chat, music: SoundscapeWidgetState.read()))
        }
    }

    func getTimeline(in context: Context, completion: @escaping @Sendable (Timeline<MusicChatEntry>) -> Void) {
        activity.getTimeline(in: context) { timeline in
            let music = SoundscapeWidgetState.read()
            completion(Timeline(entries: timeline.entries.map { MusicChatEntry(date: $0.date, chat: $0, music: music) },
                                policy: timeline.policy))
        }
    }
}

private struct MusicChatWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: ActivityWidgetData.musicChatKind, provider: MusicChatProvider()) { entry in
            MusicChatContainer(entry: entry).paperWidget()
        }
        .configurationDisplayName("Music and Chat")
        .description("Play Soundscape and open your Heinzels’ chats, the ones waiting for you first.")
        .supportedFamilies([.systemLarge, .systemExtraLarge])
    }
}

private struct MusicChatContainer: View {
    let entry: MusicChatEntry
    @Environment(\.widgetFamily) private var family

    var body: some View { MusicChatView(entry: entry, family: family) }
}

private struct MusicChatView: View {
    let entry: MusicChatEntry
    let family: WidgetFamily
    var artworkFile: URL? = nil

    var body: some View {
        if family == .systemExtraLarge {
            HStack(alignment: .top, spacing: 20) {
                player.frame(maxWidth: .infinity, maxHeight: .infinity)
                Divider()
                ChatColumn(entry: entry.chat, wide: true).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        } else {
            VStack(alignment: .leading, spacing: 10) {
                player.fixedSize(horizontal: false, vertical: true)
                Divider()
                ChatColumn(entry: entry.chat, wide: false)
            }
        }
    }

    private var player: some View {
        SoundscapeWidgetView(state: entry.music, family: family, showingInfo: false, artworkFile: artworkFile)
    }
}

/// Whom to talk to, from the status snapshot: message text is not in it (see WidgetChatPanel).
private struct ChatColumn: View {
    let entry: ActivityEntry
    let wide: Bool
    @Environment(\.redactionReasons) private var redaction

    @Environment(\.isLuminanceReduced) private var dimmed

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            header
            if entry.loading || !redaction.isEmpty || dimmed {
                Text(entry.loading ? "One moment" : "Unlock to see who needs you.").font(.subheadline).quiet().unredacted()
            } else {
                ViewThatFits(in: .vertical) {
                    content(limit: WidgetChatPanel.rowLimit(wide: wide))
                    content(limit: WidgetChatPanel.rowLimit(wide: wide) - 1)
                    content(limit: WidgetChatPanel.rowLimit(wide: wide) - 2)
                    content(limit: 2)
                    content(limit: 1)
                    Link(destination: NativeRoute.chooseHeinzel.url) {
                        Text(LocalizedStringKey(WidgetChatPanel.Copy.openChats)).font(.subheadline.weight(.semibold))
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var header: some View {
        HStack(spacing: 8) {
            Label(LocalizedStringKey(WidgetChatPanel.Copy.title), systemImage: "bubble.left.and.bubble.right")
                .font(.headline)
                .widgetAccentable()
            Spacer(minLength: 0)
            Link(destination: NativeRoute.writePrompt.url) {
                Label(LocalizedStringKey(WidgetChatPanel.Copy.newChat), systemImage: "square.and.pencil")
                    .font(.subheadline.weight(.semibold))
                    .frame(minWidth: 44, minHeight: 28)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("Write a prompt")
            .accessibilityHint("Choose a Heinzel and write a prompt. Nothing is sent until you review it.")
        }
    }

    private func content(limit: Int) -> some View {
        let panel = WidgetChatPanel(snapshot: entry.activity, fresh: entry.fresh, signedOut: entry.signedOut,
                                    limit: limit)
        return VStack(alignment: .leading, spacing: 4) {
            switch panel.state {
            case .chats:
                ForEach(panel.rows) { row($0) }
                Spacer(minLength: 0)
                HStack(alignment: .bottom, spacing: 8) {
                    if panel.remaining > 0 {
                        Link(destination: NativeRoute.chooseHeinzel.url) {
                            Text(WidgetChatPanel.Copy.more(panel.remaining)).font(.caption.weight(.semibold))
                        }
                        .accessibilityLabel("View all Heinzels")
                    }
                    if entry.activity != nil {
                        Spacer(minLength: 0)
                        AsOf(entry: entry)
                    }
                }
                .privacySensitive()
            case .empty:
                notice(WidgetChatPanel.Copy.emptyTitle, detail: WidgetChatPanel.Copy.emptyDetail,
                       destination: NativeRoute.workspace.url)
            case .signedOut:
                notice(WidgetChatPanel.Copy.signedOutTitle, detail: WidgetChatPanel.Copy.signedOutDetail,
                       destination: NativeRoute.workspace.url)
            case .refresh:
                notice(WidgetChatPanel.Copy.signedOutTitle, detail: WidgetChatPanel.Copy.signedOutDetail,
                       destination: NativeRoute.workspace.url)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func notice(_ title: String, detail: String, destination: URL) -> some View {
        Link(destination: destination) {
            VStack(alignment: .leading, spacing: 4) {
                Text(LocalizedStringKey(title)).font(.subheadline.weight(.semibold))
                Text(LocalizedStringKey(detail)).font(.caption).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .contentShape(Rectangle())
        }
    }

    private func row(_ item: WidgetHeinzel) -> some View { HeinzelRow(item: item, entry: entry, face: 32) }
}
