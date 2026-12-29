"""Newer stable plugin releases from PyPI and GitHub release tags, for automatic updates (ADR 0116, ADR 0137)."""

import base64
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import ANY

import pytest

from heinzel.kernel import CorePin, Installation, PluginRelease
from heinzel.modules.system.plugin._provenance import is_first_party
from heinzel.modules.system.updater import _adapter_tags
from heinzel.modules.system.updater._plugin_closure import closure
from heinzel.modules.system.updater._plugin_releases import FIRST_PARTY, LOOKS, PinnedPlugins, PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import AgeGate
from heinzel.modules.system.updater._update_rules import plugin_plan
from heinzel.testing import scaled
from tests._git import TEMPLATE
from tests._local_time import local

REAL_LS_REMOTE = _adapter_tags.ls_remote  # the suite's autouse fixture replaces it with an offline one

pytestmark = pytest.mark.unit
UPLOAD = {"upload_time_iso_8601": "2026-10-01T08:00:00.000000Z", "yanked": False}


class Receipt(Installation):
    def __init__(self, pins, versions):
        self.pins, self.versions = pins, versions

    def plugin_pins(self):
        return self.pins

    def installed_versions(self, names):
        return {name: self.versions[name] for name in names if name in self.versions}


def test_only_index_plugins_with_a_newer_stable_release_allowed_by_their_specifier_count():
    pins = [
        CorePin("index", "heinzel-newer"),
        CorePin("index", "heinzel-current"),
        CorePin("index", "heinzel-capped<2"),
        CorePin("index", "heinzel-pre"),
        CorePin("ref", "heinzel-git @ git+https://example.test/x@main", ref="main"),
    ]
    versions = {"heinzel-newer": "1.0.0", "heinzel-current": "1.2.0", "heinzel-capped": "1.0.0", "heinzel-pre": "1.0"}
    latest = {"heinzel-newer": "1.1.0", "heinzel-current": "1.2.0", "heinzel-capped": "2.0.0", "heinzel-pre": "2.0b1"}
    asked = []

    def fetch(url, timeout):
        asked.append(url)
        return {"releases": {"1.0.0": [UPLOAD], latest[url.split("/")[-2]]: [UPLOAD]}}

    releases = PyPIPluginReleases(Receipt(pins, versions), fetch)
    assert releases.newer(5.0) == {"heinzel-newer": "1.1.0"}
    assert all(url.startswith("https://pypi.org/pypi/heinzel-") for url in asked)
    assert len(asked) == 4  # the git plugin is never asked about


def test_no_index_plugins_asks_nothing():
    def fetch(url, timeout):
        raise AssertionError(url)

    assert PyPIPluginReleases(Receipt([], {}), fetch).newer(5.0) == {}


def test_a_yanked_release_is_never_offered_and_its_age_is_its_last_upload():
    def fetch(url, timeout):
        return {
            "releases": {
                "1.0.0": [UPLOAD],
                "1.1.0": [
                    {"upload_time_iso_8601": "2026-11-01T10:00:00Z", "yanked": False},
                    {"upload_time_iso_8601": "2026-11-01T09:00:00Z", "yanked": False},
                ],
                "1.2.0": [{"upload_time_iso_8601": "2026-11-02T08:00:00Z", "yanked": True}],
                "1.3.0b1": [UPLOAD],
                "1.4.0": [],
            },
        }

    releases = PyPIPluginReleases(Receipt([CorePin("index", "heinzel-x")], {"heinzel-x": "1.0.0"}), fetch)
    assert releases.newer_releases(5.0) == {
        "heinzel-x": PluginRelease("1.1.0", datetime(2026, 11, 1, 10, 0, tzinfo=UTC)),  # the last upload
    }


def test_every_stable_release_newest_first_with_its_last_upload_for_hz_to_fall_back_to():
    def fetch(url, timeout):
        assert url == "https://pypi.org/pypi/heinzel/json"
        return {
            "releases": {
                "0.9.79": [{"upload_time_iso_8601": "2026-12-09T23:53:00Z", "yanked": False}],
                "0.9.81": [{"upload_time_iso_8601": "2026-12-10T09:30:00Z", "yanked": False}],
                "0.9.80": [{"upload_time_iso_8601": "2026-12-10T03:55:00Z", "yanked": True}],
                "0.9.82rc1": [UPLOAD],
                "0.9.100": [UPLOAD],
            },
        }

    assert PyPIPluginReleases(Receipt([], {}), fetch).releases("heinzel", 5.0) == [
        PluginRelease("0.9.100", datetime(2026, 10, 1, 8, 0, tzinfo=UTC)),
        PluginRelease("0.9.81", datetime(2026, 12, 10, 9, 30, tzinfo=UTC)),
        PluginRelease("0.9.79", datetime(2026, 12, 9, 23, 53, tzinfo=UTC)),
    ]


def test_one_release_is_as_old_as_its_last_file_and_a_yanked_one_is_none():
    asked = []

    def fetch(url, timeout):
        asked.append(url)
        return {
            "urls": [
                {"upload_time_iso_8601": "2026-10-01T08:00:00Z", "yanked": False},
                {"upload_time_iso_8601": "2026-11-02T08:00:00Z", "yanked": "x" in url},  # added today
            ]
        }

    releases = PyPIPluginReleases(Receipt([], {}), fetch)
    assert releases.release("heinzel", "1.2.3", 5.0) == PluginRelease("1.2.3", datetime(2026, 11, 2, 8, tzinfo=UTC))
    assert asked == ["https://pypi.org/pypi/heinzel/1.2.3/json"]
    assert releases.release("heinzel-x", "1.0.0", 5.0) is None


# Plugins pinned to a GitHub commit, followed by their release tags (ADR 0137) -----------------------------------------

REPO = "https://github.com/acme-example/heinzel-plugins"
API = "repos/acme-example/heinzel-plugins"
OLD = "a" * 40
NEW = {"heinzel-weather": "b" * 40, "heinzel-maps": "d" * 40, "heinzel-clock": "e" * 40}
TAGGED = datetime(2026, 10, 20, 8, 0, tzinfo=UTC)


def tagged_pin(name):
    return CorePin(
        "commit",
        f"{name} @ git+{REPO}@{OLD}#subdirectory=plugins/{name}",
        ref=OLD,
        name=name,
        git=REPO,
        subdirectory=f"plugins/{name}",
    )


