"""What macOS and Apple need to know before the Mac app or iPhone app may ask where it is (ADR 0251)."""

import plistlib
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APP = Path(__file__).resolve().parents[3] / "apple" / "App"
WHY = "So that the weather and your Heinzels know where you are."


def _plist(name: str) -> dict[str, object]:
    return plistlib.loads((APP / name).read_bytes())


def test_the_question_of_the_system_says_why() -> None:
    info = _plist("Info.plist")
    assert {info["NSLocationUsageDescription"], info["NSLocationWhenInUseUsageDescription"]} == {WHY}
    phone = _plist("iOS-Info.plist")
    # While the app is in use and never in the background: an iPhone is asked only by the page in front.
    assert {key: phone[key] for key in phone if key.startswith("NSLocation")} == {
        "NSLocationWhenInUseUsageDescription": WHY
    }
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
    assert '["ask", "settings"].contains(message.body as? String) && externalLinks.consumeActivation()' in app
    assert 'ask: action == "ask" && pressed' in app
    assert "guard pressed else { return false }" in app
    place = (APP / "WhereIAm.swift").read_text(encoding="utf-8")
    assert "CLGeocoder" not in place, "Apple is not asked for the name of a town"
    assert "MKReverseGeocodingRequest" not in place


def test_the_time_by_car_needs_its_own_yes() -> None:
    """A place allowed for the weather is no yes to sending the addresses of meetings to Apple Maps."""
    assert ".bool(forKey: drivingTime), CLLocationManager" in (APP / "CountdownPanel.swift").read_text(encoding="utf-8")
