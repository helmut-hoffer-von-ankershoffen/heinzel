"""One automatic failed-jobs rerun of a release candidate, only when every failure is a KNOWN flake (ADR 0172)."""

import datetime as dt
import re
from pathlib import Path
from subprocess import CompletedProcess

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
TODAY = dt.date(2026, 11, 28)
RUN = 4242


@pytest.fixture
def rerun(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_rerun

    return release_rerun


REGISTRY = """
[[known]]
match = "Unit tests (macos-latest, *)"
signature = "README budget .* exceeded"
bead = "omr0c"
added = 2026-11-27
until = 2026-12-04
note = "slow CLI start"

[[known]]
match = "Supervisor recovery"
signature = "recovery deadline missed"
bead = "c8g0o"
added = 2026-11-26
until = 2026-12-02
"""


def _run(**changes):
    run = {
        "id": RUN,
        "path": ".github/workflows/ci.yml",
        "head_branch": "release/v0.9.59",
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "failure",
    }
    run.update(changes)
    return run


def _job(number, name, conclusion="success"):
    return {"id": number, "name": name, "conclusion": conclusion, "run_attempt": 1, "run_id": RUN}


LOGS = {
    1: "... README budget of 12 s exceeded (14.1 s) ...",
    2: "AssertionError: unexpected 500 from the server",
    3: "error: recovery deadline missed after 30 s",
}


def _decide(rerun, jobs, run=None, registry=REGISTRY):
    seen = []

    def log_of(job):
        seen.append(job)
        return LOGS[job]

    entries = rerun.load_registry(registry, TODAY)
    return rerun.decide(run or _run(), jobs, entries, log_of), seen


@pytest.mark.parametrize("branch", ["release/v0.9.59", "release/v0.9.59rc1", "release/v0.10.0rc12"])
def test_reruns_when_every_failure_is_known(rerun, branch):
    jobs = [
        _job(1, "Unit tests (macos-latest, 3.15)", "failure"),
        _job(3, "Supervisor recovery", "timed_out"),
        _job(4, "Lint"),
        _job(5, "CI OK", "failure"),
    ]
    decision, seen = _decide(rerun, jobs, _run(head_branch=branch))
    assert decision.rerun
    assert decision.known == {"Unit tests (macos-latest, 3.15)": "omr0c", "Supervisor recovery": "c8g0o"}
    assert "KNOWN(omr0c)" in decision.reason
    assert sorted(seen) == [1, 3]


@pytest.mark.parametrize(
    ("jobs", "reason"),
    [
        ([_job(1, "Unit tests (macos-latest, 3.15)", "failure"), _job(2, "End-to-end web-2", "failure")], "UNKNOWN"),
        ([_job(2, "Unit tests (macos-latest, 3.15)", "failure")], "UNKNOWN"),  # right job, other failure
        ([_job(1, "Unit tests (ubuntu-24.04, 3.15)", "failure")], "UNKNOWN"),  # the log matches, the job does not
        ([_job(5, "CI OK", "failure")], "no failed job besides the aggregate"),
        ([_job(1, "Release candidate source", "failure")], "never rerun automatically"),
        ([_job(1, "Quarantine registry", "failure")], "never rerun automatically"),
    ],
)
def test_keeps_the_run_red_for_a_person(rerun, jobs, reason):
    decision, _ = _decide(rerun, jobs)
    assert not decision.rerun
    assert reason in decision.reason


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"run_attempt": 3}, "only attempts 1 to 2"),
        ({"head_branch": "release/vnext"}, "not a release candidate"),
        ({"head_branch": "release/v0.9.59rc0"}, "not a release candidate"),
        ({"head_branch": "release/v0.9.59RC1"}, "not a release candidate"),
        ({"head_branch": "release/v0.9.59rc01"}, "not a release candidate"),
        ({"head_branch": "release/v0.9.59rc"}, "not a release candidate"),
        ({"head_branch": "release/v0.9.59.dev1"}, "not a release candidate"),
        ({"path": ".github/workflows/acceptance.yml"}, "not a CI run"),
        ({"conclusion": "success"}, "not a failure"),
        ({"status": "in_progress", "conclusion": None}, "not a failure"),
    ],
)
def test_only_a_failed_first_attempt_of_a_release_candidate(rerun, changes, reason):
    decision, seen = _decide(rerun, [_job(1, "Unit tests (macos-latest, 3.15)", "failure")], _run(**changes))
    assert not decision.rerun
    assert reason in decision.reason
    assert not seen