def project(name, version, dependencies=()):
    deps = ", ".join(f'"{d}"' for d in dependencies)
    text = f'[project]\nname = "{name}"\nversion = "{version}"\ndependencies = [{deps}]\n'
    return {"type": "file", "content": base64.b64encode(text.encode()).decode()}


class GitHub:
    """GitHub's API as the getter reads it: answers by path, `LookupError` for anything it doesn't have."""

    def __init__(self, tags, projects=None, dates=None):
        self.answers, self.asked = {}, []
        for name, versions in tags.items():
            self.answers[f"{API}/git/matching-refs/tags/{name}/v"] = [
                {"ref": f"refs/tags/{name}/v{v}", "object": {"sha": sha, "type": "commit"}} for v, sha in versions
            ]
            for version, sha in versions:
                self.answers[f"{API}/git/ref/tags/{name}/v{version}"] = {"object": {"sha": sha, "type": "commit"}}
                when = (dates or {}).get(sha, TAGGED)
                self.answers[f"{API}/commits/{sha}"] = {"sha": sha, "commit": {"committer": {"date": when.isoformat()}}}
                self.release(name, version, when)
        for (name, sha), answer in (projects or {}).items():
            self.answers[f"{API}/contents/plugins/{name}/pyproject.toml?ref={sha}"] = answer

    def release(self, name, version, published, *, draft=False):
        """Publish a GitHub Release for the tag `<name>/v<version>`."""
        self.answers[f"{API}/releases/tags/{name}/v{version}"] = {
            "tag_name": f"{name}/v{version}",
            "draft": draft,
            "prerelease": False,
            "published_at": None if published is None else published.isoformat(),
        }

    def __call__(self, path):
        self.asked.append(path)
        if path not in self.answers:
            raise LookupError(path)
        return self.answers[path]


def weather(dependencies=(), version="0.4.1"):
    return {("heinzel-weather", NEW["heinzel-weather"]): project("heinzel-weather", version, dependencies)}


def test_a_plugin_pinned_to_a_github_commit_is_offered_its_newest_stable_tag_with_the_commit_it_names():
    github = GitHub(
        {
            "heinzel-weather": [
                ("0.4.0", OLD),
                ("0.4.1", NEW["heinzel-weather"]),
                ("0.5.0rc1", "f" * 40),  # a pre-release is never offered
                ("0.5.0.dev3", "f" * 40),
            ]
        }
    )
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    releases = PyPIPluginReleases(receipt, github=github)
    assert releases.newer_releases(5.0) == {
        "heinzel-weather": PluginRelease("0.4.1", TAGGED, commit=NEW["heinzel-weather"]),  # as old as its commit
    }
    assert github.asked[0] == f"{API}/git/matching-refs/tags/heinzel-weather/v"  # one listing of its own tags
    assert len(github.asked) == 3  # and the commit and the Release of the newest one: bounded


def test_an_annotated_tag_is_as_old_as_the_later_of_its_commit_and_itself():
    github = GitHub({})
    sha, tag = NEW["heinzel-weather"], "9" * 40
    github.answers[f"{API}/git/matching-refs/tags/heinzel-weather/v"] = [
        {"ref": "refs/tags/heinzel-weather/v0.4.1", "object": {"sha": tag, "type": "tag"}}
    ]
    github.answers[f"{API}/git/tags/{tag}"] = {
        "object": {"sha": sha, "type": "commit"},
        "tagger": {"date": "2026-11-06T08:00:00Z"},  # tagged yesterday on an older commit
    }
    github.answers[f"{API}/commits/{sha}"] = {"commit": {"committer": {"date": TAGGED.isoformat()}}}
    github.release("heinzel-weather", "0.4.1", TAGGED)
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    found = PyPIPluginReleases(receipt, github=github).newer_releases(5.0)
    assert found == {"heinzel-weather": PluginRelease("0.4.1", datetime(2026, 11, 6, 8, tzinfo=UTC), commit=sha)}


def test_a_tagged_release_is_as_old_as_its_github_release_never_older_than_its_commit():
    published = datetime(2026, 11, 6, 8, tzinfo=UTC)
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]})
    github.release("heinzel-weather", "0.4.1", published)  # a backdated commit, released only yesterday
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    found = PyPIPluginReleases(receipt, github=github).newer_releases(5.0)
    assert found["heinzel-weather"].uploaded_at == published
    assert f"{API}/releases/tags/heinzel-weather/v0.4.1" in github.asked


@pytest.mark.parametrize("released", ["none", "draft"])
def test_a_tag_without_a_published_github_release_is_never_announced_and_says_why(released):
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]}, weather())
    if released == "none":
        del github.answers[f"{API}/releases/tags/heinzel-weather/v0.4.1"]
    else:
        github.release("heinzel-weather", "0.4.1", None, draft=True)
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, lambda r: True)
    assert news.releases == {}
    assert news.held == ["heinzel-weather 0.4.1 waits: its release tag has no published GitHub Release."]
    assert news.followed == ["heinzel-weather"]


class Unreached(GitHub):
    """GitHub, where the repository listings of the plugins in `away` time out."""

    def __init__(self, tags, away):
        super().__init__(tags, {(name, sha): project(name, "0.4.1") for name, sha in NEW.items()})
        self.away = set(away)

    def __call__(self, path):
        if any(path == f"{API}/git/matching-refs/tags/{name}/v" for name in self.away):
            self.asked.append(path)
            msg = f"gh api {path} timed out"
            raise OSError(msg)
        return super().__call__(path)


TAGS = {name: [("0.4.1", sha)] for name, sha in NEW.items()}
INSTALLED = dict.fromkeys(NEW, "0.4.0")


def test_a_repository_that_is_not_reached_holds_only_its_own_plugin():
    """The Air, 25 Dec: one repository that timed out kept every other plugin from its update."""
    github = Unreached(TAGS, away=[])
    receipt = Receipt([tagged_pin(name) for name in NEW], INSTALLED)
    releases = PyPIPluginReleases(receipt, github=github, requires=lambda name: [])
    assert set(releases.newer(5.0)) == set(NEW)
    github.away = {"heinzel-weather"}  # the first one asked
    news = releases.announceable(5.0, lambda r: True)
    assert set(news.releases) == {"heinzel-maps", "heinzel-clock"}
    assert news.held == ["heinzel-weather waits: its repository couldn't be reached just now."]
    assert news.followed == sorted(NEW)  # it still follows its releases


