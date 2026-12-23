"""One early plugin retry after an interrupted handover, only on fresh proof of its exact rollback."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import DaemonInstallationLifecycle, PluginReleases
from heinzel.modules.system._handover import PendingHandoverError, RestoredHandoverError
from tests.unit.heads.web_auto_update_test import (
    EdgePlugins,
    Receipt,
    _isolate_desktop_installation,  # noqa: F401 - the autouse fixture, for these tests too
    advance,
    updater,
)

pytestmark = pytest.mark.unit
REQUEST = "b" * 64
TOOL = "c" * 64
WAIT = timedelta(hours=6)


def interrupted(*, refused=False):
    request = PendingHandoverError("manager reply uncertain", REQUEST, TOOL)
    return RestoredHandoverError(request, "dependency mismatch", refused=refused)


def rolled_back(make_kernel, tmp_path, monkeypatch, *, outcome=None):
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: TOOL)
    monkeypatch.setattr(Receipt, "startup_state_matches", lambda _self: True)
    made, clock, calls, kernel = updater(make_kernel, tmp_path, channel="edge", outcome=outcome or interrupted())
    kernel.bind(PluginReleases, EdgePlugins())
    advance(made, clock, 5 * 60)
    advance(made, clock, 30)
    assert calls["update"] == 1
    assert made.plan.retry_at == clock.now + WAIT
    observation = SimpleNamespace(
        request_id=REQUEST, fingerprint=TOOL, version="1.0.0", tick_at=(clock.now + timedelta(minutes=31)).isoformat()
    )
    lifecycle = SimpleNamespace(observation=lambda request_id: observation if request_id == REQUEST else None)
    kernel.bind(DaemonInstallationLifecycle, lifecycle)
    return made, clock, calls, observation, lifecycle


def test_a_matching_tick_and_fresh_plugin_check_allow_a_single_countdown_after_recovery(
    make_kernel, tmp_path, monkeypatch
):
    made, clock, calls, observation, _ = rolled_back(make_kernel, tmp_path, monkeypatch)
    assert made.plan.failed_handover == REQUEST
    original_retry = made.plan.retry_at
    marker = tmp_path / "state" / "daemon" / "mutation-pending.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    advance(made, clock, 32 * 60)
    assert made.plan.retry_at == original_retry
    marker.unlink()
    advance(made, clock, 10 * 60)
    assert made.plan.retry_at is None
    assert made.plan.failed_handover is None
    assert made.plan.handover_retry_until == original_retry
    assert made.status().phase == "countdown"
    advance(made, clock, 29)
    assert calls["update"] == 1
    advance(made, clock, 1)
    assert calls["update"] == 2
    assert made.applied[0] == made.applied[1]
    # The same package failed again. Even a fresh matching observation cannot cause a retry loop.
    observation.tick_at = (clock.now + timedelta(minutes=31)).isoformat()
    retry = made.plan.retry_at
    advance(made, clock, 32 * 60)
    assert made.plan.retry_at == retry
    assert made.plan.apply_at is None


@pytest.mark.parametrize(
    "reason",
    [
        "wrong-id",
        "wrong-tool",
        "wrong-version",
        "old",
        "future",
        "invalid",
        "no-tick",
        "unreadable",
        "checkpoint",
        "postponed",
        "failed-check",
        "changed-package",
        "changed-source",
    ],
)
def test_a_repair_must_match_the_failed_attempt_and_respect_the_owner(make_kernel, tmp_path, monkeypatch, reason):
    made, clock, calls, observed, lifecycle = rolled_back(make_kernel, tmp_path, monkeypatch)
    changes = {
        "wrong-id": {"request_id": "f" * 64},
        "wrong-tool": {"fingerprint": "d" * 64},
        "wrong-version": {"version": "1.1.0"},
        "old": {"tick_at": clock.now.isoformat()},
        "future": {"tick_at": (clock.now + WAIT).isoformat()},
        "invalid": {"tick_at": "yesterday"},
    }
    if reason in changes:
        vars(observed).update(changes[reason])
    elif reason == "no-tick":
        lifecycle.observation = lambda _request: None
    elif reason == "unreadable":

        def unreadable(_request):
            msg = "no receipt"
            raise OSError(msg)

        lifecycle.observation = unreadable
    elif reason == "checkpoint":
        monkeypatch.setattr(Receipt, "startup_state_matches", lambda _self: False)
    elif reason == "postponed":
        made.postpone()
    elif reason == "failed-check":
        monkeypatch.setattr(made, "_check_plugins", lambda *_args: None)
    elif reason == "changed-source":
        with made._editing() as plan:
            assert plan.plugin_cutoffs
            plan.plugin_cutoffs = {}
    elif reason == "changed-package":
        with made._editing() as plan:
            plan.plugins = {"heinzel-example": "1.9.9"}
    original_retry, window = made.plan.retry_at, made.plan.window_at
    advance(made, clock, 32 * 60)
    assert calls["update"] == 1
    assert (made.plan.retry_at, made.plan.window_at) == (original_retry, window)
    assert made.plan.apply_at is None


@pytest.mark.parametrize(
    "outcome", [HeinzelError("manager reply uncertain"), PendingHandoverError("uncertain", REQUEST, TOOL)]
)
def test_an_unrelated_error_or_a_handover_without_a_verified_rollback_cannot_shorten_the_delay(
    make_kernel, tmp_path, monkeypatch, outcome
):
    made, clock, calls, _, _ = rolled_back(make_kernel, tmp_path, monkeypatch, outcome=outcome)
    assert made.plan.failed_handover is None
    deadline = made.plan.retry_at
    advance(made, clock, 32 * 60)
    assert made.plan.retry_at == deadline
    assert calls["update"] == 1


def test_a_failed_startup_trial_remains_refused_even_when_the_rollback_handover_failed(
    make_kernel, tmp_path, monkeypatch
):
    made, clock, calls, _, _ = rolled_back(make_kernel, tmp_path, monkeypatch, outcome=interrupted(refused=True))
    assert made.plan.refused == {"core": None, "plugins": {"heinzel-example": "2.0.0"}}
    assert "will not be retried" in made.plan.message
    assert made.plan.failed_handover is None
    advance(made, clock, 7 * 3600)
    advance(made, clock, 31)
    assert calls["update"] == 1
    assert made.plan.plugins == {}


@pytest.mark.parametrize("refused", [True, False])
def test_another_writer_changed_the_plan_while_the_plugin_was_rolling_back(make_kernel, tmp_path, monkeypatch, refused):
    monkeypatch.setattr(Receipt, "startup_fingerprint", lambda _self: TOOL)
    made, clock, _, kernel = updater(make_kernel, tmp_path, channel="edge")
    kernel.bind(PluginReleases, EdgePlugins())
    advance(made, clock, 5 * 60)

    def rollback(_news):
        with made._editing() as plan:
            plan.plugins = {"heinzel-example": "2.0.1"}
        raise interrupted(refused=refused)

    monkeypatch.setattr(made, "_run_update", rollback)
    advance(made, clock, 30)
    assert made.plan.retry_at == clock.now + WAIT
    assert made.plan.failed_handover is None
    assert made.plan.refused == ({"core": None, "plugins": {"heinzel-example": "2.0.0"}} if refused else None)


def test_reloading_a_partly_installed_selection_discards_the_old_handover(make_kernel, tmp_path, monkeypatch):
    made, clock, calls, _, _ = rolled_back(make_kernel, tmp_path, monkeypatch)
    original_retry = made.plan.retry_at
    monkeypatch.setattr(Receipt, "installed_versions", lambda _self, _names: {"another-plugin": "1.1.0"})
    with made._editing() as plan:
        plan.plugins["another-plugin"] = "1.1.0"
        made._forget_installed_plugins(plan)
    assert made.plan.plugins == {"heinzel-example": "2.0.0"}
    assert made.plan.failed_handover is None
    advance(made, clock, 32 * 60)
    assert made.plan.retry_at == original_retry
    assert calls["update"] == 1
