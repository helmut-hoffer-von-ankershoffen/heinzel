"""The release page that installed versions read holds the newest stable release (scripts/release_page.py)."""

import base64
import importlib.util
import io
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_page", ROOT / "scripts/release_page.py")
assert SPEC is not None
assert SPEC.loader is not None
page = importlib.util.module_from_spec(SPEC)
sys.modules["release_page"] = page
SPEC.loader.exec_module(page)
NOW = datetime(2026, 12, 23, 12, tzinfo=UTC)
USUAL = 23_000  # bytes of one release with its twelve files


def row(version, number, *, prerelease=None, draft=False, extra=0):
    """A release as GitHub lists it; `number` is its id and how many hours ago it came out."""
    prerelease = "rc" in version or "dev" in version if prerelease is None else prerelease
    return {
        "id": number,
        "tag_name": f"v{version}",
        "draft": draft,
        "prerelease": prerelease,
        "published_at": (NOW - timedelta(hours=number)).isoformat(),
        "body": "ä" * (extra // 2),
        "assets": [{"name": page.chain.MARKER, "uploader": "x" * USUAL}],
    }


def candidates(newest, count, start=1, **more):
    return [row(f"0.9.99rc{newest - n}", start + n, **more) for n in range(count)]


def stables(count, start=500):
    return [row(f"0.9.{98 - n}", start + n) for n in range(count)]


class GitHub:
    """A made-up GitHub: the public page, the signed-in list, the markers and the one write."""

    def __init__(self, monkeypatch, releases, *, rejected=(), channel_file=None, refuse=()):
        self.releases, self.rejected, self.refuse, self.quota = releases, set(rejected), set(refuse), True
        self.channel_file, self.writes, self.waited, self.asked = channel_file, [], [], []
        monkeypatch.setattr(page.chain, "get", self.get)
        monkeypatch.setattr(page.chain, "run", self.run)
        monkeypatch.setattr(page.chain, "fetch", self.fetch)
        monkeypatch.setattr(page.chain, "marker_of", self.marker_of)
        monkeypatch.setattr(page.urllib.request, "urlopen", self.urlopen)
        monkeypatch.setattr(page.time, "sleep", self.waited.append)
        monkeypatch.setattr(page, "datetime", type("Clock", (datetime,), {"now": classmethod(lambda _c, _z: NOW)}))
        monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    def urlopen(self, request, timeout):
        assert timeout
        assert request.get_header("User-agent") == "heinzel/0.9.98"
        assert not request.has_header("Authorization")
        assert request.full_url.endswith("/releases?per_page=30")
        if not self.quota:
            raise HTTPError(request.full_url, 403, "rate limit exceeded", {}, io.BytesIO())
        public = [r for r in self.releases if not r["draft"]][:30]
        return io.BytesIO(json.dumps(public, separators=(",", ":"), ensure_ascii=False).encode())

    def get(self, path):
        if path == "releases/tags/channels":
            return None if self.channel_file is None else {"tag_name": "channels"}
        if path.startswith("releases?per_page=100&page="):
            number = int(path.rpartition("=")[2])
            return self.releases[(number - 1) * 100 : number * 100]
        return next((r for r in self.releases if path == f"releases/{r['id']}"), None)

    def fetch(self, url):
        assert url.endswith("/releases/download/channels/channels.json")
        if self.channel_file == "unreadable":
            raise page.chain.ChainError(url)
        payload = base64.b64encode(json.dumps(self.channel_file).encode()).decode()
        return json.dumps({"payload": payload, "signatures": []}).encode()

    def marker_of(self, release):
        self.asked.append(release["tag_name"])
        return {"accepted": release["tag_name"][1:] not in self.rejected}

    def run(self, argv):
        self.writes.append(argv)
        number = int(argv[4].rpartition("/")[2])
        release = next(r for r in self.releases if r["id"] == number)
        if release["tag_name"][1:] in self.refuse:
            msg = "gh api failed (1): HTTP 403"
            raise page.chain.ChainError(msg)
        release["draft"] = True
        return json.dumps(release)

    @property
    def drafts(self):
        return [r["tag_name"].removeprefix("v0.9.99rc") for r in self.releases if r["draft"]]


def test_thirty_candidates_before_the_stable_release_go_oldest_first_until_it_is_number_twenty(monkeypatch, capsys):
    """v0.9.99rc38: hz 0.9.98 and older found no stable release. rc15, the newest a day old, may be promoted."""
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    assert page.main() == 0
    assert [argv[4].rpartition("/")[2] for argv in hub.writes] == [
        "30",
        "29",
        "28",
        "27",
        "26",
        "25",
        "23",
        "22",
        "21",
        "20",
        "19",
    ]
    assert hub.drafts == ["20", "19", "18", "17", "16", "14", "13", "12", "11", "10", "9"]
    assert "the newest stable release is number 20" in capsys.readouterr().out
    assert hub.waited == [75]  # GitHub's public copy of the page is a minute old
    assert all(
        argv[:4] == ["gh", "api", "--method", "PATCH"] and argv[5:] == ["-F", "draft=true"] for argv in hub.writes
    )


def test_long_notes_are_hidden_although_the_stable_release_is_near(monkeypatch):
    releases = candidates(38, 11) + candidates(27, 3, start=12, extra=90_000) + stables(20)
    hub = GitHub(monkeypatch, releases)
    assert page.size(releases[:30]) > page.WANTED_BYTES
    assert page.main() == 0
    assert hub.drafts == ["26", "25"]  # with rc27 alone the page fits again
    assert page.size([r for r in releases if not r["draft"]][:30]) <= page.WANTED_BYTES


def test_the_newest_ten_stay_even_when_the_page_stays_too_large(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 12, extra=90_000) + stables(20))
    assert page.main() == 1
    assert hub.drafts == ["28", "27"]
    assert "the page has" in capsys.readouterr().out
    assert hub.waited == [75, 60, 60]


