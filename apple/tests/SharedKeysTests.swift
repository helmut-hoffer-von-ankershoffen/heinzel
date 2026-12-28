import Foundation
import Security
import Synchronization

/// Two and three made-up Macs that share one made-up iCloud Keychain: every key here is invented, no real keychain is
/// opened and no hz is started. The driver (tests/integration/apple_shared_keys_test.py) compiles it with
/// `apple/App/SharedKeys.swift` alone.
@main
struct SharedKeysTests {
    static let option = "keyed-models"
    static let first = "made-up-key-one-for-a-trial"
    static let second = "made-up-key-two-for-a-trial"

    /// iCloud Keychain: what one Mac writes, all of them read. It can refuse a write or a removal, answer nothing at
    /// all, or keep a key back.
    final class Cloud: SharedKeyStore {
        struct Content {
            var facts: [String: Data] = [:]
            var keys: [String: Data] = [:]
            var failing: String?
            /// How many of those writes still pass before the refusals begin.
            var passing = 0
            /// From the first refused write on, nothing can be read or written.
            var silences = false
            var silent = false
            /// A refused write is there all the same.
            var takesRefused = false
            /// What can't be removed for now.
            var stuck: String?
            var arriving = false
            var keyReads = 0
            /// Which of the next calls is refused, counting reads, writes and removals; nil once it was.
            var refusedCall: Int?

            /// Whether this call is the refused one.
            mutating func refuses() throws -> Bool {
                if silent { throw SharedKeyProblem.cloud }
                guard let left = refusedCall else { return false }
                refusedCall = left == 0 ? nil : left - 1
                if left == 0 { silent = silences }
                return left == 0
            }
        }
        let content = Mutex(Content())

        func all(_ shelf: SharedKeyShelf) throws -> [String: Data] {
            try content.withLock {
                if try $0.refuses() { throw SharedKeyProblem.cloud }
                return shelf == .facts ? $0.facts : $0.keys.mapValues { _ in Data() }
            }
        }
        func read(_ account: String, _ shelf: SharedKeyShelf) throws -> Data? {
            try content.withLock {
                if try $0.refuses() { throw SharedKeyProblem.cloud }
                if shelf == .facts { return $0.facts[account] }
                $0.keyReads += 1
                return $0.arriving ? nil : $0.keys[account]
            }
        }
        func write(_ account: String, _ data: Data, _ shelf: SharedKeyShelf) throws {
            try content.withLock {
                let refused = try $0.refuses()
                if let failing = $0.failing, account.hasPrefix(failing) {
                    if $0.passing == 0 {
                        $0.silent = $0.silences
                        if $0.takesRefused { $0.facts[account] = data }
                        throw SharedKeyProblem.cloud
                    }
                    $0.passing -= 1
                }
                if !refused || $0.takesRefused {
                    if shelf == .facts { $0.facts[account] = data } else { $0.keys[account] = data }
                }
                if refused { throw SharedKeyProblem.cloud }
            }
        }
        func remove(_ account: String, _ shelf: SharedKeyShelf) throws {
            try content.withLock {
                let refused = try $0.refuses()
                if let stuck = $0.stuck, account.hasPrefix(stuck) { throw SharedKeyProblem.cloud }
                if !refused || $0.takesRefused {
                    if shelf == .facts { $0.facts[account] = nil } else { $0.keys[account] = nil }
                }
                if refused { throw SharedKeyProblem.cloud }
            }
        }
        /// All is well again.
        func answers() {
            content.withLock {
                ($0.failing, $0.stuck, $0.silences, $0.silent, $0.takesRefused) = (nil, nil, false, false, false)
                $0.refusedCall = nil
            }
        }
        var facts: String { content.withLock { $0.facts.map { $0.key + String(decoding: $0.value, as: UTF8.self) }.joined() } }
        var keys: [String] { content.withLock { $0.keys.values.map { String(decoding: $0, as: UTF8.self) } } }
    }

    final class Login: SharedKeyLogin {
        struct Content {
            var key: String?
            var written: Date?
            var questions = 0
            var refuses = false
            /// macOS gives an error instead of an answer, as for a keychain it can't open.
            var silent = false
            /// After how many answers it begins to give errors.
            var answersLeft: Int?
        }
        let content = Mutex(Content())

        func written(_ place: SharedKeyPlace) throws -> Date? {
            try content.withLock {
                if let left = $0.answersLeft { ($0.answersLeft, $0.silent) = left == 0 ? (nil, true) : (left - 1, $0.silent) }
                if $0.silent { throw SharedKeyProblem.keychain }
                return $0.written
            }
        }
        func key(_ place: SharedKeyPlace) throws -> Data {
            try content.withLock {
                $0.questions += 1
                if $0.refuses { throw SharedKeyProblem.refused }
                guard let key = $0.key else { throw SharedKeyProblem.type }
                return Data(key.utf8)
            }
        }
        func put(_ key: String?, at date: Date) { content.withLock { $0.key = key; $0.written = key == nil ? nil : date } }
        var key: String? { content.withLock { $0.key } }
        var questions: Int { content.withLock { $0.questions } }
    }

    @MainActor static var clock = Date(timeIntervalSinceReferenceDate: 800_000_000)

