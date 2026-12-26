"""One update for everything: pinned plugins move once a person agrees, and the desktop app comes along.

Offline: uv, PyPI, GitHub and `hz app install` are fakes; nothing is installed and no app is touched.
"""

import inspect
import json
import logging
import threading
import typing
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, PluginRelease, WheelRelease
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._head_refresh import HeadRefresh
from heinzel.modules import system
from heinzel.modules.system._models import PluginPlan, PluginUpdate, UpdatePlan, UpdateResult
from heinzel.modules.system._render import plan_text, render_update
from heinzel.modules.system.updater import _update_channels, _update_core, _update_heads, _update_rules
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._plugin_releases import PinnedPlugins, PyPIPluginReleases
from heinzel.modules.system.updater._plugin_standing import standing
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install._passed import Named
from heinzel.testing import scaled
from tests.unit.runtime.updater.system_update_test import (
    DEV_WHEEL,
    REPO,
    FakeChannels,
    FakeReleases,
    FakeUv,
    RecordingProgress,
    _bind_target,
    final_steps,
    installation,
    isolated_python,  # noqa: F401 - the autouse fixture that isolates the fake interpreter
)

pytestmark = pytest.mark.unit

OLD, NEW = "a" * 40, "b" * 40
PLUGINS = f"{REPO}-plugins"
AT_COMMIT = f'{{ name = "heinzel-acme", git = "{PLUGINS}?subdirectory=plugins%2Fheinzel-acme&rev={OLD}" }}'
AT_VERSION = '{ name = "heinzel-acme", specifier = "==1.0.0" }'


def tool(tmp_path, plugin: str, uv: FakeUv):
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }}, {plugin}]\n', encoding="utf-8"
    )
    _bind_target(target)
    target.installed_versions = lambda names: {n: uv.plugins[n] for n in names if n in uv.plugins}  # type: ignore[method-assign]
    return target


def agree(service: UpdateService, **kwargs):
    """Update as a person who saw the plan just now and agreed to it."""
    return service.update(current="0.2.0", agreed=service.plan(current="0.2.0"), **kwargs)


def revisions(uv: FakeUv, target, revision: dict[str, str]) -> None:
    """Let the fresh hz list the plugin with the commit the last install named."""

    def hz(*args: str) -> str:
        if args[:3] != ("system", "plugin", "list"):
            return f"hz {uv.version}\n"
        last = next((c[-1] for c in reversed(uv.commands) if "@" in c[-1].rsplit("git+", 1)[-1]), "")
        commit = last.rsplit("@", 1)[-1].split("#", 1)[0] if "git+" in last else revision["now"]
        return json.dumps([{"distribution": n, "version": v, "revision": commit} for n, v in uv.plugins.items()])

    uv.hz = hz  # type: ignore[method-assign]
    target.hz = hz  # type: ignore[method-assign]


def newer(version: str = "1.2.0", commit: str | None = NEW):
    return lambda timeout: PinnedPlugins(newer={"heinzel-acme": PluginRelease(version, None, commit=commit)})


def test_a_commit_pinned_plugin_moves_to_its_release_tags_commit_once_agreed(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_COMMIT, uv)
    revisions(uv, target, {"now": OLD})
    result = agree(UpdateService(target, FakeReleases("0.4.0"), pinned=newer()))
    assert uv.commands[-1][-1] == f"heinzel-acme @ git+{PLUGINS}@{NEW}#subdirectory=plugins/heinzel-acme"
    [plugin] = result.plugins
    assert (plugin.status, plugin.before, plugin.after, plugin.pinned) == ("upgraded", "1.0.0", "1.2.0", None)


def test_without_agreement_a_commit_pin_stays_and_the_result_says_how_to_move_it(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_COMMIT, uv)
    revisions(uv, target, {"now": OLD})

    def never(timeout):
        msg = "nobody agreed, so no release is asked"
        raise AssertionError(msg)

    result = UpdateService(target, FakeReleases("0.4.0"), pinned=never).update(current="0.2.0")
    assert uv.commands[-1][-1] == f"heinzel-acme @ git+{PLUGINS}@{OLD}#subdirectory=plugins/heinzel-acme"
    assert result.plugins[0].pinned == OLD
    text = render_update(result).plain
    assert f"kept at 1.0.0 (pinned to {OLD}; newer releases not checked)" in text
    assert "Pinned plugins stay" not in text  # pins move by default now: no hint to agree


def test_an_exact_index_pin_follows_the_index_once_agreed(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None))
    result = agree(service)
    assert uv.commands[-1][-1] == "heinzel-acme>=1.2.0"  # a floor: it follows the index, and never goes below
    assert (result.plugins[0].status, result.plugins[0].after, result.plugins[0].pinned) == ("upgraded", "1.2.0", None)


def test_an_exact_index_pin_stays_without_agreement(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    result = UpdateService(target, FakeReleases("0.4.0"), pinned=newer()).update(current="0.2.0")
    assert uv.commands[-1][-1] == "heinzel-acme==1.0.0"
    assert (result.plugins[0].status, result.plugins[0].pinned) == ("unchanged", "==1.0.0")


def test_a_pinned_plugin_that_is_the_newest_release_is_already_newest_not_unchecked(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_COMMIT, uv)
    revisions(uv, target, {"now": OLD})
    service = UpdateService(
        target, FakeReleases("0.4.0"), pinned=lambda timeout: PinnedPlugins(current=["heinzel-acme"])
    )
    result = agree(service)
    assert uv.commands[-1][-1].endswith(f"@{OLD}#subdirectory=plugins/heinzel-acme")
    assert standing(result.plugins[0]) == "already newest (1.0.0)"
    assert "1 plugin " in render_update(result).plain


def test_an_exact_pin_at_the_newest_release_follows_the_index_from_now_on(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(
        target, FakeReleases("0.4.0"), pinned=lambda timeout: PinnedPlugins(current=["heinzel-acme"])
    )
    result = agree(service)
    assert uv.commands[-1][-1] == "heinzel-acme>=1.0.0"
    assert standing(result.plugins[0]) == "already newest (1.0.0)"


def test_releases_that_cannot_be_asked_move_nothing_and_log_why(tmp_path, caplog):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)

    def offline(timeout):
        msg = "network down"
        raise OSError(msg)

    with caplog.at_level(logging.INFO, logger="heinzel.update"):
        result = agree(UpdateService(target, FakeReleases("0.4.0"), pinned=offline))
    assert uv.commands[-1][-1] == "heinzel-acme==1.0.0"
    assert result.plugins[0].pinned == "==1.0.0"
    events = [(r.getMessage(), r.__dict__.get("phase"), r.__dict__.get("outcome")) for r in caplog.records]
    assert ("update.plan", "start", None) in events
    assert ("update.plan", "end", "skipped") in events


def test_planning_logs_one_start_and_one_outcome_with_what_moves(tmp_path, caplog):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    with caplog.at_level(logging.INFO, logger="heinzel.update"):
        UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None)).plan(current="0.2.0")
    asked = [r for r in caplog.records if r.getMessage() == "update.plan"]
    assert [r.__dict__["phase"] for r in asked] == ["start", "end"]
    assert (asked[1].__dict__["outcome"], asked[1].__dict__["moved"]) == ("ok", ["heinzel-acme"])


def test_an_explicit_source_never_moves_a_pin(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer())
    plan = service.plan(current="0.2.0")
    assert plan.plugins[0].moves_to == "heinzel-acme>=1.2.0"
    service.update(f"git+{REPO}@v0.3.0", current="0.2.0", agreed=plan)
    assert uv.commands[-1][-1] == "heinzel-acme==1.0.0"


