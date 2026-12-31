"""Guard request-scoped widget authorization wiring; WebKit runtime is a separate gate."""

import plistlib
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_webview_auth_context_is_immutable_and_main_frame_scoped() -> None:
    source = "\n".join(
        (ROOT / "apple/App" / f"{n}.swift").read_text(encoding="utf-8")
        for n in ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    )
    navigation = source.split("final class Navigation:", 1)[1]
    assert "private let widgetActivation: ActivityCatalog.Activation?" in navigation
    assert (
        "self.widgetActivation = activation?.endpoint == endpoint.origin.absoluteString ? activation : nil"
        in navigation
    )
    response = navigation.split("decidePolicyFor response:", 1)[1].split("func webView(", 1)[0]
    assert "webView === workspace" in response
    assert "response.isForMainFrame" in response
    assert "navigationFailed(problem, in: webView)" in response
    failed_navigation = navigation.split("private func navigationFailed", 1)[1].split("func webView(", 1)[0]
    assert "await WorkspaceWebSession.issue(in: view" in failed_navigation
    assert "revision == documentRevision" in failed_navigation
    assert "if issue.revokesAccess, let widgetActivation = renewedActivation" in failed_navigation
    renewed = navigation.split("private var renewedActivation:", 1)[1].split("\n    }\n", 1)[0]
    assert "HeinzelCardStore.renewed(loaded, into: current" in renewed, "only what followed from this page's own"
    assert "else { return widgetActivation }" in renewed
    assert "WidgetCredentialStore.invalidateShared(widgetActivation)" in failed_navigation
    assert "ActivityWidgetData.currentActivation()" not in failed_navigation
    finished = navigation.split("didFinish navigation:", 1)[1].split("private func resolveWorkspaceName", 1)[0]
    assert "currentNavigation === navigation" in finished
    assert "revision == documentRevision" in finished
    assert "if needsSignIn == true" in finished
    assert "WidgetCredentialStore.invalidateShared(widgetActivation)" in finished
    failed = navigation.split("private func pageFailed", 1)[1]
    assert "navigationFailed(WorkspaceProblem(navigationError: error), in: view)" in failed


def test_only_this_macs_own_workspace_can_ask_whether_the_app_is_in_use() -> None:
    """The refusal itself runs in `apple_browser_clear_test`; here: the page's request goes nowhere else."""
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    assert navigation.count("IntegratedBrowser.inUse(") == 1
    asked = navigation.split('message.body as? String == "in-use"', 1)[1].split("return (used, nil)", 1)[0]
    assert "IntegratedBrowser.inUse(for: endpoint)" in asked
    view = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
    local = view.split('let localCommands = endpoint.origin.scheme == "http"', 1)[1].split(': ""', 1)[0]
    assert "inUse: () =>" in local
    assert view.count("postMessage('in-use')") == 1


def test_widget_rotation_recreates_only_the_current_workspace_view() -> None:
    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    handler = app.split(
        ".onReceive(NotificationCenter.default.publisher(for: WidgetCredentialStore.activationChanged)", 1
    )[1]
    handler = handler.split("\n        }", 1)[0]
    assert "receive(on: RunLoop.main)" in handler
    assert "widgetViewRotation.shouldReload" in handler
    assert "currentID: activation?.id" in handler
    assert "currentEndpoint: activation?.endpoint" in handler
    assert "visibleEndpoint: endpoint?.origin.absoluteString" in handler
    assert "reloadForWidgets()" in handler
    reload = app.split("private func reloadForWidgets() {", 1)[1].split("\n    }\n", 1)[0]
    kept = reload.index("unsentText(in: view) != true")
    assert kept < reload.rindex("retryWorkspace()"), "a text somebody is writing is never loaded away"
    assert ".id(revision)" in app
    composer = app.split("private var promptComposer: NativePromptComposer {", 1)[1].split("\n    }", 1)[0]
    assert "guard let scope = widgetWorkspaceScope else { return disconnectedPromptComposer }" in composer
    assert "NativePromptDrafts.shared.composer(for: scope)" in composer
    assert "promptComposer: promptComposer" in app


