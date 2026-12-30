"""The usage ledger and its reports (ADR 0057): counts per run, today and this week, against the daily budget."""

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from rich.console import Console

from heinzel import AgentResult, Config, Settings, TokenUsage, UsageEntry
from heinzel.modules.ai import _usage, render
from heinzel.modules.ai._usage import AiSettings, UsageLedger, compact, midnight, report
from heinzel.services.core import _heinzel_news

pytestmark = pytest.mark.unit

NOW = datetime(2026, 10, 24, 18, 0, tzinfo=UTC)


def entry(hours_ago: float, **fields: object) -> UsageEntry:
    base = {"at": NOW - timedelta(hours=hours_ago), "cause": "chat", "access": "claude-code", "input_tokens": 100}
    return UsageEntry.model_validate(base | fields)


@pytest.fixture
def ledger(settings: Settings) -> UsageLedger:
    return UsageLedger(settings, Config(files=(), data={"capabilities": {"ai_access": "gateway"}}))


def test_an_agent_result_becomes_an_entry_without_any_text():
    result = AgentResult(
        runner="claude-code",
        model="sonnet",
        status="completed",
        draft="secret draft",
        duration_seconds=1,
        usage=TokenUsage(input_tokens=10, output_tokens=5, cache_read_tokens=100, cost_usd=0.01),
    )
    found = UsageEntry.of(result, "scheduled", "team/release-notes")
    assert (found.cause, found.heinzel, found.model, found.tokens, found.cost_usd) == (
        "scheduled",
        "team/release-notes",
        "sonnet",
        115,
        0.01,
    )
    assert "secret" not in found.model_dump_json()


def test_entries_are_appended_private_and_unreadable_lines_skipped(ledger):
    ledger.record(entry(1))
    ledger.record(entry(2, access=None))
    with ledger.path.open("a", encoding="utf-8") as file:
        file.write("not json\n")
    found = ledger.entries()
    assert len(found) == 2
    assert found[1].access == "gateway"  # the AI access in use, from the kernel's configuration
    assert ledger.path.stat().st_mode & 0o077 == 0


def test_what_a_heinzel_used_is_told_once_it_can_be_read(ledger, monkeypatch, settings):
    """A window with its costs open shows the new ones then, and not at its next look a minute later."""
    told, tell = [], _usage.tell
    monkeypatch.setattr(_usage, "tell", lambda *said: told.append((len(ledger.entries()), tell(*said))[0]))
    ledger.record(entry(1))  # of no Heinzel
    ledger.record(entry(1, session="hz-pip"))
    assert told == [2]
    assert [(word.session, word.parts) for word in _heinzel_news.since(settings.state_dir, 0) or ()] == [
        ("hz-pip", ("cost",))
    ]


