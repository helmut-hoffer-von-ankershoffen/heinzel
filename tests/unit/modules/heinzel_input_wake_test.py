"""Input wakes wired into contracts and the daemon tick: `recheck` on `tracker.issues_updated` (ADR 0021, 4p8.10)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import AgentResult, Config, Issue, Module, Notifications, Settings, TokenUsage, Window
from heinzel.kernel import JobInactive
from heinzel.modules.heinzel import HeinzelService, HeinzelSettings
from heinzel.modules.heinzel._contracts import read_contract
from heinzel.modules.heinzel._input_cursor import InputCursors
from heinzel.modules.heinzel._input_wake import rows

pytestmark = pytest.mark.unit

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)

CONTRACT = """---
name: bead-watch
kind: responsibility
version: 1.0.0
description: Drafts a note when a bead moves.
hz:
  schema: 1
  title: Bead watch
  requires: [tracker:read]
  inputs:
    beads:
      read: tracker.issues_updated
      args: {project: APP}
      window: 7d
      recheck: RECHECK
  outputs:
    note: {format: markdown}
  agent:
    tools: [Read]
    max_usd: 0.5
  timeout: 10m
---

# Bead watch

### Goal

Say which bead moved.

### Requires

- `beads`: the issues of APP updated in the last week.

### Maintains

- `note`: which bead moved, and to what state.

### Done when

