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
    """A release as GitHub lists it; `number` is its id and how many quarters of an hour ago it came out."""
    prerelease = "rc" in version or "dev" in version if prerelease is None else prerelease
    return {
        "id": number,
        "tag_name": f"v{version}",
        "draft": draft,
        "prerelease": prerelease,
        "published_at": (NOW - timedelta(minutes=15 * number)).isoformat(),
        "body": "ä" * (extra // 2),
        "assets": [{"name": page.chain.MARKER, "uploader": "x" * USUAL}],
    }


def candidates(newest, count, start=1, **more):
    return [row(f"0.9.99rc{newest - n}", start + n, **more) for n in range(count)]


def stables(count, start=5000):
    return [row(f"0.9.{98 - n}", start + n) for n in range(count)]


class GitHub:
    """A made-up GitHub: the public page, the signed-in list, the markers and the one write."""

    def __init__(self, monkeypatch, releases, *, rejected=(), channel_file=None, refuse=()):
        self.releases, self.rejected, self.refuse, self.quota = releases, set(rejected), set(refuse), True
        self.channel_file, self.writes, self.waited, self.asked, self.runs = channel_file, [], [], [], {}
        monkeypatch.delenv("CHANNEL_FILE", raising=False)
        monkeypatch.delenv("STARTED_BY", raising=False)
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
        if path.startswith("actions/workflows/"):
            assert path.endswith("/runs?per_page=100")
            return {"workflow_runs": self.runs.get(path.split("/")[2], [])}
        if path.startswith("releases?per_page=100"):
            number = int(path.rpartition("&page=")[2] or 1) if "&page=" in path else 1
            listed = sorted(self.releases, key=lambda r: not r["draft"])  # drafts first, as for every writer
            return listed[(number - 1) * 100 : number * 100]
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


def numbers(rows):
    return [int(r["tag_name"].rpartition("rc")[2]) for r in rows]


def test_thirty_candidates_before_the_stable_release_go_oldest_first_until_it_is_number_twenty_six(monkeypatch, capsys):
    """v0.9.99rc38: hz 0.9.98 and older found no stable release any more."""
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))  # from 11:45 back to 04:30
    assert page.main() == 0
    assert hub.drafts == ["14", "13", "12", "11", "10"]  # rc9 is the first of the day and of 03 to 06 o'clock
    assert [argv[4].rpartition("/")[2] for argv in hub.writes] == ["29", "28", "27", "26", "25"]
    assert "the newest stable release is number 26" in capsys.readouterr().out
    assert hub.waited == [75]  # GitHub's public copy of the page is a minute old
    assert all(
        argv[:4] == ["gh", "api", "--method", "PATCH"] and argv[5:] == ["-F", "draft=true"] for argv in hub.writes
    )


def test_long_notes_are_hidden_although_the_stable_release_is_near(monkeypatch):
    long = candidates(34, 3, start=5, extra=90_000)
    releases = [*candidates(38, 4), *long, *candidates(31, 7, start=8), *stables(20)]
    hub = GitHub(monkeypatch, releases)
    assert page.size(releases[:30]) > page.WANTED_BYTES
    assert page.main() == 0
    assert hub.drafts == ["33", "32"]  # older ones with short notes would free nothing: a release moves up for each
    assert page.size([r for r in releases if not r["draft"]][:30]) <= page.WANTED_BYTES


def test_what_must_stay_stays_even_when_the_page_stays_too_large(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 12, extra=400_000) + stables(20))
    assert page.main() == 1
    assert sorted(set(range(27, 39)) - {int(n) for n in hub.drafts}) == [27, 36, 37, 38]
    assert "the page has" in capsys.readouterr().out
    assert hub.waited == [75, 60, 60]


@pytest.mark.parametrize("releases", [candidates(38, 20) + stables(20), stables(40)], ids=["it-fits", "only-stables"])
def test_a_page_that_fits_is_left_alone(monkeypatch, releases):
    hub = GitHub(monkeypatch, releases)
    assert page.main() == 0
    assert (hub.writes, hub.waited, hub.asked) == ([], [], [])


