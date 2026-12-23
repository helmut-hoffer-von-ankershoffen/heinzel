"""When automatic updates ask again: within minutes after a check failed, at once after a repair (f2h7w, 4d0pr)."""

import subprocess
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import ReleaseSource
from heinzel.modules.system.updater import _busy as busy_rules
from heinzel.modules.system.updater import _schedule
from heinzel.modules.system.updater import _schedule_retry as retry
from heinzel.modules.system.updater._download import DownloadFailedError, NotThereYetError
from heinzel.modules.system.updater._schedule_plan import STEP_SECONDS, Plan, failed, found, not_there_yet
from heinzel.modules.system.updater._schedule_retry import CHECK_RETRY
from tests.unit.heads.web_auto_update_test import (
    Receipt,
    Releases,
    Result,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    advance,
    updater,
)

pytestmark = pytest.mark.unit
CADENCE = timedelta(minutes=35)
"""The longest a check takes to come round: 30 minutes and at most 5 of jitter."""


class Flaky(Releases):
    """GitHub as a Mac that just woke sees it: the first `failures` asks time out."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures, self.asked = failures, 0

    def latest_version(self, timeout):
        self.asked += 1
        if self.asked <= self.failures:
            msg = "gh api repos/org/heinzel/releases timed out"
            raise OSError(msg)
        return super().latest_version(timeout)


def _until(made, clock, seconds: int, done) -> None:
    """Tick once a minute for `seconds`, or until `done()`."""
    for _ in range(seconds // 60):
        if done():
            return
        advance(made, clock, 60)


def test_a_check_that_timed_out_is_asked_again_within_minutes_then_less_often(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    source = Flaky(failures=3)
    kernel.bind(ReleaseSource, source)
    _until(made, clock, 6 * 60, lambda: source.asked == 1)
    assert source.asked == 1
    asked_at = clock.now
    _until(made, clock, 10 * 60, lambda: source.asked == 2)
    assert clock.now - asked_at <= CHECK_RETRY + timedelta(minutes=1)
    asked_at = clock.now
    _until(made, clock, 10 * 60, lambda: source.asked == 3)
    assert CHECK_RETRY * 2 <= clock.now - asked_at <= CHECK_RETRY * 2 + timedelta(minutes=1)
    _until(made, clock, 20 * 60, lambda: source.asked == 4)
    assert source.asked == 4
    assert made.plan.core == "9.9.9"  # it answered: the news is there
    _until(made, clock, 20 * 60, lambda: source.asked == 5)
    assert source.asked == 4  # answered: back to the usual half hour


def test_a_long_outage_stays_at_the_cadence_until_a_success_resets_the_retry(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    for _ in range(64):
        made._looked = (clock.now, False, False)
        made._next_check = clock.now + CADENCE
        made._after_check(clock.now, CADENCE)
        clock.now = made._next_check
    made._looked = (clock.now, False, False)
    made._next_check = clock.now + CADENCE
    made._after_check(clock.now, CADENCE)
    assert made._next_check == clock.now + CADENCE

    made._looked = (clock.now, True, True)
    made._after_check(clock.now, CADENCE)
    made._looked = (clock.now, False, False)
    made._after_check(clock.now, CADENCE)
    assert made._next_check == clock.now + CHECK_RETRY


def _gate(tmp_path: Path) -> Path:
    gate = tmp_path / "state" / "daemon" / "mutation-pending.json"
    gate.parent.mkdir(parents=True)
    gate.write_text("{}")
    return gate


def test_a_failure_from_a_stale_gate_is_retried_at_the_next_check_once_a_repair_removed_it(make_kernel, tmp_path):
    busy = busy_rules.InstallationBusyError("Another installation change requires recovery before an automatic update.")
    outcomes: list[object] = [busy]
    made, clock, calls, _ = updater(make_kernel, tmp_path)

    def update(news):
        calls["update"] += 1
        outcome = outcomes.pop(0) if outcomes else Result(updated=True, after="9.9.9")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    made._run_update = update
    gate = _gate(tmp_path)
    advance(made, clock, 5 * 60)
    clock.now += busy_rules.BUSY_LIMIT
    advance(made, clock, 1)
    advance(made, clock, 30)
    assert calls == {"restart": 0, "update": 1}
    failed_at = made.plan.failed_at
    assert made.plan.retry_at == failed_at + timedelta(hours=6)
    assert made.plan.failed_gate
    advance(made, clock, int(CADENCE.total_seconds()))  # the gate is still there: the six hours stand
    assert made.plan.retry_at == failed_at + timedelta(hours=6)
    gate.unlink()  # `hz system doctor fix` archived it
    _until(made, clock, int(CADENCE.total_seconds()) + 120, lambda: calls["update"] == 2)
    assert calls == {"restart": 1, "update": 2}
    assert clock.now - failed_at < timedelta(hours=2)
    assert made.plan.retry_at is None
    assert made.plan.failed_target is None


@pytest.mark.parametrize("repair", ["reinstall", "gate", "unchanged"])
def test_restart_into_the_old_version_remembers_what_a_repair_can_change(make_kernel, tmp_path, monkeypatch, repair):
    tool = ["generation-1"]
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: tool[0])
    made, clock, _, _ = updater(make_kernel, tmp_path)
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.plan.restarting_to == "9.9.9"
    made._applying.close()  # the previous process exited for the restart, releasing its apply lock
    gate = _gate(tmp_path) if repair == "gate" else None
    old, _, _, _ = updater(make_kernel, tmp_path)
    assert old.plan.failed_tool == "generation-1"
    assert old.plan.failed_gate == (gate is not None)
    deadline = old.plan.retry_at
    assert deadline == old.plan.failed_at + timedelta(hours=6)

    if gate is not None:
        gate.unlink()
    elif repair == "reinstall":
        tool[0] = "generation-2"
    again, clock, calls, _ = updater(make_kernel, tmp_path)
    _until(again, clock, int(CADENCE.total_seconds()) + 120, lambda: calls["update"] == 1)
    if repair == "unchanged":
        assert calls["update"] == 0
        assert again.plan.retry_at == deadline
    else:
        assert calls["update"] == 1
        assert again.plan.retry_at is None


@pytest.mark.parametrize("reinstalled", [True, False])
def test_a_failure_waits_six_hours_unless_the_tool_was_reinstalled_since(
    make_kernel, tmp_path, monkeypatch, reinstalled
):
    tool = ["generation-1"]
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: tool[0], raising=False)
    outcomes = [Result(updated=False, after="1.0.0", message="The new hz didn't start.")]
    made, clock, calls, _ = updater(make_kernel, tmp_path)

    def update(news):
        calls["update"] += 1
        return outcomes.pop(0) if outcomes else Result(updated=True, after="9.9.9")

    made._run_update = update
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 1
    failed_at = made.plan.failed_at
    assert made.plan.failed_tool == "generation-1"
    if reinstalled:
        tool[0] = "generation-2"  # `uvx --from heinzel@latest hz-install` laid the tool down again
    _until(made, clock, int(CADENCE.total_seconds()) + 120, lambda: calls["update"] == 2)
    if reinstalled:
        assert calls["update"] == 2
        assert clock.now - failed_at < timedelta(hours=1)
    else:
        assert calls["update"] == 1
        assert made.plan.retry_at == failed_at + timedelta(hours=6)


def test_a_reinstall_respects_a_postponement_saved_by_another_window(make_kernel, tmp_path, monkeypatch):
    tool = ["generation-1"]
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: tool[0])
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    retry = made.plan.retry_at
    assert retry is not None
    assert calls["update"] == 1
    other, _, _, _ = updater(make_kernel, tmp_path)
    other.postpone()
    window = other.plan.window_at
    assert window == retry + timedelta(hours=1)
    tool[0] = "generation-2"
    advance(made, clock, int(CADENCE.total_seconds()))
    assert made.plan.window_at == window
    assert made.plan.apply_at is None
    clock.now = retry
    advance(made, clock, 1)
    assert made.plan.apply_at is None
    clock.now = window
    advance(made, clock, 0)
    advance(made, clock, 30)
    assert calls["update"] == 2


@pytest.mark.parametrize(("target", "delay"), [("9.9.10", 0), ("9.9.9", 60)])
def test_a_repair_proof_cannot_clear_a_replacement_failure(make_kernel, tmp_path, monkeypatch, target, delay):
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: "generation-1")
    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=RuntimeError("uv failed"))
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert made.plan.failed_target == "9.9.9"
    other, _, _, _ = updater(make_kernel, tmp_path)

    def repaired():
        # A second server records a failure between the first server's read and its locked edit.
        with other._editing() as plan:
            plan.core = target
            failed(plan, "uv failed", clock.now + timedelta(seconds=delay), "1.0.0")
            plan.failed_tool = "generation-1"
        return "generation-2"

    monkeypatch.setattr(made, "_tool", repaired)
    made._clear_repaired(clock.now + timedelta(minutes=5))
    assert made.plan.failed_target == target
    assert made.plan.retry_at == clock.now + timedelta(hours=6, seconds=delay)
    assert made.plan.window_at == made.plan.retry_at


class WakeStop:
    """One normal scheduler wait spanning the gap, followed by any waits for the network."""

    def __init__(self, clock, gap, *, stop_offline=False):
        self.clock = clock
        self.gap = gap
        self.stop_offline = stop_offline
        self.woke = False
        self.network_waits = []

    def wait(self, seconds):
        if seconds == STEP_SECONDS:
            if self.woke:
                return True
            self.clock.now += self.gap
            self.woke = True
            return False
        self.network_waits.append(seconds)
        self.clock.now += timedelta(seconds=seconds)
        return self.stop_offline

    def is_set(self):
        return self.stop_offline and bool(self.network_waits)


@pytest.mark.parametrize(
    "scenario",
    [
        (["Reachable,Transient Connection"], 0, 1),
        (["Not Reachable", "Reachable,Connection Required", "Reachable"], 2, 1),
        ([subprocess.TimeoutExpired("scutil", 1), "Reachable"], 1, 1),
        (["Not Reachable"] * retry.WAKE_PROBES, retry.WAKE_PROBES - 1, 1),
        ([FileNotFoundError("scutil")], 0, 1),
        (["Not Reachable"], 1, 0),  # scheduler stopped during the first wait
    ],
)
def test_overdue_check_after_wake_waits_only_while_route_is_unavailable(make_kernel, tmp_path, monkeypatch, scenario):
    answers, waits, asked = scenario
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    source = Flaky(0)
    kernel.bind(ReleaseSource, source)
    stop = WakeStop(clock, timedelta(hours=1), stop_offline=not asked)
    made._stop = stop
    probes = []

    def route(command, *, timeout):
        assert tuple(command) == ("/usr/sbin/scutil", "-r", "api.github.com")
        assert timeout == retry.WAKE_PROBE_SECONDS
        probes.append(clock.now)
        answer = answers[len(probes) - 1]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, 0, stdout=answer)

    monkeypatch.setattr(retry, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(retry.SYSTEM_RUNNER, "run", route)
    made._run()
    assert len(probes) == len(answers)
    assert len(probes) * retry.WAKE_PROBE_SECONDS + sum(stop.network_waits) <= 30
    assert source.asked == asked
    assert stop.network_waits == [retry.WAKE_WAIT_SECONDS] * waits


@pytest.mark.parametrize(
    "scenario",
    [
        ("linux", 3600, True, True, 1),
        ("darwin", 1, True, True, 1),
        ("darwin", 3600, False, True, 0),
        ("darwin", 3600, True, False, 0),
    ],
)
def test_wake_probe_is_specific_to_overdue_enabled_checks_after_a_long_mac_sleep(
    make_kernel, tmp_path, monkeypatch, scenario
):
    platform, seconds, checks, due, asked = scenario
    made, clock, _, kernel = updater(make_kernel, tmp_path, checks=checks)
    source = Flaky(0)
    kernel.bind(ReleaseSource, source)
    made._next_check = clock.now if due else clock.now + timedelta(minutes=80)  # 20 are left below
    made._stop = WakeStop(clock, timedelta(seconds=seconds))
    monkeypatch.setattr(retry, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(retry, "_network_ready", lambda: pytest.fail("unexpected network probe"))
    made._run()
    assert source.asked == asked
    assert made._stop.network_waits == []


def test_restarted_server_uses_the_same_adjustable_default_clock(make_kernel, tmp_path, monkeypatch):
    _, clock, _, kernel = updater(make_kernel, tmp_path)
    monkeypatch.setattr(_schedule, "_now", clock)
    before = AutoUpdater(kernel, restart=None)
    start = before._clock()
    clock.now += timedelta(hours=1)
    after = AutoUpdater(kernel, restart=None)
    assert before._clock() == after._clock() == start + timedelta(hours=1)


def _outcomes(made, calls, clock, outcomes: list[object]) -> list:
    """The update answers `outcomes` one by one, then works; returns when each attempt ran."""
    at = []

    def update(_news):
        calls["update"] += 1
        at.append(clock.now)
        outcome = outcomes.pop(0) if outcomes else Result(updated=True, after="9.9.9")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    made._run_update = update
    return at


def test_an_update_that_could_not_be_downloaded_is_tried_again_soon_and_then_less_often(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    at = _outcomes(made, calls, clock, [DownloadFailedError() for _ in range(9)])
    _until(made, clock, 10 * 60, lambda: calls["update"] == 1)
    status = made.status()
    assert status.message == (
        "The update couldn't be downloaded, so hz 1.0.0 keeps running as before. It will try again in 5 minutes; "
        "to update now, use Update in the footer."
    )
    assert status.last_failure.reason == "The update couldn't be downloaded: the network or the server didn't answer."
    _until(made, clock, 3 * 24 * 60 * 60, lambda: calls["update"] == 10)
    waits = [round((later - earlier).total_seconds() / 60) for earlier, later in pairwise(at)]
    for wait, planned in zip(waits, [5, 10, 20, 40, 80, 160, 320, 360, 360], strict=True):
        assert planned <= wait <= planned + 3  # the countdown and this test's one-minute steps
    assert calls["restart"] == 1


def test_a_failure_after_a_failed_download_waits_six_hours_and_ends_the_row(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    at = _outcomes(made, calls, clock, [DownloadFailedError(), RuntimeError("uv failed"), DownloadFailedError()])
    _until(made, clock, 60 * 60, lambda: calls["update"] == 2)
    assert made.plan.retry_at == at[1] + timedelta(hours=6)
    _until(made, clock, 7 * 60 * 60, lambda: calls["update"] == 3)
    assert made.plan.retry_at == at[2] + timedelta(minutes=5)


def test_the_row_of_failed_downloads_survives_a_restart_of_the_server(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    _outcomes(made, calls, clock, [DownloadFailedError(), DownloadFailedError()])
    _until(made, clock, 60 * 60, lambda: calls["update"] == 2)
    assert Plan.from_json(made.plan.to_json(), fresh=True).failed_downloads == 2
    assert Plan.from_json({"failed_downloads": "many"}).failed_downloads == 0


@pytest.mark.parametrize(
    ("error", "wait"),
    [(OSError("gh api timed out"), timedelta(minutes=5)), (ValueError("no such release"), timedelta(hours=6))],
)
def test_a_tag_that_cannot_be_asked_again_waits_by_why(make_kernel, tmp_path, error, wait):
    made, clock, calls, kernel = updater(make_kernel, tmp_path)
    _until(made, clock, 10 * 60, lambda: made.status().phase == "countdown")

    class Away(Releases):
        def release_facts(self, version, timeout):
            raise error

    kernel.bind(ReleaseSource, Away())
    advance(made, clock, 30)
    assert calls["update"] == 0
    assert made.plan.retry_at == clock.now + wait


def test_a_release_the_index_does_not_list_yet_is_no_failure_and_tried_again_in_minutes(make_kernel, tmp_path):
    """Seen live at each plugin release on Dev: everything was put back, and the update waited six hours."""
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    at = _outcomes(made, calls, clock, [NotThereYetError(["heinzel-example==2.0.0"]) for _ in range(6)])
    _until(made, clock, 10 * 60, lambda: calls["update"] == 1)
    status = made.status()
    assert status.message == (
        "Just published: the package index doesn't have heinzel-example 2.0.0 everywhere yet. Nothing was changed; it "
        "is tried again in 5 minutes."
    )
    assert (status.phase, status.last_failure, made.plan.retry_at) == ("waiting", None, None)
    assert status.next_window_at == clock.now + timedelta(minutes=5)
    assert made._applying is None  # another server may apply meanwhile
    _until(made, clock, 24 * 60 * 60, lambda: calls["update"] == 7)
    waits = [round((later - earlier).total_seconds() / 60) for earlier, later in pairwise(at)]
    for wait, planned in zip(waits, [5, 10, 20, 60, 60, 60], strict=True):
        assert planned <= wait <= planned + 3  # the countdown and this test's one-minute steps
    assert calls["restart"] == 1


def test_other_news_does_not_wait_for_the_release_that_was_missing():
    now = datetime(2026, 12, 22, 22, tzinfo=UTC)
    plan = Plan(plugins={"heinzel-example": "2.0.0"}, window_at=now)
    for _ in range(4):
        not_there_yet(plan, ["heinzel-example==2.0.0"], now)
    assert (plan.not_there, plan.window_at) == (4, now + timedelta(hours=1))
    assert Plan.from_json(plan.to_json(), fresh=True).not_there == 4
    found(plan, None, {"heinzel-example": "2.0.0"}, now)  # the same news keeps its time
    assert plan.window_at == now + timedelta(hours=1)
    found(plan, None, {"heinzel-example": "2.0.1"}, now)
    assert (plan.not_there, plan.window_at) == (0, now + timedelta(minutes=5))
