"""App Intents instantiates intents, entities and queries by type name; file-private types cannot be found.

A private `SelectHeinzelIntent` left the configurable Heinzel Status widget on its loading placeholder in the iOS
Simulator ("Failed to instantiate type SelectHeinzelIntent by name"), in Debug and Release builds alike.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
APPLE = Path(__file__).resolve().parents[3] / "apple"
CONFORMANCE = re.compile(
    r"^\s*(?P<access>(?:private|fileprivate)\s+)?(?:struct|enum|final class|class)\s+"
    r"(?P<name>\w+)\s*:\s*(?P<protocols>[^{]+)\{",
    re.MULTILINE,
)
APP_INTENT_PROTOCOLS = {
    "AppIntent",
    "WidgetConfigurationIntent",
    "ControlConfigurationIntent",
    "AppEntity",
    "AppEnum",
    "EntityQuery",
    "EntityStringQuery",
    "EnumerableEntityQuery",
    "EntityPropertyQuery",
}


def app_intent_types() -> list[tuple[str, str, bool]]:
    found = []
    for source in sorted(APPLE.rglob("*.swift")):
        if "tests" in source.relative_to(APPLE).parts:
            continue
        for match in CONFORMANCE.finditer(source.read_text(encoding="utf-8")):
            protocols = {part.strip() for part in match["protocols"].split(",")}
            if protocols & APP_INTENT_PROTOCOLS:
                found.append((str(source.relative_to(APPLE)), match["name"], bool(match["access"])))
    return found


def test_the_widget_configuration_intent_and_its_entity_are_found() -> None:
    names = {name for _, name, _ in app_intent_types()}
    assert {"SelectHeinzelIntent", "HeinzelChoice", "HeinzelChoiceQuery"} <= names


def test_app_intent_types_are_not_file_private() -> None:
    hidden = [f"{path}: {name}" for path, name, private in app_intent_types() if private]
    assert not hidden, f"App Intents cannot instantiate file-private types: {hidden}"
