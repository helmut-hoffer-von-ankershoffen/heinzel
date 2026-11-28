"""Guard the native status marks: passed checks use the design token green and keep AA contrast."""

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
SOURCE = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
DESIGN = json.loads((ROOT / "design/tokens.json").read_text())
TOKENS = {
    token["name"]: token["value"]
    for group in DESIGN.values()
    if isinstance(group, dict)
    for token in group.get("tokens", [])
}


def luminance(rgb: tuple[float, float, float]) -> float:
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def hex_rgb(value: str) -> tuple[float, float, float]:
    return tuple(int(value[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def palette(name: str) -> tuple[float, float, float]:
    match = re.search(rf"static let {name} = Color\(red: ([\d.]+), green: ([\d.]+), blue: ([\d.]+)\)", SOURCE)
    assert match, name
    return tuple(float(part) for part in match.groups())  # type: ignore[return-value]


def test_passed_checks_use_the_done_token_green() -> None:
    assert "case .passed: ConnectionPalette.ok" in SOURCE
    ok = palette("ok")
    assert all(abs(a - b) < 0.003 for a, b in zip(ok, hex_rgb(TOKENS["state-done"]), strict=True))
    # Clearly green: the green channel dominates, unlike the old near-black #305e45.
    assert ok[1] > 0.55
    assert ok[1] - max(ok[0], ok[2]) > 0.25


def test_passed_mark_holds_non_text_aa_on_the_connection_surfaces() -> None:
    ok = palette("ok")
    for surface in (palette("appSurface"), hex_rgb(TOKENS["color-card"]["light"]), (1.0, 1.0, 1.0)):
        assert contrast(ok, surface) >= 3.0
