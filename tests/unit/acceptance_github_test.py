"""The release acceptance and GitHub: who has a login, that hz never gets the token, and the limit in plain words."""

import contextlib
import importlib.util
import json
import os
import subprocess
import sys
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.modules.system._github import RateLimitedError
from heinzel.modules.system.plugin._sources import github_getter
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "ghs_ofTheJobAndNobodyElse"


def load(name: str):
    spec = importlib.util.spec_from_file_location(f"acceptance_{name}", ROOT / f"scripts/acceptance/{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness, summary = load("run_acceptance"), load("summary")


class GitHub:
    """Answers the harness instead of api.github.com and keeps what it was asked."""

    def __init__(self, monkeypatch):
        self.asked, self.status, self.limit = [], 200, {"X-RateLimit-Remaining": "9"}
        monkeypatch.setattr(harness.urllib.request, "build_opener", self.opener)

    def opener(self, *handlers):
        # urllib's own handler hands the Authorization header on to whatever host a redirect names.
        assert any(isinstance(handler, harness._NoRedirect) for handler in handlers)
        return SimpleNamespace(open=self.open)

    def open(self, request, *, timeout):
        assert timeout
        self.asked.append((request.full_url, request.get_header("Accept"), request.get_header("Authorization")))
        if self.status != 200:
            headers = Message()
            for name, value in self.limit.items():
                headers[name] = value
            words = {403: "Forbidden", 404: "Not Found"}[self.status]
            raise urllib.error.HTTPError(request.full_url, self.status, words, headers, None)
        return contextlib.nullcontext(SimpleNamespace(status=200, read=lambda _most: b'{"stars": 3}'))


@pytest.fixture
def github(monkeypatch):
    return GitHub(monkeypatch)


@pytest.fixture
def login(tmp_path_factory, github):
    folder = Path("/tmp") / f"hz-gh-{os.getpid()}-{tmp_path_factory.mktemp('gh').name}"  # noqa: S108 - a socket's path is short
    folder.mkdir(mode=0o700)
    found = harness.GitHubLogin(TOKEN, folder)
    found.stand_in(folder)
    yield found
    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()


def gh(login, *words):
    program = Path(login.address).with_name("gh")
    return subprocess.run(
        [program, *words], capture_output=True, text=True, check=False, timeout=process_hang(), env={}
    )


@pytest.mark.parametrize("limit", [{"X-RateLimit-Remaining": "0"}, {"X-RateLimit-Remaining": "9", "Retry-After": "60"}])
def test_hz_reads_github_through_the_stand_in_as_through_a_signed_in_gh(login, github, monkeypatch, limit):
    monkeypatch.setenv("PATH", str(Path(login.address).parent))
    read = github_getter(None)
    assert read("repos/a/b/contents/x?ref=c") == {"stars": 3}
    url = "https://api.github.com/repos/a/b/contents/x?ref=c"
    assert github.asked == [(url, "application/vnd.github+json", f"Bearer {TOKEN}")]
    github.status = 404
    with pytest.raises(LookupError, match="Not Found"):
        read("repos/a/none")
    assert not login.limited
    github.status, github.limit = 403, limit
    with pytest.raises(RateLimitedError):
        read("repos/a/b")
    assert login.limited
    assert login.requests == {"repos/a/b/contents/x?ref=c": 1, "repos/a/none": 1, "repos/a/b": 1}


def test_a_refusal_for_another_reason_is_no_limit(login, github):
    github.status = 403
    done = gh(login, "api", "repos/a/b")
    assert (done.returncode, done.stderr) == (1, "gh: Forbidden (HTTP 403)\n")
    assert not login.limited


@pytest.mark.parametrize(
    "words",
    [
        ("auth", "token"),
        ("auth", "git-credential", "get"),
        ("api", "-X", "DELETE", "repos/a/b"),
        ("api", "repos/a/b", "-f", "name=c"),
        ("api", "user"),
        ("api", "https://example.org/repos/a/b"),
        ("api", "repos/a/b/../../../user"),
    ],
)
def test_the_stand_in_gives_no_token_and_only_reads_repositories(login, github, words):
    done = gh(login, *words)
    assert done.returncode == 1
    assert not done.stdout
    assert not github.asked
    assert "gh auth login" not in done.stderr  # hz would take that for signed out and ask without a login


def test_the_stand_in_names_the_option_it_does_not_know(login):
    assert gh(login, "api", "-X", "DELETE", "repos/a/b").stderr == "gh: the acceptance's stand-in does not know -X\n"


def test_the_stand_in_holds_no_token_and_says_its_version(login):
    assert TOKEN not in Path(login.address).with_name("gh").read_text(encoding="utf-8")
    assert gh(login, "--version").stdout == "gh version 2 (acceptance stand-in)\n"


def test_a_case_finds_gh_only_with_a_login_and_its_environment_never_holds_the_token(login, tmp_path):
    for name, given in (("with", login), ("without", None)):
        folder = tmp_path / name
        folder.mkdir()
        ctx = {"args": SimpleNamespace(expect_version="1.2.3"), "explicit_profile": None, "github": given}
        case = harness.Case("2", folder, ctx)
        assert (case.root / "guard/gh").exists() is (given is not None)
        assert case.env["PATH"].split(os.pathsep)[0] == str(case.root / "guard")  # before a gh of the machine
        assert TOKEN not in json.dumps(case.env)


def test_no_environment_keeps_the_token_once_the_harness_runs():
    """What a process was started with stays readable for the user's other programs, so the harness starts anew."""
    program = (
        "import importlib.util, os, subprocess, sys\n"
        f"spec = importlib.util.spec_from_file_location('h', {str(ROOT / 'scripts/acceptance/run_acceptance.py')!r})\n"
        "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
        "token = h.take_token(os.environ, ['-c', os.environ['PROGRAM']])\n"
        "shown = open('/proc/self/environ').read() if sys.platform == 'linux' else subprocess.run(\n"
        "    ['/bin/ps', '-Eww', '-o', 'command=', '-p', str(os.getpid())], capture_output=True, text=True).stdout\n"
        "print(token, 'KEPT=yes' in shown, token in shown, h.LENT_TOKEN in os.environ, h.TOKEN_PIPE in os.environ)\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", program],
        env={harness.LENT_TOKEN: TOKEN, "PROGRAM": program.replace(TOKEN, ""), "KEPT": "yes"},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert done.stdout.split() == [TOKEN, "True", "False", "False", "False"], done.stderr


def test_a_run_without_a_token_starts_only_once():
    def start(*_):
        pytest.fail("started again")

    assert not harness.take_token({harness.LENT_TOKEN: "", "HOME": "/x"}, [], start)
    assert not harness.take_token({"GH_TOKEN": "gho_ofAPerson", "HOME": "/x"}, [], start)  # on their own Mac


def test_a_file_of_the_tested_hz_that_holds_the_token_is_found(login, tmp_path):
    for name in ("data_dir/a.json", "logs/1.log", "uv-cache/big.whl", "data_dir/tools/b.json"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fine", encoding="utf-8")
    assert login.reached(tmp_path) == []
    (tmp_path / "data_dir/a.json").write_text(f'{{"token": "{TOKEN}"}}', encoding="utf-8")
    (tmp_path / "data_dir/tools/b.json").write_text(TOKEN, encoding="utf-8")
    assert login.reached(tmp_path) == ["data_dir/a.json", "data_dir/tools/b.json"]


def run_case(monkeypatch, tmp_path, action, github=None):
    monkeypatch.setitem(harness.RUNNERS, "2", action)
    monkeypatch.setattr(harness, "manager_gate", dict)  # asks this machine's launchd
    ctx = {"args": SimpleNamespace(expect_version="1.2.3"), "explicit_profile": None, "github": github}
    return harness.run_case("2", tmp_path, ctx)[0]


def noted(case):
    (case.root / "cache_dir").mkdir()
    (case.root / "cache_dir/github-limit.json").write_text('{"until": 1798096139.0}', encoding="utf-8")


def said(case):
    case.write_log("update", "", "GitHub's request limit is used up until 08:08. Try again then.")


@pytest.mark.parametrize(("trace", "until"), [(noted, " until 07:08 UTC"), (said, "")])
def test_a_case_that_met_the_limit_says_so_and_not_that_the_release_failed(monkeypatch, tmp_path, trace, until):
    def action(case):
        trace(case)
        case.step("the update", lambda: harness.fail("The update installed 0.9.66, expected 0.9.99"))

    record = run_case(monkeypatch, tmp_path, action)
    limit = f"GitHub's limit of 60 requests an hour without a login is used up for this machine's address{until}."
    assert record["status"] == "REFUSED"
    assert record["first_failure"]["refused"] == (
        f"{limit} Start the acceptance again after that. "
        "It stopped at: the update The update installed 0.9.66, expected 0.9.99"
    )
    assert record["steps"][0]["failure"] == "The update installed 0.9.66, expected 0.9.99"  # nothing is hidden
    args = SimpleNamespace(candidate_wheel_url="x")
    assert harness.verdict(args, {"2": record}) == "REFUSED"
    assert harness.exit_code("REFUSED") != 0
    assert limit in summary.summarize({"cases": {"2": record}})


def test_a_forbidden_403_of_the_limit_is_named_as_the_limit(monkeypatch, tmp_path):
    def action(case):
        noted(case)
        case.scan("update", "HTTP 403")

    record = run_case(monkeypatch, tmp_path, action)
    assert record["status"] == "REFUSED"
    assert record["first_failure"]["refused"].endswith("It stopped at: HTTP 403 in its output")


def test_the_limit_of_the_jobs_own_token_is_named_as_that(monkeypatch, tmp_path):
    github = SimpleNamespace(limited=False, stand_in=lambda _folder: None)

    def action(_case):
        github.limited = True
        harness.fail("no preview")

    record = run_case(monkeypatch, tmp_path, action, github)
    assert record["first_failure"]["refused"].startswith("GitHub's hourly limit for the job's token is used up. ")


def test_the_limit_an_earlier_case_met_does_not_excuse_a_later_one(monkeypatch, tmp_path):
    github = SimpleNamespace(limited=False, stand_in=lambda _folder: None)
    record = run_case(monkeypatch, tmp_path, lambda _case: setattr(github, "limited", True), github)
    assert record["status"] == "PASS"
    (tmp_path / "second").mkdir()
    record = run_case(monkeypatch, tmp_path / "second", lambda _case: harness.fail("broken"), github)
    assert record["status"] == "FAIL"


@pytest.mark.parametrize("until", ["1e999", "NaN", "1e20"])
def test_a_damaged_note_of_the_limit_stops_no_acceptance(monkeypatch, tmp_path, until):
    def action(case):
        (case.root / "cache_dir").mkdir()
        (case.root / "cache_dir/github-limit.json").write_text(f'{{"until": {until}}}', encoding="utf-8")

    assert run_case(monkeypatch, tmp_path, action)["status"] == "PASS"


def test_hz_that_coped_with_the_limit_passes_and_a_failure_without_it_stays_one(monkeypatch, tmp_path):
    record = run_case(monkeypatch, tmp_path, noted)
    assert record["status"] == "PASS"
    assert "used up" in record["notes"]["github_limit"]
    (tmp_path / "second").mkdir()
    record = run_case(monkeypatch, tmp_path / "second", lambda _case: harness.fail("broken"))
    assert record["status"] == "FAIL"
    assert "github_limit" not in record["notes"]


def test_the_receipt_says_what_the_run_cost_the_address_at_most(monkeypatch):
    monkeypatch.setattr(harness, "_release_quota", lambda _timeout, _version: (57, 1798096139))
    before = harness.address_left("1.2.3")
    assert before == {"left": 57, "resets": "07:08:59 UTC"}
    assert harness.left_words("start", before) == (
        "GitHub's hourly limit for this address at the start: 57 of 60 requests without a login left, "
        "until 07:08:59 UTC"
    )
    lost = "this address lost 3 of its 60 requests an hour, by this run and all others"
    assert harness.address_words(before, before | {"left": 54}) == lost
    unused = {"left": 60, "resets": "07:01:00 UTC"}  # an unused hour starts with its first request
    assert harness.address_words(unused, before) == lost
    later = {"left": 59, "resets": "08:09:03 UTC"}
    assert harness.address_words(before, later) == (
        "this address had 57 requests left, and 59 after GitHub's reset between"
    )

    monkeypatch.setattr(harness, "_release_quota", lambda *_: harness._release_quota_headers({}))  # no numbers in it
    assert harness.address_left("1.2.3") is None
    assert "not known" in harness.address_words(None, before)
    assert harness.left_words("end", None) == "GitHub's hourly limit for this address at the end: not known"


def test_only_the_macos_shards_are_lent_the_read_only_token_and_only_the_harness_gets_it():
    text = (ROOT / ".github/workflows/acceptance.yml").read_text(encoding="utf-8")
    assert text.count("github.token") == 2  # none for the whole workflow either: every shard would get that one
    jobs = yaml.safe_load(text)["jobs"]
    holders = [
        (name, step["name"])
        for name, job in jobs.items()
        for step in job.get("steps", [])
        if "github.token" in json.dumps(step)
    ]
    assert holders == [
        ("pins", "Pin the release bytes once for every shard"),
        ("shard", "Run the acceptance harness"),
    ]
    lent = {harness.LENT_TOKEN: "${{ github.event_name == 'pull_request' && github.token || '' }}"}
    assert next(step for step in jobs["pins"]["steps"] if step.get("id") == "pins")["env"] == lent  # it runs no hz
    step = next(step for step in jobs["shard"]["steps"] if step.get("name") == "Run the acceptance harness")
    # Linux: without a login
    assert step["env"][harness.LENT_TOKEN] == "${{ runner.os == 'macOS' && github.token || '' }}"
    assert step["run"].startswith('exec "$(uv python find 3.15)" -I scripts/acceptance/run_acceptance.py ')
    assert all("github.token" not in json.dumps(job.get("env", {})) for job in jobs.values())
    assert all(set(job["permissions"].values()) <= {"read"} for job in jobs.values())


def test_the_summary_says_how_hz_asked_github():
    one = summary.summarize({"github": {"way": harness.SIGNED_IN, "what": "…"}})
    assert "GitHub was asked: signed in." in one
    of_all = summary.summarize({"github": {"public": harness.ANONYMOUS, "update": harness.ANONYMOUS}})
    assert "GitHub was asked: public without a login; update without a login." in of_all
