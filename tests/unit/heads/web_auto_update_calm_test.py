"""Stable stays calm: automatic updates restart hz at most every 12 hours, hz and plugins together (`_schedule_calm`).

The real scheduler, the real choice among releases and a restart of the server after each update; only PyPI, uv and the
clock are stand-ins. The release times are those of a real plugin with eight releases in 25 hours.
"""

from datetime import UTC, datetime, timedelta
from itertools import pairwise

import pytest

from heinzel import HeinzelError
from heinzel.kernel import CorePin, Installation, PluginRelease, PluginReleases, ReleaseFacts, ReleaseSource
from heinzel.modules.system._models import AnnouncedUpdate
from heinzel.modules.system._trial_start import TrialStart
from heinzel.modules.system.updater import _schedule_early, _schedule_slow
from heinzel.modules.system.updater._schedule_calm import calm_hold, settle_calm
from heinzel.modules.system.updater._schedule_clock import times_ahead
from heinzel.modules.system.updater._schedule_plan import Plan, refuse, settle
from heinzel.modules.system.updater._trial import put_back_message
from heinzel.modules.system.updater._trial_check import update_trial_checks
from tests._local_time import local
from tests.unit.heads.web_auto_update_test import Result, updater
from tests.unit.runtime.updater.oldest_enough_test import NAME, TIMES, UPLOADED, World

# Each check saves the plan, as an installed hz does: hundreds of writes that would each wait for the disk.
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
MORNING = datetime(2026, 12, 22, 9, tzinfo=UTC)
HOUR = timedelta(hours=1)
HZ = {
    "0.9.83": "2026-12-11T13:17:34",
    "0.9.84": "2026-12-12T14:36:56",
    "0.9.85": "2026-12-12T18:44:44",
    "0.9.86": "2026-12-13T02:38:55",
    "0.9.87": "2026-12-13T04:52:28",
    "0.9.88": "2026-12-13T08:39:24",
    "0.9.89": "2026-12-13T13:09:41",
    "0.9.90": "2026-12-14T02:29:20",
    "0.9.91": "2026-12-14T08:03:08",
    "0.9.92": "2026-12-14T13:06:47",
    "0.9.93": "2026-12-14T22:27:23",
    "0.9.94": "2026-12-15T05:23:54",
    "0.9.95": "2026-12-15T10:19:06",
    "0.9.96": "2026-12-15T13:24:21",
    "0.9.97": "2026-12-15T17:12:47",
    "0.9.98": "2026-12-16T07:17:28",
}
"""hz's own stable releases in those days, as PyPI has them."""
CORE_UPLOADED = {version: datetime.fromisoformat(f"{at}+00:00") for version, at in HZ.items()}


class Core(ReleaseSource):
    """hz's own releases with their upload times; the newest published one is Latest, and each is accepted."""

    def __init__(self, world, uploads):
        self.world, self.uploads = world, uploads

    def out(self):
        return [version for version, at in self.uploads.items() if at <= self.world.now]

    def latest_version(self, timeout):
        return self.out()[-1] if self.out() else "1.0.0"

    def accepted(self, version, timeout):
        return True

    def release_facts(self, version, timeout):
        return ReleaseFacts(version, self.uploads[version], "c" * 40)


class Tool(Installation):
    """The uv tool: hz from PyPI, and the plugin as `World` has it."""

    def __init__(self, world, prefix):
        self.world, self.prefix = world, prefix

    def core_pin(self):
        return CorePin("index", "heinzel")

    def plugin_pins(self):
        return self.world.receipt.pins

    def installed_versions(self, names):
        return self.world.receipt.installed_versions(names)


