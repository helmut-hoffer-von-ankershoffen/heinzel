import json
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from rich.console import Console

from heinzel import HeinzelError, __version__
from heinzel.kernel import Installation, Progress
from heinzel.modules.system import ReleaseNotes, _github, _tagged_notes
from heinzel.modules.system import changelog as changelog_module
from heinzel.modules.system._service import DEFAULT_REPOSITORY, MAX_NOTES, MAX_PAGES, PAGE_SIZE, GitHubReleases, clean
from heinzel.modules.system.changelog import ChangelogSettings, as_markdown, changelog, render, render_released

pytestmark = pytest.mark.unit

NO_TOKEN = ChangelogSettings(github_token=None)
KERNEL = SimpleNamespace(fresh_settings=lambda: SimpleNamespace(update_channel="stable", cache_dir=None))


def test_placeholders_and_brackets_are_shown_verbatim():
    text = "- Name plugins heinzel-<name>, see [link] and `heinzel-<name>` [bold]x[/bold]"
    console = Console(width=200, force_terminal=False)
    with console.capture() as capture:
        console.print(as_markdown(text))
    assert capture.get().strip() == "• " + text.removeprefix("- ").replace("`", "")


def release(tag: str, **fields: object) -> dict[str, object]:
    return {
        "tag_name": tag,
        "published_at": "2026-10-01T12:00:00Z",
        "html_url": f"https://github.com/org/heinzel/releases/tag/{tag}",
        "body": f"Notes of {tag}.",
        "draft": False,
        "prerelease": False,
    } | fields