def test_recording_never_raises(settings, tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("", encoding="utf-8")
    broken = UsageLedger(settings.model_copy(update={"state_dir": blocked}), Config.empty())
    broken.record(entry(1))  # the directory can't be made: logged, not raised


def test_the_report_splits_today_from_the_week_and_breaks_down_by_each_dimension(ledger):
    ledger.record(entry(1, model="sonnet", cost_usd=1.0, heinzel="release-notes", cause="scheduled"))
    ledger.record(entry(2, model="haiku", cost_usd=None, output_tokens=50))
    ledger.record(entry(24 * 3, model="sonnet", cost_usd=2.0))
    ledger.record(entry(24 * 9, model="sonnet", cost_usd=9.0))  # older than a week
    found = report(ledger, AiSettings(daily_budget_usd=4.0), "today", "model", now=NOW)
    assert (found.today.runs, found.today.cost_usd, found.today.unpriced) == (2, 1.0, 1)
    assert (found.week.runs, found.week.cost_usd) == (3, 3.0)
    assert [(r.key, r.tokens) for r in found.breakdowns["model"]] == [("haiku", 150), ("sonnet", 100)]
    assert [r.key for r in found.breakdowns["heinzel"]] == ["unknown", "release-notes"]
    assert {r.key for r in found.breakdowns["cause"]} == {"scheduled", "chat"}
    assert (found.level, found.tone, found.label) == (0.25, "ok", "250 tok")
    week = report(ledger, AiSettings(), "week", "access", now=NOW)
    assert week.breakdowns["access"][0].runs == 3


@pytest.mark.parametrize(("spent", "tone", "level"), [(3.0, "warn", 0.75), (4.0, "over", 1.0), (8.0, "over", 1.0)])
def test_the_meter_turns_amber_then_red(ledger, spent, tone, level):
    ledger.record(entry(0.5, cost_usd=spent))
    found = report(ledger, AiSettings(daily_budget_usd=4.0), "today", "model", now=NOW)
    assert (found.tone, found.level) == (tone, level)


@pytest.mark.parametrize(
    ("tokens", "label"), [(950, "950 tok"), (1234, "1.2k tok"), (182_000, "182k tok"), (2_500_000, "2.5M tok")]
)
def test_compact_labels(tokens, label):
    assert compact(tokens) == label


@pytest.mark.parametrize(
    "reported",
    [
        TokenUsage(input_tokens=-5, cost_usd=float("nan")),
        TokenUsage(output_tokens=-1, cost_usd=-1.0),
        TokenUsage(cache_read_tokens=-2, cost_usd=float("inf")),
    ],
)
def test_nonsense_a_runner_reports_never_fails_the_entry(reported):
    result = AgentResult(runner="x", status="completed", duration_seconds=1, usage=reported)
    found = UsageEntry.of(result, "chat")
    assert (found.tokens, found.cost_usd) == (0, None)


def test_a_big_ledger_is_pruned_to_recent_lines(ledger, monkeypatch):
    import heinzel.modules.ai._usage as usage

    monkeypatch.setattr(usage, "LIMIT", 2000)
    ledger.record(entry(24 * 90))  # older than KEEP: dropped
    for hours in range(30):
        ledger.record(entry(hours / 10))
    assert ledger.path.stat().st_size <= 2000
    kept = ledger.entries()
    assert kept
    assert all(e.at > NOW - timedelta(days=60) for e in kept)
    assert ledger.path.stat().st_mode & 0o077 == 0


def test_half_a_line_cut_inside_a_letter_costs_that_line_and_not_the_report(ledger):
    ledger.record(entry(1))
    with ledger.path.open("ab") as file:
        file.write('{"at": "2026-10-24T17:00:00Z", "heinzel": "J\u00fc'.encode()[:-1])  # hz was ended here
    assert report(ledger, AiSettings(), "week", "heinzel", now=NOW).week.runs == 1
    assert len(ledger.entries()) == 1
    ledger.record(entry(1))  # a line of its own, behind the half one
    assert len(ledger.entries()) == 2


def test_a_line_with_an_unusual_line_break_counts_and_stays_when_the_file_is_cut(ledger):
    ledger.record(entry(1, model="local\u2028model"))
    newer = '{"at": "2026-10-24T17:00:00Z", "cause": "a newer one", "note": "one\u2028two"}'
    with ledger.path.open("a", encoding="utf-8") as file:
        file.write(f"{newer}\n")
    assert [each.model for each in ledger.entries()] == ["local\u2028model"]
    assert ledger._foreign(ledger.path.read_text(encoding="utf-8")) == [newer]


def test_nothing_is_recorded_when_no_module_keeps_a_log(make_kernel):
    from heinzel.kernel import record_usage

    kernel = make_kernel()
    record_usage(kernel, entry(1))  # no ai module: nothing provides UsageLog, nothing happens


def test_midnight_is_local():
    assert midnight(NOW) <= NOW
    assert NOW - midnight(NOW) < timedelta(days=1)


def test_a_failed_recording_logs_the_error_type_only(settings, tmp_path, caplog):
    blocked = tmp_path / "blocked"
    blocked.write_text("", encoding="utf-8")
    UsageLedger(settings.model_copy(update={"state_dir": blocked}), Config.empty()).record(entry(1))
    (event,) = [r for r in caplog.records if getattr(r, "event", "") == "ai.usage.record_failed"]
    assert event.error in {"NotADirectoryError", "FileExistsError"}
    assert not event.exc_info


def test_a_broken_access_setting_records_the_entry_without_an_access(settings):
    class Broken:
        def settings(self, *_args):
            raise ValueError

    ledger = UsageLedger(settings, Broken())
    ledger.record(entry(1, access=None))
    assert [e.access for e in ledger.entries()] == [None]


def test_a_failed_prune_leaves_no_temporary_file_and_never_fails_recording(ledger, monkeypatch):
    import heinzel.modules.ai._usage as usage

    monkeypatch.setattr(usage, "LIMIT", 10)

    def refuse(self, _target):
        raise OSError

    monkeypatch.setattr(Path, "replace", refuse)
    ledger.record(entry(1))
    assert len(ledger.entries()) == 1
    # The file and its lock; no temporary file is left behind.
    assert sorted(p.name for p in ledger.path.parent.iterdir()) == sorted([ledger.path.name, "usage.lock"])


def test_a_missing_ledger_has_no_entries(ledger):
    assert ledger.entries() == []


def test_a_heinzels_chat_and_its_jobs_are_told_apart_by_their_ids_and_shown_by_their_latest_names(ledger):
    clock = {"session": "hz-1", "job": "clock", "cost_usd": 0.25, "billing": "plan"}
    ledger.record(entry(5, **clock, heinzel="Tom", job_title="Time", turn="t1"))
    ledger.record(entry(5, **clock, heinzel="Tom", job_title="Time", turn="t1"))  # the second request of that answer
    ledger.record(entry(4, **clock, heinzel="Tim", job_title="The time", turn="t2"))
    ledger.record(entry(3, session="hz-1", heinzel="Tim", turn="t3", cost_usd=1.0, billing="plan"))
    ledger.record(entry(2, session="hz-2", heinzel="Tim", turn="t4", cost_usd=0.5, billing="api"))
    found = report(ledger, AiSettings(daily_budget_usd=1.0), "month", "job", now=NOW)
    heinzels = [(r.key, r.name, r.runs, r.cost_usd, r.covered_usd) for r in found.breakdowns["heinzel"]]
    assert heinzels == [("hz-1", "Tim", 3, 1.75, 1.75), ("hz-2", "Tim", 1, 0.5, 0.0)]
    [job] = found.breakdowns["job"]
    assert (job.key, job.name, job.of, job.runs, job.cost_usd) == ("hz-1/clock", "The time", "Tim", 2, 0.75)
    assert (found.today.cost_usd, found.today.covered_usd) == (2.25, 1.75)
    assert (found.level, found.tone) == (0.5, "ok")  # the budget is about what is billed, not what a plan covers


def test_the_token_cache_counts_only_the_ais_that_tell_of_it(ledger):
    ledger.record(entry(1, model="a", input_tokens=10, cache_read_tokens=900, cache_write_tokens=90))
    ledger.record(entry(2, model="a", input_tokens=50))  # told figures once, so this one had nothing from it
    ledger.record(entry(3, model="silent", input_tokens=7000))
    ledger.record(entry(4, input_tokens=0, cache_write_tokens=8000))  # stopped before a word: an estimate
    month = report(ledger, AiSettings(), "today", "model", now=NOW).month
    assert (month.cached_tokens, month.new_tokens) == (900, 150)


def test_the_month_begins_on_its_first_day(ledger):
    ledger.record(entry(24 * 20, cost_usd=1.0))
    ledger.record(entry(24 * 25, cost_usd=5.0))  # in September
    found = report(ledger, AiSettings(), "month", "model", now=NOW)
    assert (found.month.cost_usd, found.week.cost_usd) == (1.0, 0.0)
    assert [r.cost_usd for r in found.breakdowns["model"]] == [1.0]


def test_a_line_holds_only_what_was_said(ledger):
    ledger.record(entry(1))
    assert set(json.loads(ledger.path.read_text(encoding="utf-8"))) == {"at", "cause", "access", "input_tokens"}


@pytest.mark.parametrize(
    ("costs", "money"),
    [
        ([(0.4, "plan")], "~$0.40"),
        ([(0.4, "api")], "$0.40 of $5.00"),
        ([(0.4, "api"), (3.0, "plan")], "$0.40 and ~$3.00 of $5.00"),
        ([(None, "api")], "$0.00+ of $5.00"),
        ([], "$0.00 of $5.00"),
    ],
)
def test_what_a_plan_covers_is_never_shown_as_a_bill(ledger, costs, money):
    for cost, billing in costs:
        ledger.record(entry(1, cost_usd=cost, billing=billing))
    console = Console(width=200, record=True, file=io.StringIO())
    console.print(render(report(ledger, AiSettings(), "month", "heinzel", now=NOW)))
    shown = console.export_text()
    assert f"tokens · {money} · this week" in shown
    assert ("your plan covers it" in shown) is any(billing == "plan" for _cost, billing in costs)
