"""What `hz system update` says about a plugin it did not move: only what it knows."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from heinzel.kernel import CorePin
from heinzel.modules.system import _render
from heinzel.modules.system._models import PluginUpdate, UpdateResult
from heinzel.modules.system._render import render_update, standing
from heinzel.modules.system.updater._update_rules import pinned_ref, plugin_step

pytestmark = pytest.mark.unit


def _unchanged(**fields: object) -> PluginUpdate:
    return PluginUpdate(distribution="heinzel-acme", status="unchanged", before="1.0.0", after="1.0.0", **fields)


def test_a_plugin_that_follows_a_branch_or_the_index_is_newest():
    assert standing(_unchanged()) == "already newest (1.0.0)"
    assert plugin_step(_unchanged()) == ("done", "Already newest (1.0.0)")


def test_a_pinned_plugin_is_kept_never_called_newest():
    said = standing(_unchanged(pinned="v1.0.0"))
    assert said.startswith("kept at 1.0.0 (pinned to v1.0.0")
    assert "newest" not in said


def test_a_plugin_the_update_never_reached_is_not_updated_with_a_warning():
    update = _unchanged(checked=False)
    assert standing(update).startswith("not updated (1.0.0)")
    assert plugin_step(update)[0] == "warn"


@pytest.mark.parametrize(
    ("kind", "ref", "pinned"),
    [
        ("release", "v1.0.0", "v1.0.0"),
        ("commit", "a" * 40, "a" * 40),
        ("index", "==1.0.0", "==1.0.0"),
        ("index", None, None),
        ("index", ">=1", None),
        ("default", None, None),
        ("ref", "main", None),
    ],
)
def test_pinned_reads_the_install_spec(kind, ref, pinned):
    assert pinned_ref(CorePin(kind=kind, requirement="heinzel-acme", ref=ref, name="heinzel-acme")) == pinned


def test_the_oldest_hz_that_updates_renders_with_its_own_models():
    """A 0.9.66 process prints its update with this file and its own models: exactly these fields (ADR 0180)."""
    plugin = SimpleNamespace(
        distribution="heinzel-acme",
        status="unchanged",
        before="1.0.0",
        after="1.0.0",
        disabled=False,
        reason=None,
        next=[],
        pinned=None,
        checked=True,
    )
    moved = SimpleNamespace(
        **(vars(plugin) | {"distribution": "heinzel-moved", "status": "upgraded", "after": "1.1.0"})
    )
    head = SimpleNamespace(
        head="desktop",
        status="verified",
        version="0.16.0",
        detail="Updated.",
        before="0.15.0",
        restarted=None,
        was_running=True,
        reopened=True,
        variant="native",
    )
    daemon = SimpleNamespace(**(vars(head) | {"head": "daemon", "restarted": True, "was_running": None}))
    automatic = SimpleNamespace(
        enabled=True,
        check_every_minutes=30,
        core_min_age_hours=6,
        plugin_min_age_hours=24,
        next_check_at=None,
        check_hold="held for a test",
        not_accepted=["heinzel-acme 1.1.0"],
    )
    plan = SimpleNamespace(
        current="0.15.0",
        latest="0.16.0",
        core="hz: 0.15.0 → 0.16.0",
        plugins=[
            SimpleNamespace(
                distribution="heinzel-acme",
                installed="1.0.0",
                target=None,
                action="current",
                detail="",
                moves_to=None,
                remembered=False,
            )
        ],
        desktop=True,
        desktop_running=True,
        desktop_variant="native",
        daemon=True,
        token="t",
    )
    result = SimpleNamespace(
        before="0.15.0",
        after="0.16.0",
        latest="0.16.0",
        pinned_to=None,
        updated=True,
        message="Updated hz 0.15.0 → 0.16.0.",
        next=[],
        plugins=[plugin, moved],
        automatic=automatic,
        heads=[daemon, head],
        plan=None,
        seconds=12.0,
        previewed=False,
    )

    text = render_update(cast("UpdateResult", result)).plain

    assert "0.15.0 → 0.16.0" in text
    assert "heinzel-moved" in text
    assert "restarted" in text
    assert "quit and reopened" in text
    assert "Updated to hz 0.16.0 in 12 s." in text
    assert "No automatic update check is scheduled: held for a test" in text
    assert "heinzel-acme 1.1.0" in text
    preview = SimpleNamespace(**(vars(result) | {"previewed": True, "plan": plan, "next": ["hz system update"]}))
    shown = render_update(cast("UpdateResult", preview)).plain
    assert "heinzel-acme: already newest (1.0.0)" in shown
    assert "quit and reopened because it is open." in shown
    assert "Daemon, web server: restarted" in shown
    assert shown.endswith("To update: hz system update")


def test_the_render_module_imports_no_model_an_older_hz_lacks():
    source = Path(_render.__file__).read_text(encoding="utf-8")
    runtime = source.split("if TYPE_CHECKING:")[0]
    assert "AutomaticUpdates" not in runtime
    assert "PluginUpdate" not in runtime


def test_the_stated_check_interval_is_the_web_servers():
    from heinzel.modules.system import AUTOMATIC_CHECK_MINUTES, DEV_CHECK_MINUTES
    from heinzel.modules.system.updater._schedule import CHECK_EVERY
    from heinzel.modules.system.updater._schedule_plan import DEV_CHECK_EVERY

    assert CHECK_EVERY.total_seconds() == AUTOMATIC_CHECK_MINUTES * 60
    assert DEV_CHECK_EVERY.total_seconds() == DEV_CHECK_MINUTES * 60 == 60  # owner, 18 Dec: Dev checks every minute


def test_a_next_check_time_past_the_local_calendar_is_left_out_never_a_crash(monkeypatch):
    """`hz system update` never fails on the time it prints (review of 0ttc)."""
    import time
    from datetime import UTC, datetime

    # East of UTC, the last moment of year 9999 is past the local calendar, whatever zone the runner is in.
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()

    from heinzel.modules.system._models import AutomaticUpdates

    automatic = AutomaticUpdates(
        enabled=True,
        check_every_minutes=30,
        core_min_age_hours=6,
        plugin_min_age_hours=24,
        next_check_at=datetime.max.replace(tzinfo=UTC),
    )
    try:
        assert _render._schedule(automatic) == []
    finally:
        monkeypatch.undo()
        time.tzset()


@pytest.mark.parametrize(
    ("channel", "minutes", "age", "said"),
    [
        (
            "stable",
            30,
            6,
            (
                "checks about every 30 minutes and installs the newest published stable release (not a prerelease) "
                "once it is 6 h old (plugins 24 h)."
            ),
        ),
        (
            "dev",
            1,
            0,
            (
                "checks about every minute and installs the newest release for Dev, prereleases included, once it "
                "passed its tests (plugins 24 h)."
            ),
        ),
        ("beta", 30, 2, "the newest release for Beta, prereleases included, once it is 2 h old (plugins 24 h)."),
        ("main", 30, 6, "Automatic updates follow Stable, Beta and Dev only; this installation follows main."),
    ],
)
def test_an_update_by_hand_says_what_the_followed_channel_installs_by_itself(channel, minutes, age, said):
    from heinzel.modules.system._models import AutomaticUpdates

    automatic = AutomaticUpdates(
        enabled=True,
        channel=channel,
        check_every_minutes=minutes,
        core_min_age_hours=age,
        plugin_min_age_hours=24,
    )
    assert said in _render._automatic(automatic)
