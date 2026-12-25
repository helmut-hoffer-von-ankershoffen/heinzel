"""Automatic updates install the newest plugin release that is old enough, however often the plugin releases.

The times are those of a real plugin on 18 to 22 December: eight releases in 25 hours. A computer on Stable stayed on
0.3.62 for four days, because each new release started the 24 hours again.
"""

from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.kernel import CorePin, PluginRelease
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import AgeGate
from tests._local_time import local
from tests.unit.modules.changelog_test import local_zone
from tests.unit.runtime.updater.plugin_releases_test import API, GitHub, Receipt, project, tagged_pin

pytestmark = pytest.mark.unit
NAME = "heinzel-weather"
TIMES = {
    "0.3.62": "2026-12-18T12:38:03+00:00",
    "0.3.63": "2026-12-21T16:06:39+00:00",
    "0.3.64": "2026-12-21T19:48:09+00:00",
    "0.3.65": "2026-12-21T20:40:28+00:00",
    "0.3.66": "2026-12-22T07:43:51+00:00",
    "0.3.67": "2026-12-22T11:13:01+00:00",
    "0.3.68": "2026-12-22T12:09:04+00:00",
    "0.3.69": "2026-12-22T15:09:45+00:00",
    "0.3.70": "2026-12-22T16:50:16+00:00",
}
UPLOADED = {version: datetime.fromisoformat(text) for version, text in TIMES.items()}
COMMITS = {version: f"{number:040x}" for number, version in enumerate(TIMES, 1)}
CHECK = datetime(2026, 12, 22, 17, 42, 6, tzinfo=UTC)
"""The check of 22 December whose line named 0.3.70 for the next day and installed nothing."""


class World:
    """The plugin on GitHub or on PyPI as it is at `now`, and an installation that follows it on Stable."""

    def __init__(self, source, installed="0.3.62", needs=None, core="0.9.98"):
        self.source, self.core, self.needs = source, core, needs or {}
        self.withdrawn, self.now, self.fetched = set(), CHECK, []
        self.pin = tagged_pin(NAME) if source == "git" else CorePin("index", NAME)
        self.receipt = Receipt([self.pin], {NAME: installed})
        self.github = GitHub({})
        self.releases = PyPIPluginReleases(self.receipt, self.fetch, github=self.github, requires=lambda _name: [])

    def out(self):
        return [v for v in TIMES if UPLOADED[v] <= self.now and v not in self.withdrawn]

    def publish(self):
        """What GitHub answers now."""
        versions = [(version, COMMITS[version]) for version in self.out()]
        fresh = GitHub(
            {NAME: versions},
            {(NAME, sha): project(NAME, version, self.needs.get(version, ())) for version, sha in versions},
            dates={sha: UPLOADED[version] for version, sha in versions},
        )
        self.github.answers = fresh.answers

    def fetch(self, url, _timeout):
        self.fetched.append(url)
        if url.endswith(f"/{NAME}/json"):
            files = {
                v: [{"upload_time_iso_8601": UPLOADED[v].isoformat(), "yanked": v in self.withdrawn}]
                for v in TIMES
                if UPLOADED[v] <= self.now
            }
            return {"releases": files}
        version = url.split("/")[-2]
        return {"info": {"version": version, "requires_dist": list(self.needs.get(version, ()))}}

    def check(self, now=None):
        self.now = now or self.now
        self.publish()
        return self.releases.announceable(5.0, AgeGate(24, self.now, core=self.core))

    def version(self, now=None):
        found = self.check(now).releases.get(NAME)
        return None if found is None else found.version


@pytest.fixture(params=["git", "index"])
def source(request):
    return request.param


def test_the_newest_release_that_is_a_day_old_installs_while_newer_ones_wait(source):
    world = World(source)
    news = world.check()
    assert news.releases[NAME].version == "0.3.63"
    assert news.releases[NAME].commit == (COMMITS["0.3.63"] if source == "git" else None)
    assert news.held == [
        f"{NAME} 0.3.64 waits: it is under 24 hours old; it installs itself from {local('2026-12-22 19:48')}.",
        f"{NAME} 0.3.70 waits: it is under 24 hours old; it installs itself from {local('2026-12-23 16:50')}.",
    ]