class Mac:
    """A computer with hz: `run` lets time pass; an update that works starts a new server on the saved plan."""

    def __init__(  # noqa: PLR0913 - one option per condition
        self, make_kernel, tmp_path, source="index", channel="stable", core=None, *, version="1.0.0", now=MORNING
    ):
        self.make_kernel, self.tmp_path, self.channel = make_kernel, tmp_path, channel
        self.world = World(source, core=None)
        self.world.now = now
        uploads = {"1.0.0": datetime(2026, 12, 1, tzinfo=UTC)} | (core or {}) if version == "1.0.0" else core
        self.core, self.version = Core(self.world, uploads), version
        self.restarts = []
        self.start()

    def start(self):
        made, clock, _, kernel = updater(self.make_kernel, self.tmp_path, channel=self.channel, pin="index")
        clock.now = self.world.now
        kernel.bind(Installation, Tool(self.world, self.tmp_path))
        kernel.bind(ReleaseSource, self.core)
        kernel.bind(PluginReleases, WithCore(self.world.releases, self.core))
        made._version, made._run_update, made._restart = self.version, self.update, self.restarted
        made._next_check = clock.now
        assert made.plan.restarting_to is None
        self.made, self.clock = made, clock

    def update(self, news):
        self.world.receipt.versions = {NAME: news["plugins"].get(NAME, self.installed)}
        self.version = news["core"] or self.version
        return Result(updated=True, after=self.version)

    def restarted(self):
        self.restarts.append((self.world.now, self.version, self.installed))

    @property
    def installed(self):
        return self.world.receipt.versions[NAME]

    def run(self, until, use=None):
        """Let time pass in steps of ten minutes; `use(now)` says whether someone uses hz then."""
        while self.world.now < until:
            for seconds in (0, 31):  # the second look ends a countdown
                self.clock.now = self.world.now + timedelta(seconds=seconds)
                self.world.publish()
                if use is not None and use(self.world.now):
                    self.made._activity.enter("POST /api/chat")
                    self.made._activity.leave("POST /api/chat")
                before = len(self.restarts)
                self.made.tick()
                if len(self.restarts) > before:
                    self.settle()
            self.world.now += timedelta(minutes=10)

    def settle(self):
        """The new process: the same state folder, the version that was installed."""
        with self.made._editing() as plan:
            _schedule_early.restarted(plan, self.version, self.made._kernel, self.clock.now)
            settle(plan, self.version, self.clock.now)  # as at every start; `updater` names another version there
        self.made.stop()
        self.start()

    def lines(self):
        return self.made.status().plugins_held


class WithCore(PluginReleases):
    """PyPI as both sides ask it: the plugin through `World`, hz's own releases through `Core`."""

    def __init__(self, plugins, core):
        self.plugins, self.core = plugins, core

    def announceable(self, timeout, old_enough):
        return self.plugins.announceable(timeout, old_enough)

    def tag_commit(self, name, version, timeout):
        return self.plugins.tag_commit(name, version, timeout)

    def release_requires(self, name, release, timeout):
        return self.plugins.release_requires(name, release, timeout)

    def release(self, name, version, timeout):
        return PluginRelease(version, self.core.uploads[version])

    def releases(self, name, timeout):
        return [PluginRelease(version, self.core.uploads[version]) for version in reversed(self.core.out())]


@pytest.mark.parametrize("source", ["index", "git"])
def test_eight_releases_in_a_day_are_at_most_two_restarts_and_end_on_the_newest(make_kernel, tmp_path, source):
    mac = Mac(make_kernel, tmp_path, source)
    mac.run(datetime(2026, 12, 24, 12, tzinfo=UTC))
    times = [at for at, _, _ in mac.restarts]
    assert all(later - earlier >= 12 * HOUR for earlier, later in pairwise(times))
    assert max(sum(start <= at < start + 24 * HOUR for at in times) for start in times) == 2
    order = [version for _, _, version in mac.restarts]
    assert order == ["0.3.63", "0.3.65", "0.3.69", "0.3.70"]
    for at, _, version in mac.restarts:  # each time the newest that was a day old at that moment
        old = [v for v in TIMES if UPLOADED[v] + 24 * HOUR <= at]
        assert version == old[-1]


@pytest.mark.parametrize("channel", ["dev", "beta"])
def test_dev_and_beta_do_not_wait(make_kernel, tmp_path, channel):
    mac = Mac(make_kernel, tmp_path, channel=channel)
    mac.core.dev_release = mac.core.beta_release = lambda _timeout: (_ for _ in ()).throw(OSError())
    mac.run(datetime(2026, 12, 24, tzinfo=UTC))
    assert [version for _, _, version in mac.restarts] == [v for v in TIMES if v != "0.3.62"]
    assert mac.lines() == []


