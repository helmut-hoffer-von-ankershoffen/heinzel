"""The latest report of a job stands on Today, with its time and who wrote it (ADR 0194)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CallIdentity, CardWidget, CurrentUser, HeinzelError, TextWidget, WidgetViews
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _job_operations
from heinzel.modules.heinzel._job_models import JobReport, JobReports
from heinzel.modules.heinzel._job_records import PAUSED, REMOVED
from heinzel.modules.heinzel._job_render import render_reports
from heinzel.modules.heinzel._job_today import MOST, today_card
from heinzel.modules.heinzel._job_tools import look_for
from heinzel.modules.system.ui import UiService
from tests.unit.modules.heinzel_job_cases_test import HOURLY, Life

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOW = datetime(2026, 12, 25, 7, tzinfo=UTC)
BRIEF = HOURLY.model_copy(update={"job_id": "brief", "title": "Morning brief", "tell": "never", "today": True})


@pytest.fixture
def pip(make_kernel):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        yield Life(kernel)


def card(pip) -> TextWidget | WidgetViews | None:
    """What Today shows of the jobs."""
    entries = pip.kernel.resolve(UiService).widgets()
    shown = next((each.widget for each in entries if each.id == "heinzel:job-reports"), None)
    return shown.whole if isinstance(shown, CardWidget) else shown  # an older app gets a card with the words


@pytest.mark.parametrize(
    ("way", "kind", "sees"),
    [
        ("web-session", "person", True),
        ("web-device", "person", True),
        ("cli", "person", True),
        ("cli", "agent", False),
        ("mcp-stdio", "person", False),
        ("mcp-http", "person", False),
        ("daemon", "person", False),
        ("self-chat", "person", False),
    ],
)
def test_no_agent_gets_a_report_with_the_list_of_cards(pip, way, kind, sees):
    """An outside agent, or another chat, has `system ui widgets` as a tool; a report may hold a stranger's mail."""
    pip.report = "Ada wrote: meet me at 7."
    pip.run(BRIEF)
    [listing] = [
        let for record, let in pip.kernel.lets(OperationLet) if (record.qualname, let.name) == ("system.ui", "widgets")
    ]
    identity = CallIdentity(pip.user.owner(), way, "someone", "hz", frozenset({"private:read", "private:write"}))
    with pip.user.using(identity), calling(Caller(kind, way, attended=True)):
        [entry] = pip.kernel.invoke(listing, item="heinzel:job-reports")
    assert (pip.report in entry.model_dump_json()) is sees
    assert (entry.problem is None) is sees


def report(name="Helga", title="Morning brief", **more) -> JobReport:
    fields = {"report": "Two mails wait.", "made_at": NOW} | more
    return JobReport(
        session_id=f"hz-{sum(name.encode()):026}",
        name=name,
        appearance=look_for(name, {}),
        job_id=f"job-{title.lower().replace(' ', '-')}",
        title=title,
        **fields,
    )


def one(**more) -> TextWidget:
    shown = today_card(JobReports(reports=[report(**more)]))
    assert isinstance(shown, TextWidget)
    return shown


def test_the_latest_report_stands_on_today_with_its_time_and_who_wrote_it(pip):
    assert card(pip) is None
    pip.report = "Two mails wait."
    pip.run(BRIEF)
    pip.report = "One mail waits."
    _, run = pip.run(BRIEF)
    shown = card(pip)
    assert isinstance(shown, TextWidget)
    assert (shown.title, shown.text, shown.heinzel.name) == ("Morning brief", "One mail waits.", "Pip")
    assert run.started_at <= shown.made_at.at <= datetime.now(UTC) + timedelta(seconds=1)  # kept in tenths
    assert shown.heinzel.session_id == pip.session
    assert shown.heinzel.look.hat == pip.crud.snapshot(pip.session, limit=1).appearance.hat


@pytest.mark.parametrize("away", ["not asked for", "paused", "removed", "retired"])
def test_a_job_that_is_off_has_no_card(pip, away):
    pip.run(BRIEF)
    with pip.user.local("web-session"):
        if away == "not asked for":
            pip.journal.save(pip.session, BRIEF.model_copy(update={"today": False}))
        elif away == "retired":
            pip.crud.retire(pip.session, "enough")
        else:
            pip.journal.change(pip.session, BRIEF.job_id, {"paused": PAUSED, "removed": REMOVED}[away])
    assert card(pip) is None


