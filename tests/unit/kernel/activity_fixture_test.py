"""The sample activity report the surfaces and the web app build against is a valid report (ADR 0184)."""

import json
from pathlib import Path

import pytest

from heinzel.spec._activity import WINDOWS, ActivityReport

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).parents[2] / "fixtures" / "activity_report.json"


def test_the_fixture_is_a_valid_report_with_every_window() -> None:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report = ActivityReport.model_validate(raw)

    assert report.model_dump(mode="json") == raw
    assert [process.facts.role for process in report.processes] == ["web", "daemon"]
    for process in report.processes:
        assert tuple(window.seconds for window in process.windows) == WINDOWS
        for window in process.windows:
            assert len(window.buckets) == 6
            assert sum(bucket.share for bucket in window.buckets) <= 1
            assert sum(head.share for head in window.heads) == pytest.approx(1, abs=0.01)
