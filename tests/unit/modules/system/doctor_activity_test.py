"""The process activity surfaces of Doctor: the verdict sentence, the check and the Today widget (ADR 0184)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import GraphicWidget, ListWidget, Settings, Status, WidgetViews
from heinzel.modules.system import doctor
from heinzel.modules.system.doctor import _activity
from heinzel.modules.system.doctor._compute import ComputeBreakdown, ComputeFamily
from heinzel.spec._activity import ActivityBucket, ActivityReport, ProcessActivity, WindowSeconds
from heinzel.spec._contributions import MAX_GRAPHIC_DETAIL, ShareSegment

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


def _views(widget: WidgetViews | None) -> tuple[GraphicWidget, ListWidget]:
    assert widget is not None
    graphic, facts = (view.widget for view in widget.views)
    assert isinstance(graphic, GraphicWidget)
    assert isinstance(facts, ListWidget)
    return graphic, facts


def test_the_widget_is_a_graphic_with_a_share_bar_and_a_list_of_facts():
    graphic, facts = _views(_activity.widget_for(_activity.overview(_report(), 300, None)))
    assert (graphic.label, graphic.value, graphic.caption) == ("hz web, over 5 minutes", "36%", "of one core")
    assert graphic.detail is not None
    assert graphic.detail.startswith("hz web uses 36% of one core")
    assert graphic.shares is not None
    assert graphic.shares.segments[0].label == "github"
    assert graphic.shares.segments[0].detail == "heinzel-github"
    assert 0.9 <= sum(segment.share for segment in graphic.shares.segments) <= 1.001
    rows = [(item.text, item.detail) for item in facts.items]
    assert rows[0] == ("hz web, pid 48213", "2 children, 14 threads, 312 MB memory")
    assert ("github", "heinzel-github, 18% of one core") in rows


def test_the_share_bar_folds_the_rest_into_others():
    process = _web()
    window = process.windows[1]
    many = [
        window.buckets[0].model_copy(update={"name": f"job{n}", "share": 0.1, "cpu_percent": 3.6}) for n in range(10)
    ]
    process = process.model_copy(update={"windows": [window.model_copy(update={"buckets": many})]})
    graphic, _ = _views(_activity.widget_for(_activity.overview(ActivityReport(processes=[process]), 300, None)))
    assert graphic.shares is not None
    labels = [segment.label for segment in graphic.shares.segments]
    assert labels == ["job0", "job1", "job2", "job3", "6 others"]
    assert graphic.shares.segments[-1].share == pytest.approx(0.6)


def test_the_share_bar_sends_whole_names_for_the_legend_to_wrap():
    process = _web()
    window = process.windows[1]
    names = ["hz modules.system.daemon", "org:calendar-reminders", "system.state:publish-snapshot"]
    buckets = [
        window.buckets[0].model_copy(update={"name": name, "share": 0.3, "cpu_percent": 5.0, "plugin": None})
        for name in names
    ]
    process = process.model_copy(update={"windows": [window.model_copy(update={"buckets": buckets})]})
    graphic, _ = _views(_activity.widget_for(_activity.overview(ActivityReport(processes=[process]), 300, None)))
    assert graphic.shares is not None
    assert [segment.label for segment in graphic.shares.segments] == names
    assert "…" not in graphic.shares.summary
    assert all(name in graphic.shares.summary for name in names)


def test_a_graphic_with_over_one_core_says_cores_and_warns():
    process = _web()
    hot = process.windows[1].model_copy(update={"cpu_percent": 142.0})
    result = _activity.overview(ActivityReport(processes=[process.model_copy(update={"windows": [hot]})]), 300, None)
    graphic, facts = _views(_activity.widget_for(result))
    assert (graphic.value, graphic.caption, graphic.tone) == ("1.4 cores", "142% of one core", "warn")
    assert graphic.detail is not None
    assert graphic.detail.endswith("(about 1.4 cores).")
    assert facts.items[1].tone == "warn"
    assert all(len(item.text) <= 80 for item in facts.items)


def test_the_widget_of_a_paused_sampler_has_no_bar_and_no_buckets():
    result = _activity.overview(ActivityReport(processes=[_with(_web(), state="paused")]), 300, None)
    graphic, facts = _views(_activity.widget_for(result))
    assert (graphic.value, graphic.shares) == ("Paused", None)
    assert facts.items[0].text == "hz web, pid 48213"
    assert len(facts.items) == 2
    assert facts.items[1].text.startswith("Sampling is paused for hz web")


@pytest.mark.parametrize(
    ("cpu", "covered", "state", "shown"),
    [
        (9.9, 300.0, "running", False),  # quiet: no news
        (10.0, 300.0, "running", True),  # at work
        (80.0, 300.0, "slowed", True),  # too much
        (80.0, 20.0, "running", False),  # just started
        (80.0, 300.0, "off", False),  # the person's own choice
        (0.0, 300.0, "paused", True),  # it stopped itself
    ],
)
def test_today_has_the_card_only_while_hz_is_at_work_or_something_is_wrong(cpu, covered, state, shown):
    process = _with(_web(), state=state)
    window = process.windows[1].model_copy(update={"cpu_percent": cpu, "covered_seconds": covered})
    report = ActivityReport(processes=[process.model_copy(update={"windows": [window]})])
    assert (_activity.widget_for(_activity.overview(report, 300, None)) is not None) is shown


def test_no_widget_without_a_process():
    assert _activity.widget_for(_activity.overview(ActivityReport(), 300, None)) is None


def _bucket(kind: str, name: str, plugin: str | None = None) -> ActivityBucket:
    return ActivityBucket.model_validate({"kind": kind, "name": name, "plugin": plugin, "cpu_percent": 1, "share": 0.1})


@pytest.mark.parametrize(
    ("kind", "name", "plugin", "words"),
    [
        ("internal", "hz modules.system.daemon", None, ("hz modules.system.daemon", "Heinzel core")),
        ("internal", "heinzel_google.calendar", "heinzel-google", ("heinzel_google.calendar", "heinzel-google")),
        ("job", "org:calendar-reminders", None, ("Calendar reminders", "scheduled job")),
        ("job", "weather:watch", "heinzel-weather", ("Weather watch", "scheduled job")),
        ("job", "calendar:sync", "heinzel-google", ("Calendar sync", "scheduled job")),
        ("operation", "system.state:publish", None, ("system.state:publish", "on request")),
        ("connector", "github", "heinzel-github", ("github", "heinzel-github")),
        ("connector", "imap", None, ("imap", "connector")),
        ("library", "library httpx", None, ("httpx", "library")),
        ("native", "native/unattributed", None, ("Native code", "not attributed")),
        ("other", "other", None, ("other", None)),
    ],
)
def test_the_legend_names_every_bucket_in_full_and_says_what_kind_it_is(kind, name, plugin, words):
    assert _activity.legend_words(_bucket(kind, name, plugin)) == words


def test_the_server_sends_whole_names_and_leaves_shortening_to_the_app():
    process = _web()
    window = process.windows[1]
    names = [
        ("internal", "hz modules.system.daemon"),
        ("job", "org:calendar-reminders"),
        ("operation", "system.state:publish"),
    ]
    buckets = [
        window.buckets[0].model_copy(update={"kind": kind, "name": name, "plugin": None, "share": 0.3})
        for kind, name in names
    ]
    process = process.model_copy(update={"windows": [window.model_copy(update={"buckets": buckets})]})
    graphic, _ = _views(_activity.widget_for(_activity.overview(ActivityReport(processes=[process]), 300, None)))
    assert graphic.shares is not None
    segments = [(segment.label, segment.detail) for segment in graphic.shares.segments]
    assert segments == [
        ("hz modules.system.daemon", "Heinzel core"),
        ("Calendar reminders", "scheduled job"),
        ("system.state:publish", "on request"),
    ]
    assert "…" not in graphic.shares.summary
    assert graphic.shares.summary.startswith("Share of CPU time: hz modules.system.daemon 30%, Calendar reminders 30%")


def test_a_summary_too_long_for_its_field_names_what_fits_and_counts_the_rest():
    parts = [ShareSegment(label=f"{n}" * 70, share=0.1) for n in range(5)]
    summary = _activity._summary(parts)
    assert len(summary) <= MAX_GRAPHIC_DETAIL
    assert summary.endswith("and 4 more")
    assert summary.startswith("Share of CPU time: " + "0" * 70 + " 10%")


NOW = datetime(2026, 3, 5, 9, 30, tzinfo=UTC)
TOOLS = ComputeFamily(name="Tools", processes=1, cpu_seconds=3.0, cpu_percent=1.0, share=1.0)


def _explained(seconds: WindowSeconds = 300, report: ActivityReport | None = None) -> _activity.ActivityOverview:
    result = _activity.overview(report or _report(), seconds, None)
    compute = ComputeBreakdown(window=seconds, families=[TOOLS])
    return _activity.explained(result.model_copy(update={"compute": compute}), NOW)


def test_every_view_of_the_card_says_where_its_figures_come_from():
    result = _explained()
    widget = _activity.widget_for(result)
    assert widget is not None
    assert result.about is not None
    share, process, compute = (view.widget.about for view in widget.views)
    top = _web()
    assert share == result.about.work.model_copy(update={"read_at": top.sampled_at})
    assert process == result.about.process
    assert compute == result.about.compute
    assert compute.read_at == NOW


@pytest.mark.parametrize(("seconds", "words"), [(60, "last minute"), (300, "last 5 minutes"), (3600, "last hour")])
def test_the_lines_name_the_window_that_was_asked_for(seconds, words):
    about = _explained(seconds).about
    assert about is not None
    assert words in str(about.work.what)
    assert words in str(about.heads.how)
    assert words in str(about.compute.what)


def test_an_estimate_says_how_it_was_estimated():
    about = _explained().about
    assert about is not None
    assert "the time just used goes to the work found running" in str(about.work.how)
    assert "The difference between now and" in str(about.compute.how)
    scaled = _activity.work_about(_explained(), _with(_web(), precision="estimated"))
    assert scaled is not None
    assert scaled.how == "This computer only tells the total, which is split evenly among the work found running."
    averaged = _explained().model_copy(update={"compute": ComputeBreakdown(window=300, estimated=True)})
    about = _activity.explained(averaged, NOW).about
    assert about is not None
    assert "average since it started" in str(about.compute.how)


def test_a_card_without_figures_explains_none():
    paused = _explained(report=ActivityReport(processes=[_with(_web(), state="paused")]))
    graphic, _ = _views(_activity.widget_for(paused.model_copy(update={"compute": None})))
    assert graphic.about is None


def test_the_terminal_says_it_under_the_tables(capsys):
    from rich.console import Console

    console = Console(width=200, record=True)
    console.print(_activity.render(_explained()))
    lines = [line.strip() for line in console.export_text().splitlines()]
    assert lines.count("Where from: Heinzel looks at its own work as it runs, up to ten times a second.") >= 1
    assert "Where from: The computer's own record of the processor time each program has used." in lines