def test_foreign_job_inventory_is_refused(rerun):
    job = _job(1, "Unit tests (macos-latest, 3.15)", "failure") | {"run_attempt": 2}
    decision, _ = _decide(rerun, [job])
    assert "not attempt 1" in decision.reason  # the run is on attempt 1


def test_an_expired_entry_matches_nothing(rerun):
    late = REGISTRY.replace("until = 2026-12-04", "until = 2026-11-27")
    decision, _ = _decide(rerun, [_job(1, "Unit tests (macos-latest, 3.15)", "failure")], registry=late)
    assert not decision.rerun


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ('bead = "omr0c"', 'bead = "Not a bead!"', "bead"),
        ("until = 2026-12-04", "until = 2026-12-25", "within 7 days"),
        ("added = 2026-11-27", "added = 2026-11-29", "future"),
        ('signature = "README budget .* exceeded"', 'signature = "("', "no regular expression"),
        ('signature = "README budget .* exceeded"', 'signature = ""', "signature"),
        ('note = "slow CLI start"', 'owner = "x"', "nothing but note"),
        ("added = 2026-11-27", 'added = "2026-11-27"', "TOML date"),
    ],
)
def test_a_malformed_registry_refuses_every_rerun(rerun, old, new, problem):
    with pytest.raises(rerun.RegistryError, match=problem):
        rerun.load_registry(REGISTRY.replace(old, new, 1), TODAY)


def test_the_committed_registry_is_valid(rerun):
    rerun.load_registry(rerun.REGISTRY.read_text(encoding="utf-8"), TODAY)


def test_one_automatic_rerun_leaves_the_publishers_last_attempt_to_a_person(rerun):
    assert rerun.AUTO_ATTEMPTS == 1
    assert rerun._candidate_attempts() in {1, 3}  # 1: a publisher that predates reruns (#1007)


@pytest.mark.parametrize("limit", [1, 2])
def test_no_automatic_rerun_when_the_publisher_would_refuse_or_run_out(rerun, monkeypatch, limit):
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: limit)
    fake = FakeGitHub(_run(), [_job(1, "Unit tests (macos-latest, 3.15)", "failure")])
    with pytest.raises(RuntimeError, match="last attempt"):
        rerun.run_decision(RUN, apply=True, today=TODAY, get=fake)
    assert fake.posts == []


def _job_page(path, jobs):
    size, page = (int(number) for number in re.findall(r"page=(\d+)", path))
    return {"total_count": len(jobs), "jobs": jobs[(page - 1) * size : page * size]}


class FakeGitHub:
    def __init__(self, run, jobs):
        self.run, self.jobs, self.posts = run, jobs, []

    def __call__(self, path, method="GET", raw=False):
        if method == "POST":
            self.posts.append(path)
            return {}
        if path == f"actions/runs/{RUN}":
            return self.run
        if path.startswith(f"actions/runs/{RUN}/attempts/1/jobs"):
            return _job_page(path, self.jobs)
        if path.startswith("actions/jobs/"):
            return LOGS[int(path.split("/")[2])]
        if path.startswith("check-runs/"):
            return []
        raise AssertionError(path)


@pytest.mark.parametrize("apply", [True, False])
def test_apply_posts_one_rerun_of_failed_jobs(rerun, monkeypatch, tmp_path, apply):
    registry = tmp_path / "known-flakes.toml"
    registry.write_text(REGISTRY)
    monkeypatch.setattr(rerun, "REGISTRY", registry)
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: 3)
    fake = FakeGitHub(_run(), [_job(1, "Unit tests (macos-latest, 3.15)", "failure"), _job(4, "Lint")])
    decision = rerun.run_decision(RUN, apply=apply, today=TODAY, get=fake)
    assert decision.rerun
    assert fake.posts == ([f"actions/runs/{RUN}/rerun-failed-jobs"] if apply else [])