def test_a_release_whose_needs_cannot_be_read_now_holds_only_its_own_plugin():
    github = Unreached(TAGS, away=[])
    path = f"{API}/contents/plugins/heinzel-maps/pyproject.toml?ref={NEW['heinzel-maps']}"

    def ask(asked):
        if asked == path and github.away:
            raise OSError(asked)
        return github(asked)

    receipt = Receipt([tagged_pin(name) for name in NEW], INSTALLED)
    releases = PyPIPluginReleases(receipt, github=ask, requires=lambda name: [])
    github.away = {"the project file"}
    news = releases.announceable(5.0, lambda r: True)
    assert set(news.releases) == {"heinzel-weather", "heinzel-clock"}
    assert news.held == ["heinzel-maps 0.4.1 waits: its release couldn't be read just now."]
    github.away = set()
    assert set(releases.announceable(5.0, lambda r: True).releases) == set(NEW)  # asked again, not remembered


def test_without_a_network_the_look_fails_after_two_repositories():
    github = Unreached(TAGS, away=NEW)
    releases = PyPIPluginReleases(Receipt([tagged_pin(name) for name in NEW], INSTALLED), github=github)
    with pytest.raises(OSError, match="timed out") as failed:
        releases.newer_releases(5.0)
    assert len(github.asked) == 2
    assert failed.value.unread == dict.fromkeys(NEW, "Its repository couldn't be reached just now.")


def test_without_a_network_a_plugin_from_the_index_hides_no_repository_that_was_not_read():
    def away(url, timeout):
        msg = "timed out"
        raise OSError(msg)

    pins = [CorePin("index", "heinzel-newer"), tagged_pin("heinzel-maps")]
    installed = {"heinzel-newer": "1.0.0", "heinzel-maps": "0.4.0"}
    with pytest.raises(OSError, match="timed out") as failed:
        PyPIPluginReleases(Receipt(pins, installed), away, Unreached(TAGS, away=NEW)).newer_releases(5.0)
    assert list(failed.value.unread) == ["heinzel-maps"]


@pytest.mark.parametrize("failure", [OSError("HTTP Error 403: rate limit exceeded"), ValueError("no JSON")])
def test_a_look_that_ends_at_an_older_release_says_which_repositories_it_read(failure):
    newest = "c" * 40
    github = GitHub(
        {"heinzel-weather": [("0.4.1", NEW["heinzel-weather"]), ("0.4.2", newest)], "heinzel-clock": []},
        dates={newest: TAGGED + timedelta(hours=20)},
    )  # and no answer for the repository of heinzel-maps: it can't be read

    def ask(path):
        if path == f"{API}/releases/tags/heinzel-weather/v0.4.1":
            raise failure
        return github(path)

    receipt = Receipt([tagged_pin(name) for name in NEW], INSTALLED)
    releases = PyPIPluginReleases(receipt, github=ask, requires=lambda name: [])
    with pytest.raises(OSError, match=str(failure)) as failed:
        releases.announceable(5.0, AgeGate(24, TAGGED + timedelta(hours=25)))
    assert failed.value.unread == {
        "heinzel-weather": "Its repository couldn't be reached just now.",
        "heinzel-maps": "Its repository can't be read.",
    }
    assert failed.value.bare == ["heinzel-clock"]


def test_a_plugin_from_the_index_goes_on_while_github_is_away():
    pins = [CorePin("index", "heinzel-newer"), *(tagged_pin(name) for name in NEW)]
    releases = PyPIPluginReleases(
        Receipt(pins, {"heinzel-newer": "1.0.0", **INSTALLED}),
        lambda url, timeout: {"releases": {"1.0.0": [UPLOAD], "1.1.0": [UPLOAD]}},
        Unreached(TAGS, away=NEW),
        requires=lambda name: [],
    )
    news = releases.announceable(5.0, lambda r: True)
    assert set(news.releases) == {"heinzel-newer"}
    assert news.held == [f"{name} waits: its repository couldn't be reached just now." for name in NEW]


def test_a_tag_naming_a_commit_with_a_trailing_newline_is_never_offered():
    github = GitHub({})
    github.answers[f"{API}/git/matching-refs/tags/heinzel-weather/v"] = [
        {"ref": "refs/tags/heinzel-weather/v0.4.1", "object": {"sha": NEW["heinzel-weather"] + "\n", "type": "commit"}}
    ]
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    assert PyPIPluginReleases(receipt, github=github).newer_releases(5.0) == {}


def test_git_plugins_on_a_branch_or_another_host_and_untagged_ones_are_never_offered_and_stay_by_hand():
    pins = [
        CorePin("ref", f"heinzel-crm @ git+{REPO}@main", ref="main", name="heinzel-crm", git=REPO),
        CorePin("commit", f"heinzel-x @ git+https://example.test/x@{OLD}", ref=OLD, git="https://example.test/x"),
        tagged_pin("heinzel-maps"),  # its repository has no tags of its own
    ]
    github = GitHub({"heinzel-maps": []})
    releases = PyPIPluginReleases(
        Receipt(pins, {"heinzel-crm": "1", "heinzel-x": "1", "heinzel-maps": "1"}), github=github
    )
    news = releases.announceable(5.0, lambda release: True)
    assert (news.releases, news.followed) == ({}, [])
    assert github.asked == [f"{API}/git/matching-refs/tags/heinzel-maps/v"]  # nobody else is asked


def test_a_tag_too_new_is_not_announced_but_the_plugin_is_followed():
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]}, weather())
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, lambda r: False)
    assert (news.releases, news.held, news.followed) == ({}, [], ["heinzel-weather"])


def test_a_release_too_new_for_the_age_gate_is_listed_with_when_it_is_accepted():
    """The plan says which plugin release automatic updates have not accepted yet, and from when (0ttc.1)."""
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]}, weather())
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    gate = AgeGate(24, TAGGED + timedelta(hours=2))
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, gate)
    assert news.releases == {}
    assert news.held == [
        f"heinzel-weather 0.4.1 waits: it is under 24 hours old; it installs itself from {local('2026-10-21 08:00')}."
    ]
    old = AgeGate(24, TAGGED + timedelta(hours=25))
    assert list(PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, old).releases)
    assert AgeGate(0, TAGGED).accepted_at(PluginRelease("1.0.0", None)) is None  # no gate: nothing waits