- [ ] The note names every bead that moved.
"""


class Tracker:
    """Issues in memory, oldest first, as `issues_updated` answers."""

    def __init__(self) -> None:
        self.issues: dict[str, Issue] = {}
        self.looks = 0

    def put(self, key: str, minutes: int, state: str = "open") -> None:
        self.issues[key] = Issue(
            key=key,
            title=key,
            url=f"https://track.invalid/{key}",
            state=state,
            updated_at=T0 + timedelta(minutes=minutes),
        )

    def issues_updated(self, project: str, window: Window) -> list[Issue]:
        self.looks += 1
        return sorted(self.issues.values(), key=lambda issue: issue.updated_at)


class Runner:
    def __init__(self) -> None:
        self.runs = 0
        self.fail = False

    def run(self, prompt, *, contract, tools, timeout, budget) -> AgentResult:
        self.runs += 1
        if self.fail:
            msg = "the agent crashed"
            raise RuntimeError(msg)
        return AgentResult(
            runner="fake",
            model="fake-1",
            status="completed",
            draft=f"# Note {self.runs}",
            usage=TokenUsage(cost_usd=0.01),
            duration_seconds=1.0,
        )


@pytest.fixture
def tracker() -> Tracker:
    return Tracker()


@pytest.fixture
def runner() -> Runner:
    return Runner()


@pytest.fixture
def make(make_kernel, tracker, runner, tmp_path):
    """A service whose clock the test moves; each call is a fresh process over the same state."""
    me = tmp_path / "me"
    me.mkdir()
    clock = {"now": T0}

    def build(recheck: str = "5m") -> HeinzelService:
        (me / "bead-watch.prose.md").write_text(CONTRACT.replace("RECHECK", recheck))
        module = Module("fakes", "Test-only adapters.")
        module.provides("tracker", modes={"read"}, name="host")(lambda: tracker)
        module.provides("agent-runner", modes={"read"}, name="fake")(lambda: runner)
        config = Config(
            files=(),
            data={"capabilities": {"agent_runner": "fake", "tracker": "host"}, "heinzel": {"user_dir": str(me)}},
        )
        kernel = make_kernel(builtins=True, fakes=module, config=config)
        settings = Config(files=(), data={}).settings(Settings, "hz")
        return HeinzelService(kernel, kernel.resolve(HeinzelSettings), settings, clock=lambda: clock["now"])

    build.clock = clock  # type: ignore[attr-defined]
    return build


def wake_job(service: HeinzelService):
    jobs = [job for job in service.compiled().jobs if job.name.startswith("input-")]
    assert [job.name for job in jobs] == ["input-me-bead-watch"]
    return jobs[0]


def test_recheck_is_accepted_on_tracker_issues_updated_between_5m_and_7d(tmp_path):
    path = tmp_path / "bead-watch.prose.md"
    for good in ("5m", "1h", "7d"):
        assert read_contract(path, "me", CONTRACT.replace("RECHECK", good)).valid, good
    for bad in ("1m", "8d"):
        contract = read_contract(path, "me", CONTRACT.replace("RECHECK", bad))
        assert not contract.valid
        assert any("between 5m and 7d" in problem.message for problem in contract.diagnostics)


def test_recheck_is_refused_on_any_other_read(tmp_path):
    text = (
        CONTRACT.replace("recheck: RECHECK", "recheck: 5m")
        .replace(
            "read: tracker.issues_updated\n      args: {project: APP}",
            "read: code-host.merged_pull_requests\n      args: {repository: a/b}",
        )
        .replace("[tracker:read]", "[code-host:read]")
    )
    contract = read_contract(tmp_path / "bead-watch.prose.md", "me", text)
    assert not contract.valid
    assert any("only tracker.issues_updated" in problem.message for problem in contract.diagnostics)


def test_the_tick_compiles_an_every_five_minutes_input_job_without_a_schedule(make):
    job = wake_job(make())
    assert job.schedule == "*/5 * * * *"
    assert sorted(str(r) for r in job.requires) == ["agent-runner:read", "tracker:read"]


def test_two_ticks_with_one_change_give_one_wake_with_cause_input_and_a_notice(make, tracker, runner):
    tracker.put("APP-1", 0)
    service = make()
    first = wake_job(service).func()
    assert isinstance(first, JobInactive)  # the first look only sets the cursor
    assert runner.runs == 0
    make.clock["now"] = T0 + timedelta(minutes=5)
    tracker.put("APP-1", 3, state="done")
    woken = wake_job(service).func()
    assert woken["cause"] == "input"
    assert woken["keys"] == ["APP-1"]
    assert runner.runs == 1
    notice = service._kernel.resolve(Notifications).recent()[0]
    assert notice.title == "Draft ready: Bead watch"
    assert "APP-1 changed" in notice.body
    make.clock["now"] = T0 + timedelta(minutes=10)
    assert isinstance(wake_job(service).func(), JobInactive)
    assert runner.runs == 1


def test_recheck_decides_when_to_look(make, tracker):
    tracker.put("APP-1", 0)
    service = make("1h")
    wake_job(service).func()
    make.clock["now"] = T0 + timedelta(minutes=30)
    assert isinstance(wake_job(service).func(), JobInactive)
    assert tracker.looks == 1
    make.clock["now"] = T0 + timedelta(hours=1)
    wake_job(service).func()
    assert tracker.looks == 2


def test_a_restart_mid_tick_wakes_once_and_never_twice(make, tracker, runner, monkeypatch):
    tracker.put("APP-1", 0)
    service = make()
    wake_job(service).func()
    make.clock["now"] = T0 + timedelta(minutes=5)
    tracker.put("APP-1", 3, state="done")

    class Killed(BaseException):
        """The daemon dies during the render: nothing after it runs."""

    def killed(*_args, **_kwargs):
        raise Killed

    job = wake_job(service)
    with monkeypatch.context() as patch:
        patch.setattr(HeinzelService, "render", killed)
        with pytest.raises(Killed):
            job.func()
    restarted = make()
    make.clock["now"] = T0 + timedelta(minutes=10)
    assert wake_job(restarted).func()["keys"] == ["APP-1"]
    make.clock["now"] = T0 + timedelta(minutes=15)
    assert isinstance(wake_job(make()).func(), JobInactive)
    assert runner.runs == 1


def test_a_failed_wake_is_told_once_and_not_retried_every_tick(make, tracker, runner):
    tracker.put("APP-1", 0)
    service = make()
    wake_job(service).func()
    make.clock["now"] = T0 + timedelta(minutes=5)
    tracker.put("APP-1", 3, state="done")
    runner.fail = True
    with pytest.raises(Exception, match="the agent crashed"):
        wake_job(service).func()
    assert service._kernel.resolve(Notifications).recent()[0].title == "Run failed: Bead watch"
    make.clock["now"] = T0 + timedelta(minutes=10)
    assert isinstance(wake_job(service).func(), JobInactive)
    assert runner.runs == 1


def test_the_cursor_lives_in_the_private_workflow_state(make, tracker):
    tracker.put("APP-1", 0)
    service = make()
    wake_job(service).func()
    path = Path(service.data_dir) / "workflow" / "input-cursors.json"
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_wake_left_pending_is_taken_up_on_the_next_tick_even_before_recheck_is_due(make, tracker, runner):
    tracker.put("APP-1", 0)
    service = make("1h")
    wake_job(service).func()
    make.clock["now"] = T0 + timedelta(hours=1)
    tracker.put("APP-1", 3, state="done")
    cursors = InputCursors(Path(service.data_dir) / "workflow")
    assert [
        w.key
        for w in cursors.look("me:bead-watch", "beads", rows(tracker.issues_updated("APP", None)), make.clock["now"])
    ] == ["APP-1"]
    make.clock["now"] = T0 + timedelta(hours=1, minutes=5)
    assert wake_job(service).func()["keys"] == ["APP-1"]
    assert tracker.looks == 3  # the render's own fetch: the job did not look again before recheck was due
