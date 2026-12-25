"""On Dev, a new release of a followed or first-party plugin installs at once; everything else waits (ADR 0137).

Amended 18 Dec (owner): no wait on Dev for a new release, and no build attestation asked. A first-party release from
PyPI must still be exactly the files of the published GitHub Release of the plugin repository; a tagged release still
needs its published GitHub Release and a commit that says its version. Stable is unchanged: every release waits.
"""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel.kernel import CorePin, Installation, PluginRelease
from heinzel.modules.system.plugin._sources import PluginSource
from heinzel.modules.system.updater import _adapter_tags
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import AgeGate
from tests._local_time import local
from tests.unit.runtime.updater.plugin_releases_test import API as TAG_API
from tests.unit.runtime.updater.plugin_releases_test import NEW, TAGGED, tagged_pin, weather
from tests.unit.runtime.updater.plugin_releases_test import GitHub as TaggedGitHub
from tests.unit.runtime.updater.plugin_releases_test import Receipt as TaggedReceipt

pytestmark = pytest.mark.unit
NAME = "heinzel-weather"
WHEEL, SDIST = "1" * 64, "2" * 64
UPLOADED = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
NOW = UPLOADED + timedelta(minutes=4)
API = "repos/helmut-hoffer-von-ankershoffen/heinzel-plugins"


class Receipt(Installation):
    def __init__(self):
        """Only what announcing reads: the plugin pins and their versions."""

    def plugin_pins(self):
        return [CorePin("index", NAME)]

    def installed_versions(self, names):
        return {NAME: "0.4.0"} if NAME in names else {}


def pypi(*digests, uploaded=UPLOADED):
    """PyPI's JSON for `heinzel-weather` 0.5.0 with files of `digests`, uploaded at `uploaded`."""
    files = [{"upload_time_iso_8601": uploaded.isoformat(), "yanked": False, "digests": {"sha256": d}} for d in digests]

    def fetch(url, timeout):
        if url.endswith("/0.5.0/json"):
            return {"urls": files, "info": {"requires_dist": []}}
        return {"releases": {"0.4.0": files, "0.5.0": files}}

    return fetch


class GitHub:
    """The first-party plugin repository's Releases, by API path; it has no attestation store."""

    def __init__(self, *assets, draft=False, prerelease=False):
        self.asked = []
        self.answers = {
            f"{API}/releases/tags/{NAME}/v0.5.0": {
                "draft": draft,
                "prerelease": prerelease,
                "published_at": UPLOADED.isoformat(),
                "assets": [{"name": f"file-{d[:4]}", "digest": f"sha256:{d}"} for d in assets],
            }
        }

    def __call__(self, path):
        self.asked.append(path)
        key = path.split("?")[0]
        if key not in self.answers:
            raise LookupError(path)
        return self.answers[key]


def news(github, *, dev=True, fetch=None):
    releases = PyPIPluginReleases(Receipt(), fetch or pypi(WHEEL, SDIST), github=github, requires=lambda name: [])
    return releases.announceable(5.0, AgeGate(24, NOW, dev=dev))


def test_on_dev_a_first_party_release_is_announced_at_once_without_an_attestation():
    github = GitHub(WHEEL, SDIST)
    found = news(github)
    assert found.releases == {NAME: PluginRelease("0.5.0", UPLOADED, attested_until=UPLOADED)}
    assert found.held == []  # no "not accepted yet" line for a release that moves now
    assert not [path for path in github.asked if "/attestations/" in path]  # no attestation is asked


def test_on_dev_a_third_party_release_waits_the_minimum_age():
    github = GitHub()
    github.answers.clear()  # the first-party repository never released it
    found = news(github)
    assert found.releases == {}
    assert found.held == [
        f"{NAME} 0.5.0 waits: it is under 24 hours old; it installs itself from {local('2026-12-14 09:00')}."
    ]


def test_on_stable_a_first_party_release_waits_and_github_is_not_asked():
    github = GitHub(WHEEL, SDIST)
    found = news(github, dev=False)
    assert found.releases == {}
    assert len(found.held) == 1
    assert github.asked == []


def test_on_dev_a_release_already_old_enough_is_not_asked_about_its_github_release():
    github = GitHub()
    found = news(github, fetch=pypi(WHEEL, uploaded=NOW - timedelta(days=2)))
    assert list(found.releases) == [NAME]
    assert github.asked == []


@pytest.mark.parametrize("flag", ["draft", "prerelease"])
def test_on_dev_a_draft_or_pre_release_github_release_is_never_eligible_at_once(flag):
    found = news(GitHub(WHEEL, SDIST, **{flag: True}))
    assert found.releases == {}


def test_on_dev_pypi_files_the_github_release_does_not_have_wait():
    found = news(GitHub(WHEEL), fetch=pypi(WHEEL, SDIST))
    assert found.releases == {}


def test_the_cutoff_is_the_last_checked_upload_and_a_release_without_upload_times_waits():
    later = UPLOADED + timedelta(seconds=7)
    files = [
        {"upload_time_iso_8601": t.isoformat(), "yanked": False, "digests": {"sha256": d}}
        for t, d in ((UPLOADED, WHEEL), (later, SDIST))
    ]
    releases = PyPIPluginReleases(
        Receipt(), lambda url, timeout: {"urls": files}, github=GitHub(WHEEL, SDIST), requires=lambda n: []
    )
    assert releases.released_until(NAME, "0.5.0", 5.0) == later
    files[0] = {**files[0], "upload_time_iso_8601": "garbage"}
    assert releases.released_until(NAME, "0.5.0", 5.0) is None


