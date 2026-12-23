"""Compile and run the Live Activity probe (ADR 0182): Python's sealed state opens with CryptoKit; no app launches."""

import base64
import hashlib
import itertools
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305

from heinzel.services.core._attention import Speaker, for_apps, plan
from heinzel.spec._calendar import Event
from heinzel.spec._contacts import Participant
from heinzel.testing import process_hang, scaled

ROOT = Path(__file__).resolve().parents[2]
SPEAKER = Speaker(name="Wilhelmine von der Heinzelwerkstatt", hat="#0f766e", session="hz-01J00000000000000000000000")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(75),
]


def _base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def test_the_fixture_is_what_python_seals() -> None:
    """The format of ADR 0182, written down independently of the Swift code the probe checks it with."""
    fixture = json.loads((ROOT / "apple/tests/fixtures/live-sealed.json").read_text(encoding="utf-8"))
    key = hashlib.sha256(fixture["label"].encode()).digest()
    nonce = bytes.fromhex(fixture["nonce"])
    bound = "\0".join(["heinzel-live-v1", fixture["kind"], fixture["scope"], fixture["id"]]).encode()
    plain = json.dumps(fixture["content"], separators=(",", ":")).encode()

    assert fixture["state"] == {
        "e": _base64url(nonce + ChaCha20Poly1305(key).encrypt(nonce, plain, bound)),
        "k": _base64url(hashlib.sha256(b"heinzel-live-hint\0" + key).digest()[:12]),
    }


TEAMS = (
    "https://teams.microsoft.com/l/meetup-join/"
    "19%3ameeting_ZmU0Yjk2ZTItNTk4Zi00ZDQ2LWE4ZGMtNGY3ZjQ2OWM4MDZl{0}%40thread"
    ".v2/0?context=%7b%22Tid%22%3a%2200000000-0000-0000-0000-000000000001%22%2c"
    "%22Oid%22%3a%2200000000-0000-0000-0000-000000000002%22%7d"
)
LONG = (
    "Vorstandsabstimmungsbesprechungsvorbereitung für die Rechtsschutzversicherungsgesellschaften im "
    "Geschäftsführungskreis Süd {0}"
)
PLACE = "Besprechungsraum Königsallee (24) [Video Room], Musterstraße 12, 40212 Musterstadt, Deutschland"


def busy_days() -> dict[str, dict[str, object]]:
    """Every countdown of 21 calendars at 19 moments: one to three meetings at once, long titles, private, Teams."""
    start = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)
    shapes = {
        "one": [(0, 30)],
        "two": [(0, 30), (0, 60)],
        "three": [(0, 30), (0, 60), (0, 45)],
        "in one, one next": [(-60, 0), (0, 30)],
        "in one, two next": [(-60, 0), (0, 30), (0, 60)],
        "in one, a gap": [(-60, 0), (10, 40), (10, 70)],
        "in one, overlapping": [(-60, 15), (0, 30), (0, 60)],
    }
    kinds: dict[str, dict[str, object]] = {
        "plain": {},
        "private": {"private": True},
        "unanswered": {"response": "pending"},
    }
    found: dict[str, dict[str, object]] = {}
    for (shape, spans), (kind, changes) in itertools.product(shapes.items(), kinds.items()):
        me = Participant(email="me@example.com")
        host = Participant(email="ada@example.com", name="Dr. Annemarie Musterfrau-Beispielhausen (Rechtsabteilung)")
        events = [
            Event(
                id=str(index),
                title=LONG.format(index),
                start=start + timedelta(minutes=begins),
                end=start + timedelta(minutes=ends),
                organizer=host,
                attendees=[me, host],
                response="accepted",
                conference_url=TEAMS.format(index),
                location=PLACE,
            ).model_copy(update=changes if index == len(spans) - 1 or kind == "private" else {})
            for index, (begins, ends) in enumerate(spans)
        ]
        for minute in (*range(-20, -10, 2), *range(-10, 4)):
            item = plan(events, start + timedelta(minutes=minute), speaker=SPEAKER)
            if item is not None:
                found[f"{shape}, {kind}, {minute}"] = for_apps(item).model_dump(mode="json")
    return found


def test_live_activity_state_opens_only_for_its_activity(tmp_path: Path) -> None:
    probe = tmp_path / "live-activities"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-enable-bare-slash-regex",
            str(ROOT / "apple/Shared/LiveActivities.swift"),
            str(ROOT / "apple/Shared/LiveDisplayKey.swift"),
            str(ROOT / "apple/Shared/NativeRoute.swift"),
            str(ROOT / "apple/Shared/PushPayload.swift"),
            str(ROOT / "apple/Shared/AttentionState.swift"),
            str(ROOT / "apple/App/AttentionNotifications.swift"),
            str(ROOT / "apple/tests/LiveActivityTests.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(60),
    )
    busy, days = tmp_path / "busy-days.json", busy_days()
    assert len(days) > 200, "the days are not empty"
    busy.write_text(json.dumps(days), encoding="utf-8")
    done = subprocess.run(
        [str(probe), str(ROOT / "apple/tests/fixtures/live-sealed.json"), str(busy)],
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    )
    assert "largest activity state" in done.stdout
    assert "live activity probe passed" in done.stdout


def test_signing_out_and_removing_a_workspace_end_its_countdown() -> None:
    """What the probe shows of `forget` helps only where the app calls it (review of 23 December: the card stayed)."""
    source = (ROOT / "apple/App/HeinzelApp.swift").read_text(encoding="utf-8")
    forgets = "AttentionPhone.shared?.forget()"
    disconnect = source.split("    private func disconnect() {", 1)[1].split("\n    }\n", 1)[0]
    assert disconnect.index('serverOrigin = ""') < disconnect.index(forgets), "or the next read finds the sign-in again"
    assert "PushNotifications.shared.signedOut(" in disconnect.split("endpoint = nil", 1)[0], "pushed reminders end too"
    removal = source.split("    private func forgetSingle(", 1)[1].split("\n    }\n", 1)[0]
    assert "disconnect()" in removal
    assert "signedOut(scope: WorkspaceNotifications.shared.scope(for: removed), removed: true)" in removal
    chosen = removal.split("if serverOrigin == item.address {", 1)[1].split("\n        }\n", 1)[0]
    assert chosen.index('serverOrigin = ""') < chosen.index(forgets)
    # A refusal goes the same way, whichever part of the app hears it (the third review: the widgets heard it first).
    assert forgets in source.split("PushNotifications.shared.endCountdown(of:", 1)[1].split("\n        }\n", 1)[0]
    report = source.split("}, reportError: { message in", 1)[1].split("}, appearance:", 1)[0]
    lost = source.split("            case .lost(let lost):", 1)[1].split("\n        })\n", 1)[0]
    for heard in (report, lost):
        refused = heard.split("revokesAccess", 1)[1].split("}", 1)[0]
        assert "PushNotifications.shared.signedOut(scope:" in refused, "401 and 403 alike"
    phone = (ROOT / "apple/App/LiveActivityController.swift").read_text(encoding="utf-8")
    clear = phone.split("    private func clear() async {", 1)[1].split("\n    }\n", 1)[0]
    assert "LiveActivityController.forget()" in clear
    assert "AttentionNotifications.forget(" in clear
    kept = phone.split("    static func forget(defaults:", 1)[1].split("\n    }\n", 1)[0]
    assert "removeObject(forKey: keptKey)" in kept
    assert "endNow(" in kept