def test_unknown_failure_posts_nothing(rerun, monkeypatch, tmp_path):
    registry = tmp_path / "known-flakes.toml"
    registry.write_text(REGISTRY)
    monkeypatch.setattr(rerun, "REGISTRY", registry)
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: 3)
    fake = FakeGitHub(_run(), [_job(2, "End-to-end web-2", "failure")])
    assert not rerun.run_decision(RUN, apply=True, today=TODAY, get=fake).rerun
    assert fake.posts == []


@pytest.mark.parametrize("supports_escape_flag", [True, False])
def test_gh_reads_raw_job_logs_without_rendering_them(rerun, monkeypatch, capsys, supports_escape_flag):
    flag = "--allow-escape-sequences"
    log = "\x1b[31mfailed job\x1b[0m\n"
    asked = []

    def run(argv, *, capture_output, text, check, timeout):
        assert capture_output
        assert text
        assert not check
        assert timeout == 120
        asked.append(flag in argv)
        if asked[-1] and not supports_escape_flag:
            return CompletedProcess(argv, 1, "", f"unknown flag: {flag}")
        if not asked[-1] and supports_escape_flag:
            return CompletedProcess(argv, 1, "", f"the response contains terminal escape sequences; pass {flag}")
        return CompletedProcess(argv, 0, log, "")

    monkeypatch.setattr(rerun.subprocess, "run", run)
    assert rerun.gh_api("actions/jobs/101/logs", raw=True) == log
    assert asked == ([True] if supports_escape_flag else [True, False])
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    ("path", "method", "raw"),
    [
        ("actions/runs/42", "GET", True),
        ("actions/jobs/101/logs", "GET", False),
        ("actions/runs/42/rerun-failed-jobs", "POST", False),
    ],
)
def test_gh_never_allows_terminal_escape_sequences_outside_raw_job_logs(rerun, monkeypatch, path, method, raw):
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        return CompletedProcess(argv, 1, "", "the response contains terminal escape sequences")

    monkeypatch.setattr(rerun.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="the response contains terminal escape sequences"):
        rerun.gh_api(path, method=method, raw=raw)
    assert len(asked) == 1
    assert "--allow-escape-sequences" not in asked[0]


def test_gh_job_log_error_does_not_render_output_or_retry(rerun, monkeypatch):
    asked = []

    def run(argv, **kwargs):
        asked.append(argv)
        return CompletedProcess(argv, 1, "raw job log", "HTTP 500: \x1b[31mserver error\x1b[0m")

    monkeypatch.setattr(rerun.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="HTTP 500") as exc:
        rerun.gh_api("actions/jobs/101/logs", raw=True)
    assert len(asked) == 1
    assert "\x1b" not in str(exc.value)
    assert "raw job log" not in str(exc.value)


def test_incomplete_inventory_is_an_error(rerun):
    def get(path, method="GET", raw=False):
        return {"total_count": 3, "jobs": [_job(1, "Lint")] if path.endswith("page=1") else []}

    with pytest.raises(RuntimeError, match="incomplete"):
        rerun.attempt_jobs(get, RUN)


