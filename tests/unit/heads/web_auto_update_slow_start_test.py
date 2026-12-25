"""After a trial start that didn't get there: tried again; only what proved broken is refused (ADR 0116)."""

import json
import logging
from datetime import timedelta

import pytest

from heinzel.kernel import Status
from heinzel.modules.system._handover import PendingHandoverError, RestoredHandoverError
from heinzel.modules.system._models import AnnouncedUpdate
from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater import _schedule_slow
from heinzel.modules.system.updater._download import DownloadFailedError
from heinzel.modules.system.updater._schedule_plan import FILENAME, Plan
from heinzel.modules.system.updater._trial import put_back_message
from heinzel.modules.system.updater._trial_check import update_trial_checks
from tests.unit.heads.web_auto_update_test import AutoUpdater, Result, advance, updater

pytestmark = pytest.mark.unit
SLOW = TrialStart(
    outcome="slow", seconds=601, prepare_seconds=2, cpu_seconds=41, load=47, cores=12, where=["heinzel.kernel._boot:40"]
)
BROKEN = TrialStart(outcome="ended", exit_code=3, seconds=12, error="ValueError", where=["heinzel.heads.web:58"])
HOUR = 3600


def put_back(trial, target="9.9.9"):
    message = put_back_message("1.0.0", None, (target, trial))
    return AnnouncedUpdate(
        updated=False, after="1.0.0", restored=True, refused=trial.broken, message=message, trial=trial
    )


@pytest.fixture
def busy(monkeypatch):
    state = {"busy": False}
    monkeypatch.setattr(_schedule_slow, "busy_computer", lambda: state["busy"])
    return state


def tried(made, clock, first=5 * 60):
    """Let the next try come due and its countdown pass."""
    advance(made, clock, first)
    advance(made, clock, 1)
    advance(made, clock, 31)


def test_a_slow_start_is_tried_again_after_an_hour_and_never_refused(make_kernel, tmp_path, busy):
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=put_back(SLOW))
    tried(made, clock)
    assert calls["update"] == 1
    assert made.plan.refused is None
    assert made.plan.retry_at == clock.now + timedelta(hours=1)
    status = made.status()
    assert status.message.endswith(
        "hz 1.0.0 and its plugins were put back as they were and keep running. It will try again in an hour."
    )
    assert "still starting after 10 minutes" in status.message
    assert status.last_failure.reason == (
        "hz 9.9.9 was still starting after 10 minutes (it had 41 seconds of processor time, load 47 on 12 cores)"
    )
    advance(made, clock, 50 * 60)
    advance(made, clock, 31)
    assert calls["update"] == 1
    tried(made, clock, 11 * 60)
    assert calls["update"] == 2


def test_the_next_ones_wait_for_a_calmer_computer_and_the_third_says_it_clearly(make_kernel, tmp_path, busy):
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=put_back(SLOW))
    tried(made, clock)
    tried(made, clock, HOUR)
    assert (calls["update"], made.plan.slow_starts) == (2, 2)
    assert "or later once this computer is less busy" in made.status().message
    busy["busy"] = True
    for _ in range(5):
        tried(made, clock, HOUR)
    assert calls["update"] == 2
    assert made._waited == ["a less busy computer"]
    busy["busy"] = False
    tried(made, clock, 60)
    assert calls["update"] == 3
    assert "The start didn't finish 3 times in a row on this computer, so it will now try once a day." in (
        made.status().message
    )
    assert made.plan.refused is None
    tried(made, clock, 12 * HOUR)
    assert calls["update"] == 3
    busy["busy"] = True  # and a computer that is always busy is no reason never to update
    tried(made, clock, 13 * HOUR)
    assert calls["update"] == 3
    tried(made, clock, 12 * HOUR)
    assert calls["update"] == 4


def test_a_failed_download_in_between_does_not_start_the_count_again(make_kernel, tmp_path, busy):
    """Else a hanging hz was tried 96 times in four days instead of 7."""
    made, clock, _, _ = updater(make_kernel, tmp_path, outcome=put_back(SLOW))
    slow = made._run_update
    tried(made, clock)

    def offline(_news):
        raise DownloadFailedError

    for expected in (1, 2, 3):
        assert made.plan.slow_starts == expected
        made._run_update = offline
        tried(made, clock, 25 * HOUR)
        assert (made.plan.slow_starts, made.plan.failed_downloads) == (expected, 1)
        assert made.plan.trial["outcome"] == "slow"
        made._run_update = slow
        tried(made, clock, HOUR)


def test_an_update_that_starts_in_the_end_leaves_nothing_behind(make_kernel, tmp_path, busy):
    made, clock, calls, kernel = updater(make_kernel, tmp_path, outcome=put_back(SLOW))
    tried(made, clock)
    made._run_update = lambda _news: Result(updated=True, after="9.9.9")
    tried(made, clock, HOUR)
    assert calls["restart"] == 1
    again = AutoUpdater(kernel, restart=lambda: None, development=None, clock=clock, version="9.9.9")
    assert (again.plan.slow_starts, again.plan.calm_by, again.plan.trial) == (0, None, None)
    assert update_trial_checks(kernel.settings.state_dir) == []