    @MainActor final class Mac {
        let login = Login()
        var hz: [[String]] = []
        var hzFails = false
        /// hz does what it is asked and says that it failed, as when two removals meet.
        var hzMeetsAnother = false
        var keychain = true
        /// Called when hz is about to keep a key, before it does.
        var keeps: (() -> Void)?
        private(set) var keys: SharedKeys!

        init(_ name: String, _ cloud: Cloud) {
            keys = SharedKeys(store: cloud, login: login, machine: .init(id: "id-of-\(name)", name: name),
                              now: { SharedKeysTests.clock }) { [unowned self] arguments, input in
                hz.append(arguments)
                if arguments.contains("key-place") {
                    let place = SharedKeyPlace(option: option, title: "Keyed models", service: "keyed", name: "api-key", keychain: keychain)
                    return (0, try! JSONEncoder().encode(place))
                }
                precondition(arguments.suffix(3) == ["api-key", "--service", "keyed"], "only this Mac's own hz names the credential")
                if input != nil { keeps?() }
                if hzFails { return (1, Data()) }
                SharedKeysTests.clock += 1
                if !keychain { return (0, Data()) } // it keeps and removes elsewhere: the login keychain stays as it is
                login.put(input.map { String(decoding: $0, as: UTF8.self) }, at: SharedKeysTests.clock)
                return (hzMeetsAnother ? 1 : 0, Data())
            }
        }

        func facts() async -> SharedKeys.Facts { try! await keys.facts(option: option) }
        /// Nobody presses twice in one second.
        func press(_ act: SharedKeyPress.Act) -> UUID {
            SharedKeysTests.clock += SharedKeyPress.apart
            return keys.pressed(act, option: option)!
        }
        func share(_ typed: String? = nil) async throws {
            try await keys.share(option: option, typed: typed, press: press(.share))
        }
        func take() async throws { try await keys.take(option: option, press: press(.take)) }
        func back(everywhere: Bool) async throws {
            try await keys.takeBack(option: option, everywhere: everywhere, press: press(everywhere ? .everywhere : .back))
        }
    }

    @MainActor static func problem(_ act: () async throws -> Void) async -> SharedKeyProblem? {
        do { try await act(); return nil } catch { return error as? SharedKeyProblem }
    }

    @MainActor static func states(_ mac: Mac) async -> [String] {
        await mac.facts().copies.map { "\($0.name) \($0.state.rawValue)\($0.here ? " here" : "")" }
    }

    static func main() async {
        await onePressOnEachMac()
        await aNewerKey()
        await takenBackEverywhere()
        await takenBackButKeptHere()
        await aFailureWhileTakingBackKeepsTheKeyHere()
        await aFailureBetweenTwoKeysLeavesTheSwitch()
        await aRefusedEndThatIsThereKeepsTheKeyHere()
        await aFailureWhileTakingBackEverywhere()
        await aLineRefusedAfterAllIsRemoved()
        await anotherKeyIsNeverRemoved()
        await anAppThatEndedWhileItTookAKey()
        await aKeyTypedAfterATakeCutShortStays()
        await aSharedKeyStillGoesAfterATakeCutShort()
        await hzKeptItAndSaidNo()
        await aKeychainThatDoesNotAnswer()
        onlyNotFoundMeansNoEntry()
        await onlyTheLoginKeychain()
        await hzLooksElsewhereSince()
        await hzLooksElsewhereWhereItIsRemovedOnAll()
        await aTypedKeyIsTheSameOnEachMac()
        await aRefusalChangesNothing()
        await aFailureLeavesNothingBehind()
        await aFailedShareNeverCostsTheTypedKey()
        await anAppThatEndsBeforeItsLineIsRightKeepsTheKey()
        await aReplacedKeyThatStaysIsRemovedLater()
        await aFailureAtAnyCall()
        await onlyTheOwnPressCounts()
        await onlyOwnCredential()
        print("ok")
    }