def test_a_stable_release_is_never_hidden_however_large(monkeypatch, capsys):
    hub = GitHub(monkeypatch, [row(f"0.9.{98 - n}", n + 1, extra=12_000) for n in range(40)])
    assert page.main() == 1
    assert hub.writes == []
    assert "error: hz 0.9.66 to 0.9.98 may not find the newest stable release: the page has" in capsys.readouterr().out


def test_only_accepted_candidates_hold_a_slot_and_the_newest_three_and_two_accepted_stay(monkeypatch):
    accepted = {31, 30, 28, 20, 12, 11}
    hub = GitHub(monkeypatch, [], rejected=[f"0.9.99rc{n}" for n in range(1, 39) if n not in accepted])
    keep = page.kept(candidates(38, 38) + stables(3), set(), NOW)
    # 38, 37 and 36 are the newest, 31 and 30 the newest accepted. By UTC, 09 to 12 o'clock holds 31, 30 and 28, so its
    # first is 28; 06 to 09 holds 20; 03 to 06 holds 12 and 11. For 3 hours of age it is 20, for 6 it is 12.
    assert keep == {f"v0.9.99rc{n}" for n in (38, 37, 36, 31, 30, 28, 20, 12, 11)}
    assert len(hub.asked) == 38


def test_a_plain_number_holds_the_slot_before_an_rc(monkeypatch):
    """One release then serves Beta and Dev."""
    GitHub(monkeypatch, [])
    rows = [row(f"0.9.99rc{60 - n}", n + 26) for n in range(8)]  # 05:30 down to 03:45
    rows[3] = row("0.9.98", 29, prerelease=True)  # 04:45
    keep = page.kept([*candidates(90, 12), *rows, row("0.9.90", 5000)], set(), NOW)
    assert "v0.9.98" in keep
    assert "v0.9.99rc53" not in keep  # the first of them by the clock


def test_each_age_has_a_release_for_dev_and_a_plain_one_for_beta():
    rows = [row("0.9.101rc2", 11), row("0.9.101rc1", 13), row("0.9.100", 20, prerelease=True), row("0.9.99", 21)]
    assert [r["tag_name"] for r in page.by_age(rows, NOW)] == ["v0.9.101rc1", "v0.9.100"]  # 3 h; nothing is 6 h old


def test_what_the_channel_file_names_and_what_is_in_its_tail_stays_public(monkeypatch):
    named = {
        "channels": {"dev": {"version": "0.9.99rc38"}, "beta": None},
        "earlier": [{"version": "0.9.99rc11"}, {"version": "0.9.99rc10"}],
    }
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), channel_file=named)
    hub.runs["release-tail.yml"] = [
        {"id": 1, "display_title": "Release tail v0.9.99rc12", "status": "waiting"},
        {"id": 2, "display_title": "Release tail v0.9.99rc13", "status": "completed"},
        {"id": 3, "display_title": "Release tail v0.9.99rc14", "status": "in_progress"},
    ]
    assert page.main() == 0
    assert hub.drafts == ["19", "18", "17", "16", "13"]  # rc15 came out at six o'clock, the first of its slot


def test_a_candidate_that_is_being_promoted_or_proved_stays_public(monkeypatch):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    hub.runs["promote.yml"] = [
        {"id": 1, "display_title": "Promote v0.9.99rc10", "status": "queued"},
        {"id": 2, "display_title": "Promote v0.9.99rc11 (dry run)", "status": "in_progress"},
    ]
    hub.runs["stable-update.yml"] = [{"id": 3, "display_title": "Stable update v0.9.99rc12", "status": "in_progress"}]
    assert page.main() == 0
    assert hub.drafts == ["18", "17", "16", "14", "13"]
    for name, title in (("promote.yml", "Promote v"), ("stable-update.yml", "Stable update v")):
        assert workflow(name)["run-name"].startswith(title + "${{ inputs.version }}${{ !inputs.apply && ' (dry run)'")
        assert name in page.USERS
    assert workflow("release-tail.yml")["run-name"] == "Release tail v${{ inputs.version }}"


