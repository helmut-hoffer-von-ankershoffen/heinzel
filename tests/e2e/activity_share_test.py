"""The process activity card in Chromium and WebKit, desktop and phone, light and dark (ADR 0184).

The widget is the real `widget_for` of made-up reports; `HZ_SCREENSHOTS=dir` keeps one screenshot per case.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.modules.system.doctor import _activity
from heinzel.spec._activity import ActivityReport
from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "activity_report.json"
BUCKETS = [
    ("job", "calendar:sync", "google", 46.0),
    ("connector", "imap", "mail", 9.6),
    ("internal", "hz modules.system.doctor.activity.sampler.reader", None, 5.9),
    ("library", "library pydantic", None, 4.4),
    ("native", "native/unattributed", None, 3.0),
    ("operation", "notes.search", "notes", 2.2),
    ("connector", "caldav", "google", 1.5),
    ("internal", "hz storage", None, 0.9),
]


# The names the owner saw cut after 15 characters, and enough small parts to fold into "12 others".
LONG_BUCKETS = [
    ("internal", "hz services.insights.refresh", None, 23.0),
    ("job", "heinzel-weather:watch-forecast", "heinzel-weather", 16.0),
    ("native", "native/unattributed", None, 9.0),
    ("job", "org:calendar-reminders", "org", 8.0),
    *[("job", f"system.state:publish-snapshot-{n}", None, 1.0) for n in range(13)],
]


def _report(scale: float, buckets: list[tuple[str, str, str | None, float]] = BUCKETS) -> ActivityReport:
    """The fixture's first process with the buckets of a busy background service, scaled by `scale`."""
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    process = raw["processes"][0]
    total = sum(cpu for *_, cpu in buckets) * scale
    for window in process["windows"]:
        window["cpu_percent"] = total
        window["buckets"] = [
            {"kind": kind, "name": name, "plugin": plugin, "cpu_percent": cpu * scale, "share": cpu / (total / scale)}
            for kind, name, plugin, cpu in buckets
        ]
    raw["processes"] = [process]
    raw["problems"] = []
    return ActivityReport.model_validate(raw)


@pytest.mark.timeout(900)
def test_the_activity_card_renders_its_share_bar_in_both_engines_and_both_modes(tmp_path):
    scenarios = [
        {
            "name": name,
            "views": [
                view.model_dump(mode="json")
                for view in _activity.widget_for(_activity.overview(_report(scale, buckets), 300, None)).views  # ty: ignore[possibly-missing-attribute]
            ],
        }
        for name, scale, buckets in (("busy", 1.0, BUCKETS), ("over", 2.0, BUCKETS), ("long", 1.0, LONG_BUCKETS))
    ]
    views = tmp_path / "views.json"
    views.write_text(json.dumps(scenarios), encoding="utf-8")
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
        [*run, "exec", "node", "e2e/activity-share.mjs", str(views), *([shots] if shots else [])],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(300),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == [
        {"browser": engine, "viewport": viewport, "mode": mode}
        for engine in ("chromium", "webkit")
        for viewport in ("desktop", "phone")
        for mode in ("light", "dark")
    ]
