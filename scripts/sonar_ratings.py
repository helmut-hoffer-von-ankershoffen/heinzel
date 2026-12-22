# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Sonar's ratings, judged inside CI: `python3 -I scripts/sonar_ratings.py` (ADR 0167).

The `Sonar ratings` job of .github/workflows/ci.yml runs this after the `Sonar scan` job, which analyses the head and
holds the token this script never sees; `CI OK` requires it on pull requests. On a pull request the verdict has three
parts, all read with `pullRequest=N` once SonarCloud has analysed this head. First the pull request's own code: its new
reliability, security and maintainability ratings must all be A. Second, it adds no open vulnerability or bug
(`api/issues/search`, each one named), and its own security and reliability ratings are A, so merging it cannot drop
main's overall A (learning L11 of 0.9.59: main went to security C while the gate passed). Third main's overall ratings:
all A passes, anything below A still passes with a warning, so a sub-A main never blocks the pull request that fixes
it. On a push to main the overall ratings in the analysis of exactly this commit must all be A or the job fails red, so
a sub-A main stays loud. No answer is never a pass: an unreachable or unreadable API, or no analysis of this head in
time, fails as TOOL ERROR. Read-only: anonymous GET requests to SonarCloud's public API, no token.

Environment: GITHUB_REPOSITORY (the Sonar project is the repository with an underscore), GITHUB_EVENT_NAME, GITHUB_SHA,
on a pull request PR_NUMBER, HEAD_SHA and SCAN_RESULT (the `Sonar scan` job's result), GITHUB_OUTPUT and
GITHUB_STEP_SUMMARY. Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

NAME = "Sonar ratings"
API = "https://sonarcloud.io/api/measures/component"
PULL_REQUESTS_API = "https://sonarcloud.io/api/project_pull_requests/list"
ISSUES_API = "https://sonarcloud.io/api/issues/search"
ANALYSES_API = "https://sonarcloud.io/api/project_analyses/search"
HISTORY_API = "https://sonarcloud.io/api/measures/search_history"
ANALYSES = "50"  # main's newest analyses searched for the commit of this run
ISSUE_TYPES = "VULNERABILITY,BUG"
ISSUE_PAGE = 10  # issues named in the verdict; the total counts them all
RATINGS = {"reliability_rating": "reliability", "security_rating": "security", "sqale_rating": "maintainability"}
NEW_RATINGS = {
    "new_reliability_rating": "new code reliability",
    "new_security_rating": "new code security",
    "new_maintainability_rating": "new code maintainability",
}
PR_RATINGS = {"security_rating": "security", "reliability_rating": "reliability"}
"""The pull request's own ratings: merged, any of them below A is main's overall rating below A."""
LETTERS = {"1.0": "A", "2.0": "B", "3.0": "C", "4.0": "D", "5.0": "E"}
TRIES = 4
PAUSE = 15  # seconds between tries
PR_TRIES = 20  # polls for SonarCloud's analysis of this pull request's head
PR_PAUSE = 30  # seconds between polls: 10 minutes in all
NOT_SCANNED = (
    "; CI scans no fork or Dependabot pull request (they get no token): after review, carry its commits on a branch of "
    "this repository, see .github/AGENTS.md"
)
MAX_BODY = 64 * 1024
MAX_LIST_BODY = 4 * 1024 * 1024
"""The pull request list holds every pull request SonarCloud keeps (640 KiB at #1009), not one answer's worth."""


class RatingError(ValueError):
    """The ratings were read and one is below A: a real verdict."""


class ToolError(RuntimeError):
    """SonarCloud gave no usable answer: no verdict was reached."""


def fetch(url: str) -> Any:  # noqa: ANN401 - whatever the API returns, checked by the caller
    """The JSON at url.

    Raises:
        ToolError: The API did not answer usably.
    """
    limit = MAX_LIST_BODY if url.startswith(PULL_REQUESTS_API + "?") else MAX_BODY
    try:
        with urllib.request.urlopen(url, timeout=30) as reply:  # noqa: S310 - the fixed https API above
            body = reply.read(limit + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        message = f"SonarCloud did not answer: {error}"
        raise ToolError(message) from error
    if len(body) > limit:
        message = "SonarCloud's answer is oversized"
        raise ToolError(message)
    try:
        return json.loads(body)
    except ValueError as error:
        message = "SonarCloud did not return JSON"
        raise ToolError(message) from error


def measure_value(measure: Mapping[str, Any]) -> str:
    """A measure's value: plain, or for a new-code metric in its period."""
    if "value" in measure:
        return str(measure["value"])
    period = measure.get("period")
    if not isinstance(period, dict):
        periods = measure.get("periods")
        period = periods[0] if isinstance(periods, list) and periods and isinstance(periods[0], dict) else {}
    return str(period.get("value"))


def ratings(
    project: str,
    read: Callable[[str], Any] = fetch,
    *,
    metrics: Mapping[str, str] = RATINGS,
    pull_request: str = "",
) -> dict[str, str]:
    """The project's rating values (of one pull request's new code, if named), metric -> value; missing are absent.

    Raises:
        ToolError: The answer has no measures for this project.
    """
    fields = {"component": project, "metricKeys": ",".join(metrics)}
    if pull_request:
        fields["pullRequest"] = pull_request
    answer = read(f"{API}?{urllib.parse.urlencode(fields)}")
    component = answer.get("component") if isinstance(answer, dict) else None
    if not isinstance(component, dict) or component.get("key") != project:
        message = f"SonarCloud has no project {project}"
        raise ToolError(message)
    measures = component.get("measures")
    if not isinstance(measures, list):
        message = f"SonarCloud reports no measures for {project}"
        raise ToolError(message)
    return {m["metric"]: measure_value(m) for m in measures if isinstance(m, dict) and m.get("metric") in metrics}


def analysed_head(project: str, number: str, read: Callable[[str], Any]) -> str:
    """The head SHA of SonarCloud's latest analysis of pull request `number`, or "" when there is none.

    Raises:
        ToolError: The answer has no pull request list.
    """
    answer = read(f"{PULL_REQUESTS_API}?{urllib.parse.urlencode({'project': project})}")
    listed = answer.get("pullRequests") if isinstance(answer, dict) else None
    if not isinstance(listed, list):
        message = f"SonarCloud lists no pull requests for {project}"
        raise ToolError(message)
    for item in listed:
        if isinstance(item, dict) and str(item.get("key")) == number:
            commit = item.get("commit")
            return str(commit.get("sha", "")) if isinstance(commit, dict) else ""
    return ""


def pr_issues(project: str, number: str, read: Callable[[str], Any]) -> tuple[int, list[str]]:
    """The open vulnerabilities and bugs SonarCloud reports on pull request `number`: their total and the first ones.

    Raises:
        ToolError: The answer has no issue list or total.
    """
    fields = {
        "componentKeys": project,
        "pullRequest": number,
        "types": ISSUE_TYPES,
        "issueStatuses": "OPEN,CONFIRMED",
        "ps": str(ISSUE_PAGE),
    }
    answer = read(f"{ISSUES_API}?{urllib.parse.urlencode(fields)}")
    issues = answer.get("issues") if isinstance(answer, dict) else None
    paging = answer.get("paging") if isinstance(answer, dict) else None
    total = (
        paging.get("total") if isinstance(paging, dict) else answer.get("total") if isinstance(answer, dict) else None
    )
    if not isinstance(issues, list) or type(total) is not int or total < len(issues):
        message = f"SonarCloud lists no issues for pull request {number} of {project}"
        raise ToolError(message)
    named = []
    for issue in issues:
        if not isinstance(issue, dict):
            message = "SonarCloud returned an unreadable issue"
            raise ToolError(message)
        where = str(issue.get("component", "?")).removeprefix(f"{project}:")
        line = f":{issue['line']}" if isinstance(issue.get("line"), int) else ""
        named.append(f"{issue.get('type', '?')} {issue.get('severity', '?')} {where}{line} ({issue.get('rule', '?')})")
    return total, named


def wait_for_analysis(  # noqa: PLR0913 - one pull request head, the two injected effects and the scan
    project: str,
    number: str,
    head: str,
    read: Callable[[str], Any],
    sleep: Callable[[float], None],
    *,
    scanned: bool = True,
) -> None:
    """Return once SonarCloud has analysed this head of the pull request.

    Without a scan in this run (`scanned` false: a fork or Dependabot) no analysis is on its way, so only TRIES polls.

    Raises:
        ToolError: No number or head is given, or no analysis of this head came within the polls.
    """
    tries = PR_TRIES if scanned else TRIES
    if not number or not head:
        message = "PR_NUMBER and HEAD_SHA are required on a pull request"
        raise ToolError(message)
    seen = ""
    for attempt in range(1, tries + 1):
        try:
            seen = analysed_head(project, number, read)
        except ToolError as error:
            seen = f"({error})"
        if seen == head:
            return
        if attempt < tries:
            print(f"poll {attempt}/{tries}: SonarCloud analysed {seen[:12] or 'nothing'}; again in {PR_PAUSE}s")
            sleep(PR_PAUSE)
    message = f"SonarCloud has no analysis of pull request {number} at {head[:12]} (latest: {seen[:12] or 'none'})"
    if not scanned:
        message += NOT_SCANNED
    raise ToolError(message)


def below_a(values: Mapping[str, str], metrics: Mapping[str, str]) -> tuple[dict[str, str], list[str]]:
    """Every rating's letter, and the ones that are not A."""
    letters = {label: LETTERS.get(values.get(metric, ""), "not reported") for metric, label in metrics.items()}
    return letters, [f"{label} is {letter}" for label, letter in letters.items() if letter != "A"]


def judge_added(own: Mapping[str, str], issues: tuple[int, list[str]], notes: list[str]) -> None:
    """Refuse a pull request that adds a vulnerability or bug, or whose own security or reliability is below A.

    Raises:
        RatingError: SonarCloud reports an open vulnerability or bug on it, or one of its own ratings is not A.
    """
    total, named = issues
    letters, low = below_a(own, PR_RATINGS)
    notes.append(
        f"Added: {total} open vulnerabilities and bugs; this pull request's own "
        + ", ".join(f"{label} {letter}" for label, letter in letters.items())
        + "; required none and A."
    )
    notes.extend(f"Adds {issue}" for issue in named)
    if total:
        more = f" and {total - len(named)} more" if total > len(named) else ""
        message = f"this pull request adds {total} vulnerabilities or bugs: {'; '.join(named)}{more}"
        raise RatingError(message)
    if low:
        message = "this pull request's own " + ", ".join(low) + ", needs A: merged, it drops main's overall rating"
        raise RatingError(message)


def judge_pull_request(  # noqa: PLR0913 - the three reads of one pull request and main, then the notes
    project: str,
    new: Mapping[str, str],
    overall: Mapping[str, str],
    notes: list[str],
    *,
    own: Mapping[str, str] | None = None,
    issues: tuple[int, list[str]] = (0, []),
) -> str:
    """The passing verdict of a pull request: its new code is A, it adds no vulnerability or bug; main below A warns.

    Raises:
        RatingError: A new-code or own rating is below A or not reported, or the pull request adds an issue.
    """
    letters, low = below_a(new, NEW_RATINGS)
    notes.append(f"Scope: this pull request's new code in the SonarCloud project {project}.")
    notes.append("Measured: " + ", ".join(f"{label} {letter}" for label, letter in letters.items()) + "; required A.")
    if low:
        message = ", ".join(low) + ", needs A (see the pull request's issues on SonarCloud)"
        raise RatingError(message)
    judge_added({} if own is None else own, issues, notes)
    main_letters, main_low = below_a(overall, RATINGS)
    notes.append("Main overall: " + ", ".join(f"{label} {letter}" for label, letter in main_letters.items()) + ".")
    if main_low:
        warning = "main's overall " + ", ".join(main_low) + ", needs A; the main run fails until someone fixes it"
        print(f"::warning title={NAME}::{warning}")
        notes.append(f"Warning: {warning}.")
        return f"{NAME} passed: this pull request's new code is A (main is below A: {', '.join(main_low)})"
    return f"{NAME} passed: this pull request's new code is A, and main's overall ratings are A"


def judge(project: str, values: Mapping[str, str], notes: list[str]) -> str:
    """The passing verdict, or why a rating is not A.

    Raises:
        RatingError: A rating is below A or not reported.
    """
    letters, low = below_a(values, RATINGS)
    notes.append(f"Scope: overall code of the SonarCloud project {project} (main's analysis of this commit).")
    notes.append("Measured: " + ", ".join(f"{label} {letter}" for label, letter in letters.items()) + "; required A.")
    if low:
        message = ", ".join(low) + ", needs A (see the project's issues on SonarCloud)"
        raise RatingError(message)
    return f"{NAME} passed: reliability, security and maintainability are A"


def publish(env: Mapping[str, str], headline: str, notes: list[str], *, failed: bool) -> None:
    """Print the verdict, annotate a failure, and hand it to CI OK and the job summary."""
    print("\n".join([headline, *notes]))
    if failed:
        print(f"::error title={NAME}::{headline}")
    if path := env.get("GITHUB_OUTPUT"):
        with Path(path).open("a", encoding="utf-8") as output:
            output.write(f"verdict={headline[:1000].replace(chr(10), ' ')}\n")
    if path := env.get("GITHUB_STEP_SUMMARY"):
        with Path(path).open("a", encoding="utf-8") as summary:
            summary.write(f"### {headline}\n\n" + "\n".join(f"- {note}" for note in notes) + "\n")


def retried(once: Callable[[], Any], sleep: Callable[[float], None]) -> Any:  # noqa: ANN401 - what `once` returns
    """The answer of `once`, tried TRIES times before giving up; the last try's ToolError is the caller's."""
    for attempt in range(1, TRIES):
        try:
            return once()
        except ToolError as error:
            print(f"try {attempt}/{TRIES}: {error}; again in {PAUSE}s", flush=True)
            sleep(PAUSE)
    return once()


def commit_ratings(project: str, sha: str, read: Callable[[str], Any]) -> dict[str, str]:
    """Main's overall ratings in the newest analysis of exactly this commit, whatever a neighbouring run analysed since.

    Raises:
        ToolError: No commit is named, main has no recent analysis of it, or that analysis reports no ratings.
    """
    answer = read(f"{ANALYSES_API}?{urllib.parse.urlencode({'project': project, 'ps': ANALYSES})}")
    listed = answer.get("analyses") if isinstance(answer, dict) else None
    dates = [
        str(item.get("date"))
        for item in (listed if isinstance(listed, list) else [])
        if isinstance(item, dict) and sha and item.get("revision") == sha
    ]
    if not dates:
        message = f"SonarCloud has no analysis of main at {sha[:12] or 'no commit'}"
        raise ToolError(message)
    fields = {"component": project, "metrics": ",".join(RATINGS), "from": max(dates), "to": max(dates)}
    answer = read(f"{HISTORY_API}?{urllib.parse.urlencode(fields)}")
    measures = answer.get("measures") if isinstance(answer, dict) else None
    if not isinstance(measures, list):
        message = f"SonarCloud reports no ratings of main at {sha[:12]}"
        raise ToolError(message)
    return {
        measure["metric"]: str(point.get("value"))
        for measure in measures
        for point in measure["history"]
        if measure["metric"] in RATINGS and point.get("date") == max(dates)
    }


def verdict_of(
    env: Mapping[str, str], read: Callable[[str], Any], sleep: Callable[[float], None], notes: list[str]
) -> str:
    """The passing verdict for this event: a pull request's two parts, or main's overall bar.

    Raises:
        ToolError: No project is named, or SonarCloud gave no usable answer.
    """
    project = env.get("GITHUB_REPOSITORY", "").replace("/", "_")
    if not project:
        message = "GITHUB_REPOSITORY is not set"
        raise ToolError(message)
    if env.get("GITHUB_EVENT_NAME") != "pull_request":
        sha = env.get("GITHUB_SHA", "")
        notes.append(f"Commit: main at {sha[:12]}.")
        return judge(project, retried(lambda: commit_ratings(project, sha, read), sleep), notes)
    number, head = env.get("PR_NUMBER", ""), env.get("HEAD_SHA", "")
    wait_for_analysis(project, number, head, read, sleep, scanned=env.get("SCAN_RESULT") != "skipped")
    new = retried(lambda: ratings(project, read, metrics=NEW_RATINGS, pull_request=number), sleep)
    own = retried(lambda: ratings(project, read, metrics=PR_RATINGS, pull_request=number), sleep)
    issues = retried(lambda: pr_issues(project, number, read), sleep)
    overall = retried(lambda: ratings(project, read), sleep)
    return judge_pull_request(project, new, overall, notes, own=own, issues=issues)


def main(
    env: Mapping[str, str] = os.environ,
    read: Callable[[str], Any] = fetch,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Judge, publish and return the exit code: 0 passed, 1 below A, 2 tool error."""
    notes: list[str] = []
    try:
        verdict = verdict_of(env, read, sleep, notes)
    except RatingError as error:
        publish(env, f"{NAME} FAILED (not met): {error}", notes, failed=True)
        return 1
    except (ToolError, KeyError, TypeError) as error:
        headline = f"{NAME} TOOL ERROR (no answer, the ratings were not judged): {type(error).__name__}: {error}"
        publish(env, headline, notes, failed=True)
        return 2
    publish(env, verdict, notes, failed=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
