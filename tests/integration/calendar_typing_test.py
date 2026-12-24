"""A connector typed strictly builds an `Event` from `Invitee`s or `Participant`s and reads `list[Invitee]` back."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration

SNIPPET = """
from datetime import UTC, datetime

from heinzel import Event, Invitee, Participant, WorkingLocation, is_https_url

start = datetime(2026, 11, 17, 9, tzinfo=UTC)
end = datetime(2026, 11, 17, 10, tzinfo=UTC)
guests: list[Invitee] = [Invitee(name="Mira", email="mira@example.com", response="accepted")]
plain: list[Participant] = [Participant(name="Tom", email="tom@example.com")]
event = Event(id="e1", title="Planning", start=start, end=end, attendees=guests)
older = Event(id="e2", title="Planning", start=start, end=end, attendees=plain)
place = Event(
    id="e3",
    title="Office",
    start=start,
    end=end,
    kind="working_location",
    working_location=WorkingLocation(type="office", label="Berlin"),
    color="#33b679",
)
read: list[Invitee] = event.attendees
safe: bool = is_https_url("https://meet.example.com/x")
"""


def test_a_strict_pyright_accepts_a_connector_building_events(tmp_path: Path) -> None:
    (tmp_path / "connector.py").write_text(SNIPPET, encoding="utf-8")
    environment = Path(sys.prefix)  # named, so pyright starts no interpreter to ask where the packages are
    config = {"typeCheckingMode": "strict", "pythonVersion": "3.15"}
    config |= {"venvPath": str(environment.parent), "venv": environment.name}
    (tmp_path / "pyrightconfig.json").write_text(json.dumps(config), encoding="utf-8")
    pyright = Path(sys.executable).with_name("pyright")
    found = subprocess.run(
        [str(pyright), "--outputjson", "-p", str(tmp_path / "pyrightconfig.json"), str(tmp_path / "connector.py")],
        capture_output=True,
        text=True,
        timeout=scaled(120),
        check=False,
    )
    report = json.loads(found.stdout)
    assert [d["message"] for d in report["generalDiagnostics"]] == []
    assert report["summary"]["filesAnalyzed"] == 1