def test_nothing_is_hidden_while_the_channel_file_is_being_written(monkeypatch, capsys):
    """That run may have read the list already, and starts the page again when it is done."""
    hub = GitHub(monkeypatch, candidates(38, 28) + stables(20))
    hub.runs["channel-file.yml"] = [
        {"id": 7, "display_title": "Channel file", "status": "in_progress"},
        {"id": 8, "display_title": "Channel file", "status": "queued"},
    ]
    monkeypatch.setenv("STARTED_BY", "7")
    assert page.main() == 0
    assert hub.writes == []
    assert "the channel file is being written; nothing is hidden" in capsys.readouterr().out
    hub.runs["channel-file.yml"][1]["status"] = "completed"
    assert page.main() == 0  # the run that started this one is done with its file, though not completed
    assert len(hub.writes) == 3


def test_a_page_that_no_longer_shows_stable_is_an_alarm_even_while_the_file_is_being_written(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    hub.runs["channel-file.yml"] = [{"id": 8, "display_title": "Channel file", "status": "waiting"}]
    assert page.main() == 1
    assert hub.writes == []
    assert "error: hz 0.9.66 to 0.9.98 may not find the newest stable release" in capsys.readouterr().out


def test_a_missing_channel_file_hides_nothing_once_it_is_switched_on(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    monkeypatch.setenv("CHANNEL_FILE", "on")
    assert page.main() == 1
    assert hub.writes == []
    assert "the channel file is switched on, but its release is not there" in capsys.readouterr().out


def test_the_runs_that_use_a_candidate_must_be_readable(monkeypatch):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20))
    hub.runs["promote.yml"] = None
    assert page.main() == 1
    assert hub.writes == []


def offered(accepted, now):
    """What the channel file names: the newest, and for each age the newest that is at least so old."""
    return {r["tag_name"] for r in [*accepted[:1], *page.by_age(accepted, now)]}


def test_ten_days_at_four_candidates_an_hour_leave_every_age_a_release_and_stable_on_the_page(monkeypatch):
    """The file first, drafts after it. A candidate ten hours in its tail stays, though thirty newer ones came."""
    GitHub(monkeypatch, [])
    monkeypatch.setattr(page, "WANTED_BYTES", 10**9)
    public, start, longest, seen = [row("0.9.98", 0)], NOW - timedelta(days=10), 0, set()
    waiting = "v0.9.99rc700"
    for number in range(1, 961):
        now = start + timedelta(minutes=15 * number)
        new = {"tag_name": f"v0.9.99rc{number}", "draft": False, "prerelease": True, "published_at": now.isoformat()}
        public.insert(0, new)
        named = offered([r for r in public if r["prerelease"]], now)
        assert named <= {r["tag_name"] for r in public}
        tail = {waiting} if 700 <= number < 740 else set()
        gone = page.superseded(public, page.kept(public, named | tail, now))
        public = [r for r in public if r not in gone]
        shown = {r["tag_name"] for r in public}
        assert named | tail <= shown
        longest = max(longest, page.place(public))
        if number <= 192 * 4 + 1:
            continue  # the first eight days fill the slots
        ages = [now - page.moment(r) for r in public if r["prerelease"]]
        for age in page.AGES:
            youngest = min(old for old in ages if old >= age)
            assert youngest <= age + timedelta(hours=3 if age <= timedelta(hours=24) else 24)
        assert any(timedelta(hours=24) <= old <= timedelta(hours=27) for old in ages)
        seen.add(len(ages))
    assert longest <= page.LAST_PLACE
    assert max(seen) <= 25


def test_the_ages_are_those_of_the_channel_file():
    feed = page.chain.load_script("release_feed")
    assert getattr(feed, "AGES", page.AGES) == page.AGES


def test_nothing_is_hidden_when_the_channel_file_cannot_be_read(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), channel_file="unreadable")
    assert page.main() == 1
    assert hub.writes == []
    assert "could not be put in order" in capsys.readouterr().out


