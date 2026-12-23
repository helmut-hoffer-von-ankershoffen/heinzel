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

    @MainActor static func main() {
        placesAreKept()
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
