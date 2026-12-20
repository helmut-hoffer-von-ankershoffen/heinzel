"""Each Today card with a page opens it from the same corner, in Chromium and WebKit, desktop and phone, light and dark.

The process activity card is the real `widget_for` with the page its widget declares; the others are cards as a
plugin declares them: a panel, a plugin page and the Doctor. `HZ_SCREENSHOTS=dir` keeps one screenshot per case.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel import GraphicRow, GraphicWidget, MetricWidget, Navigate, Sparkline
from heinzel.modules.system import doctor
from heinzel.modules.system.doctor import _activity
from heinzel.modules.system.doctor._compute import ComputeBreakdown, ComputeFamily
from heinzel.spec._activity import ActivityReport
from heinzel.spec._look_lets import WidgetLet
from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "activity_report.json"


def _entry(id_: str, widget: dict, detail: Navigate | None, views: list | None = None, order: int = 500) -> dict:
    return {
        "id": id_,
        "module": id_.partition(":")[0],
        "plugin": None,
        "order": order,
        "refresh": 60,
        "slots": {"today": True},
        "problem": None,
        "widget": widget,
        "views": views,
        "selected": None,
        "detail": detail.model_dump(mode="json") if detail else None,
    }


def _activity_entry() -> dict:
    """The real card: `widget_for` of a busy report with compute by kind, and the page its widget declares."""
    report = ActivityReport.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    result = _activity.overview(report, 300, None).model_copy(
        update={
            "compute": ComputeBreakdown(
                window=300,
                families=[
                    ComputeFamily(name="Python", processes=3, cpu_seconds=51.2, cpu_percent=17.1, share=0.8),
                    ComputeFamily(name="Web content", processes=2, cpu_seconds=12.8, cpu_percent=4.3, share=0.2),
                ],
            )
        }
    )
    card = _activity.widget_for(result)
    assert card is not None
    let = next(let for let in doctor.module.lets if isinstance(let, WidgetLet))
    views = [view.model_dump(mode="json") for view in card.views]
    return _entry("system.doctor:process-activity", views[0]["widget"], let.detail, views, order=610)


@pytest.mark.timeout(900)
def test_every_card_with_a_page_opens_it_from_the_same_corner(tmp_path):
    activity = _activity_entry()
    entries = [
        activity,
        _entry(
            "panel:today",
            MetricWidget(label="Panel value", value="42").model_dump(mode="json"),
            Navigate(path="/?panel=panel:inspector"),
        ),
        _entry(
            "page:forecast",
            MetricWidget(label="Forecast", value="18°").model_dump(mode="json"),
            Navigate(path="/plugins/page/forecast"),
        ),
        _entry(
            "machine:load",
            MetricWidget(label="Computer resources", value="31%").model_dump(mode="json"),
            Navigate(path="/doctor"),
        ),
        _entry(
            "work:today",
            GraphicWidget(
                label="Activity",
                value="13 open PRs",
                caption="3 ready · 4 need work · 6 in CI",
                rows=[
                    GraphicRow(label="PRs merged today", value="21", spark=Sparkline(summary="Merges", values=[4, 21])),
                    GraphicRow(label="Open bugs", value="60", spark=Sparkline(summary="Bugs", values=[65, 60])),
                ],
            ).model_dump(mode="json"),
            Navigate(path="/plugins/work/activity"),
        ),
        _entry("plain:today", MetricWidget(label="No page", value="1").model_dump(mode="json"), None),
    ]
    title = activity["widget"]["label"]
    cases = [
        {"id": activity["id"], "title": title, "lands": "/doctor/activity"},
        {"id": activity["id"], "title": title, "view": "Compute by kind", "lands": "/doctor/activity?show=compute"},
        {"id": "work:today", "title": "Activity", "lands": "/plugins/work/activity"},
        {"id": "panel:today", "title": "Panel value", "lands": "/?panel=panel:inspector"},
        {"id": "page:forecast", "title": "Forecast", "lands": "/plugins/page/forecast"},
        {"id": "machine:load", "title": "Computer resources", "lands": "/doctor"},
    ]
    fixture = tmp_path / "widgets.json"
    fixture.write_text(json.dumps({"entries": entries, "cases": cases, "closed": ["plain:today"]}), encoding="utf-8")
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
        [*run, "exec", "node", "e2e/widget-detail.mjs", str(fixture), *([shots] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(600),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "viewport": viewport, "mode": mode}
        for engine in ("chromium", "webkit")
        for viewport in ("desktop", "phone")
        for mode in ("light", "dark")
    ]