@pytest.mark.parametrize("count", [31, 90, 1000])
def test_the_inventory_is_read_in_small_pages_up_to_its_bound(rerun, count):
    jobs, asked = [_job(number, f"job {number}") for number in range(count)], []

    def get(path):
        asked.append(path)
        return _job_page(path, jobs)

    assert rerun.attempt_jobs(get, RUN, 2) == jobs
    assert asked == [
        f"actions/runs/{RUN}/attempts/2/jobs?per_page=30&page={page}" for page in range(1, (count + 29) // 30 + 1)
    ]


def test_an_inventory_with_a_page_missing_or_beyond_the_bound_is_an_error(rerun):
    jobs = [_job(number, f"job {number}") for number in range(1001)]

    def without_the_second(path):
        page = _job_page(path, jobs[:90])
        return page | {"jobs": []} if path.endswith("&page=2") else page

    for get in (without_the_second, lambda path: _job_page(path, jobs)):
        with pytest.raises(RuntimeError, match="incomplete"):
            rerun.attempt_jobs(get, RUN)


NODE_REGISTRY = REGISTRY.replace(
    'note = "slow CLI start"', 'note = "slow CLI start"\ntests = ["tests/e2e/docs_test.py::test_readme_instructions"]'
)


@pytest.mark.parametrize("known", [True, False], ids=["listed", "unlisted"])
@pytest.mark.parametrize("before_signature_tail", [False, True])
def test_colored_failed_nodes_require_a_registry_entry(rerun, monkeypatch, tmp_path, known, before_signature_tail):
    registry = tmp_path / "known-flakes.toml"
    registry.write_text(NODE_REGISTRY)
    monkeypatch.setattr(rerun, "REGISTRY", registry)
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: 3)
    monkeypatch.setattr(rerun, "LOG_BYTES", 256)
    node = "tests/e2e/docs_test.py::test_readme_instructions" if known else "tests/unit/kernel_test.py::test_new_bug"
    failure = f"2026-11-28T10:00:00Z \x1b[31mFAILED\x1b[0m \x1b[1m{node}\x1b[0m - error"
    pad = "progress\n" * 32
    log = f"{failure}\n{pad}{LOGS[1]}" if before_signature_tail else f"{LOGS[1]}\n{failure}"
    monkeypatch.setitem(LOGS, 1, log)
    fake = FakeGitHub(_run(), [_job(1, "Unit tests (macos-latest, 3.15)", "failure")])

    assert rerun.run_decision(RUN, apply=True, today=TODAY, get=fake).rerun is known
    assert fake.posts == ([f"actions/runs/{RUN}/rerun-failed-jobs"] if known else [])


@pytest.mark.parametrize("before_signature_tail", [False, True])
def test_unrecognized_log_control_characters_prevent_reruns(rerun, monkeypatch, tmp_path, before_signature_tail):
    registry = tmp_path / "known-flakes.toml"
    registry.write_text(NODE_REGISTRY)
    monkeypatch.setattr(rerun, "REGISTRY", registry)
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: 3)
    monkeypatch.setattr(rerun, "LOG_BYTES", 256)
    pad = "progress\n" * 32
    log = f"\x1b[K\n{pad}{LOGS[1]}" if before_signature_tail else f"{LOGS[1]}\n\x1b[K"
    monkeypatch.setitem(LOGS, 1, log)
    fake = FakeGitHub(_run(), [_job(1, "Unit tests (macos-latest, 3.15)", "failure")])

    with pytest.raises(RuntimeError, match="unsupported control characters"):
        rerun.run_decision(RUN, apply=True, today=TODAY, get=fake)
    assert fake.posts == []


def test_known_flake_signatures_only_match_the_log_tail(rerun, monkeypatch):
    monkeypatch.setattr(rerun, "LOG_BYTES", 256)
    jobs = [_job(1, "Unit tests (macos-latest, 3.15)", "failure")]
    entries = rerun.load_registry(NODE_REGISTRY, TODAY)
    log = f"{LOGS[1]}\n" + "progress\n" * 32

    assert not rerun.decide(_run(), jobs, entries, lambda _job: log).rerun


@pytest.mark.parametrize(
    ("log", "registry", "rerun_expected"),
    [
        (
            "README budget of 12 s exceeded\nFAILED tests/e2e/docs_test.py::test_readme_instructions - Assert",
            NODE_REGISTRY,
            True,
        ),
        (
            (
                "README budget of 12 s exceeded\nFAILED tests/e2e/docs_test.py::test_readme_instructions - x\n"
                "FAILED tests/unit/kernel_test.py::test_new_bug - AssertionError"
            ),
            NODE_REGISTRY,
            False,
        ),
        (
            "README budget of 12 s exceeded\nFAILED tests/e2e/docs_test.py::test_readme_instructions - x",
            REGISTRY,
            False,
        ),
        (
            (
                "README budget of 12 s exceeded\n"
                "2026-11-28T10:00:00Z ERROR tests/e2e/docs_test.py::test_readme_instructions"
            ),
            NODE_REGISTRY,
            True,
        ),
    ],
)
def test_failing_test_nodes_must_all_be_listed(rerun, log, registry, rerun_expected):
    entries = rerun.load_registry(registry, TODAY)
    jobs = [_job(1, "Unit tests (macos-latest, 3.15)", "failure")]
    decision = rerun.decide(_run(), jobs, entries, lambda job: log)
    assert decision.rerun is rerun_expected


