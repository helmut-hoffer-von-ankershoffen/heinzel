"""`hz system daemon` through the CLI head, with a test-only job module.

Every directory is a temporary one (heinzel.testing); install and uninstall get a fake runner, so no test ever
reaches the real launchd or systemd.
"""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest
from typer.testing import CliRunner

from heinzel import JobLet, Module
from heinzel.heads.cli import build
from heinzel.modules.system.daemon import DaemonService, DaemonSettings

pytestmark = pytest.mark.integration

runner = CliRunner()
STUCK = threading.Event()
PACKING = "system.daemon:pack-receipts"
SERVERS = "system.claude:servers-left"
WORDS = "system.runner.chat:clear-words"
"""hz's own job, which is there with every other one."""


def job_module(calls: list[str]) -> Module:
    module = Module("example", "Jobs for tests.")

    @module.job(schedule="* * * * *")
    def minutely() -> str:
        """Run every minute."""
        calls.append("minutely")
        return "done"

    return module


def stuck_module() -> Module:
    """A job that overruns its timeout; only `tick --job` runs it, since no test runs on 1 January at midnight."""
    module = Module("slow", "A job that never finishes.")

    def stuck() -> None:
        STUCK.wait()

    module.add(
        JobLet(
            name="stuck", func=stuck, summary="Never finishes.", schedule="0 0 1 1 *", timeout=timedelta(seconds=0.01)
        )
    )
    return module


@pytest.fixture
def calls() -> list[str]:
    return []


@pytest.fixture
def without_workflow(settings):
    """Isolate daemon tests from the built-in jobs."""
    disabled = frozenset({"heinzel", "system.state", "system.notify", "org"})
    return settings.model_copy(update={"disabled_modules": disabled})


@pytest.fixture
def kernel(make_kernel, calls, without_workflow):
    return make_kernel(builtins=True, settings_=without_workflow, example=job_module(calls))


def hz(kernel, *args: str):
    result = runner.invoke(build(kernel), list(args))
    assert result.exit_code == 0, result.output
    return result


def test_tick_runs_due_jobs_writes_receipts_and_logs(kernel, calls, settings):
    report = json.loads(hz(kernel, "system", "daemon", "tick", "--json").output)
    ran = {run["job"]: run["disposition"] for run in report["runs"]}
    # Packing is due every three hours, so a test run at that minute sees it too; it has nothing to pack here.
    assert ran.pop(PACKING, "skipped") == "skipped"
    assert ran.pop(WORDS, "skipped") in {"skipped", "rendered"}  # the same, once a day
    assert ran == {"example:minutely": "rendered", SERVERS: "rendered"}
    assert calls == ["minutely"]
    named = [each.read_text() for each in (settings.data_dir / "receipts").glob("*.json")]
    assert len([each for each in named if WORDS not in each]) == 2  # of the job, and of the first look for servers
    logs = json.loads(hz(kernel, "system", "daemon", "logs", "--lines", "5", "--json").output)
    assert logs[-1]["message"] == f"tick done: {len(report['runs'])} run(s)"
    assert "tick done" in hz(kernel, "system", "daemon", "logs").output


def test_a_job_that_overruns_its_timeout_fails(make_kernel):
    kernel = make_kernel(builtins=True, slow=stuck_module())
    result = runner.invoke(build(kernel), ["system", "daemon", "tick", "--job", "slow:stuck", "--json"])
    assert result.exit_code == 1  # a failed job makes the tick fail, so launchd, systemd and CI see it
    [run] = json.loads(result.stdout)["runs"]
    assert (run["disposition"], run["wake"]) == ("failed", "manual")
    assert run["error"].startswith("timed out after 0.01s and was abandoned")
    STUCK.set()


def test_rendered_tick_jobs_and_dry_run(kernel, settings):
    noon = datetime(2026, 3, 4, 12, 0, 30, tzinfo=UTC)  # a pinned clock: the minute never rolls over between ticks
    kernel.bind(DaemonService, DaemonService(kernel, settings, DaemonSettings(), clock=lambda: noon, zone=UTC))
    assert "Dry run" in hz(kernel, "system", "daemon", "tick", "--dry-run").output
    assert "example:minutely" in hz(kernel, "system", "daemon", "tick").output
    assert "Nothing was due" in hz(kernel, "system", "daemon", "tick").output
    assert "Jobs" in hz(kernel, "system", "daemon", "jobs").output
    listed = json.loads(hz(kernel, "system", "daemon", "jobs", "--json").output)
    assert [job["job"] for job in listed] == ["example:minutely", SERVERS, PACKING, WORDS]


