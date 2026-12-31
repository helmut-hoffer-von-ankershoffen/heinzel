"""The Apple widget whose content hz sends as data: reading, keeping, links, presses and the drawing itself."""

import json
import plistlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.integration
on_a_mac = pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain")
ROOT = Path(__file__).resolve().parents[2]
CARDS = ROOT / "apple/tests/fixtures/heinzel-cards"
MODEL = [
    f"apple/Shared/{name}.swift"
    for name in ("NativeRoute", "HeinzelCard", "HeinzelCardReading", "HeinzelCardColours", "HeinzelCardIcons")
]
VIEWS = [f"apple/Widgets/HeinzelCardView{name}.swift" for name in ("", "Parts", "Chart", "Page")]
FLOW = [
    *(f"apple/Shared/HeinzelCard{name}.swift" for name in ("Store", "Client", "Press", "Picker")),
    "apple/Shared/WidgetRenewal.swift",
    *(
        f"apple/Shared/{name}.swift"
        for name in (
            "ActivityCatalog",
            "ActivityWidgetData",
            "WidgetCredentialStore",
            "WidgetFencedEnrollment",
            "WidgetSnapshotClient",
        )
    ),
    "apple/Widgets/HeinzelCardPlan.swift",
]


def _built(tmp_path: Path, *sources: str, fast: bool = False) -> Path:
    probe = tmp_path / "cards"
    target = ["-target", "arm64-apple-macos15.0"]
    optimization = ["-O"] if fast else ["-wmo", "-Onone"]
    how = ["-parse-as-library", "-swift-version", "6", *optimization, *target]
    command = ["xcrun", "swiftc", *how, *sources, "-o", str(probe)]
    subprocess.run(command, cwd=ROOT, check=True, timeout=scaled(240))
    return probe


def _passes(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    assert "PASS: " in done.stdout


@on_a_mac
@pytest.mark.macos_specific
@pytest.mark.timeout(300)
def test_cards_are_read_kept_linked_pressed_and_planned(tmp_path: Path) -> None:
    probe = _built(tmp_path, *MODEL, *FLOW, *VIEWS, "apple/tests/HeinzelCardTests.swift")
    _passes(str(probe), str(CARDS))


@on_a_mac
@pytest.mark.macos_specific
@pytest.mark.timeout(300)
def test_two_thousand_random_cards_are_refused_or_drawn(tmp_path: Path) -> None:
    _passes(str(_built(tmp_path, *MODEL, *VIEWS, "apple/tests/HeinzelCardDrawing.swift", fast=True)), "fuzz")


def test_hz_and_the_app_know_the_same_icons() -> None:
    listed = json.loads((ROOT / "src/heinzel/spec/heinzel_card_icons.json").read_text(encoding="utf-8"))["icons"]
    source = (
        (ROOT / "apple/Shared/HeinzelCardIcons.swift").read_text(encoding="utf-8").split("names: Set<String> = [", 1)[1]
    )
    assert listed == sorted(set(listed))
    assert sorted(re.findall(r'"([^"]+)"', source)) == listed


def test_the_widget_draws_words_only_as_plain_text() -> None:
    """A title of a card may hold Markdown or a key of the app's texts; `Text(verbatim:)` shows it as it is."""
    ours = r"verbatim:|timerInterval:|at,|\"|level,|message\."
    for path in [ROOT / name for name in VIEWS]:
        source = path.read_text(encoding="utf-8")
        for call in re.findall(rf"\bText\((?!{ours})[^)]*\)", source):
            pytest.fail(f"{path.name}: {call}")
        assert not re.findall(r"accessibility(?:Label|Value|Hint)\((?!Text\()[^)]*", source), path.name


def test_every_word_of_the_app_on_a_card_is_there_in_german() -> None:
    """A card is in one language: what the app writes on it by itself is looked up, and nothing is missing there."""
    model = (ROOT / "apple/Shared/HeinzelCard.swift").read_text("utf-8")
    table = model.split("static let german = [", 1)[1].split("\n    ]", 1)[0]
    known = set(re.findall(r'^ +"([^"]+)": "[^"]+",$', table, re.MULTILINE))
    drawn = "\n".join((ROOT / view).read_text("utf-8") for view in VIEWS)
    asked = set(re.findall(r'(?:says|language)\((?:form == \.all \? |change == \.same \? )?"([^"]+)"', drawn + model))
    colours = (ROOT / "apple/Shared/HeinzelCardColours.swift").read_text("utf-8").split("var meaning:", 1)[1]
    asked |= set(re.findall(r'return \("[a-z.]+", "([^"]+)"\)', colours.split("default:", 1)[0]))
    assert len(asked) > 20
    assert asked - known == set()
    assert re.findall(r'\b(?:Text|Label)\("[^\\]', drawn) == [], "a word that is not looked up stays English"


def test_only_the_app_signs_a_press_and_the_widget_has_no_key() -> None:
    widget = plistlib.loads((ROOT / "apple/Widgets/iOS-Info.plist").read_bytes())
    assert "HeinzelPushKeychainGroup" not in widget
    client = (ROOT / "apple/Shared/HeinzelCardClient.swift").read_text(encoding="utf-8")
    renewal = client.split("func renew(_ body: Data)", 1)[1].split("\n    }\n", 1)[0]
    assert "request(WidgetRenewal.route)" in renewal
    assert client.count("httpMethod") == renewal.count("httpMethod") == 1, "it reads, and renews itself; nothing else"
    source = (ROOT / "apple/Shared/WidgetRenewal.swift").read_text(encoding="utf-8")
    assert 'static let route = "widget-renew"' in source
    assert "httpMethod" not in source
    host = (ROOT / "apple/App/HeinzelCardHost.swift").read_text(encoding="utf-8")
    assert "DeviceActionSigner.ready(workspace: activation.endpoint)" in host


def test_no_other_part_of_the_system_is_offered_the_names_of_cards() -> None:
    """Siri, Shortcuts and Spotlight could show a private title where others read along."""
    picker = (ROOT / "apple/Shared/HeinzelCardPicker.swift").read_text(encoding="utf-8")
    choosing = picker.split("struct SelectHeinzelCardIntent", 1)[1].split("@Parameter", 1)[0]
    assert "static let isDiscoverable = false" in choosing
    for path in (ROOT / "apple").glob("*/HeinzelCard*.swift"):
        source = path.read_text(encoding="utf-8")
        assert not re.search(r"IndexedEntity|\.donate\(|RelevantIntent", source), path.name


def test_ending_a_pairing_ends_the_kept_cards() -> None:
    data = (ROOT / "apple/Shared/ActivityWidgetData.swift").read_text(encoding="utf-8")
    ended = data.split("static func didInvalidate()", 1)[1].split("\n    }", 1)[0]
    assert "removeItem(at: cards)" in ended
    assert "reloadTimelines(ofKind: cardsKind)" in data


def test_a_widget_takes_up_its_renewal_before_it_looks_for_a_credential() -> None:
    """With an answer lost until the old one ran out there is none to find; the renewal alone brings the new one."""
    picker = (ROOT / "apple/Shared/HeinzelCardPicker.swift").read_text(encoding="utf-8")
    update = picker.split("static func update(", 1)[1].split("\n    }\n", 1)[0]
    assert update.index("await WidgetRenewal.keepUp()") < update.index("return") < update.index("ask(")
    assert update.index("await WidgetRenewal.keepUp()") < update.index("capture()")
    # A workspace switch during the await must stop both cache cleanup and the first request.
    assert (
        update.index("capture()")
        < update.index("held.scope == scope")
        < update.index("cards.wipeOthers()")
        < update.index("ask(")
    )