class FakeGitHub:
    """Answers each request with the next of `pages` (raising it if it is an exception) and records url and headers."""

    def __init__(self) -> None:
        self.pages: list[object] = [[]]
        self.requests: list[tuple[str, dict[str, str], float]] = []

    def open(self, request, timeout):
        self.requests.append((request.full_url, dict(request.header_items()), timeout))
        answer = self.pages[min(len(self.requests), len(self.pages)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer).encode()


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(_github, "_open", fake.open)
    # Nothing answers at the release tags here, so GitHub's API is asked (`tagged_notes_test.py` has the other way).
    monkeypatch.setattr(_tagged_notes, "newer", lambda *_args: None)
    return fake


def test_newer_releases_come_newest_first_without_drafts_prereleases_or_odd_tags(github):
    github.pages = [
        [
            release("v1.2.0", published_at="yesterday", html_url="https://evil.example/x", body=None),
            release("v1.10.0"),
            release("v2.0.0rc1", prerelease=False),
            release("v1.9.0", prerelease=True),
            release("v1.8.0", draft=True),
            release("not-a-version"),
            "no release",
            release("v1.9.5"),
            release("1.9.5", body="the same release, tagged twice"),
            release("v1.0.0"),
        ]
    ]
    newer = GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert [(r.version, r.date and r.date.isoformat(), r.url, r.notes) for r in newer] == [
        ("1.10.0", "2026-10-01", "https://github.com/org/heinzel/releases/tag/v1.10.0", "Notes of v1.10.0."),
        ("1.9.5", "2026-10-01", "https://github.com/org/heinzel/releases/tag/v1.9.5", "Notes of v1.9.5."),
        ("1.2.0", None, None, ""),
    ]
    [(url, headers, timeout)] = github.requests
    assert url == f"https://api.github.com/repos/org/heinzel/releases?per_page={PAGE_SIZE}&page=1"
    assert "Authorization" not in headers  # no token unless one is set (ADR 0031)
    assert headers["User-agent"] == f"heinzel/{__version__}"
    assert timeout == 5


@pytest.mark.parametrize("published_at", ["2026-10-01", "2026-10-01T12:00:00"])
def test_newer_release_keeps_the_day_when_the_publish_instant_is_unknown(github, published_at):
    github.pages = [[release("v1.1.0", published_at=published_at)]]
    [note] = GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert note.published_at is None
    assert "hz 1.1.0 (2026-10-01)" in rendered([note])


def test_pages_are_asked_until_one_reaches_the_installed_version_and_never_more_than_the_limit(github):
    full = [release(f"v9.{n}.0") for n in range(PAGE_SIZE)]
    github.pages = [full, [*full[:-1], release("v0.1.0")]]
    assert len(GitHubReleases("org/heinzel").newer_than("1.0.0", 5)) == PAGE_SIZE
    assert len(github.requests) == 2
    github.requests.clear()
    github.pages = [full]
    GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert len(github.requests) == MAX_PAGES


RLO, LRI, RLM, ZWSP, ZWJ, BOM, LINE_SEPARATOR = map(chr, (0x202E, 0x2066, 0x200F, 0x200B, 0x200D, 0xFEFF, 0x2028))
TAG_A = chr(0xE0041)
"""A Unicode tag character: invisible to people, read by models."""


def test_notes_are_third_party_text_without_controls_or_invisible_characters(github):
    body = f"a\x1b[31mred\x1b]52;c;AAAA\x07{RLO}evil{LRI}x{RLM}\r\nnext\x9b{ZWSP}{BOM}{TAG_A}{LINE_SEPARATOR}!"
    github.pages = [[release("v2.0.0", body=body)]]
    [notes] = GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert notes.notes == "a[31mred]52;c;AAAAevilx\nnext!"


def test_a_run_of_variation_selectors_keeps_only_the_first():
    selectors = "".join(map(chr, (0xFE0F, 0xFE01, 0xFE02, 0xE0100, 0xE01EF)))
    assert clean(f"{chr(0xFE00)}a{selectors}b{chr(0xE0101)}") == f"a{chr(0xFE0F)}b"


def test_clean_keeps_tabs_line_feeds_and_emoji():
    family = f"x{ZWJ}y"
    assert clean(f"\ttab\nline{chr(0x061C)}\r{family}") == f"\ttab\nline\n{family}"


@pytest.mark.parametrize(
    "html_url",
    [
        f"https://github.com/org/heinzel/releases/tag/v2.0.0{RLO}",
        "https://github.com/someone-else/heinzel/releases/tag/v2.0.0",
        "https://github.com/org/heinzel/releases/tag/v2.0.0/../../../evil",
        "https://github.com/org/hein" + chr(0x212A) + "el/releases/tag/v2.0.0",
        None,
    ],
)
def test_only_a_plain_release_page_of_the_repository_is_its_url(github, html_url):
    github.pages = [[release("v2.0.0", html_url=html_url, body="x" * (MAX_NOTES + 10))]]
    [notes] = GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert notes.url is None
    assert notes.notes.endswith("read all of it on the release page)")


def test_long_notes_are_cut_with_a_pointer_outside_any_code_block(github):
    github.pages = [[release("v3.0.0", body="```\n" + "x" * MAX_NOTES)]]
    [notes] = GitHubReleases("org/heinzel").newer_than("1.0.0", 5)
    assert notes.notes == (
        "```\n" + "x" * (MAX_NOTES - 4) + "\n```\n\n"
        "... (cut short; read all of it on https://github.com/org/heinzel/releases/tag/v3.0.0)"
    )


@pytest.mark.parametrize("answer", [{"message": "Not Found"}, "text"])
def test_an_answer_that_is_no_list_is_an_error(github, answer):
    github.pages = [answer]
    with pytest.raises(TypeError):
        GitHubReleases("org/heinzel").newer_than("1.0.0", 5)


@pytest.fixture
def installation(tmp_path):
    return Installation(Progress(), prefix=tmp_path, uv="uv")


def test_changelog_without_newer_never_asks(github, installation):
    assert changelog(installation, NO_TOKEN, KERNEL).startswith("# Changelog")
    assert github.requests == []


def test_changelog_newer_asks_the_installed_repository(github, installation):
    github.pages = [[release("v99.0.0"), release(f"v{__version__}")]]
    [notes] = changelog(installation, NO_TOKEN, KERNEL, newer=True)
    assert notes.version == "99.0.0"
    assert f"repos/{DEFAULT_REPOSITORY}/releases" in github.requests[0][0]


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (urllib.error.URLError("nodename nor servname provided"), "nodename nor servname provided"),
        (urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, None), "HTTP Error 403: rate limit exceeded"),  # type: ignore[arg-type]
        (TimeoutError("timed out"), "timed out"),
        (ValueError("the answer is larger than 1000000 bytes"), "larger than"),
        (TypeError("the answer is no list of releases"), "no list"),
    ],
)
def test_changelog_newer_offline_is_one_clear_error(github, installation, error, reason):
    github.pages = [error]
    with pytest.raises(HeinzelError, match="Could not read what is newer than hz") as raised:
        changelog(installation, NO_TOKEN, KERNEL, newer=True)
    assert reason in str(raised.value)
    assert f"https://github.com/{DEFAULT_REPOSITORY}/releases" in str(raised.value)


