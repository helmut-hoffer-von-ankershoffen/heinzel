"""What the updater says of each plugin's releases, and a look asked for now: it moves the time, never the rules."""

from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.kernel import PluginRelease, PluginReleases
from heinzel.modules.system.updater._schedule_plan import PluginHold, failed
from heinzel.spec._updater_looks import ASK, READ, UNKNOWN, PluginLooks, PluginOffer, UpdaterLooks
from tests._local_time import local
from tests.unit.heads.web_auto_update_test import START, Plugins, advance, updater

pytestmark = pytest.mark.unit
NAME = "heinzel-example"


def looks(made):
    return UpdaterLooks(made.plugin_looks)


def test_before_the_first_look_only_its_time_is_known(make_kernel, tmp_path):
    made, _, _, _ = updater(make_kernel, tmp_path)
    assert looks(made).read() == PluginLooks(next_look=made._next_check)


def test_a_look_names_the_version_offered_when_it_was_and_when_the_next_is(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    made.check(clock.now)
    found = looks(made).read()
    assert found.plugins == {NAME: PluginOffer(offered="2.0.0")}
    assert (found.last_look, found.next_look, found.look_error) == (START, made._next_check, None)


def test_a_release_too_new_is_offered_with_why_it_waits(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(uploaded=START - timedelta(hours=1)))
    made.check(clock.now)
    offer = looks(made).read().plugins[NAME]
    assert offer.offered == "2.0.0"
    assert offer.waits == f"It is under 24 hours old; it installs itself from {local('2026-11-03 08:00')}."


def test_of_two_that_wait_the_newest_is_offered(make_kernel, tmp_path):
    made, _, _, _ = updater(make_kernel, tmp_path)
    made.plan.held_plugins = [
        f"{NAME} 1.9.0 waits: it is under 24 hours old.",
        f"{NAME} 1.10.0 waits: it needs hz 9.",
        f"{NAME} waits: its repository couldn't be reached just now.",
        "not a line about a plugin",
    ]
    assert looks(made).read().plugins == {NAME: PluginOffer(offered="1.10.0", waits="It needs hz 9.")}


def test_a_plugin_whose_repository_cannot_be_read_says_so_without_an_offer(make_kernel, tmp_path):
    made, _, _, _ = updater(make_kernel, tmp_path)
    made.plan.held_plugins = [f"{NAME} waits: its repository couldn't be reached just now."]
    assert looks(made).read().plugins == {
        NAME: PluginOffer(waits="Its repository couldn't be reached just now."),
    }


def test_a_plugin_the_updater_leaves_alone_says_why(make_kernel, tmp_path):
    made, _, _, _ = updater(make_kernel, tmp_path)
    made.holds = lambda: [
        PluginHold(name="heinzel-a", why="source", how="folder"),
        PluginHold(name="heinzel-b", why="pinned", version="1.0.0"),
        PluginHold(name="heinzel-c", why="kept"),
    ]
    found = {name: offer.waits for name, offer in looks(made).read().plugins.items()}
    assert found == {
        "heinzel-a": "It is installed from a folder, so hz does not look for it: only you update it.",
        "heinzel-b": "It is pinned to 1.0.0: only you move it.",
        "heinzel-c": "You keep it as installed; `hz system keep heinzel-c --undo` lets it update again.",
    }


def test_after_a_failed_update_the_offer_says_why_and_when_it_is_tried_again(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    made.check(clock.now)
    failed(made.plan, "It broke.", clock.now, reason="no room")
    assert looks(made).read().plugins[NAME].waits == (
        f"The last automatic update failed: no room. hz tries again at {local('2026-11-02 15:00')}."
    )
    made.plan.blocked = "heinzel-example can't be read: keep it or remove it."
    assert looks(made).read().plugins[NAME].waits == made.plan.blocked


def test_the_error_of_the_last_look_stays_until_a_look_goes_well(make_kernel, tmp_path):
    made, clock, _, kernel = updater(make_kernel, tmp_path)

    class Away(PluginReleases):
        def newer_releases(self, timeout):
            msg = "GitHub did not answer"
            raise HeinzelError(msg)

        def release(self, name, version, timeout):
            return PluginRelease(version, START)

    kernel.bind(PluginReleases, Away())
    made.check(clock.now)
    assert looks(made).read().look_error == "GitHub did not answer"
    kernel.bind(PluginReleases, Plugins())
    made.check(clock.now)
    assert looks(made).read().look_error is None


def test_a_look_asked_for_is_the_updaters_own_next_look_and_keeps_every_rule(make_kernel, tmp_path):
    """Asking installs nothing by itself: a plugin release that is too new is found and still waits."""
    made, clock, _, kernel = updater(make_kernel, tmp_path)
    kernel.bind(PluginReleases, Plugins(uploaded=START - timedelta(hours=1)))
    before = looks(made).read()
    assert before.next_look is not None
    assert before.next_look > clock.now
    asked = looks(made).look()
    assert asked.asked
    assert asked.next_look == clock.now
    assert made.plan.held_plugins == []  # nothing was looked up in the caller's thread
    advance(made, clock, 1)
    found = looks(made).read()
    assert found.last_look == clock.now
    assert found.plugins[NAME].offered == "2.0.0"
    assert "24 hours" in found.plugins[NAME].waits
    assert made.plan.plugins == {}
    advance(made, clock, 60)
    assert [news["plugins"] for news in made.applied] == [{}]  # only the hz release that was old enough


def test_asked_again_within_a_minute_nothing_is_looked_up_twice(make_kernel, tmp_path):
    made, clock, _, _ = updater(make_kernel, tmp_path)
    made.check(clock.now)
    clock.now += timedelta(seconds=59)
    due = made._next_check
    again = looks(made).look()
    assert not again.asked
    assert (again.last_look, made._next_check) == (START, due)
    clock.now += timedelta(seconds=1)
    assert looks(made).look().asked


def test_where_the_updater_does_not_run_a_look_is_refused_with_the_reason(make_kernel, tmp_path):
    made, _, _, _ = updater(make_kernel, tmp_path, on=False)
    due = made._next_check
    with pytest.raises(HeinzelError, match=r"does not look.*Automatic updates are off"):
        looks(made).look()
    assert made._next_check == due
    assert "Automatic updates are off" in (looks(made).read().no_look or "")


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {"next_look": "2026-11-11T12:00:00"},
        {"next_look": "9999-12-31T23:59:59-05:00"},
        {"look_error": "two\nlines"},
        {"look_error": "x" * 2000},
        {"plugins": {NAME: {"offered": "\x1b[2J"}}},
        {"plugins": "none"},
    ],
)
def test_an_answer_that_is_missing_or_odd_is_never_trusted(answer):
    asked = []

    def send(command):
        asked.append(command)
        return answer

    service = UpdaterLooks(send)
    assert service.read() == PluginLooks(no_look=UNKNOWN)
    with pytest.raises(HeinzelError, match="did not answer"):
        service.look()
    assert asked == [READ, ASK]


def test_an_answer_too_large_for_the_socket_leaves_out_why_releases_wait():
    many = {f"heinzel-{n}": PluginOffer(offered="1.0.0", waits="w" * 200) for n in range(100)}
    said = PluginLooks(plugins=many | {"heinzel-last": PluginOffer(waits="only words")}).answer()
    assert said["plugins"] == {f"heinzel-{n}": {"offered": "1.0.0"} for n in range(100)}