def test_a_plugin_that_blocks_at_its_new_release_is_kept_at_the_commit_it_has(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [
        (
            "error: No solution found when resolving dependencies\n  cause: Because heinzel-acme==1.2.0 depends on "
            "heinzel<0.3 and you require heinzel==0.4.0, we can conclude that your requirements are unsatisfiable."
        )
    ]
    target = tool(tmp_path, AT_COMMIT, uv)
    revisions(uv, target, {"now": OLD})
    result = agree(UpdateService(target, FakeReleases("0.4.0"), pinned=newer()))
    assert uv.commands[0][-1].endswith(f"@{NEW}#subdirectory=plugins/heinzel-acme")
    assert uv.commands[-1][-1] == f"heinzel-acme @ git+{PLUGINS}@{OLD}#subdirectory=plugins/heinzel-acme"
    assert (result.plugins[0].status, result.plugins[0].after) == ("failed", "1.0.0")
    assert result.after == "0.4.0"


# The plan.


def planned(tmp_path, plugin: str, found: PinnedPlugins, **kwargs) -> UpdatePlan:
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, plugin, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=lambda timeout: found, **kwargs)
    plan = service.plan(current="0.2.0")
    assert uv.commands == []  # a plan only asks
    return plan


def test_the_plan_names_the_core_and_where_a_commit_pin_moves(tmp_path):
    plan = planned(tmp_path, AT_COMMIT, newer()(5.0))
    assert (plan.current, plan.latest, plan.core) == ("0.2.0", "0.4.0", "hz 0.2.0 → 0.4.0")
    [plugin] = plan.plugins
    assert (plugin.action, plugin.installed, plugin.target) == ("update", "1.0.0", "1.2.0")
    assert plugin.detail == "Pinned to aaaaaaaaaaaa; moves to release 1.2.0, to the commit of its release tag."


@pytest.mark.parametrize("channel", ["stable", "beta", "dev", "main"])
@pytest.mark.parametrize(
    ("core", "names"),
    [
        ('path = "/somewhere/heinzel-0.2.0-py3-none-any.whl"', "/somewhere/heinzel-0.2.0-py3-none-any.whl"),
        ('url = "https://example.com/heinzel-0.2.0-py3-none-any.whl"', "https://example.com/heinzel-0.2.0"),
        (f'git = "{REPO}?rev={OLD}"', f"commit {OLD}"),
        (f'git = "{REPO}?rev=a-branch"', "a-branch"),
        (f'git = "{REPO}?rev=v0.2.0"', None),
        ("", None),
    ],
)
def test_the_plan_promises_hz_no_move_that_the_update_does_not_make(monkeypatch, tmp_path, core, names, channel):
    target = installation(tmp_path, core, FakeUv("0.2.0"))
    service = UpdateService(target, FakeChannels(highest="0.4.0", dev="0.4.0"), pinned=lambda timeout: PinnedPlugins())
    installs: list[str] = []

    def install(requirement, *_args, **_kwargs):
        installs.append(requirement)
        return result_of(before="0.2.0", after="0.4.0", updated=True, plugins=[])

    monkeypatch.setattr(service, "_install", install)
    monkeypatch.setattr(service, "_with_plugins", lambda result, *_args: result)
    plan = service.plan(current="0.2.0", channel=channel)
    assert installs == []  # a plan only asks
    result = service.update(current="0.2.0", channel=channel)
    if channel == "main":  # it names no release
        assert (len(installs), plan.target) == (1, None)
        assert "newest commit of main" in plan.core
        return
    assert (plan.target is not None) == bool(installs)
    if installs:
        assert plan.core == "hz 0.2.0 → 0.4.0"
    else:
        assert names in plan.core
        assert plan.core == f"hz 0.2.0 stays. {result.message.splitlines()[0]}"  # both say the same


def test_the_plan_moves_no_hz_from_a_file_to_a_version_asked_for_by_its_number(tmp_path):
    target = installation(tmp_path, 'path = "/somewhere/heinzel-0.2.0-py3-none-any.whl"', FakeUv("0.2.0"))
    service = UpdateService(target, FakeChannels(), pinned=lambda _: PinnedPlugins())
    plan = service.plan(current="0.2.0", channel="dev", named=Named(WheelRelease("0.4.0", DEV_WHEEL, "a" * 64), "Hm."))
    assert (plan.target, plan.left_out) == (None, None)
    assert plan.core.startswith("hz 0.2.0 stays. Installed from /somewhere/heinzel-0.2.0-py3-none-any.whl")


def test_an_hz_from_a_file_says_so_and_never_that_it_is_the_newest(tmp_path):
    """On Dev the newest stable release may be older: `stays, newer than 0.9.98` named neither the file nor a way."""
    target = installation(tmp_path, 'path = "/somewhere/heinzel-0.4.0rc2-py3-none-any.whl"', FakeUv("0.4.0rc2"))
    service = UpdateService(target, FakeChannels(highest="0.3.0", dev="0.4.0rc3"), pinned=lambda _: PinnedPlugins())
    service._progress = progress = RecordingProgress()
    shown = render_update(service.update(current="0.4.0rc2", channel="dev")).plain
    assert "Installed from /somewhere/heinzel-0.4.0rc2-py3-none-any.whl; to update, run hz system update --s" in shown
    assert final_steps(progress)["check"] == ("done", "stays where it was installed from")
    assert "newer than" not in shown
    assert "newest release" not in shown


def test_the_plan_says_an_exact_pin_follows_the_index_afterwards(tmp_path):
    [plugin] = planned(tmp_path, AT_VERSION, newer(commit=None)(5.0)).plugins
    assert plugin.detail == "Pinned to ==1.0.0; moves to release 1.2.0, then it follows the package index."
    assert plugin.moves_to == "heinzel-acme>=1.2.0"


def test_the_plan_keeps_a_commit_without_release_tags_and_says_so(tmp_path):
    [plugin] = planned(tmp_path, AT_COMMIT, PinnedPlugins()).plugins
    assert plugin.action == "kept"
    assert plugin.detail == "Pinned to aaaaaaaaaaaa, which names no release to follow; an update leaves it as it is."


def test_the_plan_says_why_a_pinned_plugin_could_not_be_asked(tmp_path):
    found = PinnedPlugins(unasked={"heinzel-acme": "GitHub couldn't be asked (rate limit)"})
    [plugin] = planned(tmp_path, AT_COMMIT, found).plugins
    assert (plugin.action, plugin.target) == ("kept", None)
    assert plugin.detail == "Pinned to aaaaaaaaaaaa; stays there: GitHub couldn't be asked (rate limit)."


def test_the_plan_offers_an_index_follower_its_newer_release(tmp_path):
    following = '{ name = "heinzel-acme", specifier = ">=1" }'
    [plugin] = planned(tmp_path, following, PinnedPlugins(), newer=lambda timeout: {"heinzel-acme": "1.3.0"}).plugins
    assert (plugin.action, plugin.target) == ("update", "1.3.0")


def test_a_plan_whose_sources_are_offline_still_answers(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_COMMIT, uv)

    def offline(timeout):
        msg = "network down"
        raise OSError(msg)

    plan = UpdateService(target, FakeReleases(HeinzelError("offline")), pinned=offline, newer=offline).plan("0.2.0")
    assert plan.latest is None
    assert plan.core == "hz 0.2.0: the newest release couldn't be asked; the update asks again."
    assert plan.plugins[0].action == "kept"
    assert "couldn't be asked (network down)" in plan.plugins[0].detail