    @MainActor static func onePressOnEachMac() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        clock += 60
        let before = await air.facts()
        precondition(before.offer == nil && before.here && before.copies.isEmpty)
        precondition(air.login.questions == 0, "looking asks nobody for a password")
        try! await air.share()
        precondition(air.login.questions == 1)
        let here = await air.facts()
        precondition(here.offer?.mine == true && here.offer?.used == true && here.offer?.newer == false)
        let there = await mini.facts()
        precondition(there.offer?.from == "Air" && there.offer?.at == clock && there.offer?.newer == true && !there.here)
        precondition(mini.login.key == nil, "nothing arrives without the press on that Mac")
        precondition(cloud.content.withLock { $0.keyReads } == 0, "no look at the list loads a key")
        try! await mini.take()
        precondition(mini.login.key == first)
        let after = await mini.facts()
        precondition(after.offer?.used == true && after.offer?.newer == false)
        let list = await states(air)
        precondition(list == ["Air uses here", "Mini uses"], "\(list)")
        // Where the key is, and where it never is.
        precondition(cloud.keys == [first] && !cloud.facts.contains(first))
        precondition(!(air.hz + mini.hz).joined().contains { $0.contains(first) }, "never in an argument")
        let told = String(decoding: try! JSONEncoder().encode(await air.facts()), as: UTF8.self)
        precondition(!told.contains(first) && !told.contains("api-key"), "the page gets facts")
    }

    @MainActor static func aNewerKey() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        clock += 3600
        air.login.put(second, at: clock) // hz kept the typed key first
        clock += 1
        try! await air.share(" \(second)\n")
        precondition(air.login.questions == 1, "a typed key needs no question")
        precondition(cloud.keys == [second], "the older key doesn't stay in iCloud")
        let there = await mini.facts()
        precondition(there.offer?.newer == true && there.offer?.used == false && there.here)
        precondition(mini.login.key == first, "it goes on with the old one until the press")
        let between = await states(air)
        precondition(between == ["Air uses here", "Mini older"], "\(between)")
        try! await mini.take()
        precondition(mini.login.key == second)
        // A key typed on the Mini later is newer than the shared one: it is not offered over it.
        clock += 3600
        mini.login.put("typed-on-the-mini", at: clock)
        let own = await mini.facts()
        precondition(own.offer?.newer == false && own.offer?.used == false)
        let list = await states(air)
        precondition(list == ["Air uses here", "Mini own"], "\(list)")
    }

    @MainActor static func takenBackEverywhere() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud), pro = Mac("Pro", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        clock += 60
        air.login.put(second, at: clock)
        try! await air.share(second)
        try! await pro.take() // the Mini still works with the older key
        clock += 3600
        try! await air.back(everywhere: true)
        let asked = clock
        precondition(air.login.key == nil && cloud.keys.isEmpty)
        let first = await states(air)
        precondition(first == ["Air gone here", "Mini waits", "Pro waits"], "\(first)")
        let waiting = await air.facts().copies.first { $0.name == "Mini" }
        precondition(waiting!.at.timeIntervalSince(asked) >= -2, "since when it waits")
        // The Mini slept; its hz fails at the first look and works at the second.
        clock += 86400
        mini.hzFails = true
        await mini.keys.settle()
        precondition(mini.login.key != nil)
        let still = await states(air)
        precondition(still.contains("Mini waits"))
        mini.hzFails = false
        await mini.keys.settle()
        precondition(mini.login.key == nil)
        let second = await states(air)
        precondition(second == ["Air gone here", "Mini gone", "Pro waits"], "\(second)")
        let late = await problem { try await mini.take() }
        precondition(late == .ended, "nothing is left to take")
        await pro.keys.settle()
        let third = await states(air)
        precondition(third == ["Air gone here", "Mini gone", "Pro gone"], "\(third)")
        // A new key later finds nobody still waiting.
        clock += 60
        air.login.put("made-up-key-three", at: clock)
        clock += 1
        try! await air.share("made-up-key-three")
        try! await mini.take()
        await mini.keys.settle()
        precondition(mini.login.key == "made-up-key-three")
    }

    @MainActor static func takenBackButKeptHere() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        try! await air.back(everywhere: false)
        await air.keys.settle()
        mini.hzMeetsAnother = true
        await mini.keys.settle()
        precondition(air.login.key == first && mini.login.key == nil && cloud.keys.isEmpty)
        let list = await states(air)
        precondition(list == ["Air own here", "Mini gone"], "\(list)")
    }

    /// The dialog said that this Mac keeps the key: so it does, wherever iCloud Keychain stopped answering. The page looks
    /// again at once, and that look removes keys that were taken back.
    @MainActor static func aFailureWhileTakingBackKeepsTheKeyHere() async {
        for (part, write, silences) in [("mac:", true, false), ("end:", true, false), ("end:", true, true),
                                        ("key:", false, false), ("offer:", false, false)] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            try! await mini.take()
            cloud.content.withLock { if write { $0.failing = part } else { $0.stuck = part }; $0.silences = silences }
            let failed = await problem { try await air.back(everywhere: false) }
            precondition(failed == .cloud, part)
            // The page looks again at once: with nothing to read it gets no facts.
            let during = try? await air.keys.facts(option: option)
            precondition(air.login.key == first && during?.here == (silences ? nil : true), "\(part) this Mac keeps the key")
            cloud.answers()
            clock += 300
            await air.keys.settle()
            precondition(air.login.key == first, "\(part) also at a later look")
            if write {
                // Nothing was taken back yet, the list says so, and the same button still does it.
                let list = await states(air)
                let offer = await air.facts().offer
                precondition(list == ["Air uses here", "Mini uses"] && offer?.used == true, "\(part) \(list)")
                try! await air.back(everywhere: false)
            }
            let list = await states(air)
            precondition(list == ["Air own here", "Mini waits"], "\(part) \(list)")
            precondition(cloud.keys.isEmpty, "\(part) no key stays in iCloud with no button to remove it")
            await mini.keys.settle()
            await air.keys.settle()
            precondition(air.login.key == first && mini.login.key == nil, part)
        }
    }

    /// A Mac that slept still has the key before this one, so two keys are ended. Where only one of them could be, this
    /// Mac still shares its key, says so, and the same button does the rest.
    @MainActor static func aFailureBetweenTwoKeysLeavesTheSwitch() async {
        // The keys' names are random: often enough that no order passes by luck.
        for round in 0..<24 {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            try! await mini.take()
            clock += 60
            air.login.put(second, at: clock)
            try! await air.share(second)
            cloud.content.withLock { $0.failing = "end:"; $0.passing = 1; $0.silences = round % 2 == 1 }
            let failed = await problem { try await air.back(everywhere: false) }
            precondition(failed == .cloud)
            cloud.answers()
            let facts = await air.facts()
            let list = await states(air)
            precondition(facts.offer?.used == true && list == ["Air uses here", "Mini waits"], "\(list)")
            try! await air.back(everywhere: false)
            await mini.keys.settle()
            await air.keys.settle()
            let after = await states(air)
            precondition(air.login.key == second && mini.login.key == nil && after == ["Air own here", "Mini gone"], "\(after)")
        }
    }

    /// iCloud Keychain may refuse the end of this Mac's key, answer nothing more, and have it all the same. The dialog said
    /// that this Mac keeps the key, so nothing counts it as shared again before that can be read.
    @MainActor static func aRefusedEndThatIsThereKeepsTheKeyHere() async {
        for silences in [false, true] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            try! await mini.take()
            cloud.content.withLock { $0.failing = "end:"; $0.takesRefused = true; $0.silences = silences }
            let failed = await problem { try await air.back(everywhere: false) }
            precondition(failed == .cloud)
            cloud.answers()
            await air.keys.settle()
            await mini.keys.settle()
            let list = await states(air)
            precondition(air.login.key == first && list == ["Air own here", "Mini gone"], "\(silences) \(list)")
            precondition(mini.login.key == nil && cloud.keys.isEmpty)
        }
    }

    /// Taken back everywhere, this Mac's copy goes too, at the next look at the latest, and none stays in iCloud.
    @MainActor static func aFailureWhileTakingBackEverywhere() async {
        for part in ["key:", "offer:"] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            try! await mini.take()
            cloud.content.withLock { $0.stuck = part }
            let failed = await problem { try await air.back(everywhere: true) }
            precondition(failed == .cloud, part)
            cloud.content.withLock { $0.stuck = nil }
            // Any Mac that looks clears it, also one that is not in the list.
            await Mac("Pro", cloud).keys.settle()
            precondition(cloud.keys.isEmpty, "\(part) no key stays in iCloud with no button to remove it")
            await air.keys.settle()
            let list = await states(air)
            precondition(air.login.key == nil && list == ["Air gone here", "Mini waits"], "\(part) \(list)")
        }
    }

    /// All is done but this Mac's line about it: that is no failure, and the other Macs read it after the next look.
    @MainActor static func aLineRefusedAfterAllIsRemoved() async {
        let cloud = Cloud(), air = Mac("Air", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        cloud.content.withLock { $0.failing = "mac:" }
        let failed = await problem { try await air.back(everywhere: true) }
        precondition(failed == nil && air.login.key == nil && cloud.keys.isEmpty)
        cloud.answers()
        await air.keys.settle()
        let list = await states(Mac("Pro", cloud))
        precondition(list == ["Air gone"], "\(list)")
    }

    @MainActor static func anotherKeyIsNeverRemoved() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        clock += 60
        mini.login.put("typed-on-the-mini", at: clock)
        try! await air.back(everywhere: true)
        await mini.keys.settle()
        precondition(mini.login.key == "typed-on-the-mini")
        let list = await states(air)
        precondition(list == ["Air gone here", "Mini own"], "\(list)")
        // A Mac that never took it is not touched, and not named.
        let pro = Mac("Pro", cloud)
        pro.login.put("typed-on-the-pro", at: clock)
        await pro.keys.settle()
        precondition(pro.login.key == "typed-on-the-pro")
    }

    /// It noted that it takes the key, and hz kept it or not: the time of the keychain's entry tells which.
    @MainActor static func anAppThatEndedWhileItTookAKey() async {
        for kept in [false, true] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            mini.login.put(second, at: clock)
            clock += 60
            air.login.put(first, at: clock)
            clock += 60
            try! await air.share()
            clock += 60
            var noted: [String: Data] = [:]
            let old = try! mini.login.written(.init(option: option, title: "", service: "", name: "", keychain: true))!
            mini.keeps = { noted = cloud.content.withLock { $0.facts } }
            try! await mini.take()
            cloud.content.withLock { $0.facts = noted } // as the app left it when it ended
            if !kept { mini.login.put(second, at: old) }
            clock += 60
            try! await air.back(everywhere: true)
            await mini.keys.settle()
            precondition(mini.login.key == (kept ? nil : second), "kept: \(kept)")
            let list = await states(mini)
            precondition(list == [kept ? "Mini gone here" : "Mini own here", "Air gone"], "\(list)")
        }
    }

    enum Cut: CaseIterable {
        /// iCloud Keychain refuses the line that says when hz kept the key, and answers again at the next look.
        case refused
        /// It still refuses at the next look, and answers only after another key was typed.
        case refusedForLonger
        /// The app ended when hz had kept the key.
        case ended
        /// The app ended there and was started again only after another key was typed.
        case endedForLonger
    }

    /// Whatever cut a take short: a key typed on that Mac afterwards is its own and stays, also one typed right away while
    /// the app runs.
    @MainActor static func aKeyTypedAfterATakeCutShortStays() async {
        for (cut, later) in Cut.allCases.map({ ($0, 300.0) }) + [(.refused, 20), (.refusedForLonger, 20), (.ended, 20)] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            await takeCutShort(mini, cloud, cut)
            if cut != .endedForLonger { _ = await mini.facts() }
            clock += later
            mini.login.put("typed-on-the-mini", at: clock)
            cloud.content.withLock { $0.failing = nil }
            clock += 300
            await mini.keys.settle()
            let list = await states(air)
            precondition(list == ["Air uses here", "Mini own"], "\(cut), typed \(later) seconds later: \(list)")
            try! await air.back(everywhere: true)
            await mini.keys.settle()
            precondition(mini.login.key == "typed-on-the-mini", "\(cut): a key typed by hand is never removed")
        }
    }

    /// And without another key there, the shared one is in the list and goes when it is taken back.
    @MainActor static func aSharedKeyStillGoesAfterATakeCutShort() async {
        for cut in Cut.allCases {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            air.login.put(first, at: clock)
            try! await air.share()
            await takeCutShort(mini, cloud, cut)
            _ = await mini.facts()
            clock += 86400
            cloud.content.withLock { $0.failing = nil }
            await mini.keys.settle()
            let list = await states(air)
            precondition(mini.login.key == first && list == ["Air uses here", "Mini uses"], "\(cut) \(list)")
            try! await air.back(everywhere: true)
            await mini.keys.settle()
            let after = await states(air)
            precondition(mini.login.key == nil && after == ["Air gone here", "Mini gone"], "\(cut) \(after)")
        }
    }

    @MainActor static func takeCutShort(_ mac: Mac, _ cloud: Cloud, _ cut: Cut) async {
        var noted: [String: Data] = [:]
        mac.keeps = {
            noted = cloud.content.withLock { $0.facts }
            if [.refused, .refusedForLonger].contains(cut) { cloud.content.withLock { $0.failing = "mac:" } }
        }
        try? await mac.take()
        mac.keeps = nil
        switch cut {
        case .refused: cloud.content.withLock { $0.failing = nil }
        case .refusedForLonger: break
        case .ended, .endedForLonger: cloud.content.withLock { $0.facts = noted }
        }
    }

    @MainActor static func aRefusalChangesNothing() async {
        let cloud = Cloud(), air = Mac("Air", cloud)
        air.login.put(first, at: clock)
        air.login.content.withLock { $0.refuses = true }
        let no = await problem { try await air.share() }
        precondition(no == .refused && cloud.keys.isEmpty && cloud.facts.isEmpty && air.login.key == first)
        air.login.put(nil, at: clock)
        let none = await problem { try await air.share() }
        precondition(none == .type)
    }

    /// hz kept the key and then ended badly, or after the app stopped waiting: the Mac has it, so it is in the list.
    @MainActor static func hzKeptItAndSaidNo() async {
        for own in [nil, second] {
            let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
            mini.login.put(own, at: clock)
            clock += 60
            air.login.put(first, at: clock)
            try! await air.share()
            mini.hzMeetsAnother = true
            try! await mini.take()
            mini.hzMeetsAnother = false
            let list = await states(air)
            precondition(mini.login.key == first && list == ["Air uses here", "Mini uses"], "\(list)")
            try! await air.back(everywhere: true)
            await mini.keys.settle()
            precondition(mini.login.key == nil)
        }
    }

    /// An error of the login keychain is no "there is none": nothing is listed as removed, and the key goes at a later look.
    @MainActor static func aKeychainThatDoesNotAnswer() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        air.login.content.withLock { $0.silent = true }
        for typed in [nil, first] {
            let unshared = await problem { try await air.share(typed) }
            precondition(unshared == .keychain && cloud.keys.isEmpty && cloud.facts.isEmpty)
        }
        air.login.content.withLock { $0.silent = false }
        try! await air.share()
        mini.login.content.withLock { $0.silent = true }
        let untaken = await problem { try await mini.take() }
        let alone = await states(air)
        precondition(untaken == .keychain && mini.login.key == nil && alone == ["Air uses here"], "\(alone)")
        mini.login.content.withLock { $0.silent = false }
        // It stops answering while hz keeps the key: the list has this Mac, and the next look finds the key.
        mini.keeps = { mini.login.content.withLock { $0.silent = true } }
        let unsure = await problem { try await mini.take() }
        mini.keeps = nil
        let listed = await states(air)
        precondition(unsure == .keychain && listed == ["Air uses here", "Mini uses"], "\(listed)")
        await mini.keys.settle()
        clock += 3600
        // Both Macs' keychains give errors while the key is taken back everywhere.
        air.login.content.withLock { $0.silent = true }
        let failed = await problem { try await air.back(everywhere: true) }
        await mini.keys.settle()
        air.login.content.withLock { $0.silent = false }
        mini.login.content.withLock { $0.silent = false }
        precondition(failed == .keychain && mini.login.key == first)
        let waiting = await states(Mac("Pro", cloud))
        precondition(waiting == ["Air waits", "Mini waits"], "\(waiting)")
        await air.keys.settle()
        await mini.keys.settle()
        let list = await states(air)
        precondition(air.login.key == nil && mini.login.key == nil && list == ["Air gone here", "Mini gone"], "\(list)")
    }

    /// macOS's own answers, made up here: no keychain is opened.
    static func onlyNotFoundMeansNoEntry() {
        let entry = [kSecAttrModificationDate as String: Date(timeIntervalSinceReferenceDate: 1)]
        precondition(try! SharedKeyLoginKeychain.written(errSecItemNotFound, nil) == nil)
        precondition(try! SharedKeyLoginKeychain.written(errSecSuccess, entry) == entry.values.first)
        for (status, item) in [(errSecInteractionNotAllowed, nil), (errSecAuthFailed, nil), (errSecNoSuchKeychain, nil),
                               (errSecNotAvailable, nil), (errSecSuccess, [:])] as [(OSStatus, [String: Any]?)] {
            do {
                _ = try SharedKeyLoginKeychain.written(status, item)
                preconditionFailure("\(status) says nothing about the entry")
            } catch { precondition(error as? SharedKeyProblem == .keychain) }
        }
    }

    /// Where hz keeps its keys outside the login keychain, the app knows no time of writing: nothing goes there or comes
    /// from there, and a key typed there stays.
    @MainActor static func onlyTheLoginKeychain() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        mini.keychain = false
        for typed in [nil, second] {
            let no = await problem { try await mini.share(typed) }
            precondition(no == .elsewhere && mini.login.questions == 0 && cloud.facts.isEmpty && cloud.keys.isEmpty)
        }
        air.login.put(first, at: clock)
        try! await air.share()
        let there = await mini.facts()
        precondition(there.offer?.newer == false && !there.readable, "it isn't offered")
        let taken = await problem { try await mini.take() }
        let list = await states(air)
        precondition(taken == .elsewhere && mini.login.key == nil && list == ["Air uses here"], "\(list)")
    }

    /// The key was taken into the login keychain, and hz was told to keep keys elsewhere afterwards.
    @MainActor static func hzLooksElsewhereSince() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        clock += 3600
        mini.keychain = false
        try! await air.back(everywhere: true)
        await mini.keys.settle()
        let list = await states(air)
        precondition(list == ["Air gone here", "Mini waits"], "\(list)")
        precondition(!mini.hz.contains { $0.contains("remove") }, "hz would have removed another key")
    }

    /// The same on the Mac where "Remove on all my Macs" is pressed: the shared key is still in its login keychain, so the
    /// list doesn't say that it was removed, and it goes when hz looks there again.
    @MainActor static func hzLooksElsewhereWhereItIsRemovedOnAll() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        try! await mini.take()
        clock += 3600
        mini.keychain = false
        try! await mini.back(everywhere: true)
        let list = await states(mini)
        precondition(mini.login.key == first && list == ["Mini waits here", "Air waits"], "\(list)")
        clock += 3600
        mini.keychain = true
        await mini.keys.settle()
        let after = await states(mini)
        precondition(mini.login.key == nil && after == ["Mini gone here", "Air waits"], "\(after)")
    }

    @MainActor static func aTypedKeyIsTheSameOnEachMac() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share(" \(first.prefix(9))\n  \(first.dropFirst(9))\t")
        try! await mini.take()
        precondition(mini.login.key == first)
    }

    @MainActor static func aFailureLeavesNothingBehind() async {
        for part in ["key:", "mac:", "offer:"] {
            let cloud = Cloud(), air = Mac("Air", cloud)
            air.login.put(first, at: clock)
            cloud.content.withLock { $0.failing = part }
            let failed = await problem { try await air.share() }
            precondition(failed == .cloud && cloud.keys.isEmpty && cloud.facts.isEmpty, part)
        }
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        cloud.content.withLock { $0.arriving = true }
        let early = await problem { try await mini.take() }
        precondition(early == .arriving && mini.login.key == nil)
        cloud.content.withLock { $0.arriving = false }
        mini.hzFails = true
        let failed = await problem { try await mini.take() }
        let list = await states(air)
        precondition(failed == .hz && list == ["Air uses here"], "\(list)")
        // Where the list can't be written, the key isn't taken: no copy without a line about it.
        mini.hzFails = false
        cloud.content.withLock { $0.failing = "mac:" }
        let unlisted = await problem { try await mini.take() }
        precondition(unlisted == .cloud && mini.login.key == nil)
    }

    /// iCloud Keychain refuses the offer and then answers nothing, so nothing can be undone at once. The page said that the
    /// key is not shared: it leaves iCloud Keychain at the next look, and another Mac's key taken back never costs it.
    @MainActor static func aFailedShareNeverCostsTheTypedKey() async {
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud)
        air.login.put(first, at: clock)
        cloud.content.withLock { $0.failing = "offer:"; $0.silences = true }
        for typed in [nil, first] { // and once more while it is still silent
            let failed = await problem { try await air.share(typed) }
            precondition(failed == .cloud)
        }
        cloud.answers()
        clock += 300
        await air.keys.settle()
        precondition(cloud.keys.isEmpty && cloud.facts.isEmpty, "nothing half done stays: \(cloud.facts)")
        mini.login.put(second, at: clock)
        clock += 60
        try! await mini.share()
        try! await mini.back(everywhere: false)
        await air.keys.settle()
        precondition(air.login.key == first, "a key that was never shared stays")
    }

    /// The refused offer is there all the same, and this Mac's line about it can't be removed. The key isn't ended before
    /// that line is gone: else the app, started again, would remove this Mac's own key.
    @MainActor static func anAppThatEndsBeforeItsLineIsRightKeepsTheKey() async {
        let cloud = Cloud(), air = Mac("Air", cloud)
        air.login.put(first, at: clock)
        cloud.content.withLock { ($0.failing, $0.takesRefused, $0.stuck) = ("offer:", true, "mac:") }
        let failed = await problem { try await air.share() }
        cloud.content.withLock { $0.failing = nil }
        await air.keys.settle()
        let again = Mac("Air", cloud)
        again.login.put(first, at: air.login.content.withLock { $0.written! })
        cloud.answers()
        await again.keys.settle()
        precondition(failed == .cloud && again.login.key == first, "a key the page said isn't shared stays")
    }

    /// The key before a newer one can't be removed or not even listed: the next look removes it, with the new one offered.
    @MainActor static func aReplacedKeyThatStaysIsRemovedLater() async {
        let cloud = Cloud(), air = Mac("Air", cloud)
        air.login.put(first, at: clock)
        try! await air.share()
        clock += 60
        air.login.put(second, at: clock)
        cloud.content.withLock { $0.stuck = "key:" }
        try! await air.share(second)
        precondition(cloud.keys.count == 2)
        cloud.answers()
        await air.keys.settle()
        precondition(cloud.keys == [second], "the older key doesn't stay in iCloud")
    }

    enum Act: CaseIterable {
        case share, shareNewer, take, takeNewer, back, everywhere, look
        /// hz itself fails too.
        case takeWithoutHz
        /// The Mac where the press is made has a key of its own since.
        case everywhereWithOwn
    }
    enum Fault: CaseIterable {
        case refused, refusedThenSilent, thereAllTheSame, thereThenSilent
        /// The login keychain gives errors from that call on.
        case login
    }
    /// What happens between the failure and the look that finds all well again.
    enum Between: CaseIterable {
        case nothing
        /// A key is typed on the acting Mac.
        case typedAtOnce, typedAfterALook, typedOnceItAnswers
        /// Another Mac takes what is offered.
        case taken
    }

    /// The table: in every act each single call to a keychain fails in every way, and afterwards all is well again. Whatever
    /// call it was, no typed key is lost, no key stays in iCloud Keychain without an offer, and the list is true. The same
    /// where one more call is refused at the first look afterwards.
    @MainActor static func aFailureAtAnyCall() async {
        for act in Act.allCases {
            for fault in Fault.allCases {
                for between in Between.allCases {
                    var call = 0
                    while await failed(act, fault, call, between, again: nil) {
                        if [.nothing, .typedAtOnce].contains(between) {
                            for again in 0..<8 { _ = await failed(act, fault, call, between, again: again) }
                        }
                        call += 1
                    }
                    // Taking a key back from the others asks this Mac's login keychain nothing.
                    precondition(call < 60 && (call > 0) != (act == .back && fault == .login), "\(act) \(fault): \(call) calls")
                }
            }
        }
    }

    /// False when the act had fewer calls than that.
    @MainActor static func failed(_ act: Act, _ fault: Fault, _ call: Int, _ between: Between, again: Int?) async -> Bool {
        let row = "\(act), call \(call) \(fault), \(between), again \(again.map(String.init) ?? "never")"
        let hand = "typed-by-hand", typed = ![.nothing, .taken].contains(between)
        let cloud = Cloud(), air = Mac("Air", cloud), mini = Mac("Mini", cloud), pro = Mac("Pro", cloud)
        let macs = [air, mini, pro]
        air.login.put(first, at: clock)
        mini.login.put("the-minis-own", at: clock)
        clock += 60
        if act != .share { try! await air.share() }
        if [.shareNewer, .takeNewer].contains(act) { try! await mini.take() }
        if [.back, .everywhere, .everywhereWithOwn, .look].contains(act) { try! await pro.take() } // it goes on with the older key
        if ![.share, .take, .takeWithoutHz].contains(act) {
            clock += 60
            air.login.put(second, at: clock)
            clock += 60
            if act != .shareNewer { try! await air.share() }
        }
        if [.back, .everywhere, .everywhereWithOwn, .look].contains(act) { try! await mini.take() }
        clock += 600
        if act == .look { try! await air.back(everywhere: true) }
        if act == .everywhereWithOwn {
            air.login.put("typed-since", at: clock)
            await air.keys.settle()
        }
        let actor = [.take, .takeNewer, .takeWithoutHz, .look].contains(act) ? mini : air
        actor.hzFails = act == .takeWithoutHz
        let before = actor.login.key, offered = await pro.facts().offer?.at
        clock += 60
        if fault == .login { actor.login.content.withLock { $0.answersLeft = call } } else {
            cloud.content.withLock {
                $0.refusedCall = call
                $0.silences = [.refusedThenSilent, .thereThenSilent].contains(fault)
                $0.takesRefused = [.thereAllTheSame, .thereThenSilent].contains(fault)
            }
        }
        let told = await problem {
            switch act {
            case .share, .shareNewer: try await actor.share()
            case .take, .takeNewer, .takeWithoutHz: try await actor.take()
            case .back: try await actor.back(everywhere: false)
            case .everywhere, .everywhereWithOwn: try await actor.back(everywhere: true)
            case .look: await actor.keys.settle()
            }
        }
        let reached = fault == .login ? actor.login.content.withLock { $0.answersLeft == nil }
            : cloud.content.withLock { $0.refusedCall == nil }
        guard reached else { return false }
        func type() { clock += 20; actor.login.put(hand, at: clock) }
        actor.hzFails = false
        if between == .typedAfterALook { _ = try? await actor.keys.facts(option: option) }
        if [.typedAtOnce, .typedAfterALook].contains(between) { type() }
        cloud.answers()
        actor.login.content.withLock { ($0.silent, $0.answersLeft) = (false, nil) }
        if between == .typedOnceItAnswers { _ = await actor.facts(); type() }
        if between == .taken { try? await (actor === air ? mini : pro).take() }
        clock += 300
        if let again {
            cloud.content.withLock { $0.refusedCall = again }
            await actor.keys.settle()
            cloud.answers()
        }
        for _ in 0..<2 { for mac in macs { await mac.keys.settle() } }
        let left = cloud.keys.count // before the page asks, which looks too
        if told != nil && act == .share { precondition(!cloud.facts.contains("offer:"), "\(row): the refused offer stays") }

        // What is there now, and what each Mac says.
        let facts = await actor.facts()
        precondition(left == (facts.offer == nil ? 0 : 1), "\(row): \(left) keys in iCloud Keychain")
        for mac in macs {
            let own = await mac.facts(), line = own.copies.first(where: \.here)?.state, key = mac.login.key
            precondition(line != .waits, "\(row): it looked, and its copy is still there")
            if line == .uses || line == .older { precondition(key == first || key == second, "\(row): \(key ?? "none") as shared") }
            if line == .gone && key != hand { precondition(key == nil, "\(row): listed as removed") }
            if line == nil || line == .own { precondition(key != nil || mac === pro, "\(row): its own key is lost") }
        }
        if typed { precondition(actor.login.key == hand, "\(row): the typed key is lost") }
        if !typed && ![.everywhere, .everywhereWithOwn, .look].contains(act) { precondition(actor.login.key != nil, row) }
        if told != nil && [.share, .shareNewer].contains(act) {
            precondition(facts.offer?.at == offered, "\(row): the page said that it isn't shared")
            precondition(mini.login.key != before, "\(row): another Mac still has it")
        }
        if act == .back && !typed {
            precondition(actor.login.key == before, "\(row): this Mac keeps the key")
            precondition(facts.offer?.used ?? true, "\(row): still shared, and no switch to take it back")
        }

        // Another Mac shares a key and takes it back from all others: that costs nobody a key of their own.
        var kept: [String?] = []
        for mac in [air, mini] {
            let line = await mac.facts().copies.first(where: \.here)?.state
            kept.append(line == .uses || line == .older ? nil : mac.login.key)
        }
        clock += 60
        pro.login.put("the-pros-own", at: clock)
        clock += 60
        await pro.keys.settle()
        try! await pro.share()
        try! await pro.back(everywhere: false)
        for mac in macs { await mac.keys.settle() }
        precondition([air, mini].map(\.login.key) == kept, "\(row): \(kept), now \(macs.map(\.login.key))")
        precondition(pro.login.key == "the-pros-own" && cloud.keys.isEmpty, "\(row): \(cloud.keys.count) keys stay")
        return true
    }

    @MainActor static func onlyTheOwnPressCounts() async {
        let cloud = Cloud(), air = Mac("Air", cloud)
        air.login.put(first, at: clock)
        let none = await problem { try await air.keys.share(option: option, typed: nil, press: nil) }
        let made = await problem { try await air.keys.share(option: option, typed: nil, press: UUID()) }
        let other = await problem {
            try await air.keys.share(option: option, typed: nil, press: air.keys.pressed(.take, option: option))
        }
        let elsewhere = await problem {
            try await air.keys.share(option: option, typed: nil, press: air.keys.pressed(.share, option: "another"))
        }
        let press = air.keys.pressed(.share, option: option)
        clock += SharedKeyPress.lasts
        let late = await problem { try await air.keys.share(option: option, typed: nil, press: press) }
        precondition([none, made, other, elsewhere, late].allSatisfy { $0 == .press })
        precondition(air.login.questions == 0 && cloud.facts.isEmpty)
        let once = air.keys.pressed(.share, option: option)
        precondition(air.keys.pressed(.everywhere, option: option) == nil, "one click is one press")
        try! await air.keys.share(option: option, typed: nil, press: once)
        let twice = await problem { try await air.keys.share(option: option, typed: nil, press: once) }
        precondition(twice == .press)
    }

    /// What this Mac's hz answers is checked too, and an option's name can't become an argument.
    @MainActor static func onlyOwnCredential() async {
        for (asked, answer) in [
            ("--help", nil), ("Keyed", nil), ("a b", nil),
            (option, SharedKeyPlace(option: "another", title: "", service: "keyed", name: "api-key", keychain: true)),
            (option, SharedKeyPlace(option: option, title: "", service: "--all", name: "api-key", keychain: true)),
            (option, SharedKeyPlace(option: option, title: "", service: "keyed", name: "../x", keychain: true)),
        ] as [(String, SharedKeyPlace?)] {
            var runs = 0
            let keys = SharedKeys(store: Cloud(), login: Login(), machine: .init(id: "id", name: "Air")) { _, _ in
                runs += 1
                return (0, try! JSONEncoder().encode(answer))
            }
            let refused = await problem { _ = try await keys.facts(option: asked) }
            precondition(refused == .hz && runs == (answer == nil ? 0 : 1), asked)
        }
    }
}
