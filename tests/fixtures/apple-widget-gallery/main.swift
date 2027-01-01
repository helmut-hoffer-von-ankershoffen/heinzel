/// Every chat widget in every size and state, drawn to one PNG each. Fictional Heinzels and words.
@main @MainActor private struct Gallery {
    typealias Said = (name: String, long: String, activity: String, says: String, by: String, minutes: Double, question: Bool, wants: String)
    static let people: [Said] = [
        ("Mika", "Reise nach Kopenhagen im Frühling", "idle", "Shall I book the train at 9:12, or do you want to sleep in?", "heinzel", 4, true, ""),
        ("Nora", "Vereinskasse und Mitgliederliste", "working", "Which three gifts fit a six-year-old who likes dinosaurs?", "you", 1, false, ""),
        ("Sam", "Donaudampfschifffahrtsgesellschaft", "proud", "Dinner for eight is planned. The shopping list is in your notes, with the shop for each thing.", "heinzel", 0.5, false, ""),
        ("Lea", "The one that reads the school mails", "waiting_for_you", "I can look every morning at seven.", "heinzel", 62, false, "May it use more of your data?"),
        ("Kai", "Garten", "working", "Sort the photos of the summer", "you", 12, false, ""),
        ("Otto", "Otto", "asleep", "A report is ready.", "heinzel", 190, false, ""),
        ("Ida", "Ida", "idle", "The bill is right: 42 euros for eleven months.", "heinzel", 300, false, ""),
        ("Bruno", "Bruno", "stuck", "Read the long contract", "you", 1500, false, ""),
        ("Greta", "Greta", "idle", "That was all, thank you", "you", 1700, false, ""),
        ("Emil", "Emil", "idle", "", "heinzel", 0, false, ""),
        ("Frieda", "Frieda", "paused", "The next match is on Sunday at three.", "heinzel", 4400, false, ""),
        ("Jonas", "Jonas", "idle", "Seven words in Danish: hej, ja, nej, vand, brød, smør, ost.", "heinzel", 9000, false, ""),
        ("Marlene", "Marlene", "asleep", "Good night.", "heinzel", 9900, false, ""),
        ("Paul", "Paul", "waiting_on_others", "I wait for the reply of the hotel.", "heinzel", 12000, false, ""),
        ("Wilma", "Wilma", "idle", "It rains until four.", "heinzel", 20000, false, ""),
    ]

    static func snapshot(_ count: Int, now: Date, age: TimeInterval, long: Bool, faces: Bool, calm: Bool) -> ActivityWidgetData {
        var list = people.prefix(count).enumerated().map { index, one in
            WidgetHeinzel(id: "hz-" + String(repeating: "0", count: 24) + String(format: "%02d", index),
                          name: long ? one.long : one.name, state: "awake", activity: calm && ["waiting_for_you", "stuck"].contains(one.activity) ? "idle" : one.activity,
                          asks: one.wants.isEmpty || calm ? 0 : 1, lastApproved: nil, nextWake: index == 5 ? now.addingTimeInterval(3600).timeIntervalSince1970 : nil,
                          portrait: faces ? try? Data(contentsOf: URL(fileURLWithPath: facesDirectory + "/\(index)\(calm ? "-calm" : "").png")) : nil,
                          says: calm && one.question ? "Your seat is booked: the train at 9:12, coach 7." : one.says, saidBy: one.by, saidAt: now.addingTimeInterval(-one.minutes * 60 - age).timeIntervalSince1970,
                          wants: calm ? "" : one.wants, question: calm ? false : one.question,
                          wroteAt: now.addingTimeInterval(-Double(index) * 600 - age).timeIntervalSince1970)
        }
        if count == 1 {
            list[0].talk = [
                .init(by: "you", words: "I want to be in Hamburg by noon on Tuesday. Which train is best?"),
                .init(by: "heinzel", words: "Three fit: 8:12, 9:12 and 10:06. The one at 9:12 needs no change and has a quiet car."),
                .init(by: "you", words: "Good, not the early one."),
            ]
        }
        let asks = list.filter { ($0.asks ?? 0) > 0 }.count
        var data = ActivityWidgetData(awake: count, waiting: asks, updatedAt: now.addingTimeInterval(-age), heinzels: list)
        data.workspaceScope = String(repeating: "a", count: 64)
        data.rosterCount = count
        return data
    }