def test_pause_resume_and_status(kernel, calls):
    assert json.loads(hz(kernel, "system", "daemon", "pause", "--json").output) == {"paused": True}
    assert "Paused" in hz(kernel, "system", "daemon", "tick").output
    status = json.loads(hz(kernel, "system", "daemon", "status", "--json").output)
    assert (status["installed"], status["paused"], status["jobs"]) == (False, True, 4)
    assert json.loads(hz(kernel, "system", "daemon", "resume", "--json").output) == {"paused": False}
    assert calls == []


def test_status_help_explains_five_minute_checkin_readiness(kernel):
    result = runner.invoke(build(kernel), ["system", "daemon", "status", "--help"])
    assert result.exit_code == 0, result.output
    assert "Check-ins need a resumed daemon with 5m ticks" in result.output
    assert "matching service version" in result.output


def test_doctor_reports_the_daemon(kernel):
    report = json.loads(runner.invoke(build(kernel), ["system", "doctor", "--json"]).output)
    assert report["checks"]["system.daemon"][0]["detail"].startswith("not installed")


def test_tick_says_another_tick_is_running(kernel, settings):
    from heinzel.modules.system.daemon._runtime import lock

    with lock(settings.state_dir / "daemon" / "tick.lock"):
        assert "Another tick is running" in hz(kernel, "system", "daemon", "tick").output


def test_the_packing_of_receipts_is_a_job_like_any_other_also_where_nothing_else_is(make_kernel, without_workflow):
    """Housekeeping is ordinary jobs (ADR 0020, decision 10): who looks here sees it, and what is wrong with it."""
    kernel = make_kernel(builtins=True, settings_=without_workflow)
    jobs = {each["job"]: each for each in json.loads(hz(kernel, "system", "daemon", "jobs", "--json").output)}
    assert set(jobs) == {SERVERS, PACKING, WORDS}
    job = jobs[PACKING]
    assert (job["job"], job["problem"], job["last_disposition"]) == (PACKING, None, None)
    assert "none is deleted" in " ".join(job["summary"].split())


def test_install_dry_run_and_uninstall_with_a_fake_service_manager(kernel, settings, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "hz").touch()
    from tests.fixtures.daemon_manager import RecordedManager, record_tool

    manager = RecordedManager(bin_dir)
    installation = record_tool(tmp_path / "tools/heinzel", bin_dir)
    service = DaemonService(
        kernel,
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        runner=manager,
        platform="linux",
        which=lambda name: f"/usr/bin/{name}",
        quiescence_installation=installation,
        quiescence_probe=manager.probe,
        linux_manager_identity=lambda: (1, 2, 3),
    )
    manager.attach(service)
    kernel.bind(DaemonService, service)
    dry = hz(kernel, "system", "daemon", "install", "--interval", "10m", "--mode", "tick", "--dry-run").output
    assert "OnCalendar=*:0/10" in dry
    assert "Would run" in dry
    resident = hz(kernel, "system", "daemon", "install", "--dry-run").output
    assert "system daemon serve, kept running in the background." in " ".join(resident.split())
    installed = json.loads(hz(kernel, "system", "daemon", "install", "--json").stdout)
    assert (installed["interval_minutes"], installed["mode"]) == (1, "resident")
    assert ["/usr/bin/systemctl", "--user", "enable", "hz-daemon.timer"] in manager.commands
    assert ["/usr/bin/systemctl", "--user", "restart", "hz-daemon.timer"] in manager.commands
    assert ["/usr/bin/systemctl", "--user", "restart", "hz-daemon.service"] in manager.commands
    status = json.loads(hz(kernel, "system", "daemon", "status", "--json").stdout)
    assert (status["mode"], status["supervisor"], status["tasks"], status["keeping"]) == ("resident", None, [], [])
    assert "Installed" in hz(kernel, "system", "daemon", "install").output
    removed = json.loads(hz(kernel, "system", "daemon", "uninstall", "--json").stdout)
    assert len(removed["removed"]) == 2


def test_install_rejects_a_malformed_interval(kernel):
    result = runner.invoke(build(kernel), ["system", "daemon", "install", "--interval", "5 minutes"])
    assert result.exit_code != 0
    assert "interval" in result.output
