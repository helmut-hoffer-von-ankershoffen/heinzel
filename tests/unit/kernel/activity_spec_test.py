"""The process activity report's model refuses what the sampler must never write (ADR 0184)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from heinzel.spec._activity import (
    MAX_BUCKETS,
    MAX_NAME,
    ActivityBucket,
    ActivityReport,
    ActivityWindow,
    HeadShare,
    ProcessActivity,
    ProcessFacts,
    SamplerState,
)

pytestmark = pytest.mark.unit

STARTED = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


def _facts(**changes: Any) -> ProcessFacts:
    fields: dict[str, Any] = {
        "role": "web",
        "name": "hz",
        "pid": 4242,
        "started_at": STARTED,
        "uptime_seconds": 120.0,
        "threads": 9,
        "children": 0,
        "rss_mb": 180.5,
    }
    return ProcessFacts.model_validate(fields | changes)


def _bucket(**changes: Any) -> ActivityBucket:
    fields: dict[str, Any] = {"kind": "connector", "name": "github", "cpu_percent": 12.5, "share": 0.4}
    return ActivityBucket.model_validate(fields | changes)


def test_a_complete_report_round_trips_through_json() -> None:
    window = ActivityWindow(
        seconds=60,
        covered_seconds=42,
        cpu_percent=31.0,
        buckets=[_bucket(), _bucket(kind="native", name="native/unattributed", cpu_percent=3.0, share=0.1)],
        heads=[HeadShare(head="rest", cpu_percent=20.0, share=0.65)],
    )
    sampler = SamplerState(state="running", interval_ms=100, overhead_percent=0.2, precision="exact")
    report = ActivityReport(
        processes=[ProcessActivity(facts=_facts(), windows=[window], sampler=sampler, sampled_at=STARTED)]
    )

    assert ActivityReport.model_validate_json(report.model_dump_json()) == report


@pytest.mark.parametrize(
    ("model", "fields"),
    [
        (ActivityBucket, {"kind": "frame", "name": "x", "cpu_percent": 1, "share": 0.1}),
        (ActivityBucket, {"kind": "job", "name": "x", "cpu_percent": -1, "share": 0.1}),
        (ActivityBucket, {"kind": "job", "name": "x", "cpu_percent": 1, "share": 1.5}),
        (ActivityBucket, {"kind": "job", "name": "\u200b", "cpu_percent": 1, "share": 0.1}),
        (ActivityBucket, {"kind": "job", "name": "x", "cpu_percent": 1, "share": 0.1, "frames": ["a.py:1"]}),
        (HeadShare, {"head": "browser", "cpu_percent": 1, "share": 0.1}),
        (SamplerState, {"state": "sleeping", "interval_ms": 100, "overhead_percent": 0, "precision": "exact"}),
        (SamplerState, {"state": "running", "interval_ms": 100, "overhead_percent": 0, "precision": "rough"}),
        (ActivityWindow, {"seconds": 120, "covered_seconds": 0, "cpu_percent": 0}),
        (ActivityWindow, {"seconds": 60, "covered_seconds": 61, "cpu_percent": 0}),
    ],
)
def test_unknown_kinds_and_impossible_values_are_refused(model: type[Any], fields: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(fields)


def test_a_window_holds_at_most_the_bucket_limit() -> None:
    with pytest.raises(ValidationError):
        ActivityWindow(seconds=60, covered_seconds=60, cpu_percent=1, buckets=[_bucket()] * (MAX_BUCKETS + 1))


def test_a_process_lists_each_window_once() -> None:
    window = ActivityWindow(seconds=300, covered_seconds=300, cpu_percent=1)
    sampler = SamplerState(state="off", interval_ms=0, overhead_percent=0, precision="estimated")

    with pytest.raises(ValidationError, match="Each window appears once"):
        ProcessActivity(facts=_facts(), windows=[window, window], sampler=sampler, sampled_at=STARTED)


def test_names_become_one_short_clean_line() -> None:
    facts = _facts(name="hz\x1b[31m\nweb", parent_name="launchd", top_children=["git\u202e", "x" * 500])

    assert facts.name == "hz[31m web"
    assert facts.top_children == ["git", "x" * MAX_NAME]
    assert _bucket(name="  library   httpx ").name == "library httpx"
    assert _bucket(plugin=None).plugin is None


def test_naive_timestamps_are_refused() -> None:
    with pytest.raises(ValidationError):
        _facts(started_at=datetime(2026, 12, 6, 8, 0))  # noqa: DTZ001 - the naive value under test


def test_problems_are_kept_as_plain_lines() -> None:
    report = ActivityReport(problems=["snapshot of 77\nis stale\x07"])

    assert report.problems == ["snapshot of 77 is stale"]
