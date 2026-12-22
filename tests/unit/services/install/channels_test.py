"""What each update channel offers: one table of channel x installed version x published releases (ADR 0114)."""

import pytest
from packaging.version import Version

from heinzel.kernel import ReleaseCache
from heinzel.services.install._channels import Offer, label, offered, shown_version

pytestmark = pytest.mark.unit


def published(text):
    """`0.9.100?` is flagged and accepted, `0.9.100!` flagged and not accepted yet, anything else as its number says."""
    version = Version(text.rstrip("?!"))
    return Offer(version, flagged=text[-1] in "?!" or version.is_prerelease, sha256=text.rstrip("?!"))


OLD = ("0.9.98", "0.9.99rc26", "0.9.99rc27")
"""Today: Stable and the release candidates of the next version."""
NEW = ("0.9.99", "0.9.100?", "0.9.101!", "0.9.101.dev3", "0.9.100.dev31")
"""After the switch: Stable, a candidate on Beta, one still being tested, and builds."""
CAUGHT_UP = ("0.9.99", "0.9.100", "0.9.100.dev31")
"""The candidate became Stable: the same files, without the flag."""


@pytest.mark.parametrize(
    ("channel", "offers", "installed", "moves_to"),
    [
        ("stable", OLD, "0.9.97", "0.9.98"),
        ("stable", OLD, "0.9.98", None),
        ("stable", OLD, "0.9.99rc27", None),
        ("stable", NEW, "0.9.98", "0.9.99"),
        ("stable", NEW, "0.9.99rc27", "0.9.99"),
        ("stable", NEW, "0.9.100", None),  # left Beta: waits
        ("stable", NEW, "0.9.100.dev31", None),  # left Dev: waits
        ("stable", CAUGHT_UP, "0.9.100.dev31", "0.9.100"),
        ("beta", OLD, "0.9.97", "0.9.98"),
        ("beta", OLD, "0.9.98", None),  # an rcN has no plain number
        ("beta", OLD, "0.9.99rc27", None),
        ("beta", NEW, "0.9.98", "0.9.100"),
        ("beta", NEW, "0.9.99rc27", "0.9.100"),
        ("beta", NEW, "0.9.99", "0.9.100"),
        ("beta", NEW, "0.9.100.dev31", "0.9.100"),
        ("beta", NEW, "0.9.100", None),  # 0.9.101 is not accepted yet
        ("beta", NEW, "0.9.101.dev3", None),  # left Dev: waits
        ("beta", CAUGHT_UP, "0.9.99", "0.9.100"),
        ("edge", OLD, "0.9.98", "0.9.99rc27"),
        ("edge", OLD, "0.9.99rc26", "0.9.99rc27"),
        ("edge", OLD, "0.9.99rc27", None),
        ("edge", NEW, "0.9.98", "0.9.101.dev3"),
        ("edge", NEW, "0.9.99rc27", "0.9.101.dev3"),
        ("edge", NEW, "0.9.100", "0.9.101.dev3"),
        ("edge", NEW, "0.9.101.dev3", None),
        ("edge", CAUGHT_UP, "0.9.100.dev31", "0.9.100"),
        ("edge", ("0.9.99rc9", "0.9.99rc10"), "0.9.99rc9", "0.9.99rc10"),  # numbers, not text
        ("edge", ("0.9.99", "0.9.100.dev9", "0.9.100.dev10"), "0.9.99", "0.9.100.dev10"),
    ],
)
def test_what_each_channel_moves_an_installation_to(channel, offers, installed, moves_to):
    accepted = {offer.rstrip("?") for offer in offers if not offer.endswith("!")}
    found = next(offered(channel, map(published, offers), lambda v: v if v in accepted else None), None)
    newer = found is not None and found.version > Version(installed)
    assert (str(found.version) if newer else None) == moves_to


@pytest.mark.parametrize("digest", [None, "", "another"])
def test_a_flagged_final_counts_only_with_its_own_wheel_accepted(digest):
    offers = [published("0.9.100?"), published("0.9.99")]
    for channel in ("beta", "edge"):
        assert str(next(offered(channel, offers, lambda _v: digest)).version) == "0.9.99"


def test_a_local_build_is_never_offered():
    assert list(offered("edge", [Offer(Version("0.9.99+local"))], lambda _v: None)) == []


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("0.9.100.dev31", "0.9.100-dev.31"),
        ("v0.9.100.dev31", "v0.9.100-dev.31"),
        ("Updated hz 0.9.99 → 0.9.100.dev0.", "Updated hz 0.9.99 → 0.9.100-dev.0."),
        ("0.9.99rc27", "0.9.99rc27"),
        ("0.9.100", "0.9.100"),
        ("uvx --from heinzel==0.9.100.dev31", "uvx --from heinzel==0.9.100.dev31"),
        ("https://example.invalid/v0.9.100.dev31/heinzel-0.9.100.dev31-py3-none-any.whl",) * 2,
    ],
)
def test_people_read_a_build_with_dashes_and_tools_read_the_file_form(text, shown):
    assert shown_version(text) == shown


def test_the_stored_word_edge_reads_dev():
    assert [label(name) for name in ("stable", "beta", "edge", "main")] == ["stable", "Beta", "Dev", "main"]


@pytest.mark.parametrize(
    ("seen_on", "latest", "asked", "news"),
    [
        ("stable", "0.9.99", "stable", True),
        ("beta", "0.9.100", "beta", True),
        ("beta", "0.9.100", "edge", True),
        ("beta", "0.9.100", "stable", False),  # just went back to Stable: the candidate is no news there
        ("edge", "0.9.100.dev3", "beta", False),
        ("edge", "0.9.100.dev3", "edge", True),
    ],
)
def test_the_cached_release_is_news_only_where_the_channel_takes_it(tmp_path, seen_on, latest, asked, news):
    cache = ReleaseCache(tmp_path)
    cache.remember(latest, channel=seen_on)
    cache.stamp(error="offline")  # a failed look keeps where it was seen
    assert cache.newer_than("0.9.98", asked) == (latest if news else None)