def test_the_plan_in_plain_lines():
    plan = UpdatePlan(
        current="0.2.0",
        latest="0.4.0",
        core="hz 0.2.0 → 0.4.0",
        plugins=[
            PluginPlan(distribution="heinzel-a", installed="1.0.0", target="1.2.0", action="update", detail="Moves."),
            PluginPlan(distribution="heinzel-b", installed="2.0.0", action="current"),
            PluginPlan(distribution="heinzel-c", installed=None, action="kept", detail="Pinned."),
        ],
        desktop=True,
    )
    assert plan_text(plan).splitlines() == [
        "hz 0.2.0 → 0.4.0",
        "Plugins:",
        "  heinzel-a: 1.0.0 → 1.2.0. Moves.",
        "  heinzel-b: already newest (2.0.0)",
        "  heinzel-c: kept at version unknown. Pinned.",
        "Desktop app: updated with `hz app install`.",
    ]
    assert plan_text(plan.model_copy(update={"desktop_running": True, "daemon": True})).splitlines()[-2:] == [
        "Desktop app: updated with `hz app install`, quit and reopened because it is open.",
        "Daemon, web server: restarted when something changed or the daemon runs older code.",
    ]


def test_the_plan_names_every_plugin_action_and_a_private_repository_never_crashes_the_preview():
    actions = typing.get_args(PluginPlan.model_fields["action"].annotation)
    plugins = [PluginPlan(distribution=f"heinzel-{a}", installed="1.0.0", action=a) for a in actions]
    lines = plan_text(UpdatePlan(current="0.2.0", latest="0.2.0", core="hz 0.2.0", plugins=plugins)).splitlines()
    assert len(lines) == 2 + len(actions)
    assert "  heinzel-unreadable: repository can't be read (1.0.0)" in lines


# The desktop app: a fake `hz app install`, never the real one.


@pytest.fixture
def desktop_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    receipt = home / _update_rules.DESKTOP_RECEIPT
    receipt.parent.mkdir(parents=True)
    receipt.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(_update_heads.platform, "system", lambda: "Darwin")
    return home


def with_desktop(tmp_path, home, app, *, running=False):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    return UpdateService(target, FakeReleases("0.4.0"), home=home, desktop=app, running=lambda: running)


class App:
    """A fake `hz app install`: records whether it was asked to restart the app, and answers as told."""

    def __init__(self, code: int = 0, output: str = "Installed.") -> None:
        self.calls: list[bool] = []
        self.answer = (code, output)

    def __call__(self, *, restart: bool = False) -> tuple[int, str]:
        self.calls.append(restart)
        return self.answer


def test_the_desktop_app_is_left_alone_when_asked_to_and_the_row_says_how_to_update_it_later(tmp_path, desktop_home):
    app = App()
    result = with_desktop(tmp_path, desktop_home, app).update(current="0.2.0")
    [head] = result.heads
    assert (head.head, head.status) == ("desktop", "pending")
    assert head.detail == "left alone; update it later with `hz app install`."
    assert app.calls == []


def test_the_desktop_app_is_updated_by_the_new_hz_when_asked_for(tmp_path, desktop_home, caplog):
    app = App()
    service = with_desktop(tmp_path, desktop_home, app)
    with caplog.at_level(logging.INFO, logger="heinzel.update"):
        result = service.update(current="0.2.0", desktop=True)
    assert app.calls == [False]  # not open: nothing to quit or reopen
    [head] = result.heads
    assert (head.status, head.version, head.detail) == ("verified", "0.4.0", "Updated by `hz app install`.")
    assert (head.was_running, head.reopened) == (False, False)
    assert result.message.endswith("Desktop app: verified. Updated by `hz app install`.")
    assert "Not everything runs the new version yet" not in result.message
    events = [(r.__dict__.get("phase"), r.__dict__.get("outcome")) for r in caplog.records if r.msg == "update.desktop"]
    assert events == [("start", None), ("end", "ok")]


def test_an_open_app_is_quit_and_reopened_by_the_restart_install(tmp_path, desktop_home):
    app = App()
    result = with_desktop(tmp_path, desktop_home, app, running=True).update(current="0.2.0", desktop=True, restart=True)
    assert app.calls == [True]  # `hz app install --restart` quits it, installs, and opens it again
    [head] = result.heads
    assert (head.status, head.was_running, head.reopened) == ("verified", True, True)
    assert "quit and reopened" in render_update(result).plain


def test_an_open_app_is_never_quit_without_the_restart(tmp_path, desktop_home):
    app = App()
    result = with_desktop(tmp_path, desktop_home, app, running=True).update(current="0.2.0", desktop=True)
    assert app.calls == []
    [head] = result.heads
    assert (head.status, head.detail, head.was_running) == ("pending", "installs when you quit it.", True)
    assert "installs when you quit it" in render_update(result).plain


def test_the_app_that_runs_the_update_itself_is_never_quit(tmp_path, desktop_home):
    app = App()
    result = with_desktop(tmp_path, desktop_home, app, running=True).update(
        current="0.2.0", desktop=True, restart=True, from_app=True
    )
    assert app.calls == []
    assert result.heads[0].detail == "installs when you quit the app."


def test_a_closed_app_is_updated_without_a_restart_even_when_one_is_asked_for(tmp_path, desktop_home):
    app = App()
    result = with_desktop(tmp_path, desktop_home, app, running=False).update(
        current="0.2.0", desktop=True, restart=True
    )
    assert app.calls == [False]  # nothing to quit and nothing to reopen
    assert (result.heads[0].was_running, result.heads[0].reopened) == (False, False)


def test_an_app_still_open_after_the_wait_is_deferred_and_a_warning_never_a_failure(tmp_path, desktop_home):
    app = App(_update_rules.DEFERRED, "Heinzelmännchen is still open after 20 s, so it was not replaced.")
    result = with_desktop(tmp_path, desktop_home, app, running=True).update(current="0.2.0", desktop=True, restart=True)
    [head] = result.heads
    assert (head.status, head.reopened) == ("pending", False)
    assert head.detail == "still open after 20 s, so it installs when you quit it: `hz app install`."
    assert (result.updated, result.after) == (True, "0.4.0")
    assert render_update(result).plain.splitlines()[-2].startswith(" ! Desktop app")


def test_the_deferred_code_and_the_wait_are_the_ones_the_installer_uses():
    from heinzel.heads import _desktop_installation
    from heinzel.heads.cli import _app

    assert _update_rules.QUIT_SECONDS == _desktop_installation.QUIT_SECONDS
    assert _update_rules.DEFERRED == _app.RESTART_DEFERRED


def test_a_desktop_app_that_cannot_be_updated_never_undoes_the_update(tmp_path, desktop_home, caplog):
    app = App(
        1, "Heinzelmaennchen is open, so the app cannot be replaced right now.\nQuit it, then run hz app install."
    )
    with caplog.at_level(logging.INFO, logger="heinzel.update"):
        result = with_desktop(tmp_path, desktop_home, app).update(current="0.2.0", desktop=True)
    assert (result.updated, result.after) == (True, "0.4.0")
    [head] = result.heads
    assert head.status == "failed"
    assert "is open, so the app cannot be replaced right now. Quit it" in head.detail
    assert head.detail.endswith("hz itself is updated. Run `hz app install` again.")
    ended = [r for r in caplog.records if r.msg == "update.desktop" and r.__dict__.get("phase") == "end"]
    assert [(r.__dict__["outcome"], r.__dict__["exit_code"]) for r in ended] == [("error", 1)]