def test_a_broken_start_is_refused_for_good_with_its_reason_everywhere(make_kernel, tmp_path, caplog):
    caplog.set_level(logging.INFO)
    made, clock, calls, kernel = updater(make_kernel, tmp_path, outcome=put_back(BROKEN))
    tried(made, clock)
    reason = "hz 9.9.9 ended by itself with exit code 3 after 12 seconds (ValueError in heinzel.heads.web, line 58)"
    assert reason in made.status().message
    assert made.status().last_failure.reason == reason
    for _ in range(10):
        tried(made, clock, 30 * 60)
    assert calls["update"] == 1
    kept = json.loads((kernel.settings.state_dir / "web" / FILENAME).read_text())
    assert (kept["refused"]["core"], kept["refused_reason"]) == ("9.9.9", reason)
    assert (kept["trial"]["outcome"], kept["trial"]["error"]) == ("ended", "ValueError")
    [record] = [r for r in caplog.records if getattr(r, "event", r.getMessage()).startswith("update.auto.trial")]
    assert record.levelno == logging.WARNING
    [check] = update_trial_checks(kernel.settings.state_dir)
    assert check.status is Status.DEGRADED
    assert reason in check.detail
    assert "it was at heinzel.heads.web:58" in check.detail
    assert check.by_itself == "Heinzel skips it and takes the next one by itself"
    [off] = update_trial_checks(kernel.settings.state_dir, automatic=False)
    assert (off.by_itself, off.remedy) == (None, "Take the next one under Settings, Updates")
    # The reason survives the restart, and with it the refusal.
    again = AutoUpdater(kernel, restart=lambda: None, development=None, clock=clock, version="1.0.0")
    assert (again.plan.refused["core"], again.plan.refused_reason) == ("9.9.9", reason)


def test_the_doctor_says_that_a_slow_start_is_tried_again(make_kernel, tmp_path, busy):
    made, clock, _, kernel = updater(make_kernel, tmp_path, outcome=put_back(SLOW))
    tried(made, clock)
    [check] = update_trial_checks(kernel.settings.state_dir)
    assert check.status is Status.UP
    assert "still starting after 10 minutes" in check.detail
    assert "2 seconds of that prepared its folders" in check.detail
    assert check.detail.endswith("it was at heinzel.kernel._boot:40; it is tried again")
    for _ in range(2):
        tried(made, clock, HOUR)
    [check] = update_trial_checks(kernel.settings.state_dir)
    assert (check.status, check.fix) == (Status.DEGRADED, "hz system update")
    assert check.detail.endswith("3 times in a row, so it is tried once a day")
    assert (check.by_itself, check.remedy) == (None, "Try it again under Settings, Updates")
    [off] = update_trial_checks(kernel.settings.state_dir, automatic=False)
    assert off.detail.endswith("3 times in a row")


@pytest.mark.parametrize("trial", [SLOW, BROKEN])
def test_a_version_the_old_rule_refused_gets_one_new_try(make_kernel, tmp_path, busy, trial):
    """The state file of 0.9.99rc33 and older: refused, without a reason."""
    made, clock, calls, kernel = updater(make_kernel, tmp_path, outcome=put_back(trial))
    advance(made, clock, 5 * 60)
    news = {"core": made.plan.core, "plugins": dict(made.plan.plugins)}
    old = Plan(refused=news).to_json()
    del old["refused_reason"]
    path = kernel.settings.state_dir / "web" / FILENAME
    path.write_text(json.dumps(old))
    again = AutoUpdater(
        kernel,
        restart=lambda: None,
        development=None,
        clock=clock,
        version="1.0.0",
        settings=made._read_settings,
        update=made._run_update,
    )
    assert again.plan.refused is None
    tried(again, clock, 5 * 60)
    assert calls["update"] == 1
    assert (again.plan.refused == news) is trial.broken
    for _ in range(10):
        tried(again, clock, 5 * 60)
    assert calls["update"] == 1
    assert Plan.from_json(json.loads(path.read_text())).refused == (news if trial.broken else None)


@pytest.mark.parametrize("trial", [SLOW, BROKEN])
def test_a_put_back_whose_handover_is_uncertain_keeps_the_same_rule(make_kernel, tmp_path, busy, trial):
    pending = PendingHandoverError("manager reply uncertain", "b" * 64, "c" * 64)
    outcome = RestoredHandoverError(pending, None, refused=trial.broken, tried=("9.9.9", trial))
    made, clock, calls, _ = updater(make_kernel, tmp_path, outcome=outcome)
    tried(made, clock)
    assert calls["update"] == 1
    assert (made.plan.refused is not None) is trial.broken
    assert made.plan.trial["outcome"] == trial.outcome
    assert "None" not in str(outcome)
    tried(made, clock, HOUR)
    assert calls["update"] == (1 if trial.broken else 2)
