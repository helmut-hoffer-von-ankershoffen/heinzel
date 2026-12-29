"""The Mac app asks macOS for the place only when it is of use, takes a no, and tells hz a rounded one (ADR 0251)."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from heinzel.modules.system.place._named_told import Said
from heinzel.testing import process_hang, scaled
from tests.unit.modules.made_up_devices import places_in

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires Core Location"),
]
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(120)  # A cold Swift compiler.
def test_the_app_asks_macos_seldom_and_never_after_a_no(tmp_path: Path) -> None:
    _run(tmp_path, ["apple/App/WhereIAm.swift", "apple/tests/WhereIAmTests.swift"])


@pytest.mark.timeout(120)  # A cold Swift compiler.
def test_a_crossing_is_told_once_and_the_exact_middle_never(tmp_path: Path) -> None:
    """The places the person named (ADR 0264), with a made-up hz and a made-up system."""
    own = ["apple/App/NamedPlaces.swift", "apple/tests/NamedPlacesTests.swift"]
    _run(tmp_path, ["apple/App/WhereIAm.swift", *own])


@pytest.mark.timeout(180)  # The same.
def test_the_app_and_the_real_hz_understand_each_other(tmp_path: Path) -> None:
    """Every body the app's own tests make goes into the real service, and the app reads each of its answers."""
    bodies, answers = tmp_path / "bodies", tmp_path / "answers"
    own = ["apple/App/NamedPlaces.swift", "apple/tests/NamedPlacesTests.swift"]
    binary = _run(tmp_path, ["apple/App/WhereIAm.swift", *own], HEINZEL_BODIES=str(bodies))
    said = [json.loads(line) for line in bodies.read_text().splitlines()]
    assert len(said) > 50
    assert all(set(each) - {"places"} <= set(Said.model_fields) for each in said), "hz would not hear a new word"
    now = [datetime.fromisoformat("2027-01-01T00:00:00Z")]
    places = places_in(tmp_path, lambda: now[0])
    home = places.set_town("home", "Lisbon", 1)
    places.needs({home.id: [0.05, home.km, 30_000]}, {home.id: ["notes"]}, None)  # a line too near, and one too far
    heard, crossed, told = list[dict[str, object]](), set[str](), set[str]()
    before = ""
    for each in said:
        if each["own"] != before:  # the next phone of these tests; the one before is not paired any more
            places.unpaired(f"device:{before}")
            before = each["own"]
        assert each["screen"] == "mac-app", "compiled for this Mac"
        each["screen"] = "iphone-app"  # which leads, as the made-up system of these tests is a phone's
        now[0] = max([now[0], *(datetime.fromisoformat(one["at"]) for one in _with_a_time(each))])
        for one in [
            *each["circles"],
            *each["crossings"],
        ]:  # the app's made-up hz calls the place and its line otherwise
            name = "circle" if "circle" in one else "id"
            if one[name] == "home-1000":
                one[name], one["point"] = f"{home.id}-{round(home.km * 1000)}", home.point
                crossed |= {one["id"]} if name == "circle" else set()
        answer = places.told(f"device:{before}", json.dumps(each).encode())
        assert answer is not None, f"hz refuses {each}"
        assert answer["taken"] == [one["id"] for one in each["crossings"]]
        assert {one["id"] for one in answer["circles"]} >= {f"{home.id}-100", f"{home.id}-20000000"}
        heard.append(answer)
        told |= {one.id.split()[0] for one in places.crossed(home.id, now[0] - timedelta(days=9))}
    assert len(crossed) > 30
    assert len(told) > 30, "what the app tells wakes a rule"
    assert told <= crossed
    answers.write_text("\n".join(json.dumps(each) for each in heard))
    _again(binary, HEINZEL_ANSWERS=str(answers))


def _with_a_time(said: dict[str, list[dict[str, str]]]) -> list[dict[str, str]]:
    return [each for each in [*said["circles"], *said["crossings"], said.get("fix") or {}] if "at" in each]


def _run(tmp_path: Path, sources: list[str], **more: str) -> Path:
    binary = tmp_path / "test"
    subprocess.run(
        ["xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", *sources, "-o", str(binary)],
        cwd=ROOT,
        check=True,
        timeout=scaled(90),
    )
    _again(binary, **more)
    return binary


def _again(binary: Path, **more: str) -> None:
    result = subprocess.run(
        [str(binary)], capture_output=True, text=True, check=False, timeout=process_hang(), env={**os.environ, **more}
    )
    assert result.returncode == 0, result.stderr
