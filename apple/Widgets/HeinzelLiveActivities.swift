#if os(iOS)
import ActivityKit
import AppIntents
import SwiftUI
import UIKit
import WidgetKit

/// The Lock Screen and Dynamic Island views of the two Live Activities (ADR 0182). They open the sealed state while
/// rendering; when that fails they say the generic line.
struct MeetingLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: MeetingActivity.self) { context in
            let content = context.attributes.open(context.state)
            if let object = content?.attention {
                CountdownBanner(object: object, workspace: context.attributes.scope, stale: context.isStale)
                    .widgetURL(NativeRoute.workspace.url)
            } else {
                MeetingBanner(meeting: MeetingPresentation(content, stale: context.isStale), id: context.attributes.id)
                    .liveBanner()
                    .widgetURL(NativeRoute.workspace.url)
            }
        } dynamicIsland: { context in
            let content = context.attributes.open(context.state)
            let meeting = MeetingPresentation(content, stale: context.isStale)
            let object = content?.attention
            let countdown = object.map { CountdownPresentation($0, now: CountdownPresentation.drawn($0, stale: context.isStale)) }
            let tint = countdown.flatMap { CountdownPalette.tint($0.shown.colour) }
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    if let object, let countdown {
                        CountdownPortrait(speaker: object.speaker, workspace: context.attributes.scope, size: countdown.heinzelSize)
                    } else {
                        Image(systemName: "calendar").font(.title2).foregroundStyle(LivePalette.accent)
                            .accessibilityHidden(true)
                    }
                }
                DynamicIslandExpandedRegion(.trailing) {
                    if let countdown {
                        CountdownClock(countdown: countdown).font(.title2.weight(.semibold))
                    } else {
                        MeetingClock(meeting: meeting).font(.title2.weight(.semibold))
                    }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    if let object, let countdown {
                        VStack(alignment: .leading, spacing: 8 - CountdownButtons.around) {
                            CountdownText(countdown: countdown)
                            CountdownButtons(object: object, countdown: countdown).padding(.bottom, -CountdownButtons.around)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    } else {
                        HStack(alignment: .center, spacing: 12) {
                            MeetingText(meeting: meeting)
                            Spacer(minLength: 0)
                            JoinLink(meeting: meeting, id: context.attributes.id)
                        }
                    }
                }
            } compactLeading: {
                CountdownMark(object: object, countdown: countdown, spoken: meeting.spoken, workspace: context.attributes.scope)
            } compactTrailing: {
                if let countdown {
                    CountdownClock(countdown: countdown).foregroundStyle(tint ?? .white).frame(maxWidth: 52)
                } else {
                    MeetingClock(meeting: meeting).frame(maxWidth: 52)
                }
            } minimal: {
                CountdownMark(object: object, countdown: countdown, spoken: meeting.spoken, workspace: context.attributes.scope)
            }
            .keylineTint(tint ?? LivePalette.accent)
            .widgetURL(NativeRoute.workspace.url)
        }
    }
}

private enum CountdownPalette {
    static let amber = Color(red: 0.96, green: 0.62, blue: 0.04)
    static let red = Color(red: 0.90, green: 0.28, blue: 0.30)
    static let glass = Color(red: 0.11, green: 0.14, blue: 0.20)

    static func tint(_ colour: AttentionColour) -> Color? {
        switch colour {
        case .none: nil
        case .amber: amber
        case .red: red
        }
    }

    /// `#rrggbb` as hz names a Heinzel's hat; the crew's teal otherwise.
    static func hat(_ hex: String) -> Color {
        let value = hex.wholeMatch(of: /#[0-9a-fA-F]{6}/) == nil ? 0x0F766E : Int(hex.dropFirst(), radix: 16) ?? 0x0F766E
        return Color(red: Double(value >> 16 & 255) / 255, green: Double(value >> 8 & 255) / 255,
                     blue: Double(value & 255) / 255)
    }
}

private struct CountdownBanner: View {
    let object: AttentionObject
    let workspace: String
    let stale: Bool