def test_tests_must_be_node_ids(rerun):
    broken = REGISTRY.replace('note = "slow CLI start"', 'tests = ["readme"]')
    with pytest.raises(rerun.RegistryError, match="node ids"):
        rerun.load_registry(broken, TODAY)


# Real lines of the failed job logs of candidate 46134258755 (attempt 1), timestamps as GitHub writes them.
MCP_LOG = (
    "2026-11-28T10:22:31.3485460Z E       AssertionError: Can't check: The MCP endpoint could not be authenticated"
    " and initialized.\n"
    "2026-11-28T10:22:31.3523190Z FAILED tests/integration/mcp_http_check_test.py::"
    "test_cli_reads_token_only_from_stdin_and_reports_ownership_unverified - AssertionError: Can't check\n"
)
README_LOG = (
    "2026-11-28T10:34:00.3423890Z E           Failed: README command exceeded its shared budget:\n"
    "2026-11-28T10:34:00.3424000Z FAILED tests/e2e/docs_test.py::test_readme_instructions - Failed: README command"
    " exceeded its shared budget:\n"
)


def test_the_committed_registry_leaves_the_former_omr0c_candidate_flakes_red(rerun):
    entries = rerun.load_registry(rerun.REGISTRY.read_text(encoding="utf-8"), dt.date(2026, 12, 5))
    jobs = [
        _job(1, "Test (macos-latest, Python 3.15, integration 2)", "failure"),
        _job(2, "End-to-end cli (macos-latest)", "failure"),
        _job(5, "CI OK", "failure"),
    ]
    logs = {1: MCP_LOG, 2: README_LOG}
    assert not rerun.decide(_run(), jobs, entries, logs.__getitem__).rerun


def _stepped(number, name, *steps):
    rows = [{"name": step, "conclusion": conclusion} for step, conclusion in steps]
    return _job(number, name, "cancelled") | {"steps": rows}


NO_RUNNER = "The job was not acquired by Runner of type hosted even after multiple attempts"


@pytest.mark.parametrize("branch", ["main", "chore/anything", "release/v0.9.62"])
@pytest.mark.parametrize("attempt", [1, 2])
def test_infrastructure_failures_are_rerun_on_any_branch_while_attempts_last(rerun, branch, attempt):
    jobs = [
        _job(1, "macOS-specific tests", "failure") | {"run_attempt": attempt, "steps": []},
        _stepped(
            2,
            "Public contract consumers",
            ("Set up job", "success"),
            ("Run actions/download-artifact@abc", "cancelled"),
        )
        | {"run_attempt": attempt},
    ]
    run = _run(head_branch=branch, run_attempt=attempt)
    decision = rerun.decide(run, jobs, [], lambda _job: "", lambda _job: [NO_RUNNER])
    assert decision.rerun, decision.reason
    assert "infrastructure" in decision.reason


@pytest.mark.parametrize(
    "job",
    [
        _stepped(2, "End-to-end web-2", ("Run make test-e2e SUITE=web-2", "failure")),
        _stepped(2, "Build", ("Run actions/checkout@abc", "failure"), ("Run make build", "failure")),
        _job(2, "macOS-specific tests", "failure") | {"steps": []},  # no steps and no runner annotation
    ],
)
def test_a_failure_that_judged_the_code_is_no_infrastructure(rerun, job):
    decision = rerun.decide(
        _run(head_branch="chore/anything"), [job], [], lambda _job: "", lambda _job: ["The operation was canceled."]
    )
    assert not decision.rerun