def test_a_refused_change_is_reported_and_the_others_still_happen(monkeypatch, capsys):
    hub = GitHub(monkeypatch, candidates(38, 30) + stables(20), refuse=["0.9.99rc10", "0.9.99rc12"])
    assert page.main() == 1
    assert hub.drafts == ["14", "13", "11"]
    said = capsys.readouterr().out
    assert "error: v0.9.99rc10 could not be made a draft: gh api failed (1): HTTP 403" in said
    assert "error: v0.9.99rc12" in said
    assert "may not find" not in said  # number 28 is still on the page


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


def test_three_hundred_drafts_before_the_public_releases_blind_nobody(monkeypatch):
    """GitHub lists all drafts first to a token with write rights; an installed hz sees none of them."""
    hidden = candidates(320, 320, start=200, draft=True)
    hub = GitHub(monkeypatch, candidates(350, 30) + hidden + stables(20))
    assert page.main() == 0
    assert [int(argv[4].rpartition("/")[2]) for argv in hub.writes] == [29, 28, 27, 26, 25]
    assert page.listing() == [r for r in hub.releases if not r["draft"]]
    assert page.chain.newest_final(page.chain.get) == "0.9.98"
    assert len(page.chain.final_releases(page.chain.get)) == 20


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
    builds = [row(f"0.9.100.dev{40 - n}", n + 1) for n in range(26)] + [row("0.9.97", 80) | {"tag_name": "channels"}]
    hub = GitHub(monkeypatch, builds + stables(20))
    assert page.main() == 0  # number 28 is still found
    assert hub.writes == []


def test_a_candidate_under_its_plain_number_is_one_until_it_is_promoted(monkeypatch):
    plain = [row(f"0.9.{160 - n}", n + 1, prerelease=True) for n in range(28)]
    hub = GitHub(monkeypatch, [*plain, *stables(20)])
    assert page.main() == 0
    assert [r["tag_name"] for r in hub.releases if r["draft"]] == ["v0.9.136", "v0.9.135", "v0.9.134"]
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

    GitHub(monkeypatch, [])
    monkeypatch.setattr(page.chain, "marker_of", marker_of)
    keep = page.kept(candidates(38, 30), set(), NOW)
    assert keep == {f"v0.9.99rc{n}" for n in (38, 37, 36, 26, 25)}


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))


def test_the_page_is_put_in_order_by_a_run_of_its_own_after_the_channel_file_and_never_beside_a_promotion():
    own = workflow("release-page.yml")
    assert own["concurrency"] == workflow("promote.yml")["concurrency"]
    ((name, job),) = own["jobs"].items()
    assert (name, job["timeout-minutes"]) == ("page", 30)
    assert job["permissions"] == {"contents": "write", "actions": "read"}
    step = job["steps"][-1]
    assert "scripts/release_page.py" in step["run"]
    assert step["env"]["CHANNEL_FILE"] == "${{ vars.CHANNEL_FILE }}"

    tail, file = workflow("release-tail.yml")["jobs"], workflow("channel-file.yml")["jobs"]
    start = 'gh workflow run release-page.yml -R "$GITHUB_REPOSITORY" --ref main'
    assert step["env"]["STARTED_BY"] == "${{ inputs.started_by }}"
    for jobs, more in ((tail, ""), (file, ' -f started_by="$GITHUB_RUN_ID"')):
        assert jobs["release-page"]["steps"][0]["run"] == start + more
        assert jobs["release-page"]["permissions"] == {"actions": "write"}
        assert not [other for other in jobs.values() if "release-page" in str(other.get("needs", ""))]
    assert file["release-page"]["needs"] == "sign"
    condition = file["release-page"]["if"]
    assert condition.startswith("!cancelled() && ")  # also when the file failed: the one online protects what it names
    assert "vars.CHANNEL_FILE == 'on'" in condition
    assert tail["release-page"]["needs"] == "verdict"
    assert "vars.CHANNEL_FILE != 'on'" in tail["release-page"]["if"]
    assert "vars.CHANNEL_FILE == 'on'" in tail["channel-file"]["if"]
    assert "release_page.py" not in str(tail)