    var body: some View {
        let countdown = CountdownPresentation(object, now: CountdownPresentation.drawn(object, stale: stale))
        VStack(alignment: .leading, spacing: 10 - CountdownButtons.around) {
            HStack(alignment: .center, spacing: 10) {
                CountdownPortrait(speaker: object.speaker, workspace: workspace, size: countdown.heinzelSize)
                CountdownText(countdown: countdown)
                Spacer(minLength: 0)
                CountdownClock(countdown: countdown).font(.title2.weight(.semibold))
                    .foregroundStyle(CountdownPalette.tint(countdown.shown.colour) ?? .white)
            }
            CountdownButtons(object: object, countdown: countdown).padding(.bottom, -CountdownButtons.around)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .foregroundStyle(.white)
        .overlay {
            if let tint = CountdownPalette.tint(countdown.shown.colour) {
                ContainerRelativeShape().strokeBorder(tint, lineWidth: 3)
            }
        }
        .activityBackgroundTint(CountdownPalette.glass)
        .activitySystemActionForegroundColor(.white)
    }
}

private struct CountdownText: View {
    let countdown: CountdownPresentation

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(countdown.headline).font(.subheadline.weight(.semibold)).lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            if let detail = countdown.detail {
                HStack(spacing: 0) {
                    Text(detail.dropLast(countdown.detailEnd.count))
                    Text(countdown.detailEnd).layoutPriority(1)
                }
                .font(.caption).lineLimit(1).opacity(0.75)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(countdown.spoken)
    }
}

private struct CountdownClock: View {
    let countdown: CountdownPresentation

    var body: some View {
        switch countdown.clock {
        case .down(let target):
            timer(Text(timerInterval: min(Date.now, target)...target, countsDown: true))
        case .up(let target):
            HStack(spacing: 0) {
                Text("+")
                timer(Text(timerInterval: target...Date.distantFuture, countsDown: false))
            }
        case .at(let time):
            Text(time).monospacedDigit()
        case .none:
            EmptyView()
        }
    }

    /// A timer text takes all the width it is offered, so it is bounded.
    private func timer(_ text: Text) -> some View {
        text.monospacedDigit().multilineTextAlignment(.trailing).frame(maxWidth: 66, alignment: .trailing)
    }
}

private struct CountdownMark: View {
    let object: AttentionObject?
    let countdown: CountdownPresentation?
    let spoken: String
    let workspace: String

    var body: some View {
        if let object, let countdown {
            CountdownPortrait(speaker: object.speaker, workspace: workspace, size: countdown.compactSize)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(countdown.spoken)
        } else {
            Image(systemName: "calendar").foregroundStyle(LivePalette.accent).accessibilityLabel(spoken)
        }
    }
}

private struct CountdownButtons: View {
    /// A button is drawn 30 points high and takes a tap 44 points high: this much above it and below it.
    static let around: CGFloat = 7

    let object: AttentionObject
    let countdown: CountdownPresentation

    var body: some View {
        if !countdown.buttons.isEmpty || countdown.waiting != nil || countdown.muted != nil {
            HStack(spacing: 6) {
                ForEach(countdown.buttons) { button in control(button, primary: button.primary) }
                if let waiting = countdown.waiting {
                    Text(waiting).font(.caption).opacity(0.75)
                }
                Spacer(minLength: 0)
                if let muted = countdown.muted {
                    Button(intent: AttentionMuteIntent(id: object.id, on: !muted)) {
                        Image(systemName: muted ? "speaker.slash.fill" : "speaker.wave.2.fill")
                            .font(.footnote).frame(width: 32, height: 30)
                            .background(.white.opacity(0.18), in: Capsule())
                            .padding(.vertical, Self.around).padding(.horizontal, 6).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .padding(.horizontal, -6)
                    .accessibilityLabel(muted ? "Unmute" : "Mute")
                }
            }
        }
    }

    @ViewBuilder
    private func control(_ button: CountdownPresentation.Button, primary: Bool) -> some View {
        let label = Text(button.title)
            .font(.footnote.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.8)
            .padding(.horizontal, 10).frame(height: 30)
            .foregroundStyle(primary ? Color.black : Color.white)
            .background(primary ? Color.white : Color.white.opacity(0.18), in: Capsule())
            .padding(.vertical, Self.around).contentShape(Rectangle())
        if button.inPlace {
            Button(intent: AttentionActIntent(id: object.id, act: button.act, accept: button.accept, meeting: object.mark)) { label }
                .buttonStyle(.plain)
        } else if let url = LiveRoute.attention(id: object.id, act: button.act, meeting: object.mark) {
            Link(destination: url) { label }
        }
    }
}

/// The prototype's Heinzel, drawn in its 40 by 44 box with the speaker's hat.
private struct HeinzelFace: View {
    let hat: String
    let size: Double

