"""Sonar's overall-code ratings are judged inside CI, and anything below A, or no answer, fails."""

import json

import pytest

pytestmark = pytest.mark.unit

PROJECT = "owner_thing"


@pytest.fixture
def sonar(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import sonar_ratings

    return sonar_ratings


def _answer(**values: str) -> dict:
    measures = [{"metric": metric, "value": value} for metric, value in values.items()]
    return {"component": {"key": PROJECT, "measures": measures}}


ALL_A = {"reliability_rating": "1.0", "security_rating": "1.0", "sqale_rating": "1.0"}


def _run(sonar, tmp_path, read) -> tuple[int, str, list[float]]:
    slept: list[float] = []
    env = {"GITHUB_REPOSITORY": "owner/thing", "GITHUB_OUTPUT": str(tmp_path / "out")}
    code = sonar.main(env, read, slept.append)
    return code, (tmp_path / "out").read_text(encoding="utf-8"), slept


def test_all_three_ratings_a_pass(sonar, tmp_path):
    seen: list[str] = []

    def read(url: str) -> dict:
        seen.append(url)
        return _answer(**ALL_A)

    code, output, _ = _run(sonar, tmp_path, read)
    assert code == 0
    assert output == "verdict=Sonar ratings passed: reliability, security and maintainability are A\n"
    assert seen == [f"{sonar.API}?component={PROJECT}&metricKeys=reliability_rating%2Csecurity_rating%2Csqale_rating"]


@pytest.mark.parametrize(
    "case",
    [
        ({**ALL_A, "security_rating": "2.0"}, "security is B, needs A"),
        ({**ALL_A, "sqale_rating": "5.0"}, "maintainability is E, needs A"),
        ({"reliability_rating": "1.0", "security_rating": "1.0"}, "maintainability is not reported, needs A"),
    ],
)
def test_a_rating_below_a_fails_as_not_met(sonar, tmp_path, case):
    values, reason = case
    code, output, _ = _run(sonar, tmp_path, lambda _url: _answer(**values))
    assert code == 1
    assert output.startswith("verdict=Sonar ratings FAILED (not met): ")
    assert reason in output


@pytest.mark.parametrize(
    "answer",
    [{"errors": [{"msg": "Component key not found"}]}, {"component": {"key": "other"}}, ["not", "a", "dict"]],
)
def test_an_unusable_answer_is_a_tool_error_after_retries(sonar, tmp_path, answer):
    code, output, slept = _run(sonar, tmp_path, lambda _url: answer)
    assert code == 2
    assert output.startswith("verdict=Sonar ratings TOOL ERROR (no answer, the ratings were not judged): ")
    assert slept == [sonar.PAUSE] * (sonar.TRIES - 1)


def test_an_unreachable_api_is_retried_then_a_tool_error(sonar, tmp_path):
    def read(_url: str) -> dict:
        message = "SonarCloud did not answer: timed out"
        raise sonar.ToolError(message)

    code, output, slept = _run(sonar, tmp_path, read)
    assert code == 2
    assert "SonarCloud did not answer: timed out" in output
    assert len(slept) == sonar.TRIES - 1


def test_a_late_answer_still_counts(sonar, tmp_path):
    answers = iter([sonar.ToolError("down"), _answer(**ALL_A)])

    def read(_url: str) -> dict:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    code, _, slept = _run(sonar, tmp_path, read)
    assert code == 0
    assert slept == [sonar.PAUSE]


def test_no_repository_is_a_tool_error(sonar, tmp_path):
    env = {"GITHUB_OUTPUT": str(tmp_path / "out")}
    assert sonar.main(env, lambda _url: _answer(**ALL_A), lambda _s: None) == 2


# --- tvftb: the pull request's new code decides; main's overall ratings warn on a PR and fail on main ----------------

HEAD = "c" * 40
NEW_A = {"new_reliability_rating": "1.0", "new_security_rating": "1.0", "new_maintainability_rating": "1.0"}


OWN_A = {"security_rating": "1.0", "reliability_rating": "1.0"}


def _pull_request_reader(sonar, *, new=None, main=None, analysed=HEAD, seen=None, own=None, issues=None):  # noqa: PLR0913
    new = NEW_A if new is None else new
    main = ALL_A if main is None else main
    own = OWN_A if own is None else own
    issues = [] if issues is None else issues

    def read(url: str) -> dict:
        if seen is not None:
            seen.append(url)
        if url.startswith(sonar.PULL_REQUESTS_API):
            listed = [] if analysed is None else [{"key": "7", "commit": {"sha": analysed}}, {"key": "8"}]
            return {"pullRequests": listed}
        if url.startswith(sonar.ISSUES_API + "?"):
            assert "pullRequest=7" in url
            return {"issues": issues[: sonar.ISSUE_PAGE], "paging": {"total": len(issues)}}
        if "pullRequest=7" in url and "new_" not in url:
            return _answer(**own)
        if "pullRequest=7" in url:
            measures = [{"metric": metric, "period": {"index": 0, "value": value}} for metric, value in new.items()]
            return {"component": {"key": PROJECT, "measures": measures}}
        return _answer(**main)

    return read


def _run_pull_request(sonar, tmp_path, read) -> tuple[int, str, list[float]]:
    slept: list[float] = []
    env = {
        "GITHUB_REPOSITORY": "owner/thing",
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "GITHUB_EVENT_NAME": "pull_request",
        "PR_NUMBER": "7",
        "HEAD_SHA": HEAD,
    }
    code = sonar.main(env, read, slept.append)
    return code, (tmp_path / "out").read_text(encoding="utf-8"), slept


def test_a_pull_request_with_new_code_a_passes_and_warns_while_main_is_below_a(sonar, tmp_path, capsys):
    seen: list[str] = []
    read = _pull_request_reader(sonar, main={**ALL_A, "sqale_rating": "2.0"}, seen=seen)
    code, output, _ = _run_pull_request(sonar, tmp_path, read)
    assert code == 0
    assert output.startswith("verdict=Sonar ratings passed: this pull request's new code is A")
    printed = capsys.readouterr().out
    assert "::warning title=Sonar ratings::" in printed
    assert "maintainability is B" in printed
    assert any("pullRequest=7" in url and "new_security_rating" in url for url in seen)


def test_a_pull_request_with_new_code_a_and_main_a_passes_without_a_warning(sonar, tmp_path, capsys):
    code, _, _ = _run_pull_request(sonar, tmp_path, _pull_request_reader(sonar))
    assert code == 0
    assert "::warning" not in capsys.readouterr().out


def test_a_pull_request_whose_new_code_is_b_fails(sonar, tmp_path):
    read = _pull_request_reader(sonar, new={**NEW_A, "new_reliability_rating": "2.0"})
    code, output, _ = _run_pull_request(sonar, tmp_path, read)
    assert code == 1
    assert "new code reliability is B, needs A" in output


@pytest.mark.parametrize("analysed", [None, "d" * 40])
def test_a_missing_or_stale_pull_request_analysis_is_a_tool_error_after_polling(sonar, tmp_path, analysed):
    code, output, slept = _run_pull_request(sonar, tmp_path, _pull_request_reader(sonar, analysed=analysed))
    assert code == 2
    assert output.startswith("verdict=Sonar ratings TOOL ERROR")
    assert HEAD[:12] in output
    assert slept == [sonar.PR_PAUSE] * (sonar.PR_TRIES - 1)


def test_a_late_pull_request_analysis_still_counts(sonar, tmp_path):
    shas = iter(["d" * 40, HEAD])
    base = _pull_request_reader(sonar)

    def read(url: str) -> dict:
        if url.startswith(sonar.PULL_REQUESTS_API):
            return {"pullRequests": [{"key": "7", "commit": {"sha": next(shas)}}]}
        return base(url)

    code, _, slept = _run_pull_request(sonar, tmp_path, read)
    assert code == 0
    assert slept == [sonar.PR_PAUSE]


def test_a_pull_request_run_without_its_number_or_head_is_a_tool_error(sonar, tmp_path):
    env = {
        "GITHUB_REPOSITORY": "owner/thing",
        "GITHUB_OUTPUT": str(tmp_path / "out"),
        "GITHUB_EVENT_NAME": "pull_request",
    }
    assert sonar.main(env, _pull_request_reader(sonar), lambda _s: None) == 2


def test_the_main_run_fails_red_when_main_is_below_a(sonar, tmp_path):
    env = {"GITHUB_REPOSITORY": "owner/thing", "GITHUB_OUTPUT": str(tmp_path / "out"), "GITHUB_EVENT_NAME": "push"}
    code = sonar.main(env, lambda _url: _answer(**{**ALL_A, "security_rating": "3.0"}), lambda _s: None)
    assert code == 1
    assert "security is C, needs A" in (tmp_path / "out").read_text(encoding="utf-8")


class _Reply:
    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self, limit: int) -> bytes:
        return self.body[:limit]