@pytest.mark.parametrize("variable", ["GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_CHANGELOG__GITHUB_TOKEN"])
def test_changelog_newer_sends_a_github_token_from_the_environment(github, installation, monkeypatch, variable):
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_CHANGELOG__GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(variable, "t0ken")
    github.pages = [[release("v99.0.0"), release(f"v{__version__}")]]
    changelog(installation, ChangelogSettings(), KERNEL, newer=True)
    [(url, headers, _)] = github.requests
    assert url.startswith("https://api.github.com/")
    assert headers["Authorization"] == "Bearer t0ken"


def test_a_token_never_follows_a_redirect_off_api_github_com():
    redirects = _github._GitHubApiRedirects()
    request = urllib.request.Request("https://api.github.com/x", headers={"Authorization": "Bearer t0ken"})
    for elsewhere in ("https://evil.example/x", "http://api.github.com/x", "https://api.github.com.evil.example/x"):
        assert redirects.redirect_request(request, None, 302, "Found", {}, elsewhere) is None


@pytest.mark.parametrize(("token", "hinted"), [(None, True), (SecretStr("t0ken"), False)])
def test_a_rate_limited_changelog_newer_without_a_token_suggests_one(github, installation, token, hinted):
    error = urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, None)  # type: ignore[arg-type]
    github.pages = [error]
    with error, pytest.raises(HeinzelError) as raised:
        changelog(installation, ChangelogSettings(github_token=token), KERNEL, newer=True)
    assert ("Set GH_TOKEN or GITHUB_TOKEN" in str(raised.value)) is hinted


def test_changelog_newer_needs_a_release_version(github, installation, monkeypatch):
    monkeypatch.setattr(changelog_module, "__version__", "not a version")
    with pytest.raises(HeinzelError, match="is no release version"):
        changelog(installation, NO_TOKEN, KERNEL, newer=True)
    assert github.requests == []


def rendered(result) -> str:
    console = Console(width=100, force_terminal=False)
    with console.capture() as capture:
        console.print(render(result))
    return capture.get()


def test_render_shows_each_newer_release_with_date_page_and_notes_and_link_targets():
    text = rendered(
        [
            ReleaseNotes(
                version="9.0.0",
                date=None,
                notes="- see [the docs](https://example.org/docs)",
                url="https://github.com/org/heinzel/releases/tag/v9.0.0",
            ),
            ReleaseNotes.model_validate({"version": "8.0.0", "date": "2026-10-01", "notes": "", "url": None}),
        ]
    )
    assert f"2 releases are newer than the installed hz {__version__}" in text
    assert "hz 9.0.0" in text
    assert "https://github.com/org/heinzel/releases/tag/v9.0.0" in text
    assert "https://example.org/docs" in text  # a link shows where it goes
    assert "hz 8.0.0 (2026-10-01)" in text
    assert "No release notes." in text
    assert text.rstrip().endswith("Update with: hz system update")