    var body: some View {
        let colour = CountdownPalette.hat(hat)
        let skin = Color(red: 0.95, green: 0.79, blue: 0.65)
        let eye = Color(red: 0.11, green: 0.14, blue: 0.19)
        Canvas { context, canvas in
            context.scaleBy(x: canvas.width / 40, y: canvas.height / 44)
            func oval(_ x: Double, _ y: Double, _ rx: Double, _ ry: Double, _ fill: Color) {
                context.fill(Path(ellipseIn: CGRect(x: x - rx, y: y - ry, width: 2 * rx, height: 2 * ry)), with: .color(fill))
            }
            let cap = Path { path in
                path.move(to: CGPoint(x: 22, y: 1))
                path.addCurve(to: CGPoint(x: 34, y: 22), control1: CGPoint(x: 24, y: 9), control2: CGPoint(x: 30, y: 16))
                path.addLine(to: CGPoint(x: 6, y: 22))
                path.addCurve(to: CGPoint(x: 22, y: 1), control1: CGPoint(x: 11, y: 17), control2: CGPoint(x: 17, y: 10))
            }
            context.fill(cap, with: .color(colour))
            context.fill(Path(roundedRect: CGRect(x: 4.5, y: 20, width: 31, height: 4.5), cornerRadius: 2.2), with: .color(colour))
            oval(20, 28, 9, 9, skin)
            let beard = Path { path in
                path.move(to: CGPoint(x: 10.6, y: 29))
                path.addCurve(to: CGPoint(x: 20, y: 43.6), control1: CGPoint(x: 11, y: 40), control2: CGPoint(x: 17, y: 43.6))
                path.addCurve(to: CGPoint(x: 29.4, y: 29), control1: CGPoint(x: 23, y: 43.6), control2: CGPoint(x: 29, y: 40))
                path.addCurve(to: CGPoint(x: 10.6, y: 29), control1: CGPoint(x: 26, y: 32.6), control2: CGPoint(x: 14, y: 32.6))
            }
            context.fill(beard, with: .color(.white))
            oval(16, 27, 1.5, 1.9, eye)
            oval(24, 27, 1.5, 1.9, eye)
            oval(20, 30.6, 2.5, 2.5, Color(red: 0.89, green: 0.61, blue: 0.47))
        }
        .frame(width: size, height: size * 1.1)
        .accessibilityHidden(true)
    }
}

struct WorkLiveActivity: Widget {
    /// Local work deliberately uses only the crew mark. A portrait, a name or even a personalized question
    /// could identify the chat to a bystander. A missing or revoked pairing must not route to the current chat.
    private struct Display {
        let content: WorkContent?
        let workspace: String?
        let work: WorkPresentation
        let card: LocalWorkCard?
        let link: URL

        init(_ context: ActivityViewContext<WorkActivity>) {
            let local = context.attributes.id.hasPrefix("work-")
            let scope = context.attributes.workspace
            let activation = ActivityWidgetData.currentActivation()
            let allowed = !local || (scope != nil && activation?.scope == scope &&
                activation.map { !ActivityWidgetData.wasRefused($0.id) } == true)
            let opened = allowed ? context.attributes.open(context.state) : nil
            if local {
                let bound = opened?.receipt != nil && opened?.receipt?.activation == activation?.id &&
                    opened?.receipt?.workspace == scope ? opened : nil
                let ticket: UUID? = {
                    guard !context.isStale, let bound, let receipt = bound.receipt, let activation, let scope,
                          bound.destination(ticket: receipt.ticket, workspace: scope, activation: activation.id, now: .now) != nil
                    else { return nil }
                    return receipt.ticket
                }()
                card = LocalWorkCard(bound, available: ticket != nil)
                link = ticket.map(LiveRoute.localWork) ?? NativeRoute.workspaces.url
                content = nil
            } else {
                card = nil
                link = LiveRoute.work(opened, workspace: scope)
                content = opened
            }
            work = WorkPresentation(content, stale: context.isStale)
            workspace = scope
        }

        @MainActor func portrait(_ size: CGFloat) -> LivePortrait { LivePortrait(content, workspace: workspace, size: size) }
    }