def test_a_release_that_waits_says_for_what_and_until_when_on_the_clock_of_this_machine(monkeypatch):
    """`is not accepted yet` said neither, and the time was London's (cddob)."""
    with local_zone(monkeypatch, "Europe/Berlin"):
        [_, newest] = World("index").check().held
    assert newest == f"{NAME} 0.3.70 waits: it is under 24 hours old; it installs itself from 2026-12-23 17:50 CET."


def test_it_follows_one_day_behind_and_never_steps_back(source):
    """Checked every half hour and installed at once, for three days."""
    world, seen = World(source), ["0.3.62"]
    now = datetime(2026, 12, 21, 12, tzinfo=UTC)
    while now < datetime(2026, 12, 24, 12, tzinfo=UTC):
        if (found := world.version(now)) is not None:
            assert now - UPLOADED[found] >= timedelta(hours=24)
            assert list(TIMES).index(found) > list(TIMES).index(seen[-1])
            seen.append(found)
            world.receipt.versions = {NAME: found}
        now += timedelta(minutes=30)
    # 0.3.64 and 0.3.65, and 0.3.67 and 0.3.68, came due within one half hour or an hour of each other.
    assert seen == ["0.3.62", "0.3.63", "0.3.64", "0.3.65", "0.3.66", "0.3.67", "0.3.68", "0.3.69", "0.3.70"]


def test_a_release_withdrawn_while_it_waited_is_skipped(source):
    world = World(source)
    assert world.version(CHECK) == "0.3.63"
    world.withdrawn = {"0.3.63", "0.3.65"}  # yanked, or its GitHub Release and tag are gone
    assert world.version(CHECK) is None
    assert world.version(datetime(2026, 12, 22, 21, tzinfo=UTC)) == "0.3.64"


def test_a_release_that_does_not_fit_hz_makes_room_for_an_older_one_that_does(source):
    """uv would refuse the whole update for it, every 6 hours, also for the other plugins."""
    needs = {"0.3.65": ["heinzel>=0.9.99"], "0.3.64": ["heinzel>=0.9.99"], "0.3.63": ["heinzel>=0.9"]}
    now = datetime(2026, 12, 22, 21, tzinfo=UTC)
    news = World(source, needs=needs).check(now)
    assert news.releases[NAME].version == "0.3.63"
    assert f"{NAME} 0.3.65 waits: it needs hz >=0.9.99, not hz 0.9.98." in news.held
    assert not any("0.3.64" in line for line in news.held)  # why the newest waits is enough
    assert World(source, needs=needs, core="0.9.99").version(now) == "0.3.65"  # installed with that hz
    assert World(source, needs={v: ["heinzel<0.9"] for v in TIMES}).version(now) is None


def test_a_release_with_no_older_one_that_fits_waits_and_the_present_one_stays(source):
    needs = {"0.3.63": ["heinzel>=1"], "0.3.62": []}
    news = World(source, needs=needs).check()
    assert news.releases == {}
    assert news.held[-1] == f"{NAME} 0.3.63 waits: it needs hz >=1, not hz 0.9.98."


def test_many_releases_a_day_cost_few_requests():
    """GitHub is asked once about a tag that waits, and again when it is due; what a release needs is read once."""
    world, waiting = World("git"), Counter()
    now = datetime(2026, 12, 22, tzinfo=UTC)
    for _ in range(48):  # a day of checks, nothing installed
        world.github.asked.clear()
        world.version(now)
        newest = world.out()[-1]
        for version in world.out()[:-1]:
            if now - UPLOADED[version] < timedelta(hours=24):  # an older one that waits
                waiting[version] += world.github.asked.count(f"{API}/releases/tags/{NAME}/v{version}")
        assert len(world.github.asked) <= 12
        now += timedelta(minutes=30)
    assert newest == "0.3.70"
    assert set(waiting.values()) == {1}
    index = World("index")
    for _ in range(3):
        index.check()
    asked = [url.split("/pypi/")[1] for url in index.fetched]
    assert asked == [f"{NAME}/json", f"{NAME}/0.3.63/json", f"{NAME}/json", f"{NAME}/json"]


