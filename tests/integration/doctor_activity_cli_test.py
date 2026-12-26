"""`hz system doctor activity` through the CLI, MCP, REST and web heads, with the reader answering a fixture."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import Status
from heinzel.modules.system import doctor
from heinzel.modules.system.doctor import _activity, _compute
from heinzel.spec._activity import ActivityReport
from heinzel.testing.heads import HEADS, operate

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "activity_report.json"


@pytest.fixture(autouse=True)
def _reader(monkeypatch):
    report = ActivityReport.model_validate(json.loads(FIXTURE.read_text()))
    monkeypatch.setattr(_activity, "read_report", lambda _state: report)
    monkeypatch.setattr(_compute, "read_table", lambda _roots: [])  # an empty table: the live one changes between heads
    monkeypatch.setattr(_activity, "clock", lambda: datetime(2026, 3, 5, 9, 30, tzinfo=UTC))


def test_json_carries_the_compute_breakdown_by_kind(kernel):
    result = operate("cli", kernel, "system.doctor.activity", window=300)
    assert result.status == 0, result.detail
    assert isinstance(result.payload, dict)
    families = [family["name"] for family in result.payload["compute"]["families"]]
    assert families == ["Python", "Mac app", "Graphics and media", "Web content", "Tools", "Other"]


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


def test_json_has_the_verdict_the_window_and_one_window_per_process(kernel):
    result = operate("cli", kernel, "system.doctor.activity", window=60, pid=48190)
    assert result.status == 0, result.detail
    data = result.payload
    assert isinstance(data, dict)
    assert data["window"] == 60
    assert data["verdict"].startswith("hz daemon uses 19% of one core over 1 minute, mostly job org:digest")
    (process,) = data["report"]["processes"]
    assert process["facts"]["pid"] == 48190
    assert [w["seconds"] for w in process["windows"]] == [60]


def test_a_window_that_is_not_kept_is_refused_with_the_choices(kernel):
    result = operate("cli", kernel, "system.doctor.activity", window=120)
    assert result.status != 0
    assert "60, 300, 3600" in result.detail


def test_a_pid_nobody_reports_says_so(kernel):
    result = operate("cli", kernel, "system.doctor.activity", pid=7)
    assert isinstance(result.payload, dict)
    assert result.payload["verdict"] == "No long-lived hz process with pid 7 is reporting."


def test_doctor_still_runs_and_carries_the_activity_check(kernel):
    checks = doctor.core(kernel)
    check = next(c for c in checks if c.name == "process activity")
    assert (check.name, check.status) == ("process activity", Status.UP)


@pytest.mark.parametrize("head", HEADS)
def test_every_head_answers_the_same(kernel, head):
    result = operate(head, kernel, "system.doctor.activity", window=300)
    assert result.error_kind is None, result.detail
    assert result.status == (200 if head in {"api", "web"} else 0), result.detail
    expected = operate("cli", kernel, "system.doctor.activity", window=300)
    assert result.payload == expected.payload
    assert isinstance(result.payload, dict)
    assert result.payload["window"] == 300
    compute = result.payload["about"]["compute"]
    assert compute["missing"] == "Programs that have already ended, and Heinzel open in an ordinary browser."
    assert compute["read_at"] == "2026-03-05T09:30:00Z"
