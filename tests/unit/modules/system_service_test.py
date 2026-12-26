import io
import json
import urllib.error
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from heinzel import Config, Kernel, Module, ModuleRecord, Settings, Status, __version__
from heinzel.kernel import ConfigFile, Installation, Origin, Progress, ReleaseCache, ReleaseSource, WheelRelease
from heinzel.modules.system import GitHubReleases, SystemService, _github, github_releases
from heinzel.modules.system._service import DEFAULT_REPOSITORY, repository_of
from heinzel.modules.system.doctor import channel_checks, release_check
from heinzel.services.install._passed import Candidate, Marker

pytestmark = pytest.mark.unit


class Section(BaseModel):
    answer: int


def test_info_collects_sections_and_isolates_broken_ones(make_kernel):
    good, model, broken = Module("good", "g"), Module("model", "m"), Module("broken", "b")
    good.info(lambda: {"ok": True})
    model.info(lambda: Section(answer=42))

    @broken.info
    def explode() -> dict[str, str]:
        msg = "boom"
        raise RuntimeError(msg)

    info = SystemService(make_kernel(good=good, model=model, broken=broken)).info()

    assert info.version == __version__
    assert info.sections == {"broken": {"error": "RuntimeError: boom"}, "good": {"ok": True}, "model": {"answer": 42}}


def test_modules_lists_lets_by_kind(make_kernel):
    module = Module("x", "The x module.")

    @module.operation
    def run() -> None:
        """Run."""

    [info] = SystemService(make_kernel(x=module)).modules()
    assert (info.qualname, info.summary, info.builtin, info.lets) == (
        "x",
        "The x module.",
        False,
        {"OperationLet": ["run"]},
    )


SOURCE = f"https://api.github.com/repos/{DEFAULT_REPOSITORY}/releases/latest"
PUBLIC = {"draft": False, "prerelease": False}
RELEASE = {"tag_name": "v99.0.0", "html_url": "https://github.com/org/heinzel/releases/tag/v99.0.0", **PUBLIC}