@pytest.mark.parametrize("state", ["draft", "gone"])
def test_a_github_release_withdrawn_while_its_tag_waited_is_skipped(state):
    world = World("git")
    before = datetime(2026, 12, 22, 15, tzinfo=UTC)
    assert world.version(before) is None  # 0.3.63 is known and due at 16:06

    def withdrawn():
        world.publish()
        path = f"{API}/releases/tags/{NAME}/v0.3.63"
        if state == "gone":
            del world.github.answers[path]
        else:
            world.github.release(NAME, "0.3.63", UPLOADED["0.3.63"], draft=True)

    world.now = CHECK
    withdrawn()
    assert world.releases.announceable(5.0, AgeGate(24, CHECK)).releases == {}


def test_a_newest_tag_without_a_release_does_not_hold_the_older_ones():
    world = World("git")
    world.publish()
    del world.github.answers[f"{API}/releases/tags/{NAME}/v0.3.70"]
    news = world.releases.announceable(5.0, AgeGate(24, CHECK))
    assert news.releases[NAME].version == "0.3.63"
    assert f"{NAME} 0.3.70 waits: its release tag has no published GitHub Release." in news.held


def test_a_range_takes_the_newest_release_it_allows():
    world = World("index")
    world.receipt.pins = [CorePin("index", f"{NAME}<0.3.65")]
    assert world.version(datetime(2026, 12, 23, tzinfo=UTC)) == "0.3.64"
    world.receipt.pins = [CorePin("index", f"{NAME}==0.3.62")]
    news = world.check(datetime(2026, 12, 23, tzinfo=UTC))
    assert news.releases == {}
    assert "it is pinned to 0.3.62" in news.held[0]


def test_what_another_plugin_does_not_allow_makes_room_and_what_needs_it_moves_as_it_is():
    """heinzel-clock stays and allows heinzel-maps only below 0.4; heinzel-route needs the maps that then move."""
    old = datetime(2026, 11, 1, tzinfo=UTC)
    listed = {"heinzel-maps": ["0.3.0", "0.4.0"], "heinzel-route": ["2.0.0", "2.1.0"], "heinzel-clock": ["1.0.0"]}
    needs = {("heinzel-route", "2.1.0"): ["heinzel-maps>=0.3"], ("heinzel-route", "2.0.0"): []}

    def fetch(url, _timeout):
        name, *version = url.split("/pypi/")[1].split("/")[:-1]
        if version:
            return {"info": {"requires_dist": needs.get((name, version[0]), [])}}
        return {"releases": {v: [{"upload_time_iso_8601": old.isoformat()}] for v in listed[name]}}

    installed = {"heinzel-maps": "0.2.0", "heinzel-route": "1.0.0", "heinzel-clock": "1.0.0"}
    requires = {"heinzel-clock": ["heinzel-maps<0.4"], "heinzel-maps": [], "heinzel-route": []}
    receipt = Receipt([CorePin("index", name) for name in installed], installed)
    news = PyPIPluginReleases(receipt, fetch, requires=requires.__getitem__).announceable(5.0, AgeGate(24, CHECK))
    assert {name: release.version for name, release in news.releases.items()} == {
        "heinzel-maps": "0.3.0",
        "heinzel-route": "2.1.0",
    }
    assert news.held == ["heinzel-maps 0.4.0 waits: heinzel-clock 1.0.0 needs heinzel-maps<0.4."]


def test_a_maintainers_plugin_on_dev_still_installs_its_newest_release_at_once(monkeypatch):
    world = World("git")
    world.publish()
    monkeypatch.setattr(
        "heinzel.modules.system.updater._plugin_releases._adapter_tags.owned", lambda *_args, **_kwargs: True
    )
    news = world.releases.announceable(5.0, AgeGate(24, CHECK, dev=True))
    assert news.releases == {
        NAME: PluginRelease("0.3.70", UPLOADED["0.3.70"], commit=COMMITS["0.3.70"]),
    }
    assert news.held == []