def test_the_message_says_from_when_they_install(make_kernel, tmp_path):
    mac = Mac(make_kernel, tmp_path)
    mac.run(datetime(2026, 12, 22, 21, 30, tzinfo=UTC))
    [(first, _, version)] = mac.restarts
    assert (version, mac.made.plan.plugins) == ("0.3.63", {NAME: "0.3.65"})
    again = first + timedelta(seconds=31) + 12 * HOUR
    line = (
        f"Plugin updates install from {again.astimezone():%Y-%m-%d %H:%M %Z}: on Stable automatic updates "
        "restart hz at most every 12 hours. To update now, use Update in the footer."
    )
    status = mac.made.status()
    assert (status.phase, status.next_window_at, status.plugins_held[0]) == ("waiting", again, line)
    assert mac.made.check_schedule()["update_holds"][0] == line


def test_a_meeting_countdown_holds_an_update_after_the_pause_and_is_not_asked_about_during_it(make_kernel, tmp_path):
    mac, asked = Mac(make_kernel, tmp_path), []
    mac.run(datetime(2026, 12, 22, 21, 30, tzinfo=UTC))
    [(first, _, _)] = mac.restarts
    ends = first + 12 * HOUR

    def meeting(_wait):
        asked.append(mac.world.now)
        return mac.world.now < ends + HOUR

    mac.made.meeting = meeting
    mac.run(ends + 2 * HOUR)
    assert asked[0] >= ends  # reading the calendar for hours would tell nothing
    assert len(mac.restarts) == 2
    assert mac.restarts[1][0] >= ends + HOUR


def test_an_hz_that_a_person_installed_is_loaded_during_the_pause(make_kernel, tmp_path, monkeypatch):
    mac = Mac(make_kernel, tmp_path)
    mac.run(datetime(2026, 12, 22, 21, 30, tzinfo=UTC))
    monkeypatch.setattr(Tool, "installed_core_version", lambda _self: "1.0.1", raising=False)
    mac.version = "1.0.1"  # what the server is that starts next
    mac.run(datetime(2026, 12, 22, 22, 30, tzinfo=UTC))
    assert len(mac.restarts) == 2


def test_a_new_hz_waits_for_the_same_pause_and_takes_the_plugins_along(make_kernel, tmp_path):
    """The plugins were updated at 16:10; hz 1.1.0 came out after that and is six hours old at 23:00."""
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 22, 17, tzinfo=UTC)})
    mac.run(datetime(2026, 12, 22, 23, 40, tzinfo=UTC))
    assert [version for _, version, _ in mac.restarts] == ["1.0.0"]
    status = mac.made.status()
    assert (status.phase, status.core, status.next_window_at) == (
        "waiting",
        "1.1.0",
        datetime(2026, 12, 23, 4, 10, 31, tzinfo=UTC),
    )
    line = (
        f"hz 1.1.0 and plugin updates install from {local('2026-12-23 04:10')}: on Stable automatic updates "
        "restart hz at most every 12 hours. To update now, use Update in the footer."
    )
    assert status.plugins_held[0] == line
    assert mac.made.check_schedule()["update_holds"][0] == line  # what `hz system update --check` prints
    mac.run(datetime(2026, 12, 23, 6, tzinfo=UTC), use=lambda _now: True)  # a new hz waits for no quiet moment
    [(first, _, _), (second, core, plugin)] = mac.restarts
    assert (core, plugin) == ("1.1.0", "0.3.65")
    assert 12 * HOUR <= second - first <= 12 * HOUR + timedelta(minutes=10)


def test_hzs_own_quick_releases_restart_stable_at_most_twice_a_day(make_kernel, tmp_path):
    """They restarted it 5, 3 and 5 times on 13, 14 and 15 December."""
    start = datetime(2026, 12, 12, 9, tzinfo=UTC)
    mac = Mac(make_kernel, tmp_path, core=CORE_UPLOADED, version="0.9.83", now=start)
    mac.run(datetime(2026, 12, 17, 12, tzinfo=UTC))
    times = [at for at, _, _ in mac.restarts]
    assert all(later - earlier >= 12 * HOUR for earlier, later in pairwise(times))
    assert max(sum(first <= at < first + 24 * HOUR for at in times) for first in times) <= 2
    for at, version, _ in mac.restarts:  # each time the newest that was six hours old at that moment
        assert version == [v for v, uploaded in CORE_UPLOADED.items() if uploaded + 6 * HOUR <= at][-1]
    assert mac.version == "0.9.98"