def test_a_desktop_install_that_cannot_start_is_a_failed_head(tmp_path, desktop_home):
    def app(*, restart=False):
        msg = "no interpreter"
        raise OSError(msg)

    result = with_desktop(tmp_path, desktop_home, app).update(current="0.2.0", desktop=True)
    assert result.heads[0].status == "failed"
    assert "no interpreter" in result.heads[0].detail


def test_nothing_newer_leaves_the_desktop_app_alone(tmp_path, desktop_home):
    app = App()
    uv = FakeUv("0.4.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    service = UpdateService(target, FakeReleases("0.4.0"), home=desktop_home, desktop=app, running=lambda: True)
    result = service.update(current="0.4.0", desktop=True, restart=True)
    assert (result.updated, app.calls) == (False, [])
    [head] = result.heads
    assert (head.status, head.was_running) == ("verified", True)


def test_an_app_already_at_the_new_version_is_not_installed_again(tmp_path, desktop_home):
    (desktop_home / _update_rules.DESKTOP_RECEIPT).write_text('{"release": "0.4.0"}', encoding="utf-8")
    app = App()
    result = with_desktop(tmp_path, desktop_home, app, running=True).update(current="0.2.0", desktop=True, restart=True)
    assert app.calls == []
    assert (result.heads[0].status, result.heads[0].before) == ("verified", "0.4.0")


def test_an_app_behind_hz_is_updated_even_when_hz_itself_is_current(tmp_path, desktop_home):
    (desktop_home / _update_rules.DESKTOP_RECEIPT).write_text('{"release": "0.3.0"}', encoding="utf-8")
    app = App()
    uv = FakeUv("0.4.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    service = UpdateService(target, FakeReleases("0.4.0"), home=desktop_home, desktop=app, running=lambda: True)
    result = service.update(current="0.4.0", desktop=True, restart=True)
    assert app.calls == [True]
    assert (result.heads[0].before, result.heads[0].version, result.heads[0].reopened) == ("0.3.0", "0.4.0", True)


def test_the_real_desktop_step_runs_hz_app_install_in_a_fresh_interpreter(monkeypatch, tmp_path):
    ran = []

    def run(command, **kwargs):
        ran.append((command, kwargs))
        return SimpleNamespace(returncode=3, stdout="out", stderr="")

    monkeypatch.setattr(_update_core.subprocess, "run", run)
    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases())
    assert service._app_install() == (3, "out")
    assert service._app_install(restart=True) == (3, "out")
    [(command, kwargs), (restarting, _)] = ran
    assert command[-4:] == ["-m", "heinzel", "app", "install"]
    assert restarting[-5:] == ["-m", "heinzel", "app", "install", "--restart"]
    assert (kwargs["timeout"], kwargs["stdin"], kwargs["check"]) == (900, _update_core.subprocess.DEVNULL, False)


# The operation: one pass, no questions, the flags that answer in advance.


class Service:
    """The update service as the operation uses it: records what it was asked to do.

    `targets` are the plugin's newest release at each successive look, so a release can appear between two plans.
    """

    def __init__(self, *, targets: tuple[str, ...] = ("1.2.0",)) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.agreed: UpdatePlan | None = None
        self._targets = list(targets)

    def plan(self, *, channel: str, skip: object = (), named: object = None) -> UpdatePlan:
        del skip, named
        self.calls.append(("plan", {"channel": channel}))
        target = self._targets.pop(0) if len(self._targets) > 1 else self._targets[0]
        plugin = PluginPlan(
            distribution="heinzel-acme",
            installed="1.0.0",
            target=target,
            action="update",
            moves_to=f"heinzel-acme>={target}",
        )
        return UpdatePlan(
            current="0.2.0",
            latest="0.4.0",
            core="hz 0.2.0 → 0.4.0",
            plugins=[plugin],
            desktop=True,
            daemon=True,
            token=f"plan-{target}",
        )

    def update(  # noqa: PLR0913 - what the operation passes on
        self,
        source,
        *,
        channel: str,
        agreed: UpdatePlan | None,
        shown,
        desktop: bool,
        restart: bool,
        from_app: bool,
        daemon: bool,
        skip: object,
        named: object = None,
    ) -> UpdateResult:
        del skip
        assert named is None  # no version was asked for by its number
        self.calls.append(
            (
                "update",
                {
                    "source": source,
                    "move_pins": agreed is not None,
                    "planned": shown is not None,
                    "desktop": desktop,
                    "restart": restart,
                    "from_app": from_app,
                    "daemon": daemon,
                },
            )
        )
        self.agreed = agreed
        return UpdateResult(
            before="0.2.0",
            after="0.4.0",
            latest="0.4.0",
            pinned_to=None,
            updated=True,
            message="Updated hz 0.2.0 → 0.4.0",
            next=[],
            plugins=[PluginUpdate(distribution="heinzel-acme", status="upgraded", before="1.0.0", after="1.2.0")],
        )


KERNEL = SimpleNamespace(  # provides no Prompter: an update that asked anything would fail on it
    provides=lambda _type: False,
    settings=SimpleNamespace(
        auto_update=False, auto_update_min_age_hours=6, auto_update_plugin_min_age_hours=24, update_channel="stable"
    ),
)
DEFAULTS = {
    "source": None,
    "move_pins": True,
    "planned": True,
    "desktop": True,
    "restart": True,
    "from_app": False,
    "daemon": True,
}


def run(service: Service, **kwargs) -> UpdateResult:
    return system.update(service, KERNEL, **kwargs)  # type: ignore[arg-type]


def names(service: Service) -> list[str]:
    return [name for name, _ in service.calls]


def test_the_update_takes_no_prompter_and_never_asks_on_any_path():
    assert "prompter" not in inspect.signature(system.update).parameters
    for kwargs in ({}, {"yes": True}, {"keep_pins": True}, {"source": "git+https://example.test/x@v1"}):
        service = Service()
        run(service, **kwargs)  # KERNEL provides no Prompter, so a question would raise
        assert names(service)[-1] == "update"


def test_by_default_everything_updates_the_app_is_restarted_and_pins_move():
    service = Service()
    result = run(service)
    assert names(service) == ["plan", "update"]
    assert service.calls[1][1] == DEFAULTS
    assert service.agreed is not None
    assert result.plan is not None
    assert service.agreed.token == result.plan.token


def test_the_flags_that_leave_things_alone():
    for kwargs, changed in (
        ({"desktop_app": False}, {"desktop": False}),
        ({"desktop": False}, {"desktop": False}),  # the earlier `--no-desktop`, hidden
        ({"desktop": True}, {}),  # the earlier `--desktop` is the default now
        ({"desktop_app_restart": False}, {"restart": False}),
        ({"daemon": False}, {"daemon": False}),
        ({"keep_pins": True}, {"move_pins": False}),
    ):
        service = Service()
        run(service, **kwargs)
        assert service.calls[1][1] == DEFAULTS | changed, kwargs


def test_yes_is_a_hidden_no_op():
    plain, agreed = Service(), Service()
    run(plain)
    run(agreed, yes=True)
    assert plain.calls == agreed.calls
    extra = inspect.signature(system.update).parameters["yes"].annotation.__metadata__[0].json_schema_extra
    assert extra == {"hidden": True}


def test_the_service_of_the_desktop_app_never_quits_the_app(monkeypatch):
    monkeypatch.setenv("HZ_CALLER", "desktop-app")
    service = Service()
    run(service)
    assert service.calls[1][1] == DEFAULTS | {"from_app": True}
    monkeypatch.setenv("HZ_CALLER", "something-else")
    other = Service()
    run(other)
    assert other.calls[1][1]["from_app"] is False


def test_a_source_is_never_planned_and_never_moves_a_pin():
    service = Service()
    run(service, source="git+https://example.test/x@v1")
    assert service.calls == [
        ("update", DEFAULTS | {"source": "git+https://example.test/x@v1", "move_pins": False, "planned": False})
    ]


def test_the_token_of_the_shown_plan_installs_exactly_that_plan():
    service = Service()
    run(service, plan="plan-1.2.0")
    assert names(service) == ["plan", "update"]
    assert service.agreed is not None
    assert service.agreed.plugins[0].moves_to == "heinzel-acme>=1.2.0"


def test_the_token_of_a_plan_that_changed_installs_nothing_and_answers_with_the_new_plan():
    service = Service(targets=("1.3.0",))  # the app showed 1.2.0; 1.3.0 was uploaded before the person ran it
    result = run(service, plan="plan-1.2.0")
    assert names(service) == ["plan"]
    assert (result.updated, result.previewed) == (False, True)
    assert result.message == "The plan changed since it was shown, so nothing was changed. This is the plan now."
    assert result.plan is not None
    assert result.plan.token == "plan-1.3.0"


def test_a_preview_only_shows_the_plan_and_names_the_command_without_yes():
    service = Service()
    result = run(service, preview=True)
    assert names(service) == ["plan"]
    assert (result.previewed, result.updated) == (True, False)
    assert result.plan is not None
    assert result.plan.token == "plan-1.2.0"
    text = render_update(result).plain
    assert text.splitlines()[0] == "hz 0.2.0 → 0.4.0"
    assert text.endswith("This was a preview; nothing was changed.\nTo update: hz system update")


# The checklist a person reads: the two transcripts of the design.

PLUGINS_QUIET = [
    PluginUpdate(distribution=f"heinzel-p{n}", status="unchanged", before="1.0.0", after="1.0.0") for n in range(17)
]


def result_of(**fields) -> UpdateResult:
    base = {
        "before": "0.9.51",
        "after": "0.9.51",
        "latest": "0.9.51",
        "pinned_to": None,
        "updated": False,
        "message": "hz 0.9.51 is the newest release.",
        "next": [],
        "plugins": PLUGINS_QUIET,
    }
    return UpdateResult(**(base | fields))


def test_transcript_a_nothing_new():
    result = result_of(
        heads=[
            HeadRefresh(head="daemon", status="verified", version="0.9.51", detail="Already runs it.", restarted=False),
            HeadRefresh(
                head="desktop", status="verified", version="0.9.51", before="0.9.51", was_running=True, detail="x"
            ),
        ]
    )
    assert render_update(result).plain.splitlines() == [
        " ✓ hz 0.9.51                  newest release",
        " ✓ 17 plugins                 all newest",
        " ✓ Desktop app 0.9.51         newest, running",
        " ✓ Daemon, web server         run 0.9.51",
        "Everything is up to date.",
    ]


def test_a_candidate_on_stable_is_not_called_the_newest_release():
    result = result_of(before="0.9.99rc18", after="0.9.99rc18", latest="0.9.98", plugins=[])
    assert render_update(result).plain.splitlines()[0].split(maxsplit=3)[1:] == [
        "hz",
        "0.9.99rc18",
        "stays, newer than 0.9.98",
    ]
    assert "newest release" in render_update(result_of(after="local build", latest="0.9.98")).plain


def test_transcript_b_updates():
    quiet = PLUGINS_QUIET[:15]
    result = result_of(
        after="0.9.52",
        updated=True,
        seconds=48.2,
        plugins=[PluginUpdate(distribution="heinzel-clock", status="upgraded", before="1.4.2", after="1.5.0"), *quiet],
        heads=[
            HeadRefresh(head="daemon", status="verified", version="0.9.52", detail="restarted", restarted=True),
            HeadRefresh(
                head="desktop",
                status="verified",
                version="0.9.52",
                before="0.9.51",
                was_running=True,
                reopened=True,
                detail="Updated by `hz app install`.",
            ),
        ],
    )
    assert render_update(result).plain.splitlines() == [
        " ✓ hz                         0.9.51 → 0.9.52",
        " ✓ heinzel-clock              1.4.2 → 1.5.0",
        " ✓ 15 plugins                 already newest",
        " ✓ Daemon, web server         restarted, run 0.9.52",
        " ✓ Desktop app                0.9.51 → 0.9.52, quit and reopened",
        "Updated to hz 0.9.52 in 48 s. What's new: hz system changelog --newer",
    ]


def test_the_checklist_never_lists_the_plugins_three_times_and_shows_no_plan_or_agreement():
    plan = UpdatePlan(current="0.9.51", latest="0.9.52", core="hz", plugins=[], token="t")
    text = render_update(result_of(plan=plan, updated=True, after="0.9.52")).plain
    assert "Plugins:" not in text
    assert "if you agree" not in text
    assert text.count("heinzel-p0") == 0


def test_a_warning_row_carries_the_command_that_finishes_the_job():
    result = result_of(
        heads=[
            HeadRefresh(head="daemon", status="pending", detail="still runs hz 0.9.50: `hz system daemon restart`."),
            HeadRefresh(
                head="desktop", status="pending", before="0.9.51", detail="installs when you quit it.", was_running=True
            ),
        ]
    )
    lines = render_update(result).plain.splitlines()
    assert lines[2].startswith(" ! Desktop app 0.9.51")
    assert lines[2].endswith("installs when you quit it")
    assert lines[3].startswith(" ! Daemon, web server")
    assert lines[3].endswith("still runs hz 0.9.50: `hz system daemon restart`")
    assert lines[-1].startswith("Finished with warnings")


def test_a_held_back_plugin_has_its_own_row_and_a_warning():
    held = PluginUpdate(distribution="heinzel-old", status="failed", before="0.1.0", after="0.1.0")
    text = render_update(result_of(plugins=[held, *PLUGINS_QUIET[:2]])).plain.splitlines()
    assert text[1].startswith(" ! heinzel-old")
    assert "held back at 0.1.0" in text[1]
    assert text[2].startswith(" ✓ 2 plugins")
    assert text[2].endswith("already newest")


def test_one_quiet_plugin_is_singular_and_a_pinned_one_keeps_its_own_row():
    pinned = PluginUpdate(
        distribution="heinzel-pin", status="unchanged", before="1.0.0", after="1.0.0", pinned="==1.0.0"
    )
    lines = render_update(result_of(plugins=[pinned, PLUGINS_QUIET[0]])).plain.splitlines()
    assert lines[1].startswith(" ✓ heinzel-pin")
    assert "kept at 1.0.0 (pinned to ==1.0.0" in lines[1]
    assert lines[2].startswith(" ✓ 1 plugin ")


# An update never lowers a version, the agreement belongs to one call, and a plan always answers.

UPLOADED = {"upload_time_iso_8601": "2026-10-01T08:00:00.000000Z", "yanked": False}
YANKED = UPLOADED | {"yanked": True}


@pytest.mark.parametrize(
    ("installed", "releases"),
    [
        ("1.3.0rc1", {"1.2.0": [UPLOADED], "1.3.0rc1": [UPLOADED]}),  # pinned to a pre-release on purpose
        ("1.3.0", {"1.2.0": [UPLOADED], "1.3.0": [YANKED]}),  # the installed release was yanked
    ],
)
def test_an_exact_pin_newer_than_the_newest_stable_release_is_never_moved_back(tmp_path, installed, releases):
    uv = FakeUv("0.2.0")
    uv.plugins, uv.available = {"heinzel-acme": installed}, {"heinzel-acme": "1.2.0"}  # a bare name would give 1.2.0
    target = tool(tmp_path, f'{{ name = "heinzel-acme", specifier = "=={installed}" }}', uv)
    asked = PyPIPluginReleases(target, lambda url, timeout: {"releases": releases})
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=asked.pinned)
    [plan] = service.plan(current="0.2.0").plugins
    assert (plan.action, plan.target, plan.moves_to) == ("kept", None, None)
    assert plan.detail == (
        f"Pinned to =={installed}, newer than its newest stable release 1.2.0; an update never moves back, so it stays."
    )
    result = agree(service)
    assert uv.commands[-1][-1] == f"heinzel-acme=={installed}"
    assert (result.plugins[0].before, result.plugins[0].after) == (installed, installed)