class FakeGitHub:
    """Answers every request with `answer` (raising it if it is an exception) and records url, headers and timeout."""

    def __init__(self) -> None:
        self.answer: object = RELEASE
        self.requests: list[tuple[str, dict[str, str], float]] = []

    def open(self, request, timeout):
        self.requests.append((request.full_url, dict(request.header_items()), timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return json.dumps(self.answer).encode()


class FakeRedirect:
    """Answers the HEAD of `github.com/<repository>/releases/latest` with a status and a Location, or raises."""

    def __init__(self) -> None:
        self.answer: tuple[int, str] | Exception = urllib.error.URLError("redirect not faked")
        self.requests: list[tuple[str, float]] = []

    def head(self, url, timeout):
        self.requests.append((url, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def redirect(monkeypatch):
    fake = FakeRedirect()
    monkeypatch.setattr(_github, "_head", fake.head)
    return fake


@pytest.fixture
def github(monkeypatch, redirect):
    """The REST API is the fake; the redirect is unavailable unless a test gives it an answer."""
    fake = FakeGitHub()
    monkeypatch.setattr(_github, "_open", fake.open)
    return fake


@pytest.mark.parametrize(
    ("requirement", "expected"),
    [
        (None, DEFAULT_REPOSITORY),
        ("heinzel>=0.1", DEFAULT_REPOSITORY),
        ("heinzel @ git+https://github.com/someone/heinzel@v0.1.0", "someone/heinzel"),
        ("heinzel @ git+https://github.com/someone/heinzel.git", "someone/heinzel"),
        ("heinzel @ git+https://github.com/someone/hz-fork#subdirectory=core", "someone/hz-fork"),
        ("heinzel @ git+https://gitlab.com/someone/heinzel", DEFAULT_REPOSITORY),
        ("heinzel @ git+https://github.com/someone", DEFAULT_REPOSITORY),
        ("heinzel @ git+https://github.com/someone/..", DEFAULT_REPOSITORY),
        ("heinzel @ git+https://github.com/some%2Fone/heinzel", DEFAULT_REPOSITORY),
    ],
)
def test_repository_of_reads_the_github_repository_from_the_requirement(requirement, expected):
    assert repository_of(requirement) == expected


def test_release_asks_the_source_and_caches_the_answer(make_kernel, github):
    kernel = make_kernel()
    check = SystemService(kernel).release(None)
    assert check.model_dump() == {
        "current": __version__,
        "latest": "99.0.0",
        "update_available": True,
        "url": RELEASE["html_url"],
        "source": SOURCE,
        "warnings": [],
    }
    assert ReleaseCache(kernel.settings.cache_dir).latest == "99.0.0"
    assert SystemService(kernel).info().latest_release == "99.0.0"


def test_release_asks_the_repository_heinzel_was_installed_from(make_kernel, github):
    SystemService(make_kernel()).release("heinzel @ git+https://github.com/someone/heinzel@v0.1.0")
    [(url, _, timeout)] = github.requests
    assert (url, timeout) == ("https://api.github.com/repos/someone/heinzel/releases/latest", 5)


def test_release_never_sends_a_token(make_kernel, github, monkeypatch):
    for variable in ("GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_PLUGIN__GITHUB_TOKEN", "HZ_SYSTEM_CHANGELOG__GITHUB_TOKEN"):
        monkeypatch.setenv(variable, "t0ken")
    SystemService(make_kernel(builtins=True)).release(None)
    [(_, headers, _)] = github.requests
    assert headers == {"Accept": "application/vnd.github+json", "User-agent": f"heinzel/{__version__}"}


def test_release_is_up_to_date_when_the_latest_is_installed(make_kernel, github):
    github.answer = {**RELEASE, "tag_name": f"v{__version__}"}
    assert SystemService(make_kernel()).release(None).update_available is False


def test_release_shows_only_release_links_to_github(make_kernel, github):
    github.answer = {**RELEASE, "html_url": "https://example.com/phish"}
    check = SystemService(make_kernel()).release(None)
    assert (check.latest, check.url) == ("99.0.0", None)


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (urllib.error.URLError("no route to host"), "no route to host"),
        (urllib.error.HTTPError(SOURCE, 403, "rate limit exceeded", {}, None), "HTTP Error 403: rate limit exceeded"),
        (TimeoutError("timed out"), "timed out"),
        ({"message": "Not Found"}, "'tag_name'"),
        ({"tag_name": "nightly", "html_url": "x"}, "Invalid version: 'nightly'"),
        (["not", "a", "release"], "list indices must be integers or slices, not str"),
    ],
)
def test_release_warns_instead_of_failing_and_keeps_the_cache(make_kernel, github, answer, reason):
    github.answer = answer
    kernel = make_kernel()
    check = SystemService(kernel).release(None)
    assert (check.latest, check.update_available, check.url) == (None, False, None)
    assert check.warnings == [f"Could not ask {SOURCE} for the latest release ({reason})."]
    assert ReleaseCache(kernel.settings.cache_dir).latest is None


def test_a_failed_release_check_stamps_the_cache_so_the_hourly_check_waits(make_kernel, github):
    github.answer = urllib.error.URLError("no route to host")
    kernel = make_kernel()
    SystemService(kernel).release(None)
    cache = ReleaseCache(kernel.settings.cache_dir)
    assert (cache.error, cache.checked_at is not None) == ("no route to host", True)


def test_the_release_source_asks_the_latest_release_without_a_token(github):
    assert GitHubReleases("someone/heinzel").latest_version(2) == "99.0.0"
    [(url, headers, timeout)] = github.requests
    assert (url, timeout) == ("https://api.github.com/repos/someone/heinzel/releases/latest", 2)
    assert "Authorization" not in headers


TAG_PAGE = "https://github.com/someone/heinzel/releases/tag/v99.1.0"
REAL_HEAD = _github._head  # the suite's autouse fixture replaces it with an offline one


def test_the_latest_release_comes_from_the_redirect_and_spends_no_rest_quota(github, redirect):
    redirect.answer = (302, TAG_PAGE)
    assert GitHubReleases("someone/heinzel").latest(2) == ("99.1.0", TAG_PAGE)
    assert redirect.requests == [("https://github.com/someone/heinzel/releases/latest", 2)]
    assert github.requests == []


def test_a_rate_limited_rest_api_does_not_blind_the_release_check(make_kernel, github, redirect):
    github.answer = urllib.error.URLError("HTTP Error 403: rate limit exceeded")
    redirect.answer = (302, f"https://github.com/{DEFAULT_REPOSITORY}/releases/tag/v99.1.0")
    kernel = make_kernel()
    check = SystemService(kernel).release(None)
    assert (check.latest, check.update_available, check.warnings) == ("99.1.0", True, [])
    assert ReleaseCache(kernel.settings.cache_dir).latest == "99.1.0"
    assert github.requests == []


@pytest.mark.parametrize(
    "answer",
    [
        urllib.error.URLError("no route to host"),
        urllib.error.HTTPError(TAG_PAGE, 404, "Not Found", {}, io.BytesIO()),
        TimeoutError("timed out"),
        (200, ""),  # no redirect at all
        (302, ""),
        (302, "https://example.com/someone/heinzel/releases/tag/v99.1.0"),  # another host
        (302, "https://github.com/someone/other/releases/tag/v99.1.0"),  # another repository
        (302, "https://github.com/someone/heinzel/releases"),  # no tag
        (302, "https://github.com/someone/heinzel/releases/tag/v99.1.0/extra"),
        (302, "https://github.com/someone/heinzel/releases/tag/v99.1.0?x=1"),
        (302, "https://github.com/someone/heinzel/releases/tag/nightly"),  # no version
    ],
)
def test_an_unusable_redirect_falls_back_to_the_rest_api(github, redirect, answer):
    redirect.answer = answer
    assert GitHubReleases("someone/heinzel").latest(2) == ("99.0.0", RELEASE["html_url"])
    assert [url for url, _, _ in github.requests] == ["https://api.github.com/repos/someone/heinzel/releases/latest"]


RC_PAGE = "https://github.com/someone/heinzel/releases/tag/v99.1.0rc1"


@pytest.mark.parametrize(
    "tag", ["v99.1.0rc1", "v99.1.0rc12", "v99.1.0a1", "v99.1.0b2", "v99.1.0.dev3", "v99.1.0rc1.dev1"]
)
def test_stable_never_takes_a_pre_release_even_when_github_marks_it_latest(make_kernel, github, redirect, tag):
    """The client layer alone keeps a release candidate from stable: the tag says pre-release, so stable refuses it."""
    redirect.answer = (302, f"https://github.com/{DEFAULT_REPOSITORY}/releases/tag/{tag}")
    github.answer = {"tag_name": tag, "html_url": RC_PAGE, "prerelease": False}  # Latest by mistake, flag forgotten
    kernel = make_kernel()
    check = SystemService(kernel).release(None)
    assert (check.latest, check.update_available, check.url) == (None, False, None)
    assert "pre-release; the stable channel takes final releases only" in check.warnings[0]
    assert ReleaseCache(kernel.settings.cache_dir).latest is None
    with pytest.raises(ValueError, match="pre-release"):
        GitHubReleases("someone/heinzel").latest_version(2)


def test_stable_refuses_a_release_github_flags_as_pre_release_whatever_its_tag(github):
    github.answer = {**RELEASE, "prerelease": True}
    with pytest.raises(ValueError, match="pre-release"):
        GitHubReleases("someone/heinzel").latest(2)


def test_a_release_candidate_behind_the_redirect_is_not_taken_from_the_rest_api_either(github, redirect):
    redirect.answer = (302, RC_PAGE)
    github.answer = {"tag_name": "v99.1.0rc1", "html_url": RC_PAGE, "prerelease": True}
    with pytest.raises(ValueError, match="pre-release"):
        GitHubReleases("someone/heinzel").latest(2)
    assert [url for url, _, _ in github.requests] == ["https://api.github.com/repos/someone/heinzel/releases/latest"]


@pytest.mark.parametrize("tag", ["v99.1.0rc", "v99.1.0-rc.1x", "v99.1.0rc1rc2", "release-candidate"])
def test_a_malformed_latest_tag_is_refused(github, tag):
    github.answer = {"tag_name": tag, "html_url": RC_PAGE, **PUBLIC}
    with pytest.raises(ValueError):  # noqa: PT011 - InvalidVersion or the pre-release refusal, both a ValueError
        GitHubReleases("someone/heinzel").latest(2)


def test_a_final_release_with_the_flag_false_is_still_offered(github):
    github.answer = {**RELEASE, "prerelease": False}
    assert GitHubReleases("someone/heinzel").latest(2) == ("99.0.0", RELEASE["html_url"])


def test_the_dev_channel_still_follows_release_candidates(monkeypatch):
    dev = GitHubReleases("someone/heinzel", channel="dev")
    candidate = Candidate(WheelRelease("99.1.0rc1", "https://example.invalid/hz.whl", "a" * 64))
    monkeypatch.setattr(dev, "published", lambda *_: iter([candidate]))
    monkeypatch.setattr(dev, "marker", lambda *_: Marker(accepted=True, sha256="a" * 64))
    assert dev.latest(2) == ("99.1.0rc1", None)


def test_the_redirect_is_asked_without_a_token_and_never_followed(monkeypatch):
    seen = []
    monkeypatch.setattr(_github, "_head", REAL_HEAD)

    class Opener:
        def open(self, request, timeout):
            seen.append((request.get_method(), request.full_url, dict(request.header_items()), timeout))
            raise urllib.error.HTTPError(request.full_url, 302, "Found", {"Location": TAG_PAGE}, io.BytesIO())

    monkeypatch.setattr(_github.urllib.request, "build_opener", lambda *handlers: seen.append(handlers) or Opener())
    for variable in ("GH_TOKEN", "GITHUB_TOKEN"):
        monkeypatch.setenv(variable, "t0ken")
    assert _github.latest_release_url("someone/heinzel", 3) == TAG_PAGE
    handlers, [method, url, headers, timeout] = seen
    assert handlers == (_github._NoRedirects,)
    assert (method, url, timeout) == ("HEAD", "https://github.com/someone/heinzel/releases/latest", 3)
    assert headers == {"User-agent": f"heinzel/{__version__}"}


def test_the_redirect_handler_refuses_every_redirect():
    handler = _github._NoRedirects()
    assert handler.redirect_request(None, None, 302, "Found", {}, TAG_PAGE) is None


def releases(*tags, prerelease=(), draft=()):
    return [{"tag_name": tag, "prerelease": tag in prerelease, "draft": tag in draft} for tag in tags]


@pytest.mark.parametrize(
    ("answer", "prereleases", "expected"),
    [
        # Published by date, a fix for an older line last: SemVer decides, not GitHub's "latest".
        (releases("v0.3.1", "v0.4.0", "v0.2.0"), False, "0.4.0"),
        (releases("v0.5.0rc1", "v0.4.0"), False, "0.4.0"),
        (releases("v0.5.0", "v0.4.0", prerelease={"v0.5.0"}), False, "0.4.0"),  # flagged on GitHub
        (releases("v0.5.0rc1", "v0.4.0"), True, "0.5.0rc1"),
        (releases("v0.6.0", "v0.4.0", draft={"v0.6.0"}), True, "0.4.0"),
        ([*releases("v0.4.0"), {"tag_name": "nightly"}, "no release", {}], False, "0.4.0"),
    ],
)
def test_the_highest_release_is_the_highest_version_not_the_newest(github, answer, prereleases, expected):
    github.answer = answer
    assert GitHubReleases("someone/heinzel").highest_version(2, prereleases=prereleases) == expected
    [(url, headers, timeout)] = github.requests
    assert (url, timeout) == ("https://api.github.com/repos/someone/heinzel/releases?per_page=32&page=1", 2)
    assert "Authorization" not in headers


@pytest.mark.parametrize(
    ("answer", "error"),
    [(releases("v1.0.0rc1"), ValueError), ([], ValueError), ({"tag_name": "v1.0.0"}, TypeError)],
)
def test_no_highest_release_is_an_error(github, answer, error):
    github.answer = answer
    with pytest.raises(error):
        GitHubReleases("someone/heinzel").highest_version(2)


def test_the_kernel_release_source_has_no_answer_of_its_own():
    with pytest.raises(NotImplementedError):
        ReleaseSource().highest_version(2)


def test_the_release_source_reads_the_repository_from_the_installation(tmp_path):
    assert (
        github_releases(
            Installation(Progress(), prefix=tmp_path, uv="uv"),
            SimpleNamespace(fresh_settings=lambda: SimpleNamespace(update_channel="stable", cache_dir=tmp_path)),
        ).repository
        == DEFAULT_REPOSITORY
    )


@pytest.mark.parametrize(
    ("cache_state", "update_check", "expected"),
    [
        (("99.0.0", None), True, (f"hz 99.0.0 is available (installed {__version__})", "hz system update")),
        ((__version__, None), True, (f"hz {__version__} is up to date (latest release {__version__})", "")),
        ((None, "offline"), True, ("no release known yet; the last check failed: offline", "hz system release")),
        (
            (None, None),
            False,
            ("no release known yet; the hourly check is off (update_check = false)", "hz system release"),
        ),
    ],
)
def test_doctor_says_what_the_release_cache_knows(settings, cache_state, update_check, expected):
    cached, error = cache_state
    cache = ReleaseCache(settings.cache_dir)
    if cached:
        cache.remember(cached)
    if error:
        cache.stamp(error=error)
    check = release_check(settings.model_copy(update={"update_check": update_check}))
    assert (check.name, check.status, (check.detail, check.fix)) == ("release", Status.UP, expected)


@pytest.mark.parametrize(
    ("stored", "variable", "expected"),
    [
        ('"of-tomorrow"', None, "hz system config set hz.update_channel stable"),
        ('"dev"', "of-tomorrow", "Change HZ_UPDATE_CHANNEL on this computer"),
        ('"of-tomorrow"', "dev", None),
        ('"dev"', None, None),
    ],
)
def test_doctor_names_a_stored_channel_it_does_not_know(tmp_path, monkeypatch, stored, variable, expected):
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    if variable is not None:
        monkeypatch.setenv("HZ_UPDATE_CHANNEL", variable)
    path = tmp_path / "config.toml"
    path.write_text(f"[hz]\nupdate_channel = {stored}\n")
    checks = channel_checks(Kernel(config=Config._read((ConfigFile("user", path),))))
    if expected is None:
        assert checks == []
        return
    (check,) = checks
    assert (check.name, check.status) == ("update channel", Status.DEGRADED)
    assert "does not know, so updates follow Stable" in check.detail
    assert "of-tomorrow" not in check.detail
    assert expected in check.fix


def test_release_facts_name_the_publish_time_and_the_commit_behind_an_annotated_tag(monkeypatch):
    answers = {
        "/releases/tags/v1.2.3": {"published_at": "2026-11-01T08:00:00Z", "prerelease": False, "draft": False},
        "/git/ref/tags/v1.2.3": {"object": {"type": "tag", "sha": "t" * 40}},
        f"/git/tags/{'t' * 40}": {"object": {"type": "commit", "sha": "c" * 40}},
    }
    monkeypatch.setattr(
        _github,
        "get_json",
        lambda url, token, timeout: answers[url.removeprefix(f"{_github.GITHUB_API}/repos/someone/heinzel")],
    )
    facts = GitHubReleases("someone/heinzel").release_facts("1.2.3", 2)
    assert facts.published_at == datetime(2026, 11, 1, 8, 0, tzinfo=UTC)
    assert (facts.commit, facts.prerelease) == ("c" * 40, False)


# The acceptance marker automatic updates require (bead m3kj) ----------------------------------------------------------


def _marker(monkeypatch, answer):
    asked = []

    def read_asset(url, timeout):
        asked.append(url)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(_github, "read_asset", read_asset)
    return asked


@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        ({"project": "heinzel", "version": "1.2.4", "accepted": True}, True),
        ({"project": "heinzel", "version": "1.2.4", "accepted": False}, False),
        ({"project": "heinzel", "version": "1.2.3", "accepted": True}, False),
        ({"project": "other", "version": "1.2.4", "accepted": True}, False),
        ({"project": "heinzel", "version": "1.2.4", "accepted": "yes"}, False),
        (["accepted"], False),
    ],
)
def test_only_a_marker_naming_this_release_as_accepted_counts(monkeypatch, marker, expected):
    asked = _marker(monkeypatch, json.dumps(marker).encode())
    assert GitHubReleases("org/heinzel").accepted("1.2.4", 1.0) is expected
    assert asked == ["https://github.com/org/heinzel/releases/download/v1.2.4/acceptance.json"]