def test_an_hz_whose_installed_version_was_withdrawn_does_not_wait(make_kernel, tmp_path):
    uploads = {"1.1.0": datetime(2026, 12, 22, 9, tzinfo=UTC), "1.1.1": datetime(2026, 12, 22, 12, tzinfo=UTC)}
    mac = Mac(make_kernel, tmp_path, core=uploads)
    mac.run(datetime(2026, 12, 22, 19, tzinfo=UTC))
    assert (mac.version, len(mac.restarts)) == ("1.1.0", 1)
    del mac.core.uploads["1.1.0"]  # yanked: the running one is a faulty release
    mac.run(datetime(2026, 12, 22, 20, tzinfo=UTC))
    assert (mac.version, len(mac.restarts)) == ("1.1.1", 2)


def test_the_pause_holds_hz_also_while_the_plugins_cannot_be_asked(make_kernel, tmp_path):
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 22, 17, tzinfo=UTC)})
    mac.run(datetime(2026, 12, 22, 17, tzinfo=UTC))

    def away(*_args):
        raise OSError

    mac.world.releases.announceable = away
    mac.run(datetime(2026, 12, 23, 3, tzinfo=UTC))
    assert [version for _, version, _ in mac.restarts] == ["1.0.0"]
    assert mac.made.plan.core == "1.1.0"


def test_plugins_wait_a_little_for_an_hz_that_is_about_to_be_old_enough(make_kernel, tmp_path):
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 22, 12, tzinfo=UTC)})
    mac.run(datetime(2026, 12, 22, 17, tzinfo=UTC))
    assert mac.restarts == []
    assert mac.lines()[0].startswith(
        f"Plugin updates install from {local('2026-12-22 18:00')}, with the next hz release, "
        "so that one restart is enough."
    )
    mac.run(datetime(2026, 12, 23, tzinfo=UTC))
    assert [(at.hour, core) for at, core, _ in mac.restarts] == [(18, "1.1.0")]


def test_plugins_do_not_wait_for_an_hz_that_comes_too_late(make_kernel, tmp_path):
    now = datetime(2026, 12, 22, 17, tzinfo=UTC)
    plan = Plan(plugins={NAME: "0.3.63"})
    settle_calm(plan, now, stable=True, withdrawn=False, core_due=now + 12 * HOUR)
    assert calm_hold(plan, now, None).until == now + 12 * HOUR
    settle_calm(plan, now, stable=True, withdrawn=False, core_due=now + 13 * HOUR)
    assert calm_hold(plan, now, None) is None


def test_the_pause_holds_when_the_new_hz_they_came_with_goes_away(make_kernel, tmp_path):
    """hz was withdrawn, or a person installed it: what is left are plugins alone, before any new check."""
    now = datetime(2026, 12, 22, 17, tzinfo=UTC)
    plan = Plan(core="1.1.0", plugins={NAME: "0.3.63"}, updated_at=now - HOUR, window_at=now)
    settle_calm(plan, now, stable=True, withdrawn=False, core_due=None)
    assert calm_hold(plan, now, None).until == now + 11 * HOUR
    settle(plan, "1.1.0", now)
    assert (plan.core, calm_hold(plan, now, None).until) == (None, now + 11 * HOUR)


def test_an_hz_that_never_becomes_ready_holds_the_plugins_for_twelve_hours_only(make_kernel, tmp_path):
    train = {f"1.1.{n}": datetime(2026, 12, 22, 11, tzinfo=UTC) + n * HOUR for n in range(60)}
    mac = Mac(make_kernel, tmp_path, core=train)
    mac.core.accepted = lambda *_: False
    mac.run(datetime(2026, 12, 23, 6, tzinfo=UTC))
    [(at, core, _)] = mac.restarts
    assert core == "1.0.0"
    # They wait from 16:10 until 04:10 at most. The hz of 05:00 comes too late, so at 04:00 nothing is left to wait for.
    assert at == datetime(2026, 12, 23, 4, tzinfo=UTC)


