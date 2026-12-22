import json
import logging
import urllib.parse

import pytest

from heinzel.modules.system import _github
from heinzel.modules.system._release_pages import MAX_REQUESTS, ReleasePages
from heinzel.modules.system._service import NEWEST, PAGE_SIZE, GitHubReleases

pytestmark = pytest.mark.unit


class Releases:
    """GitHub's release list, served by page as GitHub does; `bodies` are the notes, newest release first."""

    def __init__(self, bodies: list[str]) -> None:
        count = len(bodies)
        self.items = [
            {"tag_name": f"v1.{count - index}.0", "body": body, "draft": False, "prerelease": False}
            for index, body in enumerate(bodies)
        ]
        self.asked: list[tuple[int, int]] = []

    def open(self, request, timeout):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
        size, page = int(query["per_page"][0]), int(query["page"][0])
        self.asked.append((size, page))
        return json.dumps(self.items[(page - 1) * size : page * size]).encode()[: _github.MAX_BYTES + 1]


@pytest.fixture
def serve(monkeypatch):
    def start(bodies):
        releases = Releases(bodies)
        monkeypatch.setattr(_github, "_open", releases.open)
        return releases

    return start


def versions(notes):
    return [note.version for note in notes]


def test_a_page_over_the_limit_is_read_in_halves_with_the_same_result(serve):
    small = serve(["short"] * 40)
    expected = versions(GitHubReleases("org/heinzel").newer_than("1.0.0", 5))
    assert small.asked == [(PAGE_SIZE, 1), (PAGE_SIZE, 2), (PAGE_SIZE, 3)]
    big = serve(["x" * 100_000] * PAGE_SIZE + ["short"] * (40 - PAGE_SIZE))
    assert versions(GitHubReleases("org/heinzel").newer_than("1.0.0", 5)) == expected
    assert len(expected) == 40
    assert big.asked == [(16, 1), (8, 1), (8, 2), (16, 2), (16, 3)]


def test_one_huge_release_is_skipped_and_logged_and_the_others_are_kept(serve, caplog):
    bodies = ["short"] * 20
    bodies[2] = "x" * (_github.MAX_BYTES + 1)
    releases = serve(bodies)
    with caplog.at_level(logging.WARNING):
        found = versions(GitHubReleases("org/heinzel").newer_than("1.0.0", 5))
    assert found == [f"1.{minor}.0" for minor in range(20, 0, -1) if minor != 18]
    assert (1, 3) in releases.asked
    assert "system.release.skipped" in caplog.text


@pytest.mark.parametrize("prereleases", [False, True])
def test_the_highest_version_survives_a_page_over_the_limit(serve, prereleases):
    releases = serve(["x" * 60_000] * NEWEST)
    assert GitHubReleases("org/heinzel").highest_version(5, prereleases=prereleases) == f"1.{NEWEST}.0"
    assert releases.asked == [(32, 1), (16, 1), (16, 2)]


def test_a_short_half_ends_the_list_without_another_request(serve):
    releases = serve(["x" * 400_000] * 3)
    assert len(ReleasePages("org/heinzel", 5).read(1, 8)) == 3
    assert releases.asked == [(8, 1), (4, 1), (2, 1), (2, 2)]


def test_the_requests_of_one_question_are_bounded(serve):
    releases = serve(["x" * (_github.MAX_BYTES + 1)] * 64)
    with pytest.raises(ValueError, match="too large to read in"):
        GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert len(releases.asked) == MAX_REQUESTS