    var body: some WidgetConfiguration {
        ActivityConfiguration(for: WorkActivity.self) { context in
            let display = Display(context)
            Group {
                if let card = display.card { LocalWorkCardView(card: card) }
                else { WorkBanner(work: display.work, portrait: display.portrait(40)) }
            }
            .liveBanner()
            .widgetURL(display.link)
        } dynamicIsland: { context in
            let display = Display(context)
            let work = display.work
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    if display.card == nil { display.portrait(40) }
                }
                DynamicIslandExpandedRegion(.trailing) {
                    if display.card == nil { WorkClock(work: work).font(.title3.weight(.semibold)) }
                }
                DynamicIslandExpandedRegion(.bottom) {
                    if let card = display.card { LocalWorkCardView(card: card) }
                    else { WorkText(work: work).frame(maxWidth: .infinity, alignment: .leading) }
                }
            } compactLeading: {
                SpokenPortrait(portrait: display.portrait(22), spoken: display.card?.spoken ?? work.spoken)
            } compactTrailing: {
                if let card = display.card {
                    if let since = card.since {
                        Text(timerInterval: since...Date.distantFuture, countsDown: false).monospacedDigit().frame(maxWidth: 52)
                    } else { Image(systemName: card.symbol).accessibilityLabel(card.title) }
                } else { WorkClock(work: work).frame(maxWidth: 52) }
            } minimal: {
                SpokenPortrait(portrait: display.portrait(22), spoken: display.card?.spoken ?? work.spoken)
            }
            .keylineTint(LivePalette.accent)
            .widgetURL(display.link)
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
        } else if work.phase == .received {
            Image(systemName: "envelope.fill").accessibilityLabel("Message received")
        } else if work.phase == nil {
            Image(systemName: "arrow.clockwise").accessibilityLabel(work.status)
        }
    }
}

/// The countdown's speaker as the widgets draw it: the roster portrait of the speaking Heinzel for this workspace;
/// the prototype's face in its hat when an older hz names no session; otherwise the crew mark, never another face.
private struct CountdownPortrait: View {
    let speaker: AttentionObject.Speaker
    let workspace: String
    let size: Double

    var body: some View {
        if let session = speaker.session {
            let snapshot = ActivityWidgetData.read()
            let image = snapshot?.workspaceScope == workspace
                ? snapshot?.roster.first { $0.id == session }?.portraitImage : nil
            (image ?? Image("HeinzelCrew"))
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .accessibilityHidden(true)
        } else {
            HeinzelFace(hat: speaker.hat, size: size)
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

// The fixture renders this same native view offscreen, without opening a workspace or requesting an activity.
import SwiftUI

struct LocalWorkCardView: View {
    let card: LocalWorkCard
    @Environment(\.colorScheme) private var scheme

    private var accent: Color {
        if card.waiting {
            return scheme == .dark ? Color(red: 1, green: 0.79, blue: 0.48) : Color(red: 0.50, green: 0.27, blue: 0.06)
        }
        return scheme == .dark ? Color(red: 0.61, green: 0.84, blue: 0.71) : Color(red: 0.12, green: 0.38, blue: 0.27)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 7) {
                Image(systemName: card.symbol).foregroundStyle(accent)
                Text("Heinzel").font(.subheadline.weight(.semibold))
                Spacer(minLength: 4)
                if let since = card.since {
                    Text(timerInterval: since...Date.distantFuture, countsDown: false)
                        .font(.subheadline.monospacedDigit()).multilineTextAlignment(.trailing).frame(maxWidth: 76)
                        .accessibilityLabel("Elapsed work time")
                        .accessibilityValue(Text(timerInterval: since...Date.distantFuture, countsDown: false))
                }
            }
            Text(card.title).font(.headline).fixedSize(horizontal: false, vertical: true)
            ViewThatFits(in: .horizontal) {
                HStack {
                    detail.fixedSize()
                    Spacer(minLength: 10)
                    action.fixedSize()
                }
                VStack(alignment: .leading, spacing: 4) { detail; action }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isLink)
    }

    @ViewBuilder private var detail: some View {
        if let text = card.detail, !text.isEmpty {
            Text(text).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }

    private var action: some View {
        HStack(spacing: 4) {
            Text(card.action)
            Image(systemName: "chevron.forward").font(.caption2.weight(.bold)).accessibilityHidden(true)
        }
        .font(.caption.weight(.semibold)).foregroundStyle(accent)
    }
}