def test_they_wait_until_nobody_uses_hz_but_not_for_ever(make_kernel, tmp_path):
    evening = datetime(2026, 12, 22, 19, tzinfo=UTC)
    mac = Mac(make_kernel, tmp_path)
    mac.run(datetime(2026, 12, 22, 18, tzinfo=UTC), use=lambda now: now < evening)
    assert mac.restarts == []
    assert "once nobody has used hz for 15 minutes" in mac.lines()[0]
    assert f"at the latest at {local('2026-12-23 04:10')}" in mac.lines()[0]
    mac.run(datetime(2026, 12, 22, 21, tzinfo=UTC), use=lambda now: now < evening)
    assert [at.strftime("%H:%M") for at, _, _ in mac.restarts] == ["19:10"]

    busy = Mac(make_kernel, tmp_path / "busy")
    busy.run(datetime(2026, 12, 23, 6, tzinfo=UTC), use=lambda _now: True)
    assert [at.strftime("%d %H:%M") for at, _, _ in busy.restarts] == ["23 04:10"]


@pytest.mark.parametrize("source", ["index", "git"])
def test_a_plugin_whose_installed_version_was_withdrawn_does_not_wait(make_kernel, tmp_path, source):
    mac = Mac(make_kernel, tmp_path, source)
    mac.run(datetime(2026, 12, 22, 21, tzinfo=UTC))
    assert (mac.installed, len(mac.restarts)) == ("0.3.63", 1)
    mac.world.withdrawn = {"0.3.63"}
    mac.run(datetime(2026, 12, 22, 22, tzinfo=UTC))
    assert (mac.installed, len(mac.restarts)) == ("0.3.65", 2)


def test_when_github_cannot_say_whether_it_was_withdrawn_the_plugin_waits(make_kernel, tmp_path):
    """The check itself still answers: no error, and the same news."""
    mac = Mac(make_kernel, tmp_path, "git")
    mac.run(datetime(2026, 12, 22, 21, tzinfo=UTC))
    asked, real = [], mac.world.releases._published

    def away(base, name, version):
        if version != mac.installed:
            return real(base, name, version)
        asked.append(version)
        raise OSError

    mac.world.releases._published = away
    mac.run(datetime(2026, 12, 22, 22, tzinfo=UTC))
    assert (mac.installed, len(mac.restarts), mac.made.plan.plugins) == ("0.3.63", 1, {NAME: "0.3.65"})
    assert asked
    assert mac.made.status().plugins_checked is True


def test_a_failed_update_says_its_own_time_and_the_pause_survives_a_restart(make_kernel, tmp_path):
    mac = Mac(make_kernel, tmp_path)

    def fails(_news):
        raise HeinzelError("it does not install")  # noqa: EM101, TRY003 - a stand-in

    mac.made._run_update = fails
    mac.run(datetime(2026, 12, 22, 17, tzinfo=UTC))
    assert mac.restarts == []
    assert mac.made.plan.updated_at is None  # only an update that worked starts the pause
    assert not any("Plugin updates install" in line for line in mac.lines())
    at = datetime(2026, 12, 22, 16, tzinfo=UTC)
    plan = Plan(plugins={NAME: "0.3.63"}, updated_at=at, calm_from=at + 12 * HOUR, calm_core=at)
    assert Plan.from_json(plan.to_json(), fresh=True) == plan
    assert Plan.from_json({}).updated_at is None  # from an hz before this: the first update does not wait


def test_a_slow_start_is_tried_again_and_starts_no_pause(make_kernel, tmp_path, monkeypatch):
    """Nothing was updated, so nothing restarted: the hour after a slow start counts, not the twelve after an update."""
    monkeypatch.setattr(_schedule_slow, "busy_computer", lambda: False)
    mac = Mac(make_kernel, tmp_path)
    slow = TrialStart(outcome="slow", seconds=600)
    message = put_back_message("1.0.0", None, ("1.0.0", slow))
    works, tries = mac.made._run_update, []

    def first_slow(news):
        tries.append(mac.world.now)
        if len(tries) == 1:
            return AnnouncedUpdate(
                updated=False, after="1.0.0", restored=True, refused=False, message=message, trial=slow
            )
        return works(news)

    mac.made._run_update = first_slow
    mac.run(datetime(2026, 12, 22, 17, tzinfo=UTC))
    assert (mac.restarts, mac.made.plan.slow_starts, mac.made.plan.updated_at) == ([], 1, None)
    mac.run(datetime(2026, 12, 22, 19, tzinfo=UTC))
    assert [version for _, _, version in mac.restarts] == ["0.3.63"]
    assert HOUR <= tries[1] - tries[0] <= HOUR + timedelta(minutes=20)
    assert mac.made.plan.updated_at is not None