@pytest.mark.parametrize("dev", [False, True])
def test_an_explicit_wheel_path_inside_app_artifacts_is_never_followed(tmp_path, dev):
    path = tmp_path / "app-artifacts" / "heinzel_weather-0.4.0-py3-none-any.whl"
    pin = CorePin("local", f"heinzel-weather @ {path.as_uri()}", str(path), "heinzel-weather")
    releases = PyPIPluginReleases(
        Receipt([pin], {"heinzel-weather": "0.4.0"}), fetch=lambda *_: pytest.fail("asked the index for a local pin")
    )
    assert releases.announceable(5.0, AgeGate(0, TAGGED, dev=dev)).releases == {}


@pytest.mark.parametrize("dev", [False, True])
def test_a_frequently_tagged_plugin_can_move_while_its_newest_tag_waits(dev):
    newest = "c" * 40
    github = GitHub(
        {"heinzel-weather": [("0.4.1", NEW["heinzel-weather"]), ("0.4.2", newest)]},
        weather(),
        dates={newest: TAGGED + timedelta(hours=20)},
    )
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    gate = AgeGate(24, TAGGED + timedelta(hours=25), dev=dev)
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, gate)
    assert news.releases == {"heinzel-weather": PluginRelease("0.4.1", TAGGED, commit=NEW["heinzel-weather"])}
    assert news.held == [
        f"heinzel-weather 0.4.2 waits: it is under 24 hours old; it installs itself from {local('2026-10-22 04:00')}."
    ]


def test_older_tags_are_asked_once_while_they_wait_a_few_at_a_check_and_a_missing_commit_cannot_end_it():
    versions = [(f"0.4.{n}", f"{n:040x}") for n in range(1, 21)]
    github = GitHub({"heinzel-weather": versions}, dates={sha: TAGGED for _, sha in versions})
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    releases = PyPIPluginReleases(receipt, github=github, requires=lambda name: [])
    newest = f"{API}/releases/tags/heinzel-weather/v0.4.20"

    def look(hours):
        github.asked.clear()
        news = releases.announceable(5.0, AgeGate(24, TAGGED + timedelta(hours=hours)))
        return news, [path for path in github.asked if "/releases/tags/" in path and path != newest]

    looks = [look(hours) for hours in (1, 2, 3)]
    assert [news.releases for news, _ in looks] == [{}, {}, {}]
    assert [len(asked) for _, asked in looks] == [LOOKS, 19 - LOOKS, 0]  # then nothing until one is old enough
    del github.answers[f"{API}/commits/{versions[-1][1]}"]  # the newest tag's commit is gone: only that plugin waits
    news, _ = look(25)
    assert news.releases == {}
    assert "its repository can't be read" in news.held[0]


@pytest.mark.parametrize("reason", ["recent", "unpublished", "wrong-version", "already-installed"])
def test_a_held_tag_never_moves_to_an_ineligible_older_tag(reason):
    newest = "c" * 40
    github = GitHub(
        {"heinzel-weather": [("0.4.1", NEW["heinzel-weather"]), ("0.4.2", newest)]},
        weather(version="0.4.0" if reason == "wrong-version" else "0.4.1"),
        dates={newest: TAGGED + timedelta(hours=20)},
    )
    if reason in {"recent", "unpublished"}:
        github.release("heinzel-weather", "0.4.1", TAGGED + timedelta(hours=10), draft=reason == "unpublished")
    installed = "0.4.1" if reason == "already-installed" else "0.4.0"
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": installed})
    gate = AgeGate(24, TAGGED + timedelta(hours=25))
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, gate)
    assert news.releases == {}
    if reason == "wrong-version":
        assert any("commit that doesn't say that version" in line for line in news.held)


def test_a_tagged_commit_must_say_the_version_of_its_tag():
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]}, weather(version="0.4.0"))
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, lambda r: True)
    assert news.releases == {}
    assert news.held == ["heinzel-weather 0.4.1 waits: its tag names a commit that doesn't say that version."]


def test_a_hand_update_does_not_plan_a_tag_whose_commit_says_another_version():
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]}, weather(version="0.4.0"))
    found = PyPIPluginReleases(
        Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"}), github=github
    ).pinned(5.0)
    assert found.newer == {}
    assert found.unasked == {"heinzel-weather": "its tag v0.4.1 names a commit that doesn't say that version"}


def test_the_tag_is_asked_again_for_the_commit_it_names_now():
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]})
    releases = PyPIPluginReleases(Receipt([tagged_pin("heinzel-weather")], {}), github=github)
    assert releases.tag_commit("heinzel-weather", "0.4.1", 5.0) == NEW["heinzel-weather"]
    github.answers[f"{API}/git/ref/tags/heinzel-weather/v0.4.1"] = {"object": {"sha": "7" * 40, "type": "commit"}}
    assert releases.tag_commit("heinzel-weather", "0.4.1", 5.0) == "7" * 40  # moved: the caller refuses it
    assert releases.tag_commit("heinzel-weather", "0.9.9", 5.0) is None  # gone
    assert releases.tag_commit("heinzel-other", "0.4.1", 5.0) is None


def ls_remote(tags, *, annotated=()):
    """`git ls-remote --tags` of the plugin repository, as `_adapter_tags.ls_remote` returns it."""
    asked = []

    def listing(owner, repository, pattern, timeout):
        asked.append((owner, repository, pattern))
        prefix = pattern.removesuffix("*")
        pairs = []
        for ref, sha in tags.items():
            if ref == pattern or (pattern.endswith("*") and ref.startswith(prefix)):
                pairs.append((ref, "9" * 40 if ref in annotated else sha))
                if ref in annotated:
                    pairs.append((f"{ref}^{{}}", sha))
        return pairs

    listing.asked = asked
    return listing


def test_the_tags_of_a_public_repository_are_listed_by_git_while_the_rest_api_is_rate_limited(monkeypatch):
    github = GitHub({"heinzel-weather": [("0.4.0", OLD), ("0.4.1", NEW["heinzel-weather"])]})
    del github.answers[f"{API}/git/matching-refs/tags/heinzel-weather/v"]  # the listing would spend the API limit
    listing = ls_remote(
        {"refs/tags/heinzel-weather/v0.4.0": OLD, "refs/tags/heinzel-weather/v0.4.1": NEW["heinzel-weather"]}
    )
    monkeypatch.setattr(_adapter_tags, "ls_remote", listing)
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.1"})
    assert PyPIPluginReleases(receipt, github=github).newer_releases(5.0) == {}  # up to date: nothing else asked
    assert github.asked == []
    assert listing.asked == [("acme-example", "heinzel-plugins", "refs/tags/heinzel-weather/v*")]