@pytest.mark.parametrize(
    ("names", "attempt", "expected"),
    [
        (["macOS-specific tests"], 1, True),
        (["macOS-specific tests", "End-to-end web-2"], 1, True),
        (["macOS-specific tests", "End-to-end web-2", "Build"], 1, False),
        (["Quarantine registry"], 1, False),
        (["macOS-specific tests"], 2, False),
    ],
)
def test_a_stray_failure_on_main_is_rerun_once(rerun, names, attempt, expected):
    jobs = [
        _stepped(index, name, ("Run make test", "failure")) | {"run_attempt": attempt}
        for index, name in enumerate(names, 1)
    ]
    run = _run(head_branch="main", run_attempt=attempt)
    decision = rerun.decide(run, jobs, [], lambda _job: "")
    assert decision.rerun is expected, decision.reason


def test_a_failed_named_mac_upload_is_infrastructure(rerun):
    """The Mac job names its artifact uploads; a failed one judged nothing of the code, like any other upload."""
    workflow = (Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    names = ("Upload Heinzel Notifier", "Upload the release candidate's Mac app")
    for name in names:
        assert f"- name: {name}\n" in workflow
        job = {"id": 1, "steps": [{"name": name, "conclusion": "failure"}]}
        assert rerun.infrastructure(job, lambda _id: []) == "a fetch step failed"


# The end of a step of a real run whose session ran out of its time, without its time stamps.
OVER_TIME = """\
{stamp} SKIPPED [1] tests/unit/a_test.py:17: needs an installed tool
{stamp} !!!!!!! xdist.dsession.Interrupted: session-timeout: 660.0 sec exceeded !!!!!!!!
{stamp} 15967 passed, 1 skipped in 682.16s (0:11:22)
{stamp} ✗ tests 692.6s
{stamp} ##[warning]tests took 693s, over 85% of its 660s cap
{stamp} make: *** [test-parallel] Error 2
{stamp} ##[error]Process completed with exit code 2.
""".replace("{stamp}", "2026-12-25T10:31:53.0083830Z")
SERIAL = OVER_TIME.replace("xdist.dsession.Interrupted: ", "").replace("660", "570")  # one test after another
PASSED = "2026-12-25T10:33:00.0000000Z ✓ macos 63.1s\n"
RED_TEST = "2026-12-25T10:33:00.0000000Z ##[error]Process completed with exit code 2.\n"
UNITS = ("Unit tests, first quarter", "failure")
INTEGRATION = ("Integration tests, sessions 2, 4 and 6", "failure")


def _slow(rerun, log, *steps, job=(), **changes):
    """The decision for one job with these steps and this log."""
    red = _stepped(1, "macOS unit and integration tests", *steps) | {"conclusion": "failure"} | dict(job)
    run = _run(**{"head_branch": "fix/anything"} | changes)
    return rerun.decide(
        run, [red | {"run_attempt": run["run_attempt"]}, _job(5, "CI OK", "failure")], [], lambda _: log
    )


@pytest.mark.parametrize("branch", ["fix/anything", "batch/d4cefa07-1526-1527", "main"])
def test_a_session_out_of_time_without_a_failing_test_is_rerun_once(rerun, branch):
    decision = _slow(rerun, OVER_TIME + PASSED, UNITS, head_branch=branch)
    assert decision.rerun, decision.reason
    twice = _slow(rerun, OVER_TIME + PASSED + OVER_TIME, UNITS, INTEGRATION, head_branch=branch)
    assert twice.rerun, twice.reason
    serial = _slow(rerun, OVER_TIME + SERIAL, INTEGRATION, ("macOS-specific tests", "failure"), head_branch=branch)
    assert serial.rerun, serial.reason
    second = _slow(rerun, OVER_TIME, UNITS, head_branch=branch, run_attempt=2)
    assert not second.rerun


@pytest.mark.parametrize("has_earlier_failure", [True, False])
def test_timeout_at_end_of_large_log_does_not_hide_an_earlier_colored_failure(rerun, monkeypatch, has_earlier_failure):
    failure = "2026-12-25T10:20:00Z \x1b[31mFAILED\x1b[0m tests/unit/a_test.py::test_a - AssertionError\n"
    progress = "2026-12-25T10:21:00Z working\n"
    log = (failure if has_earlier_failure else "") + progress * (rerun.LOG_BYTES // len(progress) + 1) + OVER_TIME
    monkeypatch.setattr(rerun, "_candidate_attempts", lambda: 3)
    monkeypatch.setitem(LOGS, 1, log)
    job = _stepped(1, "Linux tests", UNITS) | {"conclusion": "failure"}
    fake = FakeGitHub(_run(head_branch="fix/anything"), [job])

    assert rerun.run_decision(RUN, apply=True, today=TODAY, get=fake).rerun is not has_earlier_failure
    assert fake.posts == ([] if has_earlier_failure else [f"actions/runs/{RUN}/rerun-failed-jobs"])


def test_the_reason_of_the_rerun_names_the_slow_job(rerun):
    decision = _slow(rerun, OVER_TIME, UNITS)
    assert "out of time without a failing test" in decision.reason
    assert "macOS unit and integration tests" in decision.reason


@pytest.mark.parametrize(
    ("log", "steps"),
    [
        (OVER_TIME.replace("15967 passed", "1 failed, 15967 passed"), [UNITS]),
        (
            "2026-12-25T10:20:00Z TEST failure tests/unit/a_test.py::test_a phase=call seconds=15.0\n" + OVER_TIME,
            [UNITS],
        ),
        ("2026-12-25T10:20:00Z E2E failure tests/e2e/a_test.py::test_a phase=call seconds=15.0\n" + OVER_TIME, [UNITS]),
        ("2026-12-25T10:20:00Z FAILED tests/unit/a_test.py::test_a - AssertionError\n" + OVER_TIME, [UNITS]),
        ("2026-12-25T10:20:00Z ERROR tests/unit/a_test.py - ImportError\n" + OVER_TIME, [UNITS]),
        (OVER_TIME.replace("1 skipped", "1 skipped, 2 errors"), [UNITS]),
        (OVER_TIME + RED_TEST, [UNITS, INTEGRATION]),  # another step failed for its own reason
        ("2026-12-25T10:20:00Z ✗ web-tests 12.0s\n" + OVER_TIME, [UNITS]),  # so did another command of the same step
        (OVER_TIME, [UNITS, ("Upload the reports", "failure")]),
        (OVER_TIME, [UNITS, INTEGRATION]),
        (RED_TEST, [UNITS]),
        ("", [UNITS]),
    ],
)
def test_a_session_out_of_time_beside_any_other_failure_stays_red(rerun, log, steps):
    assert not _slow(rerun, log, *steps).rerun


def test_a_slow_job_beside_a_job_no_runner_took_is_rerun_and_beside_a_red_job_is_not(rerun):
    slow = _stepped(1, "macOS tests", UNITS) | {"conclusion": "failure"}
    logs = {1: OVER_TIME, 2: RED_TEST}
    run = _run(head_branch="fix/anything")
    lost = _job(2, "macOS-specific tests", "failure") | {"steps": []}
    assert rerun.decide(run, [slow, lost], [], logs.__getitem__, lambda _job: [NO_RUNNER]).rerun
    red = _stepped(2, "End-to-end web-2", ("Run make test-e2e SUITE=web-2", "failure"))
    assert not rerun.decide(run, [slow, red], [], logs.__getitem__).rerun


def test_a_job_past_its_own_limit_is_no_slow_session(rerun):
    """A job that GitHub ended may hang: only a session that ended itself and named its limit counts."""
    assert not _slow(rerun, OVER_TIME, UNITS, job={"conclusion": "timed_out"}).rerun
    assert not _slow(rerun, OVER_TIME, UNITS, job={"conclusion": "cancelled"}).rerun


def test_a_release_candidate_out_of_time_stays_with_a_person(rerun):
    """A candidate is rerun for a registered flake or infrastructure only (ADR 0172)."""
    assert not _slow(rerun, OVER_TIME, UNITS, head_branch="release/v0.9.59").rerun


def test_the_session_limit_of_the_tests_is_the_one_the_rerun_reads():
    source = (ROOT / "tests/conftest.py").read_text(encoding="utf-8")
    assert 'shouldfail = f"session-timeout: {self._timeout} sec exceeded"' in source