def test_the_pull_request_list_may_be_long_while_one_answer_stays_bounded(sonar, monkeypatch):
    """SonarCloud lists every pull request it keeps; at #1009 that was 640 KiB, so one answer's bound refused it."""
    listed = {"pullRequests": [{"key": str(n), "commit": {"sha": f"{n:040x}"}} for n in range(4000)]}
    big = json.dumps(listed).encode()
    assert sonar.MAX_BODY < len(big) < sonar.MAX_LIST_BODY
    monkeypatch.setattr(sonar.urllib.request, "urlopen", lambda url, timeout: _Reply(big))
    assert sonar.analysed_head(PROJECT, "1009", sonar.fetch) == f"{1009:040x}"
    with pytest.raises(sonar.ToolError, match="oversized"):
        sonar.fetch("https://sonarcloud.io/api/measures/component?component=x")


# --- L11: a pull request that adds a vulnerability or bug, or would drop main's overall A, fails ---------------------

VULNERABILITY = {
    "type": "VULNERABILITY",
    "severity": "MAJOR",
    "component": f"{PROJECT}:scripts/x.py",
    "line": 12,
    "rule": "pythonsecurity:S8707",
}


def test_a_pull_request_that_adds_a_vulnerability_fails_and_names_it(sonar, tmp_path):
    seen: list[str] = []
    read = _pull_request_reader(sonar, issues=[VULNERABILITY], seen=seen)
    code, output, _ = _run_pull_request(sonar, tmp_path, read)
    assert code == 1
    assert "adds 1 vulnerabilities or bugs: VULNERABILITY MAJOR scripts/x.py:12 (pythonsecurity:S8707)" in output
    issues = next(url for url in seen if url.startswith(sonar.ISSUES_API))
    assert "types=VULNERABILITY%2CBUG" in issues
    assert "issueStatuses=OPEN%2CCONFIRMED" in issues


