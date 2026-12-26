"""Compile and run the probe of the widget's own renewal: lost answers, sign-out in between, wrong clocks, its end."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(75),
]
ROOT = Path(__file__).resolve().parents[2]
CARD = ("HeinzelCard", "HeinzelCardReading", "HeinzelCardColours", "HeinzelCardIcons")
FLOW = ("HeinzelCardStore", "HeinzelCardClient", "HeinzelCardPress")
WIDGET = ("ActivityCatalog", "ActivityWidgetData", "WidgetCredentialStore", "WidgetFencedEnrollment", "WidgetRenewal")
SOURCES = [f"apple/Shared/{name}.swift" for name in ("NativeRoute", *CARD, *FLOW, *WIDGET)]


def test_the_widget_keeps_its_credential_up_and_no_longer_than_hz_says(tmp_path: Path) -> None:
    probe = tmp_path / "widget-renewal"
    command = ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *SOURCES]
    subprocess.run(
        [*command, "apple/tests/WidgetRenewalTests.swift", "-o", str(probe)], cwd=ROOT, check=True, timeout=scaled(120)
    )
    done = subprocess.run([str(probe)], capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    assert "PASS: the widget keeps its reading credential up" in done.stdout


def test_an_open_page_gives_a_new_credential_each_time_the_app_is_opened() -> None:
    navigation = (ROOT / "apple/App/Navigation.swift").read_text(encoding="utf-8")
    assert "if existing.expiresAt.timeIntervalSinceNow > 3600, !due { return }" in navigation
    assert "pageIsDue(active, after: 600)" in navigation, "a page loaded again at once is no second opening"
    assert "after: 3600)" in navigation, "an app that comes back later is"