def test_an_annotated_tag_listed_by_git_still_names_its_tag_object_for_its_age(monkeypatch):
    tags = {"refs/tags/heinzel-weather/v0.4.1": NEW["heinzel-weather"]}
    monkeypatch.setattr(_adapter_tags, "ls_remote", ls_remote(tags, annotated=tags))
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]})
    later = TAGGED + timedelta(hours=3)
    github.answers[f"{API}/git/tags/{'9' * 40}"] = {
        "object": {"sha": NEW["heinzel-weather"], "type": "commit"},
        "tagger": {"date": later.isoformat()},
    }
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.0"})
    found = PyPIPluginReleases(receipt, github=github).newer_releases(5.0)
    assert found == {"heinzel-weather": PluginRelease("0.4.1", later, commit=NEW["heinzel-weather"])}


def test_the_tag_commit_is_asked_of_git_first_and_of_the_api_when_git_cannot(monkeypatch):
    tags = {"refs/tags/heinzel-weather/v0.4.1": NEW["heinzel-weather"]}
    monkeypatch.setattr(_adapter_tags, "ls_remote", ls_remote(tags, annotated=tags))
    github = GitHub({})
    releases = PyPIPluginReleases(Receipt([tagged_pin("heinzel-weather")], {}), github=github)
    assert releases.tag_commit("heinzel-weather", "0.4.1", 5.0) == NEW["heinzel-weather"]  # the peeled commit
    assert releases.tag_commit("heinzel-weather", "0.9.9", 5.0) is None  # gone
    assert github.asked == []


FIRST_PARTY_PLUGINS = ("helmut-hoffer-von-ankershoffen", "heinzel-plugins")


def test_git_is_asked_only_about_first_party_repositories():
    assert _adapter_tags.REPOSITORIES == FIRST_PARTY


@pytest.mark.parametrize(
    ("owner", "repository", "pattern"),
    [
        ("acme-example", "heinzel-plugins", "refs/tags/heinzel-weather/v*"),  # not first-party
        ("helmut-hoffer-von-ankershoffen%2F..", "heinzel-plugins", "refs/tags/heinzel-weather/v*"),
        (*FIRST_PARTY_PLUGINS, "refs/heads/*"),  # no release tag pattern
        (*FIRST_PARTY_PLUGINS, "--upload-pack=touch /tmp/x"),
        (*FIRST_PARTY_PLUGINS, "refs/tags/../v*"),
    ],
)
def test_git_refuses_anything_but_release_tags_of_first_party_repositories(monkeypatch, owner, repository, pattern):
    monkeypatch.setattr(_adapter_tags.subprocess, "run", lambda *a, **k: pytest.fail("git must not run"))
    with pytest.raises(OSError, match="only for release tags"):
        REAL_LS_REMOTE(owner, repository, pattern, 5)


