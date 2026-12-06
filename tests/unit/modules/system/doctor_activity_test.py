"""The process activity surfaces of Doctor: the verdict sentence, the check and the Today widget (ADR 0184)."""

import json
from pathlib import Path

import pytest

from heinzel import ListWidget, Settings, Status
from heinzel.modules.system import doctor
from heinzel.modules.system.doctor import _activity
from heinzel.spec._activity import ActivityReport, ProcessActivity

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "activity_report.json"


def _report() -> ActivityReport:
    return ActivityReport.model_validate(json.loads(FIXTURE.read_text()))


def _web(report: ActivityReport | None = None) -> ProcessActivity:
    return (report or _report()).processes[0]


def _with(process: ProcessActivity, *, cpu: float | None = None, **sampler: object) -> ProcessActivity:
    """The process with every window at `cpu` percent and the sampler changed."""
    windows = [w.model_copy(update={"cpu_percent": cpu}) if cpu is not None else w for w in process.windows]
    return process.model_copy(update={"windows": windows, "sampler": process.sampler.model_copy(update=sampler)})


def test_the_verdict_names_the_top_bucket_and_its_plugin():
    assert _activity.verdict_for(_web(), 300) == (
        "hz web uses 36% of one core over 5 minutes, mostly connector github (heinzel-github)."
    )


def test_the_verdict_names_an_area_by_its_name_alone():
    process = _web()
    window = process.windows[1].model_copy(update={"buckets": process.windows[1].buckets[2:]})
    process = process.model_copy(update={"windows": [window]})
    assert _activity.verdict_for(process, 300) == "hz web uses 36% of one core over 5 minutes, mostly hz heads.web."


def test_a_process_below_ten_percent_is_quiet():
    sentence = _activity.verdict_for(_with(_web(), cpu=3.4), 60)
    assert sentence == "hz web is quiet: 3.4% of one core over 1 minute."


def test_more_than_one_core_says_how_many():
    sentence = _activity.verdict_for(_with(_web(), cpu=135.0), 3600)
    assert sentence.startswith("hz web uses 135% of one core over hour, mostly connector github")
    assert "(about 1.4 cores)" in sentence


@pytest.mark.parametrize(
    ("state", "words"),
    [("paused", "Sampling is paused for hz web"), ("off", "Sampling is off for hz web")],
)
def test_a_sampler_that_does_not_sample_says_so_instead_of_a_figure(state, words):
    sentence = _activity.verdict_for(_with(_web(), state=state, interval_ms=0), 300)
    assert sentence.startswith(words)
    assert "%" not in sentence


def test_estimated_shares_are_said():
    assert "estimated" in _activity.verdict_for(_with(_web(), precision="estimated"), 300)


def test_a_window_not_yet_covered_says_it_is_warming_up():
    daemon = _report().processes[1]
    sentence = _activity.verdict_for(daemon, 3600)
    assert "warming up, 204 of 3600 seconds seen" in sentence
    assert "warming up" not in _activity.verdict_for(_web(), 3600)


def test_a_window_without_data_is_warming_up():
    process = _web().model_copy(update={"windows": []})
    assert _activity.verdict_for(process, 60) == "hz web was just started: warming up, no activity to report yet."


def test_the_overview_picks_the_busiest_process_and_can_narrow_to_one():
    report = _report()
    everything = _activity.overview(report, 60, None)
    assert everything.verdict.startswith("hz web uses 46% of one core over 1 minute")
    assert [w.seconds for p in everything.report.processes for w in p.windows] == [60, 60]
    daemon = _activity.overview(report, 60, 48190)
    assert daemon.verdict.startswith("hz daemon uses 19% of one core over 1 minute, mostly job org:digest")
    assert [p.facts.pid for p in daemon.report.processes] == [48190]
    assert _activity.overview(report, 60, 1).verdict == "No long-lived hz process with pid 1 is reporting."


def test_an_empty_report_has_nothing_to_say():
    assert _activity.overview(ActivityReport(), 300, None).verdict == _activity.NO_DATA


