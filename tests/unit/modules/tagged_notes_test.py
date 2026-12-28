"""What newer releases bring, read at their tags: no request there counts against GitHub's hourly limit (bead rx0av)."""

import urllib.error
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from packaging.version import Version

from heinzel import HeinzelError
from heinzel.kernel import Installation, Progress
from heinzel.modules.system import _github, _release_index, _tagged_notes
from heinzel.modules.system._release_index import IndexRelease
from heinzel.modules.system._service import DEFAULT_REPOSITORY, GitHubReleases
from heinzel.modules.system.changelog import ChangelogSettings, changelog

pytestmark = pytest.mark.unit

LISTED = ("1.0.0", "1.1.0", "1.2.0rc1", "1.2.0rc2")
ENTRY = "- **{0}** ([#1](https://github.com/org/x/pull/1))"


def section(version: str, *entries: str) -> str:
    lines = "\n".join(ENTRY.format(entry) for entry in entries)
    return f"## [{version}](https://x.example) - 2026-12-25\n\nA summary.\n\n### Bug fixes\n\n{lines}\n\n"


# A candidate's changelog repeats everything since the last final release.
CHANGELOGS = {
    "1.0.0": "# Changelog\n\n" + section("1.0.0", "old"),
    "1.1.0": "# Changelog\n\n" + section("1.1.0", "eleven") + section("1.0.0", "old"),
    "1.2.0rc1": "# Changelog\n\n" + section("1.2.0rc1", "one") + section("1.1.0", "eleven"),
    "1.2.0rc2": "# Changelog\n\n" + section("1.2.0rc2", "one", "two") + section("1.1.0", "eleven"),
}


@pytest.fixture
def tags(monkeypatch):
    """The changelogs at the release tags; what was read is recorded, and `missing` ones answer 404."""
    seen = SimpleNamespace(urls=[], missing=set())

    def answer(url: str, _timeout: float) -> bytes:
        seen.urls.append(url)
        version = url.split("/v", 1)[1].split("/", 1)[0]
        if version in seen.missing:
            msg = "not found"
            raise urllib.error.URLError(msg)
        return CHANGELOGS[version].encode()

    def listed(_document: object) -> list[IndexRelease]:
        moment = datetime(2026, 12, 25, 8, tzinfo=UTC)
        return [IndexRelease(Version(version), "a" * 64, moment) for version in reversed(LISTED)]

    monkeypatch.setattr(_tagged_notes, "_open", answer)
    monkeypatch.setattr(_release_index, "project", lambda _timeout, _cache: {})
    monkeypatch.setattr(_release_index, "releases", listed)
    return seen


def releases(channel: str, newest: str | Exception, cache=None):
    def latest(_timeout: float) -> tuple[str, None]:
        if isinstance(newest, Exception):
            raise newest
        return newest, None

    return SimpleNamespace(repository="org/x", channel=channel, cache_dir=cache, latest=latest)


def read(source, installed: str) -> dict[str, str] | None:
    notes = _tagged_notes.newer(source, Version(installed), 5, lambda text, _page: text)
    return None if notes is None else {note.version: note.notes for note in notes}


def test_stable_reads_each_final_release_and_no_candidate(tags):
    [(version, notes)] = read(releases("stable", "1.1.0"), "1.0.0").items()
    assert version == "1.1.0"
    assert notes.startswith("A summary.")
    assert "eleven" in notes
    assert "old" not in notes
    assert all(url.startswith("https://raw.githubusercontent.com/org/x/v") for url in tags.urls)


def test_dev_says_of_each_build_only_what_that_build_brought(tags):
    found = read(releases("dev", "1.2.0rc2"), "1.1.0")
    assert found == {
        "1.2.0rc2": f"### Bug fixes\n\n{ENTRY.format('two')}",
        "1.2.0rc1": f"### Bug fixes\n\n{ENTRY.format('one')}",
    }


def test_dev_goes_by_the_index_when_the_channels_list_is_refused(tags):
    refused = releases("dev", _github.RateLimitedError(None, authenticated=False))
    assert list(read(refused, "1.2.0rc1")) == ["1.2.0rc2"]


def test_a_release_without_readable_notes_stays_in_the_list_and_none_at_all_is_no_answer(tags):
    tags.missing = {"1.2.0rc2"}
    assert read(releases("dev", "1.2.0rc2"), "1.1.0")["1.2.0rc2"] == ""
    tags.missing = set(LISTED)
    assert read(releases("dev", "1.2.0rc2"), "1.1.0") is None


def test_notes_read_once_are_kept_and_a_broken_cache_is_no_harm(tags, tmp_path):
    source = releases("dev", "1.2.0rc2", tmp_path)
    first = read(source, "1.1.0")
    asked = len(tags.urls)
    assert read(source, "1.1.0") == first
    assert len(tags.urls) == asked
    (tmp_path / _release_index.CACHE_FOLDER / _tagged_notes.FILENAME).write_text("{broken", encoding="utf-8")
    assert read(source, "1.1.0") == first


def test_nothing_newer_reads_nothing_and_an_index_out_of_reach_is_no_answer(tags, monkeypatch):
    assert read(releases("stable", "1.1.0"), "1.1.0") == {}
    assert tags.urls == []

    def offline(_timeout: float, _cache: object) -> dict[str, object]:
        msg = "offline"
        raise OSError(msg)

    monkeypatch.setattr(_release_index, "project", offline)
    assert read(releases("stable", "1.1.0"), "1.0.0") is None


def test_only_the_official_repository_is_read_at_its_tags(tags, monkeypatch):
    monkeypatch.setattr(GitHubReleases, "latest", lambda _self, _timeout: ("1.1.0", None))
    assert [note.version for note in GitHubReleases(DEFAULT_REPOSITORY).newer_than("1.0.0", 5)] == ["1.1.0"]
    tags.urls.clear()
    monkeypatch.setattr(_github, "_open", lambda _request, _timeout: b"[]")
    assert GitHubReleases("somebody/heinzel").newer_than("1.0.0", 5) == []
    assert tags.urls == []


def test_a_used_up_limit_says_when_it_ends_and_where_to_read_meanwhile(tags, monkeypatch, tmp_path):
    def refuse(*_args: object) -> object:
        raise _github.RateLimitedError(1_798_188_000, authenticated=False)

    monkeypatch.setattr(GitHubReleases, "newer_than", refuse)
    kernel = SimpleNamespace(fresh_settings=lambda: SimpleNamespace(update_channel="dev", cache_dir=None))
    with pytest.raises(HeinzelError, match=r"takes no more questions from this network until \d\d:\d\d") as raised:
        changelog(
            Installation(Progress(), prefix=tmp_path, uv="uv"), ChangelogSettings(github_token=None), kernel, newer=True
        )
    assert "when online" not in str(raised.value)
    assert f"https://github.com/{DEFAULT_REPOSITORY}/releases" in str(raised.value)


def test_a_candidates_notes_leave_the_lists_of_the_versions_before_it_with_those():
    from heinzel.modules.system._tagged_notes import own_news

    before = "### What is new\n\nSmall repairs.\n\n### 🐛 Bug fixes\n\n- Old (#1)"
    notes = (
        "### What is new\n\nChanges: 0000002\n\n#### 0.9.99rc1 - 2026-12-24\n\n- Written by hand since then.\n\n"
        "### 🐛 Bug fixes\n\n- Old (#1)\n- New (#2)"
    )
    assert own_news(notes, before) == "### 🐛 Bug fixes\n\n- New (#2)"
