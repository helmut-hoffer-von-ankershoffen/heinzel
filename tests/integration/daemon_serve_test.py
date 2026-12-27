"""`hz system serve daemon`: the foreground loop, through the CLI head, with a test-only job module."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

from heinzel import Module
from heinzel.heads.cli import build

pytestmark = pytest.mark.integration

runner = CliRunner()


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def kernel(make_kernel, settings, calls):
    module = Module("example", "Jobs for tests.")

    @module.job(schedule="* * * * *")
    def minutely() -> None:
        """Run every minute."""
        calls.append("minutely")

    # This test isolates the example job from unrelated background jobs. The built-in jobs can be due depending on when
    # the integration suite starts: system.notify every 5 minutes, system.state every 15 and heinzel:prune once a day.
    quiet = settings.model_copy(update={"disabled_modules": frozenset({"system.state", "system.notify", "heinzel"})})
    return make_kernel(builtins=True, settings_=quiet, example=module)


def test_serve_daemon_prints_each_tick_as_a_json_line(kernel, monkeypatch, calls):
    import heinzel.heads.daemon as head
    from heinzel.modules.system.daemon import _service as daemon_service

    fixed = datetime(2026, 1, 5, 12, 0, 30, tzinfo=UTC)

    class FixedClock(datetime):
        """Both ticks in one minute: on the wall clock, a second tick after xx:xx:59 has a new slot to run."""

        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz)

    monkeypatch.setattr(daemon_service, "datetime", FixedClock)
    real = head.serve

    def twice(kernel_, interval, report):
        assert interval == timedelta(seconds=30)
        real(kernel_, interval, report, ticks=2, sleep=lambda _: None)

    monkeypatch.setattr(head, "serve", twice)
    result = runner.invoke(build(kernel), ["system", "serve", "daemon", "--interval", "30s"])
    assert result.exit_code == 0, result.output
    first, second = (json.loads(line) for line in result.output.splitlines())
    assert [run["job"] for run in first["runs"]] == ["example:minutely", "system.claude:servers-left"]
    assert second["runs"] == []


def test_serve_daemon_reports_failing_ticks_and_goes_on(kernel, monkeypatch, settings):
    import heinzel.heads.daemon as head

    settings.state_dir.mkdir(parents=True, exist_ok=True)
    (settings.state_dir / "daemon").write_text("not a directory", encoding="utf-8")  # the tick lock can't be taken
    real = head.serve
    monkeypatch.setattr(head, "serve", lambda k, i, report: real(k, i, report, ticks=2, sleep=lambda _: None))
    result = runner.invoke(build(kernel), ["system", "serve", "daemon"])
    assert result.exit_code == 0
    assert result.output.count("Tick failed with a bug") == 2


def test_serve_daemon_rejects_a_malformed_interval(kernel):
    result = runner.invoke(build(kernel), ["system", "serve", "daemon", "--interval", "soon"])
    assert result.exit_code == 2
    assert "Invalid value" in result.output


def test_serve_daemon_reports_heinzel_errors_as_failed_ticks(kernel, monkeypatch):
    import heinzel.heads.daemon as head
    from heinzel import HeinzelError

    monkeypatch.setattr(head, "serve", lambda k, i, report: report(HeinzelError("ledger [broken]")))
    result = runner.invoke(build(kernel), ["system", "serve", "daemon"])
    assert result.exit_code == 0
    assert "Tick failed: ledger [broken]" in result.output