    /// Points on an iPhone of 6.3 inches and an iPad of 11.
    static func size(_ family: WidgetFamily) -> CGSize {
        switch family {
        case .systemMedium: CGSize(width: 364, height: 170)
        case .systemLarge: CGSize(width: 364, height: 382)
        case .systemExtraLarge: CGSize(width: 716, height: 344)
        case .systemSmall: CGSize(width: 170, height: 170)
        default: CGSize(width: 76, height: 76)
        }
    }

    #if os(iOS)
    static func withoutWords(_ snapshot: ActivityWidgetData) -> ActivityWidgetData {
        var silent = ActivityWidgetData(awake: snapshot.awake, waiting: snapshot.waiting, updatedAt: snapshot.updatedAt,
                                        heinzels: snapshot.roster.map { item in
            var item = item
            item.says = item.says == nil ? nil : "x"
            item.wants = item.wants?.isEmpty == false ? "x" : item.wants
            return item
        })
        silent.workspaceScope = snapshot.workspaceScope
        silent.rosterCount = snapshot.rosterCount
        return silent
    }

    static func pixels(_ entry: ActivityEntry, _ family: WidgetFamily, _ size: CGSize, container: Bool = false) -> Data {
        pixels(ActivityWidgetView(entry: entry), family, size, container: container)
    }

    static func pixels(_ card: some View, _ family: WidgetFamily, _ size: CGSize, container: Bool) -> Data {
        let view = card.frame(width: size.width, height: size.height)
            .environment(\.probeFamily, family).environment(\.probeContainer, container)
            .environment(\.widgetRenderingMode, .fullColor).environment(\.colorScheme, .dark)
        guard let image = ImageRenderer(content: view).cgImage, let data = image.dataProvider?.data else { fatalError("FAIL \(family)") }
        return data as Data
    }
    #endif

