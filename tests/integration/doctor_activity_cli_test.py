"""`hz system doctor activity` through the CLI, MCP, REST and web heads, with the reader answering a fixture."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from heinzel.heads.cli import build
from heinzel.modules.system.doctor import _activity
from heinzel.spec._activity import ActivityReport
from heinzel.testing.heads import HEADS, operate

pytestmark = pytest.mark.integration

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "activity_report.json"


@pytest.fixture(autouse=True)
def _reader(monkeypatch):
    report = ActivityReport.model_validate(json.loads(FIXTURE.read_text()))
    monkeypatch.setattr(_activity, "read_report", lambda _state: report)


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


def hz(kernel, *args: str):
    return CliRunner().invoke(build(kernel), ["system", "doctor", *args])


def test_the_command_prints_the_verdict_first_then_buckets_heads_and_facts(kernel):
    result = hz(kernel, "activity")
    assert result.exit_code == 0, result.output
    flat = " ".join(result.output.split())  # a terminal wraps lines
    assert flat.startswith("hz web uses 36% of one core over 5 minutes, mostly connector github (heinzel-github).")
    assert result.output.index("Busiest work") < result.output.index("Heads:") < result.output.index("Process:")
    assert "hz daemon (pid 48190)" in result.output


def test_json_has_the_verdict_the_window_and_one_window_per_process(kernel):
    result = hz(kernel, "activity", "--window", "60", "--pid", "48190", "--json")
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["window"] == 60
    assert data["verdict"].startswith("hz daemon uses 19% of one core over 1 minute, mostly job org:digest")
    (process,) = data["report"]["processes"]
    assert process["facts"]["pid"] == 48190
    assert [w["seconds"] for w in process["windows"]] == [60]


def test_a_window_that_is_not_kept_is_refused_with_the_choices(kernel):
    result = hz(kernel, "activity", "--window", "120")
    assert result.exit_code != 0
    assert "60, 300, 3600" in result.output


def test_a_pid_nobody_reports_says_so(kernel):
    result = hz(kernel, "activity", "--pid", "7", "--json")
    assert json.loads(result.output)["verdict"] == "No long-lived hz process with pid 7 is reporting."


def test_doctor_still_runs_and_carries_the_activity_check(kernel):
    result = hz(kernel, "--json")
    checks = json.loads(result.output)["checks"]["system.doctor"]
    assert {key: next(c for c in checks if c["name"] == "process activity")[key] for key in ("name", "status")} == {
        "name": "process activity",
        "status": "up",
    }


@pytest.mark.parametrize("head", HEADS)
def test_every_head_answers_the_same(kernel, head):
    result = operate(head, kernel, "system.doctor.activity", window=300)
    assert result.error_kind is None, result.detail
    assert result.status == (200 if head in {"api", "web"} else 0), result.detail
    expected = operate("cli", kernel, "system.doctor.activity", window=300)
    assert result.payload == expected.payload
    assert isinstance(result.payload, dict)
    assert result.payload["window"] == 300