AHEAD = timedelta(days=400)


@pytest.mark.parametrize(
    "written",
    [
        ("updated_at",),
        ("calm_from",),
        ("retry_at",),
        ("window_at",),
        ("retry_at", "window_at"),
        ("calm_by",),
        ("apply_at",),
        ("failed_at", "updated_at", "calm_from", "retry_at", "window_at", "calm_by", "handover_retry_until"),
    ],
)
def test_a_clock_that_was_ahead_costs_nothing_once_it_is_right(make_kernel, tmp_path, monkeypatch, written):
    """With `updated_at` 400 days ahead plugins got no update for 400 days, with the others not even hz."""
    monkeypatch.setattr(_schedule_slow, "busy_computer", lambda: True)
    mac = Mac(make_kernel, tmp_path)
    mac.run(datetime(2026, 12, 22, 16, tzinfo=UTC))
    with mac.made._editing() as plan:
        plan.plugins, plan.window_at, plan.message = {NAME: "0.3.63"}, mac.world.now, "kept"
        for name in written:
            setattr(plan, name, mac.world.now + AHEAD)
    mac.made._next_check = mac.world.now  # the wait is worked out by a check
    mac.run(datetime(2026, 12, 23, 6, tzinfo=UTC))
    assert mac.restarts
    assert mac.restarts[0][0] <= datetime(2026, 12, 22, 17, tzinfo=UTC)
    # And from there the pause of twelve hours counts as always.
    times = [at for at, _, _ in mac.restarts]
    assert all(later - earlier >= 12 * HOUR for earlier, later in pairwise(times))


def test_a_clock_put_right_while_the_server_runs_costs_nothing_either(make_kernel, tmp_path):
    """What the server only holds in memory: the next check, the last look, a use of hz, another change's gate."""
    mac = Mac(make_kernel, tmp_path)
    ahead = mac.world.now + AHEAD
    mac.made._next_check = mac.made._gate_since = mac.made._busy_since = mac.made._used_at = ahead
    mac.made._looked = (ahead, True, True)
    mac.run(datetime(2026, 12, 22, 17, tzinfo=UTC))
    assert [version for _, _, version in mac.restarts] == ["0.3.63"]
    assert mac.made._gate_since is mac.made._busy_since is None


def test_a_clock_moved_by_seconds_changes_no_wait():
    now = datetime(2026, 12, 22, 17, tzinfo=UTC)
    plan = Plan(plugins={NAME: "0.3.63"}, updated_at=now + timedelta(seconds=40), window_at=now)
    settle_calm(plan, now, stable=True, withdrawn=False, core_due=None)
    assert times_ahead(plan, now) == []
    assert calm_hold(plan, now, None).until == now + 12 * HOUR + timedelta(seconds=40)
    for clicks in range(30):  # Postpone, thirty times: the longest a window can move by hand
        plan.window_at, plan.postponements = now + (clicks + 1) * HOUR, clicks + 1
        assert times_ahead(plan, now) == []


BROKEN = TrialStart(outcome="ended", exit_code=1, seconds=3)


def refusing(mac, broken, tries):
    """The update as `mac` does it, where the hz versions in `broken` don't start."""
    works = mac.update

    def update(news):
        tries.append((mac.world.now, news["core"], news["plugins"].get(NAME)))
        if news["core"] not in broken:
            return works(news)
        message = put_back_message(mac.version, None, (news["core"], BROKEN))
        return AnnouncedUpdate(
            updated=False, after=mac.version, restored=True, refused=True, message=message, trial=BROKEN
        )

    mac.update = update
    mac.made._run_update = update