@pytest.mark.parametrize("releases", [candidates(38, 14) + stables(20), stables(40)], ids=["it-fits", "only-stables"])
def test_a_page_that_fits_is_left_alone(monkeypatch, releases):
    hub = GitHub(monkeypatch, releases)
    assert page.main() == 0
    assert (hub.writes, hub.waited, hub.asked) == ([], [], [])


def test_a_stable_release_is_never_hidden_however_large(monkeypatch, capsys):
    hub = GitHub(monkeypatch, [row(f"0.9.{98 - n}", n + 1, extra=12_000) for n in range(40)])
    assert page.main() == 1
    assert hub.writes == []
    assert "error: hz 0.9.66 to 0.9.98 may not find the newest stable release: the page has" in capsys.readouterr().out


def test_the_newest_ten_the_accepted_ones_and_a_promotable_one_stay(monkeypatch):
    """The newest accepted is rc20, the one to go back to rc18, and the newest a day old rc12; the rest may go."""
    accepted = {20, 18, 12, 11}
    rejected = [f"0.9.99rc{n}" for n in range(1, 39) if n not in accepted]
    hub = GitHub(monkeypatch, candidates(38, 38) + stables(20), rejected=rejected)
    assert page.main() == 0
    public = {int(r["tag_name"].rpartition("rc")[2]) for r in hub.releases if r["prerelease"] and not r["draft"]}
    assert public == {*range(23, 39), 20, 18, 12}  # as many as fit before number 20


def test_what_the_channel_file_names_stays_public(monkeypatch):
    named = {
        "channels": {"dev": {"version": "0.9.99rc38"}, "beta": None},
        "earlier": [{"version": "0.9.99rc11"}, {"version": "0.9.99rc9"}],
    }
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), channel_file=named)
    assert page.main() == 0
    assert not {"11", "9"} & set(hub.drafts)
    assert len(hub.drafts) == 11


def test_nothing_is_hidden_when_the_channel_file_cannot_be_read(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), channel_file="unreadable")
    assert page.main() == 1
    assert hub.writes == []
    assert "could not be put in order" in capsys.readouterr().out


def test_a_refused_change_is_reported_and_the_others_still_happen(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), refuse=["0.9.99rc9", "0.9.99rc12"])
    assert page.main() == 1
    assert hub.drafts == ["20", "19", "18", "17", "16", "14", "13", "11", "10"]
    said = capsys.readouterr().out
    assert "error: v0.9.99rc9 could not be made a draft: gh api failed (1): HTTP 403" in said
    assert "error: v0.9.99rc12" in said
    assert "may not find" not in said  # number 22 is still on the page


def test_a_stable_release_that_stays_off_the_page_fails_loudly(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), refuse=[f"0.9.99rc{number}" for number in range(9, 39)])
    assert page.main() == 1
    assert "is not among the first 30 of 30 releases" in capsys.readouterr().out
    assert hub.waited == [0]  # nothing changed, so there is nothing to wait for