def test_a_commit_pin_newer_than_its_newest_release_tag_is_kept_and_the_plan_says_so(tmp_path):
    [plugin] = planned(tmp_path, AT_COMMIT, PinnedPlugins(ahead={"heinzel-acme": "0.9.0"})).plugins
    assert (plugin.action, plugin.moves_to) == ("kept", None)
    assert "newer than its newest stable release 0.9.0; an update never moves back" in plugin.detail


def test_a_release_tag_that_names_no_commit_moves_nothing(tmp_path):
    [plugin] = planned(tmp_path, AT_COMMIT, newer(commit=None)(5.0)).plugins
    assert (plugin.action, plugin.target, plugin.moves_to) == ("kept", None, None)
    assert plugin.detail == "Pinned to aaaaaaaaaaaa; its release tag names no commit, so it stays."


def test_the_plans_token_changes_exactly_when_what_it_would_install_changes(tmp_path):
    first = planned(tmp_path / "a", AT_VERSION, newer("1.2.0", None)(5.0))
    same = planned(tmp_path / "b", AT_VERSION, newer("1.2.0", None)(5.0))
    later = planned(tmp_path / "c", AT_VERSION, newer("1.3.0", None)(5.0))
    assert len(first.token) == 32
    assert first.token == same.token
    assert first.token != later.token