def test_enrollment_is_opt_in_and_uses_view_lifecycle_not_widget_scope() -> None:
    source = "\n".join(
        (ROOT / "apple/App" / f"{n}.swift").read_text(encoding="utf-8")
        for n in ["WorkspaceView", "NativePrompt", "TitleBarDragLayout", "Navigation"]
    )
    enrollment = source.split("private func scheduleWidgetEnrollment", 1)[1].split("\n    func webView(", 1)[0]
    assert "WidgetCredentialStore.configured()" in enrollment
    assert "self.documentRevision == revision" in enrollment
    assert "self.isEnrollmentViewCurrent()" in enrollment
    assert "WidgetEnrollmentTransport.pairedDeviceFingerprint" in enrollment
    assert "ActivityCatalog.enrollmentPairingMatches" in enrollment
    assert "guard matchesPairing && enrollment.canResume(pending)" in enrollment
    assert "else if let expired = enrollment.finishExpiredReceipt(pending)" in enrollment
    assert "enrollment.canResume(pending)" in enrollment
    recovery = enrollment.split("guard matchesPairing && enrollment.canResume(pending) else", 1)[1].split("return", 1)[
        0
    ]
    assert recovery.index("pending.previous.endpoint == endpoint.origin.absoluteString") < recovery.index(
        "enrollment.abandonInterruptedPreparation(pending)"
    )
    assert "isWidgetWorkspaceCurrent()" not in enrollment
    for target in ("App", "Widgets"):
        mac_info = plistlib.loads((ROOT / f"apple/{target}/Info.plist").read_bytes())
        ios_info = plistlib.loads((ROOT / f"apple/{target}/iOS-Info.plist").read_bytes())
        assert mac_info["HeinzelWidgetEnrollmentEnabled"] == "$(HEINZEL_MAC_WIDGET_REFRESH)"
        assert ios_info["HeinzelWidgetEnrollmentEnabled"] is True

    project = (ROOT / "apple/Heinzel.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
    configurations = re.findall(
        r"isa = XCBuildConfiguration; name = (Debug|Release); buildSettings = \{(.*?)\};",
        project,
        re.DOTALL,
    )
    assert len(configurations) == 10
    for name in ("Debug", "Release"):
        settings = [body for config, body in configurations if config == name]
        assert len(settings) == 5  # Project, app, widgets, notification service and share; every target inherits NO.
        defaults = [body for body in settings if "HEINZEL_MAC_WIDGET_REFRESH" in body]
        assert len(defaults) == 1
        assert "HEINZEL_MAC_WIDGET_REFRESH = NO;" in defaults[0]
        assert defaults[0].count("HEINZEL_MAC_WIDGET_REFRESH") == 1
        targets = [body for body in settings if "INFOPLIST_FILE =" in body]
        assert len(targets) == 4
        for extension in ("NotificationService", "Share"):
            matching = [body for body in targets if f"INFOPLIST_FILE = {extension}/Info.plist;" in body]
            assert len(matching) == 1
            assert "HEINZEL_MAC_WIDGET_REFRESH" not in matching[0]
        for target in ("Widgets", "App"):
            matching = [body for body in targets if f"INFOPLIST_FILE = {target}/Info.plist;" in body]
            assert len(matching) == 1
            body = matching[0]
            assert f"INFOPLIST_FILE = {target}/Info.plist;" in body
            assert f'"INFOPLIST_FILE[sdk=iphone*]" = {target}/iOS-Info.plist;' in body
            assert "HEINZEL_MAC_WIDGET_REFRESH" not in body

    store = (ROOT / "apple/Shared/WidgetCredentialStore.swift").read_text(encoding="utf-8")
    opt_in = store.split("static var enrollmentEnabled: Bool {", 1)[1].split("\n    }", 1)[0]
    assert "#if os(macOS)" in opt_in
    mac, ios = opt_in.split("#else", 1)
    assert (
        'return Bundle.main.object(forInfoDictionaryKey: "HeinzelWidgetEnrollmentEnabled") as? String == "YES"' in mac
    )
    assert 'return Bundle.main.object(forInfoDictionaryKey: "HeinzelWidgetEnrollmentEnabled") as? Bool == true' in ios
    configured = store.split("static func configured() -> WidgetCredentialStore? {", 1)[1].split("\n    }", 1)[0]
    assert "guard enrollmentEnabled," in configured
    assert "let url = ActivityWidgetData.sharedCatalogURL()" in configured
    assert 'let group = Bundle.main.object(forInfoDictionaryKey: "HeinzelWidgetKeychainGroup") as? String' in configured
    assert "let keychain = SharedWidgetKeychain(accessGroup: group) else { return nil }" in configured


def test_widget_backend_notice_is_document_scoped_and_preserves_pending_recovery() -> None:
    """0mdy: only a definitive missing enrollment route says the workspace may need an update, scoped to its page."""
    transport = (ROOT / "apple/Shared/WidgetEnrollmentTransport.swift").read_text(encoding="utf-8")
    assert "operation === 'negotiate' && response.status === 404" in transport
    assert 'case "unsupported": return operation == .negotiate ? .unsupported : .unavailable' in transport
    assert "case .unsupported: return .backendUnsupported" in transport
    assert "if case .unsupported = status { return .backendUnsupported }" in transport
    assert "if case .unsupported = refreshed { return .backendUnsupported }" in transport
    source = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    enrollment = source.split("private func scheduleWidgetEnrollment", 1)[1].split("\n    func webView(", 1)[0]
    assert "guard current() else { return }\n            if case .backendUnsupported" in enrollment
    assert "reportWidgetBackendUnsupported(true)" in enrollment
    assert "if case .installed = result { reportWidgetBackendUnsupported(false) }" in enrollment
    navigation = source.split("didStartProvisionalNavigation navigation:", 1)[1].split("didCommit navigation:", 1)[0]
    assert navigation.index("webView === workspace") < navigation.index("reportWidgetBackendUnsupported(false)")
    terminated = source.split("func webViewWebContentProcessDidTerminate", 1)[1].split("\n    func ", 1)[0]
    assert terminated.index("webView === workspace") < terminated.index("reportWidgetBackendUnsupported(false)")
    view = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
    assert "coordinator.reportWidgetBackendUnsupported = reportWidgetBackendUnsupported" in view
    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    callback = app.split("}, reportWidgetBackendUnsupported: { unsupported in", 1)[1].split("}, reportError:", 1)[0]
    assert "self.endpoint == endpoint" in callback
    assert "serverOrigin == endpoint.origin.absoluteString" in callback
    assert "loadRevision == revision" in callback
    assert "widgetNoticeScope == scope" in callback
    assert "!obscured && showsWidgetBackendNotice(endpoint, revision: revision)" in app
    assert "if showsWidgetBackendNotice(endpoint, revision: loadRevision)" in app


def test_cloud_widget_enrollment_follows_the_selected_verified_page_without_a_second_link() -> None:
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    lifecycle = navigation.split("func setWidgetActivityEnabled", 1)[1].split("private func cardPage", 1)[0]
    assert lifecycle.index("deferredEnrollmentRevision == documentRevision") < lifecycle.index("guard enabled else")
    renewal = navigation.split("private func resumeWidgetRenewal", 1)[1].split(
        "private func scheduleWidgetEnrollment", 1
    )[0]
    assert "hasCommittedWorkspace, isSelected(), !requiresVerification()" in renewal
    assert "active?.credentialGeneration == nil" in renewal
    assert "ActivityCatalog.pendingEnrollment" in renewal
    assert "attemptedEnrollment = false" in renewal
    start = navigation.split("didStartProvisionalNavigation navigation:", 1)[1].split("didCommit navigation:", 1)[0]
    assert start.index("enrollmentTask?.cancel()") < start.index("documentRevision &+= 1")
    assert "deferredEnrollmentRevision = nil" in start
    assert "attemptedEnrollment = false" in start
    enrollment = navigation.split("private func scheduleWidgetEnrollment", 1)[1].split("\n    func webView(", 1)[0]
    assert "let fingerprint = pairing?.journal" in enrollment
    assert "WidgetEnrollmentCoordinator(enrollment: enrollment, pairing: pairing)" in enrollment
    assert "follows: !changedPairing && continues" in enrollment
    assert enrollment.index("WidgetCredentialStore.invalidateShared(previous)") < enrollment.index(
        "existing.expiresAt.timeIntervalSinceNow"
    )
    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    assert "widgetsNeedLink" not in app
    sheet = app.split("private func connectedDirectory(", 1)[1].split("private func recovery(", 1)[0]
    assert "workspaceDirectoryRows(widgetNotice: widgetNotice(for: endpoint))" in sheet
    assert "WorkspaceWidgetsNotice.text" not in sheet
    for event in (
        "WidgetCredentialStore.activationChanged",
        "WidgetCredentialStore.preparationRecovered",
        "WidgetCredentialStore.receiptRetired",
        "ActivityWidgetData.invalidated",
    ):
        assert event in sheet
    assert ".task(id: widgetEnrollmentScope(for: endpoint))" in sheet
    assert sheet.count("refreshWidgetNotice(for: endpoint)") == 3  # open, refresh, and credential change
    assert "store.capture()?.activation.endpoint == scope.origin" in sheet
    assert "guard endpoint == target, serverOrigin == scope.origin" in sheet
    assert "widgetNotice?.forRow($0)" in app
    data = (ROOT / "apple/Shared/ActivityWidgetData.swift").read_text(encoding="utf-8")
    invalidated = data.split("static func didInvalidate()", 1)[1].split("\n    }", 1)[0]
    assert "post(name: invalidated" in invalidated
    assert not any(
        "X-Hz-Widget-Installation" in source.read_text(encoding="utf-8")
        for source in (ROOT / "apple/Widgets").glob("*.swift")
    )


def test_same_pairing_widget_rotation_checks_the_current_row_after_install() -> None:
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    enrollment = navigation.split("private func scheduleWidgetEnrollment", 1)[1].split("\n    func webView(", 1)[0]
    completed = enrollment.rsplit("guard current() else { return }", 1)[1]
    assert "if case .installed = result { reportWidgetBackendUnsupported(false) }" in completed

    fenced = (ROOT / "apple/Shared/WidgetFencedEnrollment.swift").read_text(encoding="utf-8")
    assert "if !follows { NotificationCenter.default.post(name: WidgetCredentialStore.activationChanged" in fenced

    app = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    callback = app.split("}, reportWidgetBackendUnsupported: { unsupported in", 1)[1].split("}, reportError:", 1)[0]
    current = callback.index("loadRevision == revision, widgetNoticeScope == scope else { return }")
    assert current < callback.index("if !unsupported { refreshWidgetNotice(for: endpoint) }")
    assert "reloadForWidgets()" not in callback