def test_git_runs_https_only_in_an_empty_home_with_none_of_the_callers_git_environment(monkeypatch):
    seen = {}

    def run(command, **kwargs):
        seen["command"], seen["env"], seen["cwd"] = command, kwargs["env"], kwargs["cwd"]
        lines = [f"{OLD}\trefs/tags/heinzel-weather/v0.4.0", f"{OLD}\trefs/heads/main", f"{OLD}\trefs/tags/x\ty"]
        return SimpleNamespace(returncode=0, stdout="\n".join(lines), stderr="")

    for name, value in {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "url.file:///elsewhere.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://github.com/",
        "GIT_CONFIG_PARAMETERS": "'http.sslverify'='false'",
        "GIT_SSL_NO_VERIFY": "1",
        "GIT_DIR": "/elsewhere",
        "HOME": "/Users/someone",
        "HZ_CREDENTIAL_GITHUB": "secret",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(_adapter_tags.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(_adapter_tags.subprocess, "run", run)
    assert REAL_LS_REMOTE(*FIRST_PARTY_PLUGINS, "refs/tags/heinzel-weather/v*", 5) == [
        ("refs/tags/heinzel-weather/v0.4.0", OLD)
    ]
    assert seen["command"] == [
        "/usr/bin/git",
        *("-c", "protocol.allow=never", "-c", "protocol.https.allow=always", "-c", "credential.helper="),
        *("ls-remote", "--tags", "--", "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins.git"),
        "refs/tags/heinzel-weather/v*",
    ]
    env = seen["env"]
    assert set(env) - set(_adapter_tags.PASSED) == {
        "HOME",
        "XDG_CONFIG_HOME",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_CONFIG_NOSYSTEM",
        "GIT_CEILING_DIRECTORIES",
        "GIT_TERMINAL_PROMPT",
        "GIT_ALLOW_PROTOCOL",
    }
    assert env["HOME"] == seen["cwd"] != "/Users/someone"
    assert (env["GIT_ALLOW_PROTOCOL"], env["GIT_TERMINAL_PROMPT"]) == ("https", "0")


def test_a_git_environment_or_repository_that_redirects_the_remote_fails_closed(tmp_path, monkeypatch):
    """With real git: a URL rewrite to a local repository, in the environment or the working folder, is never used."""
    git = shutil.which("git")
    assert git is not None, "this test needs git, as hz's own tag listing does"
    elsewhere = tmp_path / "elsewhere"
    url = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins.git"
    for argv in (
        ["init", "-q", str(elsewhere)],
        [
            "-C",
            str(elsewhere),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        ["-C", str(elsewhere), "tag", "heinzel-weather/v9.9.9"],
        ["-C", str(elsewhere), "config", f"url.file://{elsewhere}.insteadOf", url],
    ):
        subprocess.run(
            [git, *argv],
            capture_output=True,
            check=True,
            timeout=scaled(60),
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path), **TEMPLATE},
        )
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.file://{elsewhere}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", url)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")  # github.com itself stays out of reach of the suite
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    try:
        found = REAL_LS_REMOTE(*FIRST_PARTY_PLUGINS, "refs/tags/heinzel-weather/v*", 10)
    except OSError:
        return  # failed closed: the redirected remote was never read
    assert ("refs/tags/heinzel-weather/v9.9.9", ANY) not in found
    assert all(ref != "refs/tags/heinzel-weather/v9.9.9" for ref, _ in found)


# Plugins that need plugins --------------------------------------------------------------------------------------------


def three_plugins(*, maps_young=False, maps_tag="0.3.0", maps_needs=(), clock_requires=()):
    """heinzel-weather 0.4.1 needs heinzel-maps>=0.3; heinzel-clock moves on its own."""
    github = GitHub(
        {
            "heinzel-weather": [("0.4.1", NEW["heinzel-weather"])],
            "heinzel-maps": [(maps_tag, NEW["heinzel-maps"])],
            "heinzel-clock": [("1.1.0", NEW["heinzel-clock"])],
        },
        {
            **weather(["heinzel>=1", "heinzel-maps>=0.3"]),
            ("heinzel-maps", NEW["heinzel-maps"]): project("heinzel-maps", maps_tag, maps_needs),
            ("heinzel-clock", NEW["heinzel-clock"]): project("heinzel-clock", "1.1.0"),
        },
        dates={NEW["heinzel-maps"]: datetime(2026, 11, 7, tzinfo=UTC)} if maps_young else None,
    )
    names = ["heinzel-weather", "heinzel-maps", "heinzel-clock"]
    installed = {"heinzel-weather": "0.4.0", "heinzel-maps": "0.2.0", "heinzel-clock": "1.0.0"}
    requires = {"heinzel-weather": ["heinzel-maps>=0.2"], "heinzel-maps": [], "heinzel-clock": list(clock_requires)}
    return PyPIPluginReleases(
        Receipt([tagged_pin(n) for n in names], installed), github=github, requires=lambda name: requires[name]
    )


def old_enough(release):
    return release.uploaded_at is not None and release.uploaded_at < datetime(2026, 11, 1, tzinfo=UTC)


def test_a_plugin_that_needs_another_newer_is_announced_with_it_dependencies_first():
    news = three_plugins().announceable(5.0, old_enough)
    assert list(news.releases) == ["heinzel-clock", "heinzel-maps", "heinzel-weather"]  # maps before weather
    assert news.releases["heinzel-weather"].commit == NEW["heinzel-weather"]
    assert news.held == []


def test_a_plugin_whose_dependency_is_too_new_waits_too_and_unrelated_ones_move():
    news = three_plugins(maps_young=True).announceable(5.0, old_enough)
    assert list(news.releases) == ["heinzel-clock"]  # unrelated: moves all the same
    assert news.held == [
        (
            "heinzel-weather 0.4.1 waits for heinzel-maps: it needs heinzel-maps>=0.3, whose update to 0.3.0 can't "
            "be installed yet."
        )
    ]


def test_a_plugin_whose_dependency_has_no_release_that_fits_waits():
    news = three_plugins(maps_tag="0.2.5").announceable(5.0, old_enough)
    assert sorted(news.releases) == ["heinzel-clock", "heinzel-maps"]
    assert news.held == [
        "heinzel-weather 0.4.1 waits for heinzel-maps: it needs heinzel-maps>=0.3, which would move to 0.2.5."
    ]


def test_a_dependency_an_installed_plugin_does_not_allow_waits_and_so_does_what_needs_it():
    news = three_plugins(clock_requires=["heinzel-maps<0.3"]).announceable(5.0, lambda r: r.version != "1.1.0")
    assert news.releases == {}  # heinzel-clock (too new here) stays and caps heinzel-maps
    assert news.held == [
        "heinzel-maps 0.3.0 waits: heinzel-clock 1.0.0 needs heinzel-maps<0.3.",
        (
            "heinzel-weather 0.4.1 waits for heinzel-maps: it needs heinzel-maps>=0.3, whose update to 0.3.0 can't "
            "be installed yet."
        ),
    ]


def test_the_closure_reads_extras_and_markers_and_ignores_packages_that_are_no_plugins():
    order, held = closure(
        {"a": "1.0", "b": "1.0"},
        {"a": [], "b": []},
        {"a": "2.0", "b": "2.0"},
        {"a": ['b>=2; python_version >= "3"', 'b<1; extra == "old"', "httpx>=0.28", "heinzel>=1"], "b": []},
        {"a": "2.0", "b": "2.0"},
    )
    assert (order, held) == (["b", "a"], [])


def test_a_pypi_plugin_that_needs_a_tagged_one_moves_with_it():
    github = GitHub(
        {"heinzel-maps": [("0.3.0", NEW["heinzel-maps"])]},
        {
            ("heinzel-maps", NEW["heinzel-maps"]): project("heinzel-maps", "0.3.0"),
        },
    )

    def fetch(url, timeout):
        if url.endswith("/heinzel-route/json"):
            return {"releases": {"2.0.0": [UPLOAD]}}
        return {"info": {"requires_dist": ["heinzel-maps>=0.3"]}}

    pins = [CorePin("index", "heinzel-route"), tagged_pin("heinzel-maps")]
    receipt = Receipt(pins, {"heinzel-route": "1.0.0", "heinzel-maps": "0.2.0"})
    news = PyPIPluginReleases(receipt, fetch, github=github, requires=lambda name: []).announceable(5.0, old_enough)
    assert list(news.releases) == ["heinzel-maps", "heinzel-route"]


def test_what_is_announced_comes_through_the_release_and_requirement_seams_alone():
    """Announcing reads releases and their requirements only through these two seams, so fakes of them hold."""

    class Faked(PyPIPluginReleases):
        def newer_releases(self, timeout):
            return {"heinzel-example": PluginRelease("9.0.0", datetime(2026, 1, 1, tzinfo=UTC))}

        def release_requires(self, name, release, timeout):
            return []

    def fetch(url, timeout):
        pytest.fail(f"asked {url}")

    news = Faked(Receipt([], {}), fetch=fetch, requires=lambda name: []).announceable(1.0, lambda release: True)
    assert {name: release.version for name, release in news.releases.items()} == {"heinzel-example": "9.0.0"}


# Pinned plugins, for an update a person agreed to.


def test_pinned_sorts_exact_index_pins_and_tagged_commits_into_newer_current_and_unasked():
    pins = [
        CorePin("index", "heinzel-old==1.0.0", ref="==1.0.0", name="heinzel-old"),
        CorePin("index", "heinzel-top==1.2.0", ref="==1.2.0", name="heinzel-top"),
        CorePin("index", "heinzel-range>=1", ref=">=1", name="heinzel-range"),  # follows the index already
        CorePin("index", "heinzel-star==1.*", ref="==1.*", name="heinzel-star"),  # a range, not a record of an add
        tagged_pin("heinzel-weather"),
        tagged_pin("heinzel-clock"),
        tagged_pin("heinzel-untagged"),
        CorePin("ref", "heinzel-git @ git+https://example.test/x@main", ref="main", name="heinzel-git"),
    ]
    versions = dict.fromkeys(("heinzel-old", "heinzel-range", "heinzel-star", "heinzel-untagged"), "1.0.0")
    versions |= {"heinzel-top": "1.2.0", "heinzel-weather": "0.4.0", "heinzel-clock": "0.9.7"}
    asked = []

    def fetch(url, timeout):
        asked.append(url.split("/")[-2])
        return {"releases": {"1.0.0": [UPLOAD], "1.2.0": [UPLOAD], "1.3.0rc1": [UPLOAD]}}

    github = GitHub(
        {
            "heinzel-weather": [("0.4.0", OLD), ("0.4.1", NEW["heinzel-weather"])],
            "heinzel-clock": [("0.9.7", OLD)],
        },
        weather(),
    )
    github.answers[f"{API}/git/matching-refs/tags/heinzel-untagged/v"] = []
    found = PyPIPluginReleases(Receipt(pins, versions), fetch, github=github).pinned(5.0)
    assert asked == ["heinzel-old", "heinzel-top"]
    assert found.newer == {
        "heinzel-old": PluginRelease("1.2.0", datetime(2026, 10, 1, 8, tzinfo=UTC)),
        "heinzel-weather": PluginRelease("0.4.1", TAGGED, commit=NEW["heinzel-weather"]),
    }
    assert found.current == ["heinzel-top", "heinzel-clock"]
    assert found.unasked == {}  # a repository that tags no release of it is left out: nothing says where it goes


def test_pinned_never_moves_back_from_a_version_newer_than_the_newest_release():
    github = GitHub({"heinzel-weather": [("0.4.1", NEW["heinzel-weather"])]})
    receipt = Receipt([tagged_pin("heinzel-weather")], {"heinzel-weather": "0.4.2"})  # added from an unreleased commit
    found = PyPIPluginReleases(receipt, github=github).pinned(5.0)
    assert (found.newer, found.current, found.ahead) == ({}, [], {"heinzel-weather": "0.4.1"})


def test_pinned_says_why_a_plugin_could_not_be_asked_and_still_answers_the_others():
    def fetch(url, timeout):
        if "heinzel-down" in url:
            msg = "network down"
            raise OSError(msg)
        return {"releases": {"1.1.0": [UPLOAD]}}

    pins = [
        CorePin("index", "heinzel-down==1.0.0", ref="==1.0.0", name="heinzel-down"),
        CorePin("index", "heinzel-up==1.0.0", ref="==1.0.0", name="heinzel-up"),
        CorePin("index", "heinzel-gone==1.0.0", ref="==1.0.0", name="heinzel-gone"),
        tagged_pin("heinzel-weather"),
    ]
    versions = {"heinzel-down": "1.0.0", "heinzel-up": "1.0.0", "heinzel-weather": "0.4.0"}
    found = PyPIPluginReleases(Receipt(pins, versions), fetch, github=GitHub({})).pinned(5.0)
    assert list(found.newer) == ["heinzel-up"]
    assert found.unasked == {
        "heinzel-down": "PyPI couldn't be asked (network down)",
        "heinzel-gone": "its installed version couldn't be read",
        "heinzel-weather": f"GitHub couldn't be asked ({API}/git/matching-refs/tags/heinzel-weather/v)",
    }


def test_pinned_asks_nothing_when_nothing_is_pinned():
    def fetch(url, timeout):
        raise AssertionError(url)

    receipt = Receipt([CorePin("index", "heinzel-x", name="heinzel-x")], {"heinzel-x": "1.0.0"})
    found = PyPIPluginReleases(receipt, fetch).pinned(5.0)
    assert (found.newer, found.current, found.unasked) == ({}, [], {})


def test_pinned_skips_a_requirement_it_cannot_read_and_reports_a_project_without_a_stable_release():
    pins = [
        CorePin("local", "./not a requirement", name="heinzel-odd"),
        CorePin("index", "heinzel-pre==1.0.0", ref="==1.0.0", name="heinzel-pre"),
    ]

    def fetch(url, timeout):
        return {"releases": {"2.0.0rc1": [UPLOAD]}}

    found = PyPIPluginReleases(Receipt(pins, {"heinzel-pre": "1.0.0"}), fetch).pinned(5.0)
    assert (found.newer, found.current) == ({}, [])
    assert found.unasked == {"heinzel-pre": "PyPI names no stable release of it"}


@pytest.mark.parametrize(
    ("installed", "releases"),
    [
        ("1.3.0rc1", {"1.2.0": [UPLOAD], "1.3.0rc1": [UPLOAD]}),
        ("1.3.0", {"1.2.0": [UPLOAD], "1.3.0": [UPLOAD | {"yanked": True}]}),
        ("1.2.0.post1", {"1.2.0": [UPLOAD]}),
    ],
)
def test_pinned_files_an_exact_pin_newer_than_the_newest_stable_release_as_ahead_not_current(installed, releases):
    pins = [CorePin("index", f"heinzel-acme=={installed}", ref=f"=={installed}", name="heinzel-acme")]
    receipt = Receipt(pins, {"heinzel-acme": installed})
    found = PyPIPluginReleases(receipt, lambda url, timeout: {"releases": releases}).pinned(5.0)
    assert (found.newer, found.current, found.ahead) == ({}, [], {"heinzel-acme": "1.2.0"})


def test_pinned_files_an_installed_version_it_cannot_compare_as_ahead_so_it_stays():
    pins = [CorePin("index", "heinzel-acme==1.2.0", ref="==1.2.0", name="heinzel-acme")]
    receipt = Receipt(pins, {"heinzel-acme": "not-a-version"})
    found = PyPIPluginReleases(receipt, lambda url, timeout: {"releases": {"1.2.0": [UPLOAD]}}).pinned(5.0)
    assert (found.newer, found.current, found.ahead) == ({}, [], {"heinzel-acme": "1.2.0"})


def test_an_exactly_pinned_plugin_with_a_newer_release_is_held_with_the_update_that_moves_it():
    pins = [CorePin("index", "heinzel-clock==0.9.7"), CorePin("index", "heinzel-capped<2")]
    versions = {"heinzel-clock": "0.9.7", "heinzel-capped": "1.0.0"}
    latest = {"heinzel-clock": "0.9.8", "heinzel-capped": "2.0.0"}

    def fetch(url, timeout):
        return {"releases": {"0.9.7": [UPLOAD], latest[url.split("/")[-2]]: [UPLOAD]}}

    releases = PyPIPluginReleases(Receipt(pins, versions), fetch, requires=lambda name: [])
    news = releases.announceable(5.0, lambda release: True)
    assert news.releases == {}  # an exact pin never moves by itself
    assert news.held == [
        (
            "heinzel-clock 0.9.8 waits: it is pinned to 0.9.7; `hz system update` moves it and then it follows the "
            "package index."
        )
    ]  # a range the person wrote (<2) stays silent


# A first-party plugin installed from git before its releases went to PyPI moves to PyPI (kuvbh) ----------------------

OWN = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins"
OWN_API = "repos/helmut-hoffer-von-ankershoffen/heinzel-plugins"
WHEEL, SDIST = "1" * 64, "2" * 64


def own_pin(name):
    return CorePin("commit", f"{name} @ git+{OWN}@{OLD}#subdirectory=plugins/{name}", OLD, name, OWN, f"plugins/{name}")


def on_pypi(version, *digests):
    """PyPI's JSON for a plugin with one stable release `version` whose files have `digests`."""

    def fetch(url, timeout):
        if url.endswith(f"/{version}/json"):
            files = [{**UPLOAD, "digests": {"sha256": digest}} for digest in digests]
            return {"urls": files}
        return {"releases": {version: [UPLOAD]}}

    return fetch


def own_release(version, *digests, draft=False):
    """The plugin repository's GitHub Release `heinzel-weather/v<version>` with files of `digests`."""
    answers = {
        f"{OWN_API}/releases/tags/heinzel-weather/v{version}": {
            "draft": draft,
            "prerelease": False,
            "assets": [{"name": f"file-{d[:4]}", "digest": f"sha256:{d}"} for d in digests],
        },
        f"{OWN_API}/git/matching-refs/tags/heinzel-weather/v": [],
    }

    def get(path):
        if path not in answers:
            raise LookupError(path)
        return answers[path]

    return get


@pytest.mark.parametrize("installed", ["0.4.0", "0.5.0"])
def test_a_first_party_plugin_from_git_moves_to_its_release_on_pypi_when_the_files_are_its_github_release(installed):
    receipt = Receipt([own_pin("heinzel-weather")], {"heinzel-weather": installed})
    releases = PyPIPluginReleases(receipt, on_pypi("0.5.0", WHEEL, SDIST), github=own_release("0.5.0", WHEEL, SDIST))
    found = releases.pinned(5.0)
    assert found.to_index == {"heinzel-weather": PluginRelease("0.5.0", datetime(2026, 10, 1, 8, tzinfo=UTC))}
    assert (found.newer, found.current, found.unasked) == ({}, [], {})


@pytest.mark.parametrize(
    ("pin", "fetch", "github"),
    [
        pytest.param(
            own_pin("heinzel-weather"),
            on_pypi("0.5.0", WHEEL, "3" * 64),
            own_release("0.5.0", WHEEL, SDIST),
            id="file-not-released",
        ),
        pytest.param(
            own_pin("heinzel-weather"),
            on_pypi("0.5.0", WHEEL),
            own_release("0.5.0", WHEEL, draft=True),
            id="draft-release",
        ),
        pytest.param(own_pin("heinzel-weather"), on_pypi("0.5.0", WHEEL), own_release("0.4.9", WHEEL), id="no-release"),
        pytest.param(own_pin("heinzel-weather"), on_pypi("0.3.0", WHEEL), own_release("0.3.0", WHEEL), id="older"),
        pytest.param(own_pin("heinzel-weather"), on_pypi("0.5.0"), own_release("0.5.0"), id="no-files"),
        pytest.param(
            tagged_pin("heinzel-weather"), on_pypi("0.5.0", WHEEL), own_release("0.5.0", WHEEL), id="other-repo"
        ),
    ],
)
def test_a_plugin_stays_on_git_unless_pypi_has_the_very_files_of_its_first_party_release(pin, fetch, github):
    receipt = Receipt([pin], {"heinzel-weather": "0.4.0"})
    found = PyPIPluginReleases(receipt, fetch, github=github).pinned(5.0)
    assert found.to_index == {}


def test_the_plan_moves_a_first_party_plugin_from_git_to_the_package_index_keeping_its_settings():
    found = PinnedPlugins(to_index={"heinzel-weather": PluginRelease("0.5.0", None)})
    plan = plugin_plan(own_pin("heinzel-weather"), {"heinzel-weather": "0.4.0"}, found, {})
    assert (plan.action, plan.target, plan.moves_to) == ("update", "0.5.0", "heinzel-weather>=0.5.0")
    assert "on PyPI" in plan.detail
    same = plugin_plan(own_pin("heinzel-weather"), {"heinzel-weather": "0.5.0"}, found, {})
    assert (same.action, same.target, same.moves_to) == ("current", None, "heinzel-weather>=0.5.0")


def test_the_first_party_repositories_are_those_plugin_provenance_trusts():
    for owner, name in FIRST_PARTY:
        assert is_first_party(f"https://github.com/{owner}/{name}")
    assert is_first_party(OWN)
    assert not is_first_party(REPO)


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (LookupError("Not Found"), "Its repository can't be read."),
        (OSError("timed out"), "Its repository couldn't be reached just now."),
    ],
)
def test_a_repository_that_failed_is_unread_and_only_a_read_one_tags_nothing(error, why):
    class Failing(GitHub):
        def __call__(self, path):
            if path == f"{API}/git/matching-refs/tags/heinzel-weather/v":
                raise error
            return super().__call__(path)

    github = Failing({"heinzel-maps": []}, {})
    receipt = Receipt([tagged_pin("heinzel-weather"), tagged_pin("heinzel-maps")], {})
    news = PyPIPluginReleases(receipt, github=github, requires=lambda name: []).announceable(5.0, lambda r: True)
    assert (news.bare, news.unread, news.followed) == (["heinzel-maps"], {"heinzel-weather": why}, [])