def test_a_release_without_a_marker_is_not_accepted_and_other_errors_raise(monkeypatch):
    url = "https://github.com/org/heinzel/releases/download/v1.2.4/acceptance.json"
    _marker(monkeypatch, urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO()))
    assert GitHubReleases("org/heinzel").accepted("1.2.4", 1.0) is False
    unavailable = urllib.error.HTTPError(url, 503, "Unavailable", {}, io.BytesIO())
    _marker(monkeypatch, unavailable)
    with pytest.raises(OSError, match="503"):
        GitHubReleases("org/heinzel").accepted("1.2.4", 1.0)
    unavailable.close()
    _marker(monkeypatch, b"x" * 5000)
    with pytest.raises(ValueError, match="too large"):
        GitHubReleases("org/heinzel").accepted("1.2.4", 1.0)


def test_the_base_release_source_never_counts_a_release_as_accepted():
    assert ReleaseSource().accepted("1.2.4", 1.0) is False
    assert ReleaseSource().accepted_wheel("1.2.4", 1.0) is None


ACCEPTED = {"schema": 1, "project": "heinzel", "version": "1.2.4", "accepted": True, "wheel_sha256": "d" * 64}


@pytest.mark.parametrize(
    ("marker", "expected"),
    [
        (ACCEPTED, "d" * 64),  # the wheel the release chain's acceptance passed
        ({**ACCEPTED, "accepted": False}, None),
        ({**ACCEPTED, "version": "1.2.3"}, None),
        ({k: v for k, v in ACCEPTED.items() if k != "wheel_sha256"}, ""),  # accepted, but bound to no wheel
        ({**ACCEPTED, "wheel_sha256": "D" * 64}, ""),
        ({**ACCEPTED, "schema": 2}, ""),
        ({k: v for k, v in ACCEPTED.items() if k != "schema"}, ""),
    ],
)
def test_dev_reads_which_wheel_a_marker_accepted_and_nothing_unbound_matches(monkeypatch, marker, expected):
    _marker(monkeypatch, json.dumps(marker).encode())
    assert GitHubReleases("org/heinzel").accepted_wheel("1.2.4", 1.0) == expected


