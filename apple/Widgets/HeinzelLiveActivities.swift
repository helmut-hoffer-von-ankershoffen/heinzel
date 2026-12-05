#if os(iOS)
import ActivityKit
import SwiftUI
import UIKit
import WidgetKit

/// The Lock Screen and Dynamic Island views of the two Live Activities (ADR 0182). They open the sealed state while
/// rendering; when that fails they say the generic line.
struct MeetingLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: MeetingActivity.self) { context in
            let meeting = MeetingPresentation(context.attributes.open(context.state), stale: context.isStale)
            MeetingBanner(meeting: meeting, id: context.attributes.id)
                .liveBanner()
                .widgetURL(NativeRoute.workspace.url)
        } dynamicIsland: { context in
            let meeting = MeetingPresentation(context.attributes.open(context.state), stale: context.isStale)
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Image(systemName: "calendar").font(.title2).foregroundStyle(LivePalette.accent)
                        .accessibilityHidden(true)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    MeetingClock(meeting: meeting).font(.title2.weight(.semibold))
                }
                DynamicIslandExpandedRegion(.bottom) {
                    HStack(alignment: .center, spacing: 12) {
                        MeetingText(meeting: meeting)
                        Spacer(minLength: 0)
                        JoinLink(meeting: meeting, id: context.attributes.id)
                    }
                }
            } compactLeading: {
                Image(systemName: "calendar").foregroundStyle(LivePalette.accent)
                    .accessibilityLabel(meeting.spoken)
            } compactTrailing: {
                MeetingClock(meeting: meeting).frame(maxWidth: 52)
            } minimal: {
                Image(systemName: "calendar").foregroundStyle(LivePalette.accent)
                    .accessibilityLabel(meeting.spoken)
            }
            .keylineTint(LivePalette.accent)
            .widgetURL(NativeRoute.workspace.url)
        }
    }
}

struct WorkLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: WorkActivity.self) { context in
            let content = context.attributes.open(context.state)
            let work = WorkPresentation(content, stale: context.isStale)
            let workspace = context.attributes.workspace
            WorkBanner(work: work, portrait: LivePortrait(content, workspace: workspace, size: 40))
                .liveBanner()
                .widgetURL(LiveRoute.work(content, workspace: workspace))
        } dynamicIsland: { context in
            let content = context.attributes.open(context.state)
            let work = WorkPresentation(content, stale: context.isStale)
            let workspace = context.attributes.workspace
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) { LivePortrait(content, workspace: workspace, size: 40) }
                DynamicIslandExpandedRegion(.trailing) { WorkClock(work: work).font(.title3.weight(.semibold)) }
                DynamicIslandExpandedRegion(.bottom) {
                    WorkText(work: work).frame(maxWidth: .infinity, alignment: .leading)
                }
            } compactLeading: {
                SpokenPortrait(portrait: LivePortrait(content, workspace: workspace, size: 22), spoken: work.spoken)
            } compactTrailing: {
                WorkClock(work: work).frame(maxWidth: 52)
            } minimal: {
                SpokenPortrait(portrait: LivePortrait(content, workspace: workspace, size: 22), spoken: work.spoken)
            }
            .keylineTint(LivePalette.accent)
            .widgetURL(LiveRoute.work(content, workspace: workspace))
        }
    }
}

private enum LivePalette {
    static let accent = Color(red: 0.55, green: 0.78, blue: 0.66)

    static func dynamic(light: (CGFloat, CGFloat, CGFloat), dark: (CGFloat, CGFloat, CGFloat)) -> Color {
        Color(UIColor { traits in
            let (red, green, blue) = traits.userInterfaceStyle == .dark ? dark : light
            return UIColor(red: red, green: green, blue: blue, alpha: 1)
        })
    }

    /// The widgets' paper and ink.
    static let paper = dynamic(light: (0.97, 0.95, 0.90), dark: (0.10, 0.15, 0.13))
    static let ink = dynamic(light: (0.15, 0.23, 0.20), dark: (0.96, 0.94, 0.88))
}

private extension View {
    func liveBanner() -> some View {
        padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .foregroundStyle(LivePalette.ink)
            .activityBackgroundTint(LivePalette.paper)
            .activitySystemActionForegroundColor(LivePalette.ink)
    }
}

private struct MeetingBanner: View {
    let meeting: MeetingPresentation
    let id: String

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: "calendar").font(.title2).accessibilityHidden(true)
            MeetingText(meeting: meeting)
            Spacer(minLength: 0)
            VStack(alignment: .trailing, spacing: 6) {
                MeetingClock(meeting: meeting).font(.title2.weight(.semibold))
                JoinLink(meeting: meeting, id: id)
            }
        }
    }
}

private struct MeetingText: View {
    let meeting: MeetingPresentation

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(meeting.title).font(.headline).lineLimit(2)
            if let detail = meeting.detail {
                Text(detail).font(.subheadline).lineLimit(1).opacity(0.8)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(meeting.spoken)
    }
}

private struct MeetingClock: View {
    let meeting: MeetingPresentation

    var body: some View {
        if let start = meeting.countdownTo {
            Text(timerInterval: min(Date.now, start)...start, countsDown: true)
                .monospacedDigit()
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 84, alignment: .trailing)
        } else if meeting.isNow {
            Text("Now")
        }
    }
}

private struct JoinLink: View {
    let meeting: MeetingPresentation
    let id: String

    var body: some View {
        if meeting.join, let url = LiveRoute.join(id: id) {
            Link(destination: url) {
                Text("Join")
                    .font(.subheadline.weight(.semibold))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .background(LivePalette.accent.opacity(0.3), in: Capsule())
            }
            .accessibilityLabel("Join the meeting")
        }
    }
}

private struct WorkBanner: View {
    let work: WorkPresentation
    let portrait: LivePortrait

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            portrait
            WorkText(work: work)
            Spacer(minLength: 0)
            WorkClock(work: work).font(.title3.weight(.semibold))
        }
    }
}

private struct WorkText: View {
    let work: WorkPresentation

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(work.phase == nil ? work.status : "\(work.name) · \(work.status)").font(.headline).lineLimit(1)
            if let detail = work.detail {
                Text(detail).font(.subheadline).lineLimit(2).opacity(0.8)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(work.spoken)
    }
}

private struct WorkClock: View {
    let work: WorkPresentation

    var body: some View {
        if let since = work.since {
            Text(timerInterval: since...Date.distantFuture, countsDown: false)
                .monospacedDigit()
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: 76, alignment: .trailing)
        } else if work.phase == .done {
            Image(systemName: "checkmark.circle.fill").accessibilityLabel("Done")
        } else if work.phase == .waiting {
            Image(systemName: "exclamationmark.circle.fill").accessibilityLabel("Waiting for you")
        }
    }
}

/// The portrait the widgets already hold for this workspace; the crew mark when there is none.
private struct LivePortrait: View {
    let image: Image?
    let size: CGFloat

    init(_ content: WorkContent?, workspace: String?, size: CGFloat) {
        let snapshot = content?.session == nil ? nil : ActivityWidgetData.read()
        image = workspace != nil && snapshot?.workspaceScope == workspace
            ? snapshot?.roster.first { $0.id == content?.session }?.portraitImage : nil
        self.size = size
    }

    var body: some View {
        (image ?? Image("HeinzelCrew"))
            .resizable()
            .scaledToFit()
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

/// Where the portrait is all that shows, it speaks for the whole activity.
private struct SpokenPortrait: View {
    let portrait: LivePortrait
    let spoken: String

    var body: some View {
        portrait
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(spoken)
    }
}
#endif
