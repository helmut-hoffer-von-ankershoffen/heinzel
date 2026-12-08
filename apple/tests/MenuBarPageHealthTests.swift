import Foundation

// The menu bar window's page column is never left blank (owner report of 2026-12-08: no calendar and no widget
// column, with every widget switched on): a page that says ready but draws nothing, does not answer, or loses its web
// process is loaded again once, then named with a reason. Run by tests/integration/apple_menu_bar_page_health_test.py.

@main
struct MenuBarPageHealthTests {
    static func main() {
        // Calendar and every widget drawn: the column shows the page and the reload budget stays whole.
        var health = MenuBarPageHealth()
        let drawn = MenuBarPageProbe(contentHeight: 840, sections: 7, scrollY: 0)
        precondition(health.judge(drawn) == .fine, "a drawn page is fine")
        precondition(health.reloads == 0, "a drawn page spends no reload")

        // Ready, widgets on, but zero sections or zero height: reload once, then say why.
        for blank in [MenuBarPageProbe(contentHeight: 840, sections: 0, scrollY: 0),
                      MenuBarPageProbe(contentHeight: 0, sections: 5, scrollY: 0)] {
            var health = MenuBarPageHealth()
            precondition(health.judge(blank) == .reload, "a blank page is loaded again: \(blank)")
            precondition(health.judge(blank) == .unavailable(MenuBarPageHealth.blankReason), "then named: \(blank)")
            precondition(health.judge(blank) == .unavailable(MenuBarPageHealth.blankReason), "and stays named")
            // A drawn page afterwards restores the budget.
            precondition(health.judge(drawn) == .fine && health.reloads == 0, "recovery resets the budget")
            precondition(health.judge(blank) == .reload, "a later blank spell gets its own reload")
        }

        // No answer to the probe.
        health = MenuBarPageHealth()
        precondition(health.judge(nil) == .reload, "a silent page is loaded again")
        precondition(health.judge(nil) == .unavailable(MenuBarPageHealth.silentReason), "then named")
        // "Try again" (reset) gives a fresh reload.
        health.reset()
        precondition(health.judge(nil) == .reload, "Try again starts afresh")

        // The web content process ended.
        health = MenuBarPageHealth()
        precondition(health.terminated() == .reload, "a dead process is loaded again")
        precondition(health.terminated() == .unavailable(MenuBarPageHealth.stoppedReason), "then named")

        // The probe's answer, as WebKit hands it over.
        precondition(MenuBarPageProbe.parse([NSNumber(value: 812), NSNumber(value: 4), NSNumber(value: 0)])
            == MenuBarPageProbe(contentHeight: 812, sections: 4, scrollY: 0), "parse")
        precondition(MenuBarPageProbe.parse(nil) == nil && MenuBarPageProbe.parse(["a", 1, 2]) == nil
            && MenuBarPageProbe.parse([NSNumber(value: Double.nan), NSNumber(value: 1), NSNumber(value: 0)]) == nil,
            "anything else is no probe")

        // The log never carries the session token in the fragment.
        let url = URL(string: "http://127.0.0.1:8737/?surface=menubar-calendar&layout=sections#token=secret-value")!
        let logged = MenuBarPageLog.address(url)
        precondition(!logged.contains("secret") && !logged.contains("#"), "token logged: \(logged)")
        precondition(logged == "http://127.0.0.1:8737/?surface=menubar-calendar&layout=sections", logged)
        print("menu bar page health: ok")
    }
}
