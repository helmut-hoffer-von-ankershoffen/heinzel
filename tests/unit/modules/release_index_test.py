"""hz's newest release comes from PyPI and github.com first, so a used-up anonymous GitHub API limit never blinds it."""

import email.message
import io
import json
import urllib.error
from datetime import UTC, datetime

import pytest

from heinzel.modules.system import _github, _release_index
from heinzel.modules.system._service import DEFAULT_REPOSITORY, RELEASE_WHEELS, GitHubReleases

pytestmark = pytest.mark.unit

STORAGE = "https://release-assets.githubusercontent.com/github-production-release-asset/1/x"


def digest(version: str) -> str:
    return (version.encode().hex() * 64)[:64]


def document(*versions: str, yanked: tuple[str, ...] = ()) -> dict[str, object]:
    return {
        "info": {"version": "0.9.98"},
        "releases": {
            version: [
                {
                    "filename": f"heinzel-{version}-py3-none-any.whl",
                    "yanked": version in yanked,
                    "digests": {"sha256": digest(version)},
                    "upload_time_iso_8601": "2026-12-18T10:17:03.900308Z",
                },
                {"filename": f"heinzel-{version}.tar.gz", "yanked": False, "digests": {"sha256": "0" * 64}},
            ]
            for version in versions
        },
    }


class FakePyPI:
    """PyPI's JSON API with an ETag: an unchanged document answers 304 to a request that names its ETag."""

    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = answer
        self.requests: list[tuple[str, str | None]] = []

    def get(self, url: str, etag: str | None, timeout: float) -> tuple[int, str | None, bytes]:
        self.requests.append((url, etag))
        body = json.dumps(self.answer).encode()
        tag = f'"{hash(body)}"'
        return (304, etag, b"") if etag == tag else (200, tag, body)


class FakeGitHubCom:
    """github.com: a public release's wheel redirects to storage, Latest to its tag page, anything else answers 404."""

    def __init__(self, *public: str, latest: str | None = "0.9.98") -> None:
        self.public = set(public)
        self.latest = latest
        self.heads: list[str] = []

    def head(self, url: str, timeout: float) -> tuple[int, str]:
        self.heads.append(url)
        if url == f"https://github.com/{DEFAULT_REPOSITORY}/releases/latest" and self.latest is not None:
            return 302, f"https://github.com/{DEFAULT_REPOSITORY}/releases/tag/v{self.latest}"
        version = url.removeprefix(RELEASE_WHEELS).split("/", 1)[0]
        if version in self.public:
            return 302, STORAGE
        error = urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), io.BytesIO())
        error.close()  # as `_github._head` closes it
        raise OSError(error)


