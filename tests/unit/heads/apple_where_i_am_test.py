"""What macOS and Apple need to know before the Mac app or iPhone app may ask where it is (ADR 0251)."""

import plistlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APP = Path(__file__).resolve().parents[3] / "apple" / "App"
WHY = "So that the weather and your Heinzels know where you are."
ALWAYS = "So that your Heinzels know when you come to a place you named or leave it, also when the app is closed."


def _plist(name: str) -> dict[str, object]:
    return plistlib.loads((APP / name).read_bytes())


def test_the_question_of_the_system_says_why() -> None:
    info = _plist("Info.plist")
    assert {info["NSLocationUsageDescription"], info["NSLocationWhenInUseUsageDescription"]} == {WHY}
    phone = _plist("iOS-Info.plist")
    # The second question comes up only after the person named a place, or pressed for it (ADR 0264).
    assert {key: phone[key] for key in phone if key.startswith("NSLocation")} == {
        "NSLocationWhenInUseUsageDescription": WHY,
        "NSLocationAlwaysAndWhenInUseUsageDescription": ALWAYS,
    }
    # The system watches the lines itself; the app never measures on and on behind others.
    assert "location" not in phone.get("UIBackgroundModes", [])


@pytest.mark.parametrize("name", ["Heinzel", "MacCloudSignIn", "MacWidgetApp", "MacWidgetRefresh"])
def test_every_build_of_the_mac_app_may_ask(name: str) -> None:
    """The hardened runtime refuses the place to an app without it, and macOS then never asks."""
    assert _plist(f"{name}.entitlements")["com.apple.security.personal-information.location"] is True


def test_the_privacy_manifest_names_the_coarse_place_and_no_tracking() -> None:
    said = _plist("PrivacyInfo.xcprivacy")
    assert said["NSPrivacyTracking"] is False
    kinds = [each["NSPrivacyCollectedDataType"] for each in said["NSPrivacyCollectedDataTypes"]]
    assert kinds == ["NSPrivacyCollectedDataTypeCoarseLocation"]


def test_the_page_can_ask_only_through_the_app_and_with_a_press() -> None:
    page = (APP / "WorkspaceView.swift").read_text(encoding="utf-8")
    assert "ask === true && navigator.userActivation?.isActive" in page
    assert 'name: "heinzelPlace"' in page
    # A page may say anything: the app itself holds against it that the person has just pressed (`ExternalLinkHandoff`).
    app = " ".join((APP / "Navigation.swift").read_text(encoding="utf-8").split())
    assert '["ask", "settings", "always"].contains(message.body as? String) && externalLinks.consumeActivation()' in app
    assert 'ask: action == "ask" && pressed' in app
    assert "guard pressed else { return false }" in app
    assert "if pressed, where_.isMine(endpoint.placeName)" in app
    assert 'navigator.userActivation?.isActive ? "always" : "may"' in page
    place = (APP / "WhereIAm.swift").read_text(encoding="utf-8")
    assert "CLGeocoder" not in place, "Apple is not asked for the name of a town"
    assert "MKReverseGeocodingRequest" not in place


def test_the_app_listens_for_crossings_at_every_start_and_never_writes_a_place_down() -> None:
    """The system stops watching a line while no app listens, and a log would be a record of where somebody was."""
    push = (APP / "PushNotifications.swift").read_text(encoding="utf-8")
    start = push.index("didFinishLaunchingWithOptions")
    assert "NamedPlaces.shared.start()" in push[start : start + 300]
    app = (APP / "HeinzelApp.swift").read_text(encoding="utf-8")
    assert "alsoEnds = { NamedPlaces.shared.forget(scope: $0) }" in app, "signing out forgets the places"
    for name in ("NamedPlaces.swift", "PlaceWatch.swift", "WhereIAm.swift"):
        source = (APP / name).read_text(encoding="utf-8")
        assert not any(word in source for word in ("print(", "NSLog", "Logger(", "os_log")), name
    kept = (APP / "NamedPlaces.swift").read_text(encoding="utf-8")
    assert "isExcludedFromBackup = true" in kept
    assert "completeFileProtectionUntilFirstUserAuthentication" in kept


def test_a_line_the_system_gave_up_is_tried_again_and_told() -> None:
    """Seen in a simulator: the system kept such a line for good, and hz believed that it was watched."""
    watch = (APP / "PlaceWatch.swift").read_text(encoding="utf-8")
    assert "record?.lastEvent.state != .unmonitored" in watch
    assert "case .unmonitored: onGivenUp(event.identifier)" in watch
    assert "if let event = await monitor.record(for: key)?.lastEvent { heard(event) }" in watch, "events get lost"


def test_the_time_by_car_needs_its_own_yes() -> None:
    """A place allowed for the weather is no yes to sending the addresses of meetings to Apple Maps."""
    assert ".bool(forKey: drivingTime), CLLocationManager" in (APP / "CountdownPanel.swift").read_text(encoding="utf-8")