@pytest.mark.parametrize(
    ("direct_url", "source"),
    [
        (None, "PyPI"),
        ('{"url": "https://github.com/x/y", "vcs_info": {"vcs": "git"}}', "git"),
        ('{"url": "file:///src/y", "dir_info": {"editable": true}}', "path"),
        ('{"url": "https://example.org/y.whl", "archive_info": {}}', "PyPI"),
        ("not json", "PyPI"),
    ],
)
def test_the_install_source_of_a_distribution_comes_from_its_direct_url(monkeypatch, direct_url, source):
    from heinzel.modules.system import _service

    dist = SimpleNamespace(read_text=lambda name: direct_url if name == "direct_url.json" else None)
    monkeypatch.setattr(_service.importlib.metadata, "distribution", lambda name: dist)
    assert _service._source_of("some-plugin") == source


def test_info_names_the_installation_kind_and_modules_their_source(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setattr("sys.prefix", str(tmp_path))
    info = SystemService(make_kernel(good=Module(name="good", summary="Good."))).info()
    assert info.installation == "environment"
    (tmp_path / "uv-receipt.toml").write_text("")
    assert SystemService(make_kernel()).info().installation == "uv tool"
    assert [plugin.name for plugin in info.plugins] == ["heinzel-test"]  # the fixture kernel's one plugin


def test_info_logs_one_structured_event_with_counts_and_no_paths(make_kernel, caplog):
    with caplog.at_level("INFO", logger="heinzel.modules.system._service"):
        SystemService(make_kernel()).info()
    records = [record for record in caplog.records if getattr(record, "event", "") == "system.info.read"]
    assert len(records) == 1
    assert records[0].outcome == "ok"
    assert isinstance(records[0].plugins, int)
    assert "/" not in records[0].getMessage()


def test_installed_on_reads_the_day_from_the_metadata_file(tmp_path, monkeypatch):
    from heinzel.modules.system import _service

    metadata = tmp_path / "METADATA"
    metadata.write_text("Name: x")
    dist = SimpleNamespace(files=[SimpleNamespace(name="METADATA")], locate_file=lambda file: metadata)
    monkeypatch.setattr(_service.importlib.metadata, "distribution", lambda name: dist)
    assert _service._installed_on("x") == datetime.fromtimestamp(metadata.stat().st_mtime).astimezone()
    monkeypatch.setattr(dist, "files", None)
    assert _service._installed_on("x") is None


def test_installed_on_is_none_for_an_unknown_distribution():
    from heinzel.modules.system import _service

    assert _service._installed_on("no-such-distribution-xyz") is None


@pytest.mark.parametrize("plugins", [0, 3])
def test_info_lists_the_distributions_once_and_only_for_plugins(plugins, monkeypatch):
    from heinzel.modules.system import _service

    names = ["pytest", "pydantic", "hypothesis"][:plugins]  # installed wherever tests run, standing in for plugins
    records = [
        ModuleRecord(f"p{index}", Module(name=f"p{index}", summary="P."), Origin(name, "1", builtin=False))
        for index, name in enumerate(names)
    ]
    listed: list[int] = []
    asked: list[str] = []
    found, one = _service.importlib.metadata.distributions, _service.importlib.metadata.distribution
    monkeypatch.setattr(_service.importlib.metadata, "distributions", lambda: listed.append(1) or found())
    monkeypatch.setattr(_service.importlib.metadata, "distribution", lambda name: asked.append(name) or one(name))
    info = SystemService(Kernel(Settings(), records)).info()
    assert [plugin.name for plugin in info.plugins] == sorted(names)
    assert all(plugin.installed is not None for plugin in info.plugins)
    assert info.installed is not None
    assert len(listed) == (1 if plugins else 0)
    assert asked == ([] if plugins else ["heinzel"])


def test_a_distribution_is_named_by_its_headers_not_by_its_description():
    from heinzel.modules.system import _service

    text = "Metadata-Version: 2.4\nName: Acme.Plugin\nVersion: 1\n\nName: not-this-one\n"
    assert _service._name(SimpleNamespace(read_text=lambda name: text)) == "Acme.Plugin"
    old = SimpleNamespace(read_text=lambda name: None, metadata={"Name": "egg-info"})
    assert _service._name(old) == "egg-info"