def test_the_page_is_read_again_until_github_shows_the_change(monkeypatch):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    stale = json.dumps(hub.releases[:30], separators=(",", ":")).encode()
    answers = iter([stale, stale, None])
    fresh = hub.urlopen
    monkeypatch.setattr(
        page.urllib.request,
        "urlopen",
        lambda request, timeout: io.BytesIO(old) if (old := next(answers)) else fresh(request, timeout),
    )
    assert page.main() == 0
    assert hub.waited == [75, 60]


def test_drafts_of_the_signed_in_list_neither_count_nor_change(monkeypatch):
    """The token of the job sees every draft; an installed hz sees none."""
    hidden = candidates(24, 24, start=100, draft=True)
    hub = GitHub(monkeypatch, candidates(48, 24) + hidden + stables(20))
    assert page.main() == 0
    assert {int(argv[4].rpartition("/")[2]) for argv in hub.writes} == {23, 22, 21, 20, 19}
    assert page.listing() == [r for r in hub.releases if not r["draft"]]


@pytest.mark.parametrize("code", [403, 500])
def test_a_shared_address_without_requests_left_measures_the_signed_in_list(monkeypatch, capsys, code):
    hub = GitHub(monkeypatch, candidates(38, 30) + candidates(8, 3, start=60, draft=True) + stables(20))
    hub.quota = False
    if code == 403:
        measured = page.public_page()
        hub.quota = True
        assert page.public_page() == measured
        hub.quota = False
        assert page.main() == 0
        assert "no anonymous requests left" in capsys.readouterr().out
        return

    def broken(request, timeout):
        raise HTTPError(request.full_url, code, "error", {}, io.BytesIO())

    monkeypatch.setattr(page.urllib.request, "urlopen", broken)
    assert page.main() == 1
    assert hub.writes == []


def test_builds_and_other_pre_releases_are_nobodys_candidates(monkeypatch):
    builds = [row(f"0.9.100.dev{40 - n}", n + 1) for n in range(25)] + [row("0.9.97", 80) | {"tag_name": "channels"}]
    hub = GitHub(monkeypatch, builds + stables(20))
    assert page.main() == 0  # number 27 is still found
    assert hub.writes == []


def test_a_candidate_under_its_plain_number_is_one_until_it_is_promoted(monkeypatch):
    plain = [row(f"0.9.{160 - n}", n + 1, prerelease=True) for n in range(25)]
    hub = GitHub(monkeypatch, [*plain, *stables(20)])
    assert page.main() == 0
    hidden = [142, 141, 140, 139, 138, 136]  # 137 is the newest a day old
    assert [r["tag_name"] for r in hub.releases if r["draft"]] == [f"v0.9.{n}" for n in hidden]
    assert not any(r["draft"] for r in hub.releases if not r["prerelease"])


def test_what_is_no_candidate_any_more_is_not_touched(monkeypatch):
    old = row("0.9.99rc9", 30)
    hub = GitHub(monkeypatch, [old | {"prerelease": False}])
    with pytest.raises(page.chain.ChainError, match="no public candidate any more"):
        page.hide(old)
    hub.releases = [old | {"tag_name": "v0.9.99rc8"}]
    with pytest.raises(page.chain.ChainError, match="no public candidate any more"):
        page.hide(old)
    assert hub.writes == []
    hub.releases = [old]
    monkeypatch.setattr(page.chain, "run", lambda _: json.dumps(old))
    with pytest.raises(page.chain.ChainError, match="is still public"):
        page.hide(old)


def test_a_candidate_whose_marker_cannot_be_read_stays(monkeypatch):
    def marker_of(release):
        if release["id"] in {13, 14}:
            msg = "the acceptance marker is unreadable"
            raise page.chain.ChainError(msg)
        return {"accepted": release["id"] > 14}

    GitHub(monkeypatch, [])
    monkeypatch.setattr(page.chain, "marker_of", marker_of)
    keep = page.kept(candidates(38, 30), set(), NOW)
    assert {tag.rpartition("rc")[2] for tag in keep} >= {"26", "25", "24", "23"}


def test_the_verdict_job_keeps_the_page_after_an_accepted_release_and_never_undoes_it():
    steps = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text())["jobs"]["verdict"]["steps"]
    (step,) = [step for step in steps if "scripts/release_page.py" in step.get("run", "")]
    names = [candidate.get("id") for candidate in steps]
    assert steps.index(step) > names.index("verdict")
    assert step["if"] == "${{ !cancelled() && steps.verdict.outcome == 'success' }}"
    assert step["continue-on-error"] is True  # a red verdict would start another tail
    assert step["run"].index("status page failure") < step["run"].index("exit 1")
    assert "RELEASE_TOKEN" not in str(step)