def test_render_says_when_nothing_is_newer_and_shows_the_changelog_as_before():
    assert rendered([]).strip() == f"hz {__version__} is the latest release; nothing newer to show."
    assert rendered("# Changelog").strip() == "Changelog"


HEADED = (
    "## [0.9.54](https://x/v0.9.54) - 2026-11-22 07:41 UTC\n\nIntro.\n\n"
    "## [0.9.53](https://x/v0.9.53) - 2026-11-21\n\nOld.\n"
)


def test_changelog_preserves_the_day_with_or_without_a_cut_time():
    from datetime import date

    from heinzel.modules.system._service import changelog_release_time

    new = changelog_release_time(HEADED, "0.9.54")
    assert new.published_at is None
    assert new.day == date(2026, 11, 22)
    old = changelog_release_time(HEADED, "0.9.53")
    assert old.published_at is None
    assert old.day == date(2026, 11, 21)
    assert changelog_release_time(HEADED, "0.1.0").source is None


def test_release_time_prefers_github_caches_it_and_falls_back_offline(monkeypatch, tmp_path):
    from heinzel.modules.system import _github as github
    from heinzel.modules.system._service import release_time

    calls = []

    def answer(url, token, timeout):
        calls.append(url)
        return {"published_at": "2026-11-23T08:15:30Z"}

    monkeypatch.setattr(github, "get_json", answer)
    installation = Installation(Progress(), prefix=tmp_path, uv="uv")
    first = release_time(installation, tmp_path, "0.9.54", HEADED)
    publication = datetime(2026, 11, 23, 8, 15, 30, tzinfo=UTC)
    assert (first.source, first.published_at, first.day) == ("github", publication, publication.date())
    local_publication = publication.astimezone().strftime("%Y-%m-%d %H:%M %Z")
    assert str(render_released(first)) == f"hz 0.9.54 was released {local_publication}."

    def offline(url, token, timeout):
        msg = "offline"
        raise OSError(msg)

    monkeypatch.setattr(github, "get_json", offline)
    assert release_time(installation, tmp_path, "0.9.54", HEADED) == first
    assert len(calls) == 1
    fallback = release_time(installation, tmp_path, "0.9.53", HEADED)
    assert (fallback.source, fallback.published_at, fallback.day.isoformat()) == ("changelog", None, "2026-11-21")
    cut = release_time(installation, tmp_path / "uncached", "0.9.54", HEADED)
    assert (cut.source, cut.published_at, cut.day.isoformat()) == ("changelog", None, "2026-11-22")
    assert str(render_released(cut)) == "The changelog for hz 0.9.54 is dated 2026-11-22."


