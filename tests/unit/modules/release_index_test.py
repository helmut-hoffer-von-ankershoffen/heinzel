"""hz's newest release comes from PyPI and github.com first, so a used-up anonymous GitHub API limit never blinds it."""

import email.message
import io
import json
import urllib.error
from datetime import UTC, datetime, timedelta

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


def test_dev_finds_the_newest_public_candidate_with_pypis_digest_while_the_api_is_rate_limited(
    api, pypi, web, tmp_path
):
    release = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5)
    assert (release.version, release.sha256) == ("0.9.99rc7", digest("0.9.99rc7"))  # rc8 is no public release yet
    assert release.wheel == f"{RELEASE_WHEELS}0.9.99rc7/heinzel-0.9.99rc7-py3-none-any.whl"
    assert release.published_at is None  # unknown while the limit is used up: too new for the age gate


def test_a_yanked_release_never_counts(api, pypi, web, tmp_path):
    pypi.answer = document("0.9.98", "0.9.99rc7", yanked=("0.9.99rc7",))
    assert GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5).version == "0.9.98"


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
    first = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5)
    second = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5)
    assert first.published_at == second.published_at == datetime(2026, 12, 18, 10, 14, 48, tzinfo=UTC)
    assert len([url for url in asked if "/releases/tags/" in url]) == 1
    assert len([url for url in asked if "/releases?" in url]) == 1  # the list for builds and candidates, kept too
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
    releases = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    with pytest.raises(ValueError, match="no published release to follow"):
        releases.dev_release(5)
    assert lists  # it fell back to the REST API's list instead of trusting PyPI


def test_the_dev_wheel_is_asked_again_without_the_api_and_a_withdrawn_one_raises(api, pypi, web, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    assert releases.release_wheel("0.9.99rc7", 5).sha256 == digest("0.9.99rc7")
    pypi.answer = document("0.9.99rc7", "0.9.99rc8", yanked=("0.9.99rc7",))
    with pytest.raises(ValueError, match="not published"):
        releases.release_wheel("0.9.99rc7", 5)
    with pytest.raises(ValueError, match="not published"):
        releases.release_wheel("0.9.99rc8", 5)  # on PyPI, but GitHub shows only a draft
    assert api.urls == []
    assert len(pypi.requests) == 3


def test_a_candidate_missing_from_the_list_is_not_called_withdrawn(api, pypi, web, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    pypi.answer = document("0.9.99rc6")
    with pytest.raises(ValueError, match=r"PyPI.*few minutes") as exc:
        releases.release_wheel("0.9.99rc7", 5)
    assert "withdrawn" not in str(exc.value)
    assert len(pypi.requests) == 2
    assert api.urls == []
    pypi.answer = document("0.9.99rc7")
    assert releases.release_wheel("0.9.99rc7", 5).sha256 == digest("0.9.99rc7")


@pytest.mark.parametrize("outcome", ["published", "yanked", "draft", "unreachable"])
def test_a_missing_candidate_gets_one_fresh_lookup_before_the_same_install(api, pypi, web, tmp_path, outcome):
    releases = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    pypi.answer = document("0.9.99rc6")
    _release_index.project(5, tmp_path)
    version = "0.9.99rc8" if outcome == "draft" else "0.9.99rc7"

    attempts = []

    def get(url, etag, timeout):
        attempts.append(etag)
        if etag is None and outcome == "unreachable":
            raise OSError
        response = pypi.get(url, etag, timeout)
        pypi.answer = document(version, yanked=(version,) if outcome == "yanked" else ())
        return response

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_release_index, "_get", get)
        if outcome == "published":
            assert releases.release_wheel(version, 5).sha256 == digest(version)
        else:
            with pytest.raises(ValueError, match="few minutes" if outcome == "unreachable" else "not published"):
                releases.release_wheel(version, 5)
    assert attempts[0] is not None
    assert attempts[1:] == [None]
    assert api.urls == []


@pytest.mark.parametrize("broken", [{}, {"releases": []}])
def test_an_unusable_index_does_not_say_a_candidate_is_missing(api, pypi, web, tmp_path, broken):
    pypi.answer = broken
    with pytest.raises(ValueError, match="no usable list"):
        GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).release_wheel("0.9.99rc7", 5)
    assert len(pypi.requests) == 1
    assert not api.urls
    assert not web.heads


def test_another_repository_never_asks_pypi(api, pypi, web, tmp_path):
    releases = GitHubReleases("someone/heinzel", cache_dir=tmp_path)
    with pytest.raises(_github.RateLimitedError):
        releases.highest_version(5)
    assert pypi.requests == []