def receipt_constraints(target) -> list[object]:
    import tomllib

    return tomllib.loads((target.prefix / "uv-receipt.toml").read_text(encoding="utf-8"))["tool"].get("constraints", [])


def test_a_release_published_after_the_plan_is_never_installed_the_planned_one_is(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None))
    plan = service.plan(current="0.2.0")
    uv.available = {"heinzel-acme": "1.3.0"}  # published between the person's yes and the install
    result = service.update(current="0.2.0", agreed=plan)
    assert uv.commands[-1][-1] == "heinzel-acme>=1.2.0"  # the receipt keeps its floor, so the pin follows releases
    assert "heinzel-acme==1.2.0" in uv.constraint_contents[-1].splitlines()
    assert (result.plugins[0].status, result.plugins[0].after) == ("upgraded", "1.2.0")
    assert receipt_constraints(target) == []  # the exact guard is gone again: nothing in the receipt is frozen


def test_the_core_of_an_index_installation_is_held_to_the_planned_release(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, "", uv)
    releases = FakeReleases("0.4.0")
    service = UpdateService(target, releases)
    plan = service.plan(current="0.2.0")
    releases.highest = "0.5.0"
    result = service.update(current="0.2.0", agreed=plan)
    lines = uv.constraint_contents[-1].splitlines()
    assert "heinzel==0.4.0" in lines
    assert not [line for line in lines if line.startswith("heinzel>=")]  # the exact guard replaces the floor
    assert (result.after, result.latest) == ("0.4.0", "0.4.0")
    assert receipt_constraints(target) == []


class IgnoringUv(FakeUv):
    """A resolver that ignores the exact guard and changes the tool folder while it installs."""

    def __call__(self, command, environment=None):
        if command[1:3] == ["tool", "install"]:
            (self.prefix / "marker").write_text("after", encoding="utf-8")
        return super().__call__(command, environment)


def test_a_version_other_than_the_plans_is_put_back_and_says_to_look_again(tmp_path):
    uv = IgnoringUv("0.2.0")
    uv.obeys_exact = False
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    state = FileInstallationState(tmp_path / "state")
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None), state=state)
    plan = service.plan(current="0.2.0")
    uv.available = {"heinzel-acme": "1.3.0"}
    receipt = (target.prefix / "uv-receipt.toml").read_bytes()
    marker = target.prefix / "marker"
    marker.write_text("before", encoding="utf-8")
    with pytest.raises(HeinzelError, match="A newer release appeared; look at the plan again"):
        service.update(current="0.2.0", agreed=plan)
    assert marker.read_text(encoding="utf-8") == "before"  # the tool folder is as it was
    assert (target.prefix / "uv-receipt.toml").read_bytes() == receipt
    assert not list((tmp_path / "state").glob("before-update*"))


def test_the_agreement_belongs_to_one_call_and_is_gone_afterwards(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None))
    agree(service)
    assert uv.commands[-1][-1] == "heinzel-acme>=1.2.0"
    assert _update_rules.AGREED.get().moves == {}
    [pin] = target.plugin_pins()
    assert service._spec(pin, "new", "heinzel", None) == "heinzel-acme==1.0.0"  # nobody agreed: the pin as it is


def test_a_second_update_while_one_installs_is_refused_and_cannot_touch_its_agreement(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeReleases("0.4.0"), pinned=newer(commit=None))
    plan = service.plan(current="0.2.0")
    installing, proceed = threading.Event(), threading.Event()
    seen: dict[str, object] = {}

    def slow(command, environment=None):
        installing.set()
        assert proceed.wait(scaled(10))
        return uv(command, environment)

    target._runner = slow
    first = threading.Thread(target=lambda: seen.update(result=service.update(current="0.2.0", agreed=plan)))
    first.start()
    try:
        assert installing.wait(scaled(10))
        # Another request, in its own thread, sees no agreement and may not start a second update.
        assert _update_rules.AGREED.get().moves == {}
        with pytest.raises(HeinzelError, match="An update is already running here"):
            service.update(current="0.2.0")
    finally:
        proceed.set()
        first.join(scaled(10))
    assert uv.commands[-1][-1] == "heinzel-acme>=1.2.0"  # the first update installed what it agreed to
    assert seen["result"].plugins[0].after == "1.2.0"  # type: ignore[attr-defined]
    assert service._updating.acquire(blocking=False)  # and the lock is free again
    service._updating.release()


class _Told(Progress):
    """A progress that keeps the tasks it was told about."""

    def __init__(self) -> None:
        self.tasks: list[str] = []
        self.started = threading.Event()

    @contextmanager
    def task(self, description, total=None):
        self.tasks.append(description)
        self.started.set()
        yield lambda _amount: None


def test_an_update_that_gets_the_lock_at_once_says_nothing_about_waiting(tmp_path):
    uv = FakeUv("0.2.0")
    told = _Told()
    service = UpdateService(
        tool(tmp_path, AT_VERSION, uv),
        FakeReleases("0.4.0"),
        progress=told,
        state=FileInstallationState(tmp_path / "s"),
    )
    service.update(current="0.2.0")
    assert not any(task.startswith("Waiting for ") for task in told.tasks)