def test_a_plan_carries_the_cutoff_of_an_at_once_plugin_only(tmp_path):
    from heinzel.modules.system.updater._announced import cutoffs

    stamped = [
        "heinzel-weather@2026-12-13T09:00:00.400+00:00",
        "heinzel-maps@2026-12-13T09:00:00+00:00",
        "bad@x",
        "other@2026-12-13T09:00:00+00:00",
    ]
    found = cutoffs(stamped, ["heinzel-weather==0.5.0", "heinzel-maps==1.0.0", "bad==1"])
    assert found == {
        "heinzel-weather": datetime(2026, 12, 13, 9, 0, 1, tzinfo=UTC),
        "heinzel-maps": datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
    }
    assert (
        cutoffs(["heinzel-weather@2026-12-13T09:00:00"], ["heinzel-weather==0.5.0"]) == {}
    )  # no zone: dropped, closed


OWNER = "helmut-hoffer-von-ankershoffen"


@pytest.mark.parametrize(
    ("owner", "repository", "permitted"),
    [
        (OWNER, "heinzel-plugins", True),
        (OWNER.upper(), "Heinzel-Plugins.git", True),
        (OWNER, "heinzel-plugins.git.git", False),
        (OWNER.replace("k", "\N{KELVIN SIGN}"), "heinzel-plugins", False),
    ],
)
def test_dev_owner_matches_the_ascii_repository_after_removing_the_clone_suffix_once(owner, repository, permitted):
    source = PluginSource(kind="git", name=None, url=f"https://github.com/{owner}/{repository}")
    assert _adapter_tags.owned(source.github) is permitted
    assert _adapter_tags.owned(source.github, allowed=_adapter_tags.REPOSITORIES) is permitted


def own_pin(repository):
    """`heinzel-weather` pinned to a commit of the maintainer's `repository`, as heinzel-hm and heinzel-acme are."""
    pin = tagged_pin(NAME)
    url = f"https://github.com/{OWNER}/{repository}"
    return CorePin(
        "commit",
        pin.requirement.replace(pin.git, url),
        ref=pin.ref,
        name=NAME,
        git=url,
        subdirectory=pin.subdirectory,
    )


def followed(*, dev, now=TAGGED + timedelta(minutes=1), version="0.4.1", released=True, repository="heinzel-media"):
    """A plugin pinned to a GitHub commit whose repository tagged 0.4.1 a minute ago: what the Pro saw on 18 Dec.

    `repository` is the maintainer's repository it comes from; None: a third party's (`acme-example`).
    """
    github = TaggedGitHub({NAME: [("0.4.1", NEW[NAME])]}, weather(version=version))
    if not released:
        del github.answers[f"{TAG_API}/releases/tags/{NAME}/v0.4.1"]
    pin = tagged_pin(NAME)
    if repository is not None:
        own = f"repos/{OWNER}/{repository}"
        github.answers = {key.replace(TAG_API, own): answer for key, answer in github.answers.items()}
        pin = own_pin(repository)
    receipt = TaggedReceipt([pin], {NAME: "0.4.0"})
    releases = PyPIPluginReleases(receipt, github=github, requires=lambda name: [])
    return releases.announceable(5.0, AgeGate(24, now, dev=dev))


WAITS = f"{NAME} 0.4.1 waits: it is under 24 hours old; it installs itself from {local('2026-10-21 08:00')}."


@pytest.mark.parametrize("repository", ["heinzel-media", "heinzel-acme", "heinzel-plugins", "Heinzel-Media"])
def test_on_dev_a_new_release_of_a_plugin_from_the_maintainers_repositories_installs_at_once(repository):
    found = followed(dev=True, repository=repository)
    assert found.releases == {NAME: PluginRelease("0.4.1", TAGGED, commit=NEW[NAME])}  # no cutoff: it is no index file
    assert (found.held, found.followed) == ([], [NAME])


@pytest.mark.parametrize("repository", [None, "heinzel-media-fork", "heinzel-acme-x", "heinzel-med"])
def test_on_dev_a_followed_plugin_from_any_other_repository_waits_its_24_hours(repository):
    found = followed(dev=True, repository=repository)
    assert found.releases == {}
    assert found.held == [WAITS]
    assert found.followed == [NAME]  # still followed: it updates once old enough
    assert list(followed(dev=True, repository=repository, now=TAGGED + timedelta(hours=24)).releases) == [NAME]


def test_on_stable_a_new_release_of_a_followed_plugin_waits_its_24_hours():
    found = followed(dev=False)
    assert found.releases == {}
    assert found.held == [WAITS]
    assert list(followed(dev=False, now=TAGGED + timedelta(hours=24)).releases) == [NAME]


def test_on_dev_a_followed_plugins_tag_still_needs_its_github_release_and_a_commit_saying_its_version():
    unreleased = followed(dev=True, released=False)
    assert unreleased.releases == {}
    assert unreleased.held == [f"{NAME} 0.4.1 waits: its release tag has no published GitHub Release."]
    other = followed(dev=True, version="0.4.0")
    assert other.releases == {}
    assert other.held == [f"{NAME} 0.4.1 waits: its tag names a commit that doesn't say that version."]