def test_release_time_cache_is_bound_to_repository_and_version(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from heinzel.modules.system import _service

    repository = {"value": "one/heinzel"}
    calls = []
    monkeypatch.setattr(
        _service, "installed_releases", lambda _installation: SimpleNamespace(repository=repository["value"])
    )

    def answer(url, _token, _timeout):
        calls.append(url)
        return {"published_at": "2026-11-23T08:15:30Z" if "one/heinzel" in url else "2026-11-24T09:00:00Z"}

    monkeypatch.setattr(_service._github, "get_json", answer)
    installation = Installation(Progress(), prefix=tmp_path, uv="uv")
    one = _service.release_time(installation, tmp_path, "0.9.54", HEADED)
    repository["value"] = "two/heinzel"
    two = _service.release_time(installation, tmp_path, "0.9.54", HEADED)
    assert one.day.isoformat() == "2026-11-23"
    assert two.day.isoformat() == "2026-11-24"
    assert len(calls) == 2
    repository["value"] = "one/heinzel"
    assert _service.release_time(installation, tmp_path, "0.9.54", HEADED) == one
    assert len(calls) == 2


@contextmanager
def local_zone(monkeypatch, zone):
    """Set the process timezone and restore it after the environment is restored."""
    try:
        with monkeypatch.context() as local:
            local.setenv("TZ", zone)
            time.tzset()
            yield
    finally:
        time.tzset()


@pytest.fixture
def berlin(monkeypatch):
    with local_zone(monkeypatch, "Europe/Berlin"):
        yield


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset is Unix only")
@pytest.mark.parametrize("raises", [False, True])
def test_local_zone_restores_process_timezone(monkeypatch, raises):
    moment = datetime(2026, 11, 22, 7, 41, tzinfo=UTC)
    with local_zone(monkeypatch, "UTC"):
        assert moment.astimezone().strftime("%H:%M %Z") == "07:41 UTC"
        if raises:
            message = "timezone fixture probe"
            with pytest.raises(RuntimeError, match=message), local_zone(monkeypatch, "Europe/Berlin"):
                raise RuntimeError(message)
        else:
            with local_zone(monkeypatch, "Europe/Berlin"):
                assert moment.astimezone().strftime("%H:%M %Z") == "08:41 CET"
        assert moment.astimezone().strftime("%H:%M %Z") == "07:41 UTC"


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="time.tzset is Unix only")
@pytest.mark.usefixtures("berlin")
def test_newer_release_shows_publish_time_with_zone():
    moment = datetime(2026, 11, 22, 7, 41, tzinfo=UTC)
    note = ReleaseNotes(version="1.0.0", date=moment.date(), published_at=moment, notes="n", url=None)
    console = Console(width=200, force_terminal=False)
    with console.capture() as capture:
        console.print(render([note]))
    assert "hz 1.0.0 (2026-11-22 08:41 CET)" in capture.get()


PAGE = "https://github.com/o/r"
OWN = (
    f"# Changelog\n\n## [0.9.99rc2]({PAGE}/releases/tag/v0.9.99rc2) - 2026-12-28 09:06 UTC\n\n### What is new\n\n"
    "Small repairs, nothing you need to know.\n\n### 🐛 Bug fixes\n\n"
    f"- **chat:** Replies that were lost ([#2]({PAGE}/pull/2)) ([0000002]({PAGE}/commit/0000002))\n\n"
    f"## [0.9.99rc1]({PAGE}/releases/tag/v0.9.99rc1) - 2026-12-27\n\n### What is new\n\n- The clock is back.\n\n"
    f"### ✨ Features\n\n- A clock ([#1]({PAGE}/pull/1)) ([0000001]({PAGE}/commit/0000001))\n\n"
    f"## [0.9.98]({PAGE}/releases/tag/v0.9.98) - 2026-12-16\n"
)


def test_the_command_says_every_change_and_small_repairs_only_without_any(installation, monkeypatch):
    """0.9.99rc90 had an entry, and the command said "Small repairs, nothing you need to know."."""
    monkeypatch.setattr(changelog_module, "__version__", "0.9.99rc2")
    monkeypatch.setattr(changelog_module, "_read_changelog", lambda: OWN)
    console = Console(width=100, force_terminal=False)
    with console.capture() as capture:
        console.print(changelog_module.render_news(changelog_module.news(installation, NO_TOKEN, KERNEL)))
    lines = [line.strip("─ ") for line in capture.get().splitlines()]
    assert lines[1:-1] == [
        "hz 0.9.99rc2 (2026-12-28)",
        "Bug fixes",
        "- chat: Replies that were lost #2",
        "hz 0.9.99rc1 (2026-12-27)",
        "- The clock is back.",
        "Features",
        "- A clock #1",
        "hz 0.9.98 (2026-12-16)",
        "Small repairs, nothing you need to know.",
    ]


def test_newer_versions_say_their_changes_too(github, installation):
    fixes = OWN.partition("### 🐛")[2].partition("\n\n## ")[0]
    github.pages = [[release("v99.0.0", body=f"### 🐛{fixes}"), release(f"v{__version__}")]]
    [notes] = changelog_module.news(installation, NO_TOKEN, KERNEL, newer=True)
    assert (notes.version, notes.sentences) == ("99.0.0", [])
    assert [(change.kind, change.place, change.number) for change in notes.changes] == [("Bug fixes", "chat", 2)]