class RateLimitedApi:
    """api.github.com as it answers once the address's 60 anonymous requests are used up: 403, 0 remaining."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def open(self, request: object, timeout: float) -> object:
        url = request.full_url  # type: ignore[attr-defined]
        self.urls.append(url)
        headers = email.message.Message()
        headers["X-RateLimit-Remaining"] = "0"
        headers["X-RateLimit-Reset"] = "1797593520"
        raise urllib.error.HTTPError(url, 403, "rate limit exceeded", headers, io.BytesIO(b"{}"))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> RateLimitedApi:
    fake = RateLimitedApi()
    monkeypatch.setattr(_github.urllib.request, "build_opener", lambda *handlers: fake)
    _github._CONDITIONAL.clear()
    return fake


@pytest.fixture
def pypi(monkeypatch: pytest.MonkeyPatch) -> FakePyPI:
    fake = FakePyPI(document("0.9.97", "0.9.98", "0.9.99rc6", "0.9.99rc7", "0.9.99rc8"))
    monkeypatch.setattr(_release_index, "_get", fake.get)
    return fake


@pytest.fixture
def web(monkeypatch: pytest.MonkeyPatch) -> FakeGitHubCom:
    fake = FakeGitHubCom("0.9.97", "0.9.98", "0.9.99rc6", "0.9.99rc7")  # rc8 is still a draft
    monkeypatch.setattr(_github, "_head", fake.head)
    return fake


def test_stable_finds_the_newest_final_release_on_pypi_while_the_api_is_rate_limited(api, pypi, web, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path)
    assert releases.highest_version(5, prereleases=False) == "0.9.98"
    assert all("/releases/tags/v0.9.98" in url for url in api.urls)  # at most the one cached publication question


def test_edge_finds_the_newest_public_candidate_with_pypis_digest_while_the_api_is_rate_limited(
    api, pypi, web, tmp_path
):
    release = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path).edge_release(5)
    assert (release.version, release.sha256) == ("0.9.99rc7", digest("0.9.99rc7"))  # rc8 is no public release yet
    assert release.wheel == f"{RELEASE_WHEELS}0.9.99rc7/heinzel-0.9.99rc7-py3-none-any.whl"
    assert release.published_at is None  # unknown while the limit is used up: too new for the age gate


def test_a_yanked_release_never_counts(api, pypi, web, tmp_path):
    pypi.answer = document("0.9.98", "0.9.99rc7", yanked=("0.9.99rc7",))
    assert GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path).edge_release(5).version == "0.9.98"


def test_the_publication_moment_is_asked_once_and_kept_on_disk(monkeypatch, pypi, web, tmp_path):
    asked: list[str] = []

    def get_json(url, token, timeout):
        asked.append(url)
        assert token is None
        return {
            "tag_name": "v0.9.99rc7",
            "prerelease": True,
            "draft": False,
            "published_at": "2026-12-18T10:14:48Z",
            "assets": [{"name": "heinzel-0.9.99rc7-py3-none-any.whl", "digest": f"sha256:{digest('0.9.99rc7')}"}],
        }

    monkeypatch.setattr(_github, "get_json", get_json)
    first = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path).edge_release(5)
    second = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path).edge_release(5)
    assert first.published_at == second.published_at == datetime(2026, 12, 18, 10, 14, 48, tzinfo=UTC)
    assert len(asked) == 1
    assert pypi.requests[1][1] is not None  # the second PyPI request named the ETag of the first answer


@pytest.mark.parametrize(
    "answer",
    [
        {"tag_name": "v0.9.99rc7", "draft": True},
        {
            "tag_name": "v0.9.99rc7",
            "prerelease": True,
            "assets": [{"name": "heinzel-0.9.99rc7-py3-none-any.whl", "digest": f"sha256:{'f' * 64}"}],
        },
    ],
)
def test_when_the_api_answers_its_rules_still_hold(monkeypatch, pypi, web, tmp_path, answer):
    """A draft or a wheel whose digest differs from PyPI's is not followed: the REST API's own list decides."""
    lists: list[str] = []

    def get_json(url, token, timeout):
        if "/releases/tags/" in url:
            return answer
        lists.append(url)
        return []

    monkeypatch.setattr(_github, "get_json", get_json)
    releases = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path)
    with pytest.raises(ValueError, match="no published release to follow"):
        releases.edge_release(5)
    assert lists  # it fell back to the REST API's list instead of trusting PyPI


def test_the_edge_wheel_is_asked_again_without_the_api_and_a_withdrawn_one_raises(api, pypi, web, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path)
    assert releases.edge_wheel("0.9.99rc7", 5).sha256 == digest("0.9.99rc7")
    pypi.answer = document("0.9.99rc7", yanked=("0.9.99rc7",))
    with pytest.raises(ValueError, match="not published"):
        releases.edge_wheel("0.9.99rc7", 5)
    with pytest.raises(ValueError, match="not published"):
        releases.edge_wheel("0.9.99rc8", 5)  # on PyPI, but GitHub shows only a draft
    assert api.urls == []


def test_another_repository_never_asks_pypi(api, pypi, web, tmp_path):
    releases = GitHubReleases("someone/heinzel", cache_dir=tmp_path)
    with pytest.raises(_github.RateLimitedError):
        releases.highest_version(5)
    assert pypi.requests == []


def test_pypi_unreachable_falls_back_to_the_api(monkeypatch, web, tmp_path):
    monkeypatch.setattr(_github, "get_json", lambda url, token, timeout: [{"tag_name": "v0.9.96"}])
    assert GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path).highest_version(5) == "0.9.96"


def test_an_unchanged_pypi_document_comes_from_disk(monkeypatch, tmp_path):
    answers = iter([(200, '"a"', json.dumps(document("1.0.0")).encode()), (304, '"a"', b"")])
    seen: list[str | None] = []

    def get(url, etag, timeout):
        seen.append(etag)
        return next(answers)

    monkeypatch.setattr(_release_index, "_get", get)
    first = _release_index.project(5, tmp_path)
    again = _release_index.project(5, tmp_path)
    assert again == first
    assert seen == [None, '"a"']


def test_a_held_final_release_is_never_chosen_while_the_api_is_rate_limited(api, pypi, web, tmp_path):
    """0.9.99 is on PyPI and public, but GitHub may flag it pre-release (held for acceptance): only Latest counts."""
    pypi.answer = document("0.9.98", "0.9.99rc7", "0.9.99")
    web.public.add("0.9.99")
    assert GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path).highest_version(5) == "0.9.98"  # Latest
    assert GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path).edge_release(5).version == "0.9.99rc7"
    edge = GitHubReleases(DEFAULT_REPOSITORY, "edge", tmp_path)
    with pytest.raises(ValueError, match="can't be confirmed"):
        edge.edge_wheel("0.9.99", 5)


def test_without_latest_a_rate_limited_stable_lookup_fails_closed_and_says_why(api, pypi, web, tmp_path):
    web.latest = None  # github.com's redirect can't tell either
    releases = GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path)
    with pytest.raises(_github.RateLimitedError, match="request limit is used up"):
        releases.highest_version(5)


def test_a_final_release_the_api_flags_as_held_is_passed_over(monkeypatch, pypi, web, tmp_path):
    pypi.answer = document("0.9.98", "0.9.99")
    web.public.add("0.9.99")

    def get_json(url, token, timeout):
        version = url.rsplit("/v", 1)[1]
        return {"tag_name": f"v{version}", "draft": False, "prerelease": version == "0.9.99"}

    monkeypatch.setattr(_github, "get_json", get_json)
    assert GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path).highest_version(5) == "0.9.98"
