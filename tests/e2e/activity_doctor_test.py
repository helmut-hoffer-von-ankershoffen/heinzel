"""The Doctor page's process activity section in Chromium and WebKit, desktop and phone, light and dark (ADR 0184).

The answers are the real `overview` of made-up reports; `HZ_SCREENSHOTS=dir` keeps one screenshot per case.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import pytest

from heinzel.modules.system.doctor import _activity
from heinzel.spec._activity import WINDOWS, ActivityReport
from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "activity_report.json"


def _raw() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads(FIXTURE.read_text(encoding="utf-8")))


def _answers(raw: dict[str, Any]) -> dict[str, Any]:
    report = ActivityReport.model_validate(raw)
    return {str(seconds): _activity.overview(report, seconds, None).model_dump(mode="json") for seconds in WINDOWS}


def _scenarios() -> list[dict[str, Any]]:
    warming = _raw()
    warming["processes"] = warming["processes"][:1]
    for window in warming["processes"][0]["windows"]:
        window["covered_seconds"] = 20.0
    off = _raw()
    off["processes"] = off["processes"][:1]
    off["processes"][0]["sampler"].update(state="off", interval_ms=0)
    return [
        {
            "name": "busy",
            "answers": _answers(_raw()),
            "bars": True,
            "words": ["Estimated: this system has no per-thread"],
        },
        {
            "name": "warming",
            "answers": _answers(warming),
            "bars": True,
            "words": ["Warming up: 20 of 300 seconds seen"],
        },
        {"name": "off", "answers": _answers(off), "words": ["Sampling is off"]},
        {
            "name": "empty",
            "answers": _answers({"processes": [], "problems": []}),
            "words": ["No hz process has reported yet"],
        },
        {"name": "error", "answers": {}, "status": 500},
    ]


@pytest.mark.timeout(1200)
def test_the_doctor_activity_section_renders_in_both_engines_and_both_modes(tmp_path: Path) -> None:
    scenarios = tmp_path / "scenarios.json"
    scenarios.write_text(json.dumps(_scenarios()), encoding="utf-8")
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = os.environ.get("HZ_SCREENSHOTS")
    result = subprocess.run(
        [*run, "exec", "node", "e2e/activity-doctor.mjs", str(scenarios), *([shots] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(900),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == {"cases": 2 * 2 * 2 * 5}