def test_pypi_unreachable_falls_back_to_the_api(monkeypatch, web, tmp_path):
    release = {"tag_name": "v0.9.96", "draft": False, "prerelease": False}
    monkeypatch.setattr(_github, "get_json", lambda url, token, timeout: [release])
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
    assert GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5).version == "0.9.99rc7"
    dev = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)
    with pytest.raises(ValueError, match="can't be confirmed"):
        dev.release_wheel("0.9.99", 5)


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


def listed(version: str, *, flagged: bool = True, draft: bool = False) -> dict[str, object]:
    name = f"heinzel-{version}-py3-none-any.whl"
    asset = {
        "name": name,
        "digest": f"sha256:{digest(version)}",
        "browser_download_url": f"{RELEASE_WHEELS}{version}/{name}",
    }
    return {
        "tag_name": f"v{version}",
        "prerelease": flagged,
        "draft": draft,
        "published_at": "2026-12-22T10:00:00Z",
        "assets": [asset],
    }


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch):
    """GitHub with a candidate on Beta, one not accepted yet and a build; none of them is on PyPI."""
    found = [listed("0.9.100"), listed("0.9.101"), listed("0.9.101.dev3"), listed("0.9.98", flagged=False)]
    asked: list[str] = []

    def get_json(url, token, timeout):
        asked.append(url)
        if "/releases/tags/" not in url:
            return found
        tag = url.rsplit("/", 1)[1]
        for item in found:
            if item["tag_name"] == tag:
                return item
        raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), io.BytesIO())

    def read_asset(url, timeout):
        version = url.split("/download/v")[1].split("/")[0]
        if version == "0.9.101":
            raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), io.BytesIO())
        marker = {"schema": 1, "project": "heinzel", "version": version, "accepted": True}
        return json.dumps({**marker, "wheel_sha256": digest(version)}).encode()

    monkeypatch.setattr(_github, "get_json", get_json)
    monkeypatch.setattr(_github, "read_asset", read_asset)
    return found, asked


def test_beta_and_dev_find_what_only_github_lists_and_ask_it_seldom(github, pypi, web, tmp_path):
    _, asked = github
    for _ in range(3):
        releases = GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path)
        beta = releases.beta_release(5)
        assert (beta.version, beta.sha256) == ("0.9.100", digest("0.9.100"))
        assert releases.latest(5) == ("0.9.100", None)
        assert releases.dev_release(5).version == "0.9.101.dev3"
    assert len([url for url in asked if "/releases?" in url]) == 1
    assert GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path).highest_version(5) == "0.9.98"


def test_a_candidate_and_a_build_are_asked_again_by_their_tag(github, pypi, web, tmp_path):
    found, _ = github
    releases = GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path)
    assert releases.release_wheel("0.9.100", 5).sha256 == digest("0.9.100")
    assert releases.release_wheel("0.9.101.dev3", 5).sha256 == digest("0.9.101.dev3")
    with pytest.raises(ValueError, match="no published release"):
        releases.release_wheel("0.9.101", 5)  # not accepted
    found[0]["draft"] = True
    with pytest.raises(ValueError, match="no published release"):
        releases.release_wheel("0.9.100", 5)  # withdrawn


def test_beta_never_passes_stable_off_as_its_newest_and_dev_keeps_what_pypi_knows(api, pypi, web, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path)
    with pytest.raises(_github.RateLimitedError):
        releases.beta_release(5)
    before = len(api.urls)
    with pytest.raises(OSError, match="asked again soon"):
        releases.beta_release(5)  # a failure is kept too, so a rate limit is not hammered
    assert releases.dev_release(5).version == "0.9.99rc7"
    assert not [url for url in api.urls[before:] if "/releases?" in url]


def test_beta_takes_stable_when_no_candidate_is_newer(github, pypi, web, tmp_path):
    github[0][:] = [listed("0.9.99.dev1")]
    releases = GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path)
    releases._index.moments.remember(DEFAULT_REPOSITORY, "0.9.98", datetime(2026, 12, 16, tzinfo=UTC))  # confirmed
    assert releases.beta_release(5).version == "0.9.98"