def test_an_automatic_update_waits_for_a_cli_update_on_the_same_state_folder(tmp_path):
    service = UpdateService(tool(tmp_path, AT_VERSION, FakeUv("0.2.0")), FakeReleases("0.4.0"))
    service._state = FileInstallationState(tmp_path / "s")
    ran = threading.Event()
    nothing = SimpleNamespace(updated=False)
    service._apply_announced = lambda *_a, **_k: ran.set() or nothing  # the apply itself is tested elsewhere
    with FileInstallationState(tmp_path / "s").lock("update"):  # `hz system update` runs in another process
        worker = threading.Thread(target=lambda: service.apply_announced(object(), trial=lambda _v: True))
        worker.start()
        assert not ran.wait(scaled(0.3))
    assert ran.wait(scaled(10))
    worker.join(scaled(10))


@pytest.mark.parametrize("error", [LookupError("no such release"), KeyError("tag_name"), TypeError("not a list")])
def test_a_plan_answers_in_plain_words_whatever_the_release_sources_raise(tmp_path, error):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)

    def broken(timeout):
        raise error

    plan = UpdateService(target, FakeReleases(error), pinned=broken, newer=broken).plan(current="0.2.0")
    assert plan.core == "hz 0.2.0: the newest release couldn't be asked; the update asks again."
    assert (plan.plugins[0].action, plan.plugins[0].moves_to) == ("kept", None)
    assert "its releases couldn't be asked" in plan.plugins[0].detail


# The remaining words of the plan, and the operations beside the update.


def test_without_a_release_source_for_pins_an_agreed_update_moves_nothing(tmp_path):
    uv = FakeUv("0.2.0")
    target = tool(tmp_path, AT_VERSION, uv)
    result = agree(UpdateService(target, FakeReleases("0.4.0")))
    assert uv.commands[-1][-1] == "heinzel-acme==1.0.0"
    assert result.plugins[0].pinned == "==1.0.0"


def test_the_plan_says_when_hz_is_the_newest_release_or_follows_a_channel(tmp_path):
    uv = FakeUv("0.4.0")
    target = tool(tmp_path, AT_VERSION, uv)
    service = UpdateService(target, FakeChannels(dev="0.4.0"))
    assert service.plan(current="0.4.0").core == "hz 0.4.0 stays: it is the newest release on stable."
    assert service.plan(current="0.4.0", channel="dev").core == "hz 0.4.0 stays: it is the newest release on Dev."
    main = service.plan(current="0.4.0", channel="main")
    assert (main.core, main.target) == ("hz 0.4.0 moves to the newest commit of main.", None)


@pytest.mark.parametrize(
    ("current", "channel", "target", "says"),
    [
        ("0.9.98", "dev", "0.9.99rc18", "0.9.99rc18"),
        ("0.9.99rc18", "dev", None, "hz 0.9.99rc18 stays: it is the newest release on Dev."),
        ("0.9.99rc19", "dev", None, "hz 0.9.99rc19 stays: it is newer than the newest release on Dev, 0.9.99rc18."),
        ("0.9.97", "stable", "0.9.98", "0.9.98"),
        ("0.9.98", "stable", None, "hz 0.9.98 stays: it is the newest release on stable."),
        (
            "0.9.99rc18",
            "stable",
            None,
            "You stay on hz 0.9.99rc18 until Stable is newer; it has 0.9.98 now. Nothing is downgraded.",
        ),
    ],
)
def test_the_plan_and_the_channel_say_the_same_about_the_newest_release(tmp_path, current, channel, target, says):
    releases = FakeChannels(highest="0.9.98", dev="0.9.99rc18")
    service = UpdateService(tool(tmp_path, AT_VERSION, FakeUv(current)), releases)
    plan = service.plan(current=current, channel=channel)
    summary = service.channel_summary(channel, current)
    if target is None:
        assert plan.core == says
        assert summary == f"You are on {'Dev' if channel == 'dev' else channel}. {says}"
    else:
        assert plan.core == f"hz {current} → {says}"
        assert f"The next update moves hz {current} to {'Dev' if channel == 'dev' else channel} {says}" in summary
    assert plan.target == target


def test_the_channel_says_what_the_plan_just_learned_although_its_own_answer_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(_update_channels, "_today", {})
    releases = FakeChannels(highest="0.9.98", dev="0.9.99rc17")
    releases.repository = "owner/name"
    service = UpdateService(tool(tmp_path, AT_VERSION, FakeUv("0.9.98")), releases)
    assert service.dev_today() == ("0.9.99rc17", True)
    releases.dev = "0.9.99rc18"
    assert service.plan(current="0.9.98", channel="dev").target == "0.9.99rc18"
    assert "Dev 0.9.99rc18" in service.channel_summary("dev", "0.9.98")


def test_dev_preview_follows_the_release_wheel_and_changes_token_for_a_new_candidate(tmp_path):
    releases = FakeChannels(highest="0.9.98", dev="0.9.99rc9")
    service = UpdateService(tool(tmp_path, AT_VERSION, FakeUv("0.9.99rc8")), releases)
    plan = service.plan(current="0.9.99rc8", channel="dev")
    assert plan.latest == "0.9.99rc9"
    assert plan.core == "hz 0.9.99rc8 → 0.9.99rc9"
    assert releases.dev_asked == 1
    assert not releases.asked
    releases.dev = "0.9.99rc10"
    assert service.plan(current="0.9.99rc8", channel="dev").token != plan.token
    assert service.plan(current="0.9.99rc8", channel="stable").latest == "0.9.98"
    assert releases.dev_asked == 2


def test_dev_preview_does_not_claim_to_be_current_when_the_release_lookup_fails(tmp_path):
    class Offline(FakeChannels):
        def dev_release(self, timeout):
            msg = "offline"
            raise HeinzelError(msg)

    service = UpdateService(tool(tmp_path, AT_VERSION, FakeUv("0.4.0")), Offline())
    plan = service.plan(current="0.4.0", channel="dev")
    assert plan.latest is None
    assert "couldn't be asked" in plan.core


def test_the_plan_tells_current_pins_followers_and_branches_apart(tmp_path):
    [exact] = planned(tmp_path / "exact", AT_VERSION, PinnedPlugins(current=["heinzel-acme"])).plugins
    assert (exact.action, exact.detail) == ("current", "It follows the package index from now on.")
    [commit] = planned(tmp_path / "commit", AT_COMMIT, PinnedPlugins(current=["heinzel-acme"])).plugins
    assert (commit.action, commit.detail) == ("current", "")
    following = '{ name = "heinzel-acme", specifier = ">=1" }'
    [follower] = planned(tmp_path / "follower", following, PinnedPlugins()).plugins
    assert (follower.action, follower.target, follower.detail) == ("current", None, "")
    branch = f'{{ name = "heinzel-acme", git = "{PLUGINS}?rev=main" }}'
    [moving] = planned(tmp_path / "branch", branch, PinnedPlugins()).plugins
    assert (moving.action, moving.detail) == ("refresh", "Follows its branch; the update asks for its newest commit.")


def test_the_plan_renders_through_the_module_and_marks_what_is_asked_again():
    plan = UpdatePlan(
        current="0.2.0",
        latest=None,
        core="hz 0.2.0.",
        plugins=[PluginPlan(distribution="heinzel-a", installed="1.0.0", action="refresh", detail="Follows main.")],
    )
    assert system.render_plan(plan).plain == "hz 0.2.0.\nPlugins:\n  heinzel-a: asked again (1.0.0). Follows main."


