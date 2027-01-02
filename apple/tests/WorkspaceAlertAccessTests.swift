import UserNotifications

@main struct WorkspaceAlertAccessTests {
    /// A page made anew goes back to where it was; a tapped notification comes first, and only its own workspace takes it.
    @MainActor static func placesAreKept() {
        let notices = WorkspaceNotifications.shared
        let studio = Endpoint("https://studio.example")!, attic = Endpoint("https://attic.example")!
        precondition(notices.openedScope == nil)
        notices.keepPlace(URL(string: "https://studio.example/")!, for: studio)
        notices.keepPlace(URL(string: "https://elsewhere.example/x")!, for: studio)
        precondition(notices.openedScope == nil, "nothing to go back to")
        notices.keepPlace(URL(string: "https://studio.example/heinzel?chat=hz-1#token=secret")!, for: studio)
        precondition(notices.openedScope == "https://studio.example" && notices.takeOpenedPath(for: attic) == nil)
        precondition(notices.takeOpenedPath(for: studio) == "/heinzel?chat=hz-1" && notices.openedScope == nil, "once, without the token")
        notices.open(scope: "https://attic.example", path: "/settings")
        notices.keepPlace(URL(string: "https://studio.example/heinzel")!, for: studio)
        precondition(notices.takeOpenedPath(for: attic) == "/settings", "a tapped notification comes first")
        print("PASS: a page made anew keeps its place")
    }

    /// Removed on the Mac, and the widgets' refresh hears it before the countdown: their sign-in goes, and the countdown's
    /// next read finds none and learns nothing. The page's report has to end it then.
    @MainActor static func aRefusalHeardElsewhereEndsTheCountdown() async {
        let studio = Endpoint("https://studio.example")!, attic = Endpoint("https://attic.example")!
        let notices = WorkspaceNotifications.shared, pushes = PushNotifications.shared
        var chosen: String? = "https://studio.example", links = 1, card: String? = "Supplier review"
        pushes.endCountdown(of: { chosen }) { card = nil }
        func read() async {
            let standing = await AttentionStanding.read(gone: {
                AttentionStanding.gone(workspace: chosen, shared: false, inKeychain: false, renewing: false)
            }, find: {
                let refused = AttentionClient(origin: studio.origin) { request in
                    (Data(), HTTPURLResponse(url: request.url!, statusCode: 401, httpVersion: nil, headerFields: nil)!)
                }!
                return Array(repeating: AttentionLink(client: refused, token: "t", workspaceID: "w", scope: "s"), count: links)
            })
            if case .ended = standing { card = nil }
        }

        links = 0
        await read()
        precondition(card != nil, "a missing sign-in alone is no refusal: it may be one that is being renewed")
        pushes.signedOut(scope: notices.scope(for: attic))
        precondition(card != nil, "another workspace refused this phone")
        pushes.signedOut(scope: notices.scope(for: studio))
        precondition(card == nil, "the page heard the refusal: the card may neither stay nor ring")

        // The other order, and a removal, which has no chosen workspace any more when it says so.
        (card, links) = ("Supplier review", 1)
        await read()
        precondition(card == nil)
        (card, chosen) = ("Supplier review", "")
        pushes.signedOut(scope: notices.scope(for: studio), removed: true)
        precondition(card == nil)
        print("PASS: a refusal ends the countdown, whoever hears it first")
    }

    /// In front of the app only what the page asked it to sound for makes one; a push doesn't, the page is there.
    static func onlyWhatThePageAskedForSoundsInFront() {
        func options(_ info: [String: String]) -> UNNotificationPresentationOptions {
            let content = UNMutableNotificationContent()
            content.sound = .default
            content.userInfo = info
            return WorkspaceNotifications.presentation(of: content)
        }
        precondition(options(["workspace": "w", "path": "/", "sound": "1"]) == [.banner, .list, .sound])
        precondition(options(["attention": "a"]) == [.banner, .list, .sound])
        precondition(options(["workspace": "w", "path": "/"]) == [.banner, .list])
        precondition(options(["notice": "n", "workspace": "w"]) == [.banner, .list])
        print("PASS: only what the page asked for sounds in front")
    }