def test_the_human_view_has_the_verdict_buckets_heads_and_facts(capsys):
    from rich.console import Console

    console = Console(width=200, record=True)
    console.print(_activity.render(_activity.overview(_report(), 300, 48213)))
    text = console.export_text()
    lines = text.splitlines()
    assert lines[0].startswith("hz web uses 36% of one core over 5 minutes")
    assert "connector github" in text
    assert "heinzel-github" in text
    assert "Heads: rest 25%, mcp 3.2%, other 8.0%" in text
    assert (
        "Process: up 2 h 51 min, 14 threads, 2 children (git, node), 312 MB memory (peak 402 MB), 87 open files."
        in text
    )
    assert "The snapshot of process 47002 is stale" in text


def test_the_check_is_up_below_half_a_core_and_says_what_it_saw():
    check = _activity.check_for(_report())
    assert (check.name, check.status) == ("process activity", Status.UP)
    assert check.detail == "hz web: 36% of one core over 5 minutes"


def test_the_check_degrades_above_half_a_core_with_the_top_three_buckets():
    process = _web()
    hot = process.windows[1].model_copy(update={"cpu_percent": 50.1})
    report = ActivityReport(processes=[process.model_copy(update={"windows": [hot]})])
    check = _activity.check_for(report)
    assert check.status is Status.DEGRADED
    assert check.detail.startswith("hz web uses 50% of one core over 5 minutes: connector github (heinzel-github) 18%")
    assert check.detail.count(";") == 2  # three buckets
    assert "library httpx" not in check.detail
    assert check.fix == "See what keeps it busy: hz system doctor activity"


def test_the_check_does_not_degrade_at_exactly_half_a_core():
    process = _web()
    window = process.windows[1].model_copy(update={"cpu_percent": 50.0})
    report = ActivityReport(processes=[process.model_copy(update={"windows": [window]})])
    assert _activity.check_for(report).status is Status.UP


@pytest.mark.parametrize(("state", "note"), [("off", "sampling is off"), ("paused", "sampling is paused")])
def test_a_sampler_that_is_off_is_up_with_a_note(state, note):
    report = ActivityReport(processes=[_with(_web(), cpu=300.0, state=state)])
    check = _activity.check_for(report)
    assert check.status is Status.UP
    assert note in check.detail


def test_no_process_is_up():
    assert _activity.check_for(ActivityReport()).status is Status.UP


def test_a_reader_that_fails_is_a_finding_not_a_crash(monkeypatch):
    def broken(_state: Path) -> ActivityReport:
        msg = "snapshot unreadable"
        raise OSError(msg)

    monkeypatch.setattr(_activity, "read_report", broken)
    check = doctor.activity_check(Settings())
    assert (check.status, check.detail) == (Status.DEGRADED, "OSError: snapshot unreadable")


def test_the_check_is_part_of_the_core_checks(monkeypatch):
    monkeypatch.setattr(_activity, "read_report", lambda _state: _report())
    assert doctor.activity_check(Settings()).name == "process activity"


def test_the_widget_has_the_verdict_three_buckets_and_the_process_line():
    widget = _activity.widget_for(_activity.overview(_report(), 300, None))
    assert isinstance(widget, ListWidget)
    assert widget.title == "Process activity"
    rows = [(item.text, item.detail) for item in widget.items]
    assert rows == [
        ("hz web uses 36% of one core over 5 minutes", "mostly connector github (heinzel-github)"),
        ("github", "heinzel-github, 18% of one core"),
        ("org.attention", "core, 7.6% of one core"),
        ("hz heads.web", "core, 4.8% of one core"),
        ("hz web, pid 48213", "2 children, 14 threads, 312 MB memory"),
    ]
    assert widget.items[0].tone == "neutral"


def test_the_widget_text_fits_the_card_and_warns_when_busy():
    process = _web()
    hot = process.windows[1].model_copy(update={"cpu_percent": 120.0})
    result = _activity.overview(ActivityReport(processes=[process.model_copy(update={"windows": [hot]})]), 300, None)
    widget = _activity.widget_for(result)
    assert widget is not None
    assert widget.items[0].tone == "warn"
    assert all(len(item.text) <= 80 for item in widget.items)


def test_the_widget_of_a_paused_sampler_names_no_buckets():
    result = _activity.overview(ActivityReport(processes=[_with(_web(), state="paused")]), 300, None)
    widget = _activity.widget_for(result)
    assert widget is not None
    assert len(widget.items) == 2
    assert widget.items[0].text.startswith("Sampling is paused for hz web")
    assert widget.items[1].text == "hz web, pid 48213"


def test_no_widget_without_a_process():
    assert _activity.widget_for(_activity.overview(ActivityReport(), 300, None)) is None