def test_a_preview_from_a_source_says_it_installs_exactly_that():
    service = Service()
    result = run(service, preview=True, source="git+https://example.test/x@v1")
    assert service.calls == []
    assert result.plan is None
    assert result.message == "This was a preview; nothing was changed. `--source` installs exactly what it names."
    assert result.next == ["hz system update --source git+https://example.test/x@v1"]
    assert render_update(result).plain.splitlines()[0] == result.message


class Channels:
    """The channel words of the update service, and the configuration a switch writes."""

    def __init__(self) -> None:
        self.saved: list[tuple[str, str]] = []

    def channel_summary(self, selected: str) -> str:
        return f"Following {selected}."

    def channel_statement(self, selected: str, to: str) -> str:
        return f"From {selected} to {to}."

    def nothing_on_beta(self) -> bool:
        return False

    def dev_today(self) -> tuple[str | None, bool]:
        return "0.9.98rc1", True

    def channel_today(self, channel: str) -> tuple[str | None, bool]:
        assert channel == "beta"
        return "0.9.97", False

    def waits(self, channel: str) -> bool:
        return channel == "beta"

    def left_out(self, channel: str) -> str | None:
        return f"0.9.98rc2 is left out on {channel}."

    def is_candidate(self, version: str) -> bool:
        return version.endswith("rc1")

    def set(self, key: str, value: str) -> None:
        self.saved.append((key, value))


def test_the_channel_is_shown_described_and_switched_only_with_yes():
    channels = Channels()
    shown = system.channel(channels, channels, KERNEL)  # type: ignore[arg-type]
    assert (shown.channel, shown.changed, shown.statement) == ("stable", False, "Following stable.")
    assert (shown.dev, shown.dev_candidate) == ("0.9.98rc1", True)  # what Dev takes today, shown before a switch
    assert shown.installed == system.__version__
    described = system.channel(channels, channels, KERNEL, "dev")  # type: ignore[arg-type]
    assert (described.changed, described.statement, channels.saved) == (False, "From stable to dev.", [])
    switched = system.channel(channels, channels, KERNEL, "dev", yes=True)  # type: ignore[arg-type]
    assert (switched.channel, switched.changed, channels.saved) == ("dev", True, [("hz.update_channel", "dev")])
    assert system.render_channel(switched).plain == "From stable to dev.\nSwitched to Dev."
    assert system.render_channel(described).plain == "From stable to dev."
    assert (shown.beta, shown.installed_ahead) == ("0.9.97", False)
    left = [f"0.9.98rc2 is left out on {followed}." for followed in ("stable", "dev")]
    assert [shown.left_out, switched.left_out] == left  # of the channel followed
    dev = system.channel(channels, channels, KERNEL, "dev", yes=True)  # type: ignore[arg-type]
    assert (dev.channel, channels.saved[-1]) == ("dev", ("hz.update_channel", "dev"))  # the word old versions know
    beta = system.channel(channels, channels, KERNEL, "beta", yes=True)  # type: ignore[arg-type]
    assert (beta.channel, beta.installed_ahead, channels.saved[-1]) == ("beta", True, ("hz.update_channel", "beta"))


def test_nothing_is_recovered_where_no_automatic_update_stopped_half_way(tmp_path):
    state = tmp_path / "state"
    kernel = SimpleNamespace(settings=SimpleNamespace(state_dir=state))
    installed = tool(tmp_path / "installed", AT_COMMIT, FakeUv("0.2.0"))
    uninstalled = Installation(Progress(), prefix=tmp_path / "uninstalled", uv="unused")
    for target in (installed, uninstalled):
        service = UpdateService(target, FakeReleases("0.4.0"), state=FileInstallationState(state))
        assert system.recover_announced(service, kernel) is False  # type: ignore[arg-type]
    assert not state.exists()


# Which desktop app is there: a genuine copy hz did not record is brought along; a native one updates itself.


def found_app(variant, version="0.1.0"):
    bundle_id = {"native": "team.heinzel.apple", "electron": "org.heinzelmaennchen.desktop"}.get(variant, "com.x")
    return DesktopApp(path="/Applications/Heinzelmaennchen.app", variant=variant, bundle_id=bundle_id, version=version)


def with_found(tmp_path, home, app, found, *, running=False):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    return UpdateService(
        target, FakeReleases("0.4.0"), home=home, desktop=app, running=lambda: running, found=lambda: found
    )


def test_an_electron_app_hz_did_not_record_is_brought_along_and_reopened(tmp_path, monkeypatch):
    monkeypatch.setattr(_update_heads.platform, "system", lambda: "Darwin")
    home = tmp_path / "home"
    home.mkdir()  # no install record at all: installed from a download or by an older hz
    app = App()
    service = with_found(tmp_path, home, app, found_app("electron"), running=True)
    result = service.update(current="0.2.0", desktop=True, restart=True)
    assert app.calls == [True]  # `hz app install --restart`: it replaces the genuine copy, quits and reopens it
    [head] = result.heads
    assert (head.status, head.before, head.version, head.variant, head.reopened) == (
        "verified",
        "0.1.0",
        "0.4.0",
        "native",  # what is there now
        True,
    )


def test_an_app_whose_record_does_not_match_is_updated_and_the_row_names_the_new_app(tmp_path, desktop_home):
    (desktop_home / _update_rules.DESKTOP_RECEIPT).write_text('{"release": "0.3.0"}', encoding="utf-8")
    app = App()
    service = with_found(tmp_path, desktop_home, app, found_app("electron", "0.3.5"), running=True)
    result = service.update(current="0.2.0", desktop=True, restart=True)
    assert app.calls == [True]
    lines = render_update(result).plain.splitlines()
    row = next(line for line in lines if "Native app" in line)
    assert row.endswith("0.3.0 → 0.4.0, quit and reopened")


def test_a_native_app_hz_did_not_record_updates_itself_and_is_never_replaced(tmp_path, desktop_home):
    app = App()  # the record names an Electron install; the native app took its place
    service = with_found(tmp_path, desktop_home, app, found_app("native", "0.3.0"), running=True)
    result = service.update(current="0.2.0", desktop=True, restart=True)
    assert app.calls == []
    [head] = result.heads
    assert (head.status, head.variant) == ("pending", "native")
    assert head.detail == "it updates itself; hz app install leaves it."
    assert render_update(result).plain.splitlines()[-2].startswith(" ! Native app 0.3.0")


def test_a_native_app_hz_installed_is_updated_by_hz_app_install(tmp_path, desktop_home):
    (desktop_home / _update_rules.DESKTOP_RECEIPT).write_text(
        '{"release": "0.3.0", "flavor": "swift"}', encoding="utf-8"
    )
    app = App()
    service = with_found(tmp_path, desktop_home, app, found_app("native", "0.3.0"))
    result = service.update(current="0.2.0", desktop=True)
    assert app.calls == [False]
    assert (result.heads[0].variant, result.heads[0].status) == ("native", "verified")
    assert service.plan(current="0.2.0").desktop_variant == "native"


def test_the_summary_names_both_marks_a_row_can_carry():
    result = result_of(
        heads=[HeadRefresh(head="desktop", status="failed", detail="`hz app install` didn't update it.")]
    )
    lines = render_update(result).plain.splitlines()
    assert lines[-2].startswith(" ✗ Desktop app")
    assert lines[-1] == "Finished with warnings: the lines marked ! or ✗ say what finishes the job."