    static func enrollmentPersistsWithoutActionEscalation() {
        let suite = "push-choices-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let choices = PushEnrollmentChoices(defaults: defaults)
        precondition(!choices.mayEnroll("new"))
        choices.migrate(known: ["ambiguous", "active"], active: ["active"], resting: ["signed-out"])
        precondition(choices.mayEnroll("active"))
        precondition(choices.previous(for: "signed-out").isEmpty)
        precondition(!choices.mayEnroll("signed-out", unavailable: ["old-id-removed-remotely"]))
        precondition(choices.mayEnroll("new") && !choices.mayEnroll("ambiguous"))
        choices.set(.automatic, for: "new")
        choices.remember("former-device", for: "new")
        choices.remember("later-key-only", for: "new")
        let reopened = PushEnrollmentChoices(defaults: UserDefaults(suiteName: suite)!)
        precondition(!reopened.mayEnroll("new", unavailable: ["former-device"]))
        precondition(!reopened.mayEnroll("new", unavailable: ["later-key-only"]))
        precondition(reopened.mayEnroll("new", unavailable: ["another-device"]))
        precondition(reopened.actionScopes(for: "new", shares: false, widgets: ["widget.edit", "widget.press"])
            == ["attention", "widget.press"])
        // The server advertising share later cannot add that permission to a delivery-only enrollment.
        precondition(reopened.actionScopes(for: "new", shares: true, widgets: []) == ["attention"])
        choices.set(.automaticWithShares, for: "previously-sharing")
        precondition(reopened.actionScopes(for: "previously-sharing", shares: true, widgets: []) == ["attention", "share.send"])
        precondition(reopened.actionScopes(for: "previously-sharing", shares: false, widgets: []) == ["attention"])
        reopened.set(.stopped, for: "new")
        choices.initialize(inactive: [])
        precondition(!choices.mayEnroll("new") && choices.previous(for: "new") == ["former-device", "later-key-only"])
        precondition(choices.mayEnroll("another"))
        choices.set(.manual, for: "new")
        precondition(reopened.mayEnroll("new"))
    }

    @MainActor static func appleRegistrationAfterStopAndTimeout() async {
        var requests = 0, stops = 0, refreshes = 0
        var respond = {}
        let apple = ApplePushRegistration(register: { requests += 1; respond() },
                                          unregister: { stops += 1 }, changed: { refreshes += 1 })
        respond = { Task { @MainActor in apple.received(Data([0xab])) } }
        let first = await apple.deliveryToken()
        precondition(first == "ab" && requests == 1)
        let cached = await apple.deliveryToken()
        precondition(cached == first && requests == 1)

        apple.stop()
        apple.received(Data([0xcc])) // In-flight callback from before the last workspace stopped.
        precondition(stops == 1 && apple.token == nil && refreshes == 1)
        respond = { Task { @MainActor in apple.received(Data([0xcd])) } }
        let afterStop = await apple.deliveryToken()
        precondition(requests == 2 && afterStop == "cd" && refreshes == 2)

        var lateRequests = 0, wakes = 0
        let late = ApplePushRegistration(timeout: .zero, register: { lateRequests += 1 },
                                         unregister: {}, changed: { wakes += 1 })
        let expired = await late.deliveryToken()
        precondition(expired == nil && wakes == 0)
        late.received(Data([0xef]))
        precondition(wakes == 1)
        let recovered = await late.deliveryToken()
        precondition(recovered == "ef" && lateRequests == 1)
    }

    @MainActor static func main() async {
        await appleRegistrationAfterStopAndTimeout()
        enrollmentPersistsWithoutActionEscalation()
        let decide = PushNotifications.retirement
        precondition(decide("a", nil, true, false) == .unknown)
        precondition(decide("a", nil, false, true) == .unknown)
        precondition(decide("a", "a", true, false) == .disable)
        precondition(decide("a", "b", true, false) == .alreadyOff)
        precondition(decide("a", nil, false, false) == .alreadyOff)
        for permission in [UNAuthorizationStatus.denied, .notDetermined, .authorized, .provisional] {
            var registered = false
            let status = PushNotifications.status(authorization: permission, device: "phone") {
                registered = true
                return "registration"
            }
            if permission == .authorized || permission == .provisional {
                precondition(registered && status as? String == "registration")
            } else {
                let blocked = status as? [String: Any]
                precondition(!registered && blocked?["device"] as? String == "phone" && blocked?["permissionNeeded"] as? Bool == true)
            }
        }
        placesAreKept()
        onlyWhatThePageAskedForSoundsInFront()
        await aRefusalHeardElsewhereEndsTheCountdown()
        typealias Case = (UNAuthorizationStatus, UNNotificationSetting, UNNotificationSetting, Bool?,
                          WorkspaceAlertAccess, String)
        var cases: [Case] = [
            (.denied, .enabled, .enabled, true, .denied, "denied"),
            (.notDetermined, .disabled, .disabled, true, .permissionNeeded, "off"),
            (.provisional, .disabled, .enabled, true, .permissionNeeded, "off"),
            (.authorized, .disabled, .disabled, true, .deliveryDisabled, "denied"),
            (.authorized, .enabled, .disabled, nil, .appAllowed, "off"),
            (.authorized, .enabled, .enabled, false, .workspaceOff, "off"),
            (.authorized, .enabled, .disabled, true, .workspaceOn, "on"),
            (.authorized, .disabled, .enabled, true, .workspaceOn, "on"),
            (.authorized, .notSupported, .disabled, false, .deliveryDisabled, "denied"),
        ]
        #if os(iOS)
        cases.append((.ephemeral, .enabled, .enabled, true, .workspaceOn, "on"))
        #endif
        for (authorization, alerts, center, optedIn, expected, bridge) in cases {
            let access = WorkspaceAlertAccess(authorization: authorization, alerts: alerts,
                                              notificationCenter: center, workspaceOptIn: optedIn)
            precondition(access == expected && access.bridgeValue == bridge)
        }
        print("PASS: notification diagnostics and delivery agree in \(cases.count) cases")
    }
}