def test_many_added_issues_name_the_first_and_count_the_rest(sonar, tmp_path):
    bugs = [{**VULNERABILITY, "type": "BUG", "line": n} for n in range(1, 14)]
    code, output, _ = _run_pull_request(sonar, tmp_path, _pull_request_reader(sonar, issues=bugs))
    assert code == 1
    assert "adds 13 vulnerabilities or bugs" in output
    assert "and 3 more" in output


@pytest.mark.parametrize(
    ("own", "reason"),
    [
        ({**OWN_A, "security_rating": "3.0"}, "own security is C, needs A: merged, it drops main's overall rating"),
        ({"security_rating": "1.0"}, "own reliability is not reported, needs A"),
    ],
)
def test_a_pull_request_whose_own_rating_is_below_a_fails_even_with_new_code_a(sonar, tmp_path, own, reason):
    code, output, _ = _run_pull_request(sonar, tmp_path, _pull_request_reader(sonar, own=own))
    assert code == 1
    assert reason in output


def test_an_added_vulnerability_fails_even_while_main_is_already_below_a(sonar, tmp_path):
    read = _pull_request_reader(sonar, main={**ALL_A, "security_rating": "3.0"}, issues=[VULNERABILITY])
    assert _run_pull_request(sonar, tmp_path, read)[0] == 1


@pytest.mark.parametrize("answer", [{}, {"issues": "x", "paging": {"total": 0}}, {"issues": [], "paging": {}}])
def test_an_unreadable_issue_list_is_a_tool_error_after_retries(sonar, tmp_path, answer):
    base = _pull_request_reader(sonar)

    def read(url: str) -> dict:
        return answer if url.startswith(sonar.ISSUES_API) else base(url)

    code, output, slept = _run_pull_request(sonar, tmp_path, read)
    assert code == 2
    assert "TOOL ERROR" in output
    assert slept == [sonar.PAUSE] * (sonar.TRIES - 1)


def test_the_issue_check_reads_only(sonar):
    assert sonar.ISSUES_API.startswith("https://sonarcloud.io/api/")
    source = (__import__("pathlib").Path(sonar.__file__)).read_text(encoding="utf-8")
    assert "method=" not in source
    assert "Authorization" not in source