def test_a_run_that_did_not_get_done_leaves_the_report_before_it(pip, monkeypatch):
    monkeypatch.setattr(_job_operations, "_service_runs", lambda _kernel: True)
    pip.report = "Two mails wait."
    _, done = pip.run(BRIEF)

    def broken(*_args):
        msg = "The AI can't be reached"
        raise HeinzelError(msg)

    with monkeypatch.context() as patched:
        patched.setattr("heinzel.modules.heinzel._job_runs.said_to", broken)
        pip.run(BRIEF)
    shown = card(pip)
    [note] = shown.notes
    assert note.startswith("The run of ")
    assert note.endswith("did not get done: The AI can't be reached. This is the report before it.")
    assert shown.text == "Two mails wait."
    [again] = shown.actions
    assert again.label == "Try again"
    assert again.effect.operation == "run-job-now"
    assert again.effect.arguments == {"session_id": pip.session, "job_id": BRIEF.job_id}
    assert shown.made_at.at - done.started_at < timedelta(minutes=1)
    pip.report = "All read."
    pip.run(BRIEF)
    assert card(pip).text == "All read."


def test_before_the_first_report_the_card_says_when_it_comes(pip):
    with pip.user.local("web-session"):
        pip.journal.save(pip.session, BRIEF)
    shown = card(pip)
    off = "The background service is off, so no job runs by itself. Switch it on in Settings."
    assert (shown.notes, shown.text, shown.made_at) == ([off], "", None)
    assert [(each.label, each.effect.path) for each in shown.actions] == [("Open Settings", "/?settings=daemon")]
    assert one(report="", made_at=None, next_run=NOW).notes[0].startswith("The first report comes ")
    assert one(report="", made_at=None).notes == ["No report yet."]
    writing = one(report="", made_at=None, running=True, next_run=NOW)
    assert writing.notes == ["Helga is writing the first report."]
    missed = {"problem": "The AI can't be reached.", "failed_at": NOW}
    assert (one(**missed, running=True).notes, one(**missed, running=True).actions) == (
        ["Helga is writing a new report."],
        [],
    )
    assert one(running=True).notes == []  # the report there is good until the next one comes


def test_several_jobs_share_one_card_in_an_order_that_stays():
    names = ["Mo", "Ada", "Helga", "Bo", "Kim", "Lou", "Zoe"]
    reports = [report(name, made_at=NOW - timedelta(hours=at)) for at, name in enumerate(names)]
    shown = today_card(JobReports(reports=reports))
    assert isinstance(shown, WidgetViews)
    assert [view.label for view in shown.views] == [f"{name}: Morning brief" for name in sorted(names[:MOST])]
    later = today_card(JobReports(reports=[reports[1], reports[0]]))
    assert isinstance(later, WidgetViews)
    assert {view.id for view in later.views} < {view.id for view in shown.views}


def test_a_long_report_and_long_names_fit():
    text = one(report="word " * 2000).text
    assert len(text) <= 4000
    assert text.endswith("word\n\nThe rest is in the chat.")
    shown = today_card(JobReports(reports=[report("N" * 80, "T" * 80), report()]))
    assert isinstance(shown, WidgetViews)
    assert max(len(view.label) for view in shown.views) == 80


def test_the_terminal_shows_the_same_reports():
    assert render_reports(JobReports()).plain == "No job stands on Today."
    failed = report(problem="The AI can't be reached.", failed_at=NOW)
    said = render_reports(JobReports(reports=[failed])).plain
    assert "Morning brief" in said
    assert "Two mails wait." in said
    assert "did not get done" in said


@pytest.mark.parametrize(
    ("said", "page"),
    [
        ({"unread": ["Your mail: The sign-in has ended. Sign in again in Settings."]}, "connectors"),
        ({"unread": ["Your calendar: Club: This calendar is not shared with you any more"]}, None),
        ({"problem": "Claude Code stopped without an answer. Re-check AI access in Settings.", "failed_at": NOW}, "ai"),
    ],
)
def test_a_line_that_speaks_of_settings_has_the_way_there(said, page):
    """Seen on a phone: the card said "Sign in again in Settings" and had nothing to press."""
    shown = [each for each in one(**said).actions if each.label == "Open Settings"]
    assert [each.effect.path for each in shown] == ([f"/?settings={page}"] if page else [])


def test_one_report_nobody_can_see_leaves_the_others_and_a_seventh_is_counted():
    shown = today_card(JobReports(reports=[report("Helga", report="\u200b"), report("Kuno")]))
    assert isinstance(shown, WidgetViews)
    assert [view.widget.notes for view in shown.views] == [["This report is empty."], []]
    names = ["Ada", "Bo", "Helga", "Kim", "Kuno", "Lou", "Zoe"]
    many = today_card(JobReports(reports=[report(name) for name in names]))
    assert isinstance(many, WidgetViews)
    assert many.views[0].widget.notes == ["1 more report stands in the chat of its Heinzel."]