def test_many_newer_builds_never_hide_betas_candidate_and_the_pages_are_bounded(
    github, pypi, web, tmp_path, monkeypatch
):
    found, _ = github
    pages: list[int] = []

    def read(_self, page, size):
        pages.append(page)
        return found[(page - 1) * size : page * size]

    monkeypatch.setattr("heinzel.modules.system._channel_list.ReleasePages.read", read)
    builds = [listed(f"0.9.101.dev{number}") for number in range(400, 0, -1)]
    found[:] = [*builds[:70], listed("0.9.100"), listed("0.9.98", flagged=False), *builds[70:]]
    assert GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path).beta_release(5).version == "0.9.100"
    assert pages == [1, 2, 3]  # down to the newest Stable, no further
    assert GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path).dev_release(5).version == "0.9.101.dev400"
    assert pages == [1, 2, 3]  # kept
    pages.clear()
    found[:] = builds
    releases = GitHubReleases(DEFAULT_REPOSITORY, "beta", tmp_path / "other")
    releases._index.moments.remember(DEFAULT_REPOSITORY, "0.9.98", datetime(2026, 12, 16, tzinfo=UTC))
    assert releases.beta_release(5).version == "0.9.98"
    assert pages == [1, 2, 3, 4, 5, 6]


@pytest.fixture
def without_pypi(github, web, monkeypatch):
    """PyPI is down, and 100 builds lie above Stable in GitHub's list; the pages read."""
    pages: list[int] = []

    def read(_self, page, size):
        pages.append(page)
        return found[(page - 1) * size : page * size]

    def down(*_args, **_kwargs):
        raise OSError("PyPI is down")  # noqa: EM101, TRY003 - as the system words it

    found = [*(listed(f"0.9.101.dev{number}") for number in range(100, 0, -1)), listed("0.9.98", flagged=False)]
    monkeypatch.setattr("heinzel.modules.system._channel_list.ReleasePages.read", read)
    monkeypatch.setattr(_release_index.Lookup, "newest", down)
    return pages


def test_an_hour_of_checks_on_dev_without_pypi_stays_far_below_githubs_limit(without_pypi, tmp_path, monkeypatch):
    """Each check read the whole list anew: ten checks used up the 60 requests an hour of the whole network."""
    now = [datetime(2026, 12, 22, 12, tzinfo=UTC)]
    monkeypatch.setattr(
        "heinzel.modules.system._channel_list.datetime",
        type("Clock", (datetime,), {"now": classmethod(lambda _cls, _zone=None: now[0])}),
    )
    for _minute in range(60):
        assert GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path).dev_release(5).version == "0.9.101.dev100"
        now[0] += timedelta(minutes=1)
    assert len(without_pypi) == 8  # 4 pages, kept for 40 minutes


def test_stable_is_found_without_pypi_below_any_number_of_builds(without_pypi, tmp_path):
    releases = GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path)
    assert releases.highest_version(5) == "0.9.98"
    assert without_pypi == [1, 2, 3, 4]
    assert releases.highest_version(5) == "0.9.98"
    assert len(without_pypi) == 8  # a person who asks again gets a fresh answer


def test_an_older_release_comes_from_the_kept_list_and_only_when_it_is_old_enough(github, pypi, web, tmp_path):
    found, asked = github
    found[:] = [
        listed("0.9.101.dev4") | {"published_at": "2026-12-22T14:00:00Z"},
        listed("0.9.101.dev3") | {"published_at": "2026-12-22T12:00:00Z"},
        listed("0.9.101", draft=True) | {"published_at": "2026-12-22T09:00:00Z"},
        listed("0.9.100") | {"published_at": "2026-12-22T10:00:00Z"},
        listed("0.9.98", flagged=False) | {"published_at": "2026-12-16T10:00:00Z"},
        {"tag_name": "channels", "published_at": "2026-12-22T10:00:00Z", "assets": []},
    ]
    releases = GitHubReleases(DEFAULT_REPOSITORY, "dev", tmp_path)

    def older(channel, below, hour):
        until = datetime(2026, 12, 22, hour, tzinfo=UTC)
        found = releases.older_release(channel, below, until, 5)
        return None if found is None else (found.version, found.sha256)

    assert older("dev", "0.9.101.dev4", 13) == ("0.9.101.dev3", digest("0.9.101.dev3"))
    assert older("dev", "0.9.101.dev4", 11) == ("0.9.100", digest("0.9.100"))
    assert older("beta", "0.9.101.dev4", 13) == ("0.9.100", digest("0.9.100"))  # never a build
    assert older("beta", "0.9.100", 13) == ("0.9.98", digest("0.9.98"))
    assert older("dev", "0.9.98", 13) is None
    assert len([url for url in asked if "/releases?" in url]) == 1