def test_an_hz_that_does_not_start_holds_no_plugin_back_and_is_tried_once(make_kernel, tmp_path):
    """It was tried again with each new plugin release, 12 times in four days, and no plugin was ever updated."""
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 21, 20, tzinfo=UTC)})
    mac.world.needs = {"0.3.70": ["heinzel>=1.1"]}  # fits only the hz that doesn't start here
    tries = []
    refusing(mac, {"1.1.0"}, tries)
    mac.run(datetime(2026, 12, 25, 12, tzinfo=UTC))
    assert [core for _, core, _ in tries].count("1.1.0") == 1
    assert mac.version == "1.0.0"
    assert mac.installed == "0.3.69"
    times = [at for at, _, _ in mac.restarts]
    assert len(times) >= 3
    assert all(later - earlier >= 12 * HOUR for earlier, later in pairwise(times))
    status = mac.made.status()
    assert status.core is None
    assert status.core_held == "1.1.0"
    assert status.core_held_reason == (
        "hz 1.1.0 ended by itself with exit code 1 after 3 seconds. It is not tried again by itself; a newer hz is, "
        "and plugins go on updating."
    )
    assert status.core_held_reason in mac.made.check_schedule()["update_holds"]
    [check] = update_trial_checks(tmp_path / "state")  # the doctor still says so after the plugins' updates
    assert "hz 1.1.0 ended by itself" in check.detail
    # A newer hz is a new chance, and takes the plugin along that needs it.
    mac.core.uploads["1.1.1"] = datetime(2026, 12, 25, 12, tzinfo=UTC)
    mac.run(datetime(2026, 12, 26, 12, tzinfo=UTC))
    assert (mac.version, mac.installed) == ("1.1.1", "0.3.70")
    assert mac.made.plan.refused_core is None
    assert update_trial_checks(tmp_path / "state") == []


def test_plugins_that_do_not_start_either_do_not_bring_the_refused_hz_back(make_kernel, tmp_path):
    """Two refusals side by side: remembering only the last one tried the hz again and again in turns."""
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 21, 20, tzinfo=UTC)})
    tries = []
    refusing(mac, {"1.1.0", None}, tries)
    mac.run(datetime(2026, 12, 26, tzinfo=UTC))
    assert [core for _, core, _ in tries].count("1.1.0") == 1
    alone = [plugin for _, core, plugin in tries if core is None]
    assert len(alone) == len(set(alone)) > 1  # each plugin release once
    assert mac.restarts == []


def test_an_hz_a_plugin_updated_by_hand_stands_in_the_way_of_gets_a_new_chance(make_kernel, tmp_path, monkeypatch):
    tool = ["as it was"]
    monkeypatch.setattr(Tool, "startup_fingerprint", lambda _self: tool[0], raising=False)
    mac = Mac(make_kernel, tmp_path, core={"1.1.0": datetime(2026, 12, 22, 1, tzinfo=UTC)})
    works, tries = mac.update, []

    def update(news):
        tries.append(news["core"])
        if news["core"] and tool == ["as it was"]:
            message = (
                "heinzel-own, a plugin updated by hand, doesn't allow hz 1.1.0. Update it first; hz isn't updated."
            )
            return AnnouncedUpdate(updated=False, after="1.0.0", restored=False, refused=True, message=message)
        return works(news)

    mac.update = mac.made._run_update = update
    mac.run(datetime(2026, 12, 22, 15, tzinfo=UTC))
    assert tries == ["1.1.0"]
    assert mac.made.status().core_held_reason.startswith(
        "heinzel-own, a plugin updated by hand, doesn't allow hz 1.1.0"
    )
    tool[0] = "with the plugin updated"
    mac.run(datetime(2026, 12, 23, tzinfo=UTC))
    assert mac.version == "1.1.0"


def test_a_refused_hz_survives_the_state_file_and_an_older_hz_that_writes_it():
    plan = Plan()
    refuse(plan, {"core": "1.1.0", "plugins": {NAME: "0.3.63"}}, "it ended", None)
    again = Plan.from_json(plan.to_json(), fresh=True)
    assert (again.refused_core, again.refused_core_reason, again.refused_tool) == ("1.1.0", "it ended", None)
    refuse(again, {"core": None, "plugins": {NAME: "0.3.64"}}, "that too", None)
    assert (again.refused_core, again.refused["plugins"]) == ("1.1.0", {NAME: "0.3.64"})
    settle(again, "1.0.0", MORNING)
    assert again.refused_core == "1.1.0"
    settle(again, "1.1.0", MORNING)  # installed by hand after all
    assert again.refused_core is None