    static func main() {
        let arguments = CommandLine.arguments
        facesDirectory = arguments[1]
        let now = Date(timeIntervalSince1970: Date.now.timeIntervalSince1970.rounded(.down))
        func entry(_ count: Int, age: TimeInterval = 40, long: Bool = false, faces: Bool = true, calm: Bool = false) -> ActivityEntry {
            ActivityEntry(date: now, activity: snapshot(count, now: now, age: age, long: long, faces: faces, calm: calm), fresh: age < 300)
        }
        let states: [(String, ActivityEntry)] = [
            ("a-nobody", entry(0)), ("b-one", entry(1)), ("c-five", entry(5)), ("d-fifteen", entry(15)),
            ("e-long-names", entry(5, long: true)), ("f-nobody-waits", entry(4, calm: true)), ("g-hour-old", entry(5, age: 3600)),
            ("h-no-faces-yet", entry(5, faces: false)),
            ("i-never-set-up", ActivityEntry(date: now, activity: nil, fresh: false, signedOut: true)),
            ("j-loading", ActivityEntry(date: now, activity: nil, fresh: false, loading: true)),
        ]
        var shots: [Shot] = []
        func add(_ name: String, _ family: WidgetFamily, _ view: some View, mode: WidgetRenderingMode = .fullColor,
                 container: Bool = true, size other: CGSize? = nil) {
            shots.append(Shot(name: name, family: family, size: other ?? size(family), view: AnyView(view), mode: mode, container: container))
        }
        let letters: [(String, WidgetFamily)] = [("S", .systemSmall), ("M", .systemMedium), ("L", .systemLarge), ("XL", .systemExtraLarge)]
        for (state, one) in states {
            for (letter, family) in letters {
                add("list-\(letter)-\(state)", family, HeinzelRosterView(entry: one).paperWidget())
            }
            for (letter, family) in letters.prefix(2) {
                add("attention-\(letter)-\(state)", family, ActivityWidgetView(entry: one))
                add("write-\(letter)-\(state)", family, WritePromptWidgetView(entry: one))
                let chosen = one.activity?.roster.dropFirst(state == "c-five" ? 2 : 0).first
                let pinned = PinnedHeinzelEntry(date: now, heinzel: chosen, fresh: one.fresh, workspaceScope: one.activity?.workspaceScope,
                                                updatedAt: one.activity?.updatedAt, configured: state == "c-five", loading: one.loading,
                                                nobody: chosen == nil ? one.activity : nil)
                add("one-\(letter)-\(state)", family, PinnedHeinzelView(entry: pinned).paperWidget())
            }
            add("picker-S-\(state)", .systemSmall, HeinzelChooserView(entry: one).paperWidget())
            for (letter, family) in letters.suffix(2) {
                let music = MusicChatEntry(date: now, chat: one, music: nil)
                add("music-\(letter)-\(state)", family, MusicChatView(entry: music, family: family).paperWidget())
            }
            #if os(iOS)
            let wide = CGSize(width: 172, height: 76)
            add("lock-circle-\(state)", .accessoryCircular, ActivityWidgetView(entry: one), mode: .vibrant)
            add("lock-wide-\(state)", .accessoryRectangular, ActivityWidgetView(entry: one), mode: .vibrant, size: wide)
            add("lock-line-\(state)", .accessoryInline, ActivityWidgetView(entry: one), mode: .vibrant, size: CGSize(width: 240, height: 26))
            add("lock-write-\(state)", .accessoryRectangular, WritePromptWidgetView(entry: one), mode: .vibrant, size: wide)
            add("standby-\(state)", .systemSmall, ActivityWidgetView(entry: one), container: false)
            #endif
        }
        let available = entry(5)
        let scope = available.activity!.workspaceScope!
        let selected = available.activity!.roster[2].id
        let write = NativeRoute.writeLink(workspace: scope, id: selected)!
        precondition(NativeRoute(url: write) == .write(workspace: scope, id: selected))
        precondition(NativeRoute(url: URL(string: write.absoluteString + "?text=hello")!) == nil)
        precondition(NativeRoute(url: URL(string: write.absoluteString + "#send")!) == nil)
        let configured = available.addressed(to: scope + "/" + selected)
        let foreign = available.addressed(to: String(repeating: "b", count: 64) + "/" + selected)
        for (letter, family) in letters.prefix(2) {
            add("write-selected-\(letter)", family, WritePromptWidgetView(entry: configured))
            add("write-foreign-\(letter)", family, WritePromptWidgetView(entry: foreign))
        }
        let sleeping = entry(6)
        let scheduled = sleeping.addressed(to: scope + "/" + sleeping.activity!.roster[5].id)
        precondition(scheduled.writeWake == now.addingTimeInterval(3600))
        var stale = scheduled
        stale.fresh = false
        precondition(stale.writeWake == nil)
        let past = ActivityEntry(date: now.addingTimeInterval(3601), activity: scheduled.activity,
                                 writeChoice: scheduled.writeChoice, writeRecipient: scheduled.writeRecipient)
        precondition(past.writeWake == nil)
        add("write-wake-M", .systemMedium, WritePromptWidgetView(entry: scheduled))
        for (letter, family) in letters.prefix(2) {
            add("write-large-type-\(letter)", family,
                WritePromptWidgetView(entry: entry(6, age: 3600, long: true)).environment(\.dynamicTypeSize, .accessibility5),
                size: CGSize(width: family == .systemSmall ? 155 : 329, height: 155))
            add("write-redacted-\(letter)", family, WritePromptWidgetView(entry: configured).redacted(reason: .privacy))
            add("write-dimmed-\(letter)", family, WritePromptWidgetView(entry: configured).environment(\.isLuminanceReduced, true))
        }
        var malformed = available.activity!
        malformed.workspaceScope = "unknown"
        add("write-invalid-scope", .systemMedium, WritePromptWidgetView(entry: ActivityEntry(date: now, activity: malformed)))
        var retired = available.activity!
        retired.heinzels = [WidgetHeinzel(id: selected, name: "Former recipient", state: "retired", activity: nil,
                                          asks: nil, lastApproved: nil, nextWake: nil, portrait: nil)]
        let retiredEntry = ActivityEntry(date: now, activity: retired).addressed(to: scope + "/" + selected)
        add("write-retired", .systemMedium, WritePromptWidgetView(entry: retiredEntry))
        var reordered = available.activity!
        reordered.heinzels?.swapAt(1, 2)
        add("write-reordered-M", .systemMedium, WritePromptWidgetView(entry: ActivityEntry(date: now, activity: reordered)))
        add("write-standby-S", .systemSmall, WritePromptWidgetView(entry: available), container: false)
        let absent = entry(0).addressed(to: scope + "/" + selected)
        add("write-removed", .systemSmall, WritePromptWidgetView(entry: absent))
        var partial = ActivityWidgetData(awake: 5, waiting: 3, updatedAt: now, heinzels: [])
        partial.rosterCount = 5
        let missing = ActivityEntry(date: now, activity: partial)
        precondition(missing.waitingCount == 3 && !missing.hasCompleteRoster)
        partial.heinzels = entry(1).activity?.heinzels
        precondition(ActivityEntry(date: now, activity: partial).waitingCount == 4, "A chat question is separate from unseen asks")
        add("attention-M-partial", .systemMedium, ActivityWidgetView(entry: missing))
        #if os(iOS)
        add("lock-wide-partial", .accessoryRectangular, ActivityWidgetView(entry: missing), mode: .vibrant, size: CGSize(width: 172, height: 76))
        for (name, family) in [("circle", WidgetFamily.accessoryCircular), ("wide", .accessoryRectangular), ("line", .accessoryInline)] {
            add("lock-\(name)-private", family, ActivityWidgetView(entry: entry(5)).redacted(reason: .privacy),
                mode: .vibrant, size: CGSize(width: family == .accessoryCircular ? 76 : 172, height: family == .accessoryInline ? 26 : 76))
        }
        #endif
        for (letter, family) in letters {
            add("tinted-list-\(letter)", family, HeinzelRosterView(entry: entry(15)).paperWidget(), mode: .accented)
        }
        add("tinted-write-M", .systemMedium, WritePromptWidgetView(entry: entry(5)), mode: .accented)
        let tinted = entry(5)
        let pin = PinnedHeinzelEntry(date: now, heinzel: tinted.activity?.roster.first, fresh: true,
                                     workspaceScope: tinted.activity?.workspaceScope, updatedAt: now, configured: true)
        add("tinted-one-S", .systemSmall, PinnedHeinzelView(entry: pin).paperWidget(), mode: .accented)
        for (letter, family) in letters.prefix(2) {
            add("tinted-attention-\(letter)", family, ActivityWidgetView(entry: tinted), mode: .accented)
        }
        let long = entry(5, age: 3600, long: true)
        add("attention-S-stale-long", .systemSmall, ActivityWidgetView(entry: long))
        add("attention-S-stale-accessibility", .systemSmall, ActivityWidgetView(entry: long).environment(\.dynamicTypeSize, .accessibility1))
        var sparse = entry(15, calm: true).activity!
        sparse.heinzels?[12].question = nil
        let incomplete = ActivityEntry(date: now, activity: sparse)
        precondition(incomplete.hasCompleteRoster && !incomplete.knowsChatQuestions)
        add("attention-M-partial-words", .systemMedium, ActivityWidgetView(entry: incomplete))
        draw(shots, out: URL(fileURLWithPath: arguments[2]))
        #if os(iOS)
        // Where anybody near can read, a card looks the same with and without the words of the chats (ADR 0194).
        let spoken = entry(5), silent = ActivityEntry(date: now, activity: spoken.activity.map(withoutWords), fresh: spoken.fresh)
        let open: [(WidgetFamily, CGSize)] = [
            (.accessoryCircular, CGSize(width: 76, height: 76)), (.accessoryRectangular, CGSize(width: 172, height: 76)),
            (.accessoryInline, CGSize(width: 240, height: 26)), (.systemSmall, size(.systemSmall)),
        ]
        let another = available.addressed(to: scope + "/" + available.activity!.roster[1].id)
        precondition(pixels(WritePromptWidgetView(entry: spoken), .systemMedium, size(.systemMedium), container: true)
            != pixels(WritePromptWidgetView(entry: silent), .systemMedium, size(.systemMedium), container: true),
            "An unlocked Write card omits what the Heinzel needs")
        for (_, family) in letters.prefix(2) {
            let cards = [configured, another].map { WritePromptWidgetView(entry: $0) }
            let hidden = cards.map { pixels($0.redacted(reason: .privacy), family, size(family), container: true) }
            let dimmed = cards.map { pixels($0.environment(\.isLuminanceReduced, true), family, size(family), container: true) }
            precondition(hidden[0] == hidden[1] && dimmed[0] == dimmed[1], "A private Write card identifies its recipient")
        }
        for (family, size) in open {
            precondition(pixels(WritePromptWidgetView(entry: configured), family, size, container: false)
                == pixels(WritePromptWidgetView(entry: another), family, size, container: false),
                "A private Write widget reveals its configured recipient")
        }
        for (family, size) in open {
            precondition(pixels(spoken, family, size) == pixels(silent, family, size), "FAIL words of a chat on \(family)")
        }
        for (family, size) in open {
            let other = entry(4, calm: true)
            precondition(pixels(ActivityWidgetView(entry: spoken).redacted(reason: .privacy), family, size, container: false)
                == pixels(ActivityWidgetView(entry: other).redacted(reason: .privacy), family, size, container: false),
                "FAIL a private attention card reveals who waits on \(family)")
        }
        for (family, size) in open where family != .systemSmall {
            let expected = pixels(LockChatFallback(family: family, locked: true), family, size, container: false)
            precondition(expected == pixels(ActivityWidgetView(entry: spoken).redacted(reason: .privacy), family, size, container: false),
                         "FAIL locked fallback replaced with placeholders on \(family)")
            precondition(expected == pixels(ActivityWidgetView(entry: spoken).environment(\.isLuminanceReduced, true), family, size, container: false),
                         "FAIL Always-On fallback on \(family)")
        }
        for (_, family) in letters.dropFirst() {
            precondition(pixels(HeinzelRosterView(entry: spoken), family, size(family), container: false)
                == pixels(HeinzelRosterView(entry: silent), family, size(family), container: false),
                "FAIL words from the roster with its background removed on \(family)")
        }
        precondition(pixels(spoken, .systemSmall, size(.systemSmall), container: true)
            != pixels(silent, .systemSmall, size(.systemSmall), container: true), "FAIL the check sees no words anywhere")
        print("PASS: no words of a chat on the Lock Screen or in StandBy")
        // The same state, once of now and once not renewed for an hour: a card that looks the same hides its age.
        func ages(_ name: String, _ family: WidgetFamily, _ size: CGSize, container: Bool = true, _ card: (ActivityEntry) -> some View) {
            // With two who wait and with nobody: a card may draw its time only beside them.
            for calm in [false, true] {
                let looks = [true, false].map { fresh in
                    pixels(card(ActivityEntry(date: now, activity: entry(5, age: 3600, calm: calm).activity, fresh: fresh)), family, size, container: container)
                }
                precondition(looks[0] != looks[1], "FAIL no age on \(name)\(calm ? ", nobody waits" : "")")
            }
        }
        for (family, size) in open { ages("\(family) near anybody", family, size, container: false) { ActivityWidgetView(entry: $0) } }
        for (letter, family) in letters { ages("list-\(letter)", family, size(family)) { HeinzelRosterView(entry: $0).paperWidget() } }
        for (letter, family) in letters.prefix(2) { ages("write-\(letter)", family, size(family)) { WritePromptWidgetView(entry: $0) } }
        for (letter, family) in letters.suffix(2) {
            ages("music-\(letter)", family, size(family)) { MusicChatView(entry: MusicChatEntry(date: now, chat: $0, music: nil), family: family).paperWidget() }
        }
        ages("picker-S", .systemSmall, size(.systemSmall)) { HeinzelChooserView(entry: $0).paperWidget() }
        print("PASS: no state without its age")
        #endif
    }
}
