"""A rerun counts, and the latest attempt decides (owner, 2 December 2026): the judge on a recorded full run.

Run 51153453463 of 22 December 2026 failed in `Coverage tests (unit)` and was green on its second attempt. GitHub lists
every job in every attempt, so attempt 2 shows the kept jobs under new IDs with their old times, and the run holds two
`coverage-total` artifacts, one per execution of `Coverage`.
"""

import base64
import json
import re
from copy import deepcopy
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

RUN = 51153453463
RECORDED = json.loads(
    (Path(__file__).resolve().parents[1] / f"fixtures/full-pr-rerun/run-{RUN}.json").read_text(encoding="utf-8")
)
FIRST, SECOND = (f"actions/runs/{RUN}/attempts/{number}/jobs?per_page=100&page=1" for number in (1, 2))
TOTALS = f"actions/runs/{RUN}/artifacts?name=coverage-total"
ARTIFACTS = f"actions/runs/{RUN}/artifacts?per_page=100"
OTHER = "f" * 40
SPLIT = {
    "Test (ubuntu-24.04, Python 3.15, unit)": 6,
    "Test (ubuntu-24.04, Python 3.15, integration)": 6,
}
"""One job each in the recorded run; so many side by side since then."""
ADDED = {
    "Plugins in the browser": "Public contract consumers",
    "macOS unit and integration tests": "macOS tests",
    "macOS unit tests": "macOS tests",
    "End-to-end web-5 (ubuntu-24.04)": "End-to-end web-4 (ubuntu-24.04)",
    "End-to-end web-6 (ubuntu-24.04)": "End-to-end web-4 (ubuntu-24.04)",
    "End-to-end web-7 (ubuntu-24.04)": "End-to-end web-4 (ubuntu-24.04)",
    "End-to-end web-8 (ubuntu-24.04)": "End-to-end web-4 (ubuntu-24.04)",
    "End-to-end web-9 (ubuntu-24.04)": "End-to-end web-4 (ubuntu-24.04)",
    "Web component tests (1/2)": "Lint, contracts and types",
    "Web component tests (2/2)": "Lint, contracts and types",
    "Coverage tests (unit-2)": "Coverage tests (integration-1)",
}
"""No jobs of the recorded run, and the recorded one beside which each runs today."""


def as_today(listing):
    """The recorded job listing as today's workflow makes it, each added job with its own ID: a job that was split is
    several, and the added ones run beside theirs. The covered unit job that failed is the first of two halves now."""
    next(job for job in listing["jobs"] if job["name"] == "Coverage tests (unit)")["name"] = "Coverage tests (unit-1)"
    for number, (name, beside) in enumerate(ADDED.items(), 1):
        its = next(job for job in listing["jobs"] if job["name"] == beside)
        listing["jobs"].append(deepcopy(its) | {"name": name, "id": its["id"] * 10 + number})
        listing["total_count"] += 1
    for name, count in SPLIT.items():
        whole = next(job for job in listing["jobs"] if job["name"] == name)
        at = listing["jobs"].index(whole)
        listing["jobs"][at : at + 1] = [
            deepcopy(whole) | {"name": f"{name[:-1]}-{lane})", "id": whole["id"] * 10 + lane}
            for lane in range(1, count + 1)
        ]
        listing["total_count"] += count - 1


def data_as_today(listing):
    """The recorded coverage data under today's names: one artifact for each covered half of the unit level."""
    for row in listing["artifacts"]:
        if row["name"] == "coverage-data-unit":
            row["name"] = "coverage-data-unit-1"
    beside = next(row for row in listing["artifacts"] if row["name"] == "coverage-data-integration-1")
    listing["artifacts"].append(deepcopy(beside) | {"name": "coverage-data-unit-2", "id": beside["id"] * 10})
    listing["total_count"] += 1


class Recorded:
    """GitHub's answers and the test merge of that run; a test changes them before it asks the judge."""

    def __init__(self, focused_gate):
        self.fg, data = focused_gate, deepcopy(RECORDED)
        self.github, self.evidence, self.merge, self.tree = (
            data[key] for key in ("github", "evidence", "merge", "tree")
        )
        self.pull = self.github["pulls/1475"]
        for attempt in (FIRST, SECOND):
            as_today(self.github[attempt])
        data_as_today(self.github[ARTIFACTS])
        self.notes = []

    def job(self, name, attempt=2):
        return next(job for job in self.github[FIRST if attempt == 1 else SECOND]["jobs"] if job["name"] == name)

    def keep(self, name):
        """List the job in attempt 2 as one that the rerun kept."""
        self.job(name).update(
            {key: self.job(name, 1)[key] for key in ("started_at", "completed_at", "runner_id", "runner_name")}
        )

    def log(self, name, step):
        return self.evidence[f"actions/jobs/{self.job(name)['id']}/steps/{step}/logs"]["lines"]

    def answer(self, path):
        if path.startswith("check-runs/"):
            number = int(path.removeprefix("check-runs/"))
            job = next(job for page in (FIRST, SECOND) for job in self.github[page]["jobs"] if job["id"] == number)
            suite = {"id": self.github[f"actions/runs/{RUN}"]["check_suite_id"]}
            kept = {key: job[key] for key in ("id", "name", "head_sha", "status", "conclusion")}
            return kept | {"app": {"id": self.fg.ACTIONS_APP_ID}, "check_suite": suite}
        if "/runs?head_sha=" in path:
            return {"workflow_runs": [self.github[f"actions/runs/{RUN}"]]}
        if "/jobs?per_page=" in path:  # recorded whole, served in the pages the judge asks for
            size, page = (int(number) for number in re.findall(r"page=(\d+)", path))
            whole = self.github[path.split("?")[0] + "?per_page=100&page=1"]
            return whole | {"jobs": whole["jobs"][(page - 1) * size : page * size]}
        return self.github[path]

    def read(self, path):
        data = self.evidence[path]
        return base64.b64decode(data["base64"]) if "base64" in data else ("\n".join(data["lines"]) + "\n").encode()

    def git(self, *args):
        base, head = self.pull["base"]["sha"], self.pull["head"]["sha"]
        return {
            "ls-remote": f"{self.merge}\trefs/pull/1475/merge\n",
            "fetch": "",
            "rev-parse": self.tree if args[-1].endswith("^{tree}") else self.merge,
            "rev-list": f"{self.merge} {base} {head}\n",
            "show": "name: Run the complete CI workload without an external admission plan\n"
            "run: echo 'selected=true' >> \"$GITHUB_OUTPUT\"\n",
        }[args[0]].encode()

    def verify(self):
        gate = self.fg.Gate(self.fg.REPOSITORY, "1475", self.pull["head"]["sha"], "fictional")
        return self.fg.verify(gate, RUN, "{}", self.read, notes=self.notes)


@pytest.fixture
def recorded(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import focused_gate, merge_gate

    found = Recorded(focused_gate)
    monkeypatch.setattr(merge_gate.Gate, "github", lambda _gate, path: found.answer(path))
    monkeypatch.setattr(focused_gate, "git", found.git)
    monkeypatch.setattr(focused_gate, "git_blob", lambda _commit, path: path)
    monkeypatch.setattr(focused_gate, "raw_diff", lambda *_: b"")
    monkeypatch.setattr(focused_gate, "require_pr_base_ancestor", lambda *_: None)
    return found


def test_the_recorded_second_attempt_is_evidence_with_the_coverage_it_measured(recorded):
    assert recorded.verify() == "Whole-project coverage measured by full PR CI"
    repeated = "CI OK, Coverage, Coverage floor, Coverage tests (unit-1)"
    assert recorded.notes == [
        f"Attempt 2 decides. Ran again: {repeated}; every other job is kept from its pass.",
        "Whole-project coverage: measured 93.68%, required 80.0%. Scope: the whole project.",
    ]
    assert [row["name"] for row in recorded.github[TOTALS]["artifacts"]] == ["coverage-total", "coverage-total"]


def test_an_attempt_that_kept_its_coverage_counts_with_the_total_of_that_execution(recorded):
    """Only a job outside the coverage failed: `Coverage` and its one total are kept from attempt 1."""
    first = recorded.github[FIRST]["jobs"]
    for job in first:
        if job["conclusion"] == "failure" and job["name"] != "CI OK":
            job.update({key: recorded.job(job["name"])[key] for key in ("conclusion", "steps")})
    recorded.job("Build", 1)["conclusion"] = "failure"
    verdict, coverage = recorded.job("CI OK"), recorded.job("Coverage", 1)
    recorded.job("Build").update(started_at="2026-12-22T20:06:20Z", completed_at="2026-12-22T20:07:00Z")
    build = recorded.job("Build")["id"]
    for name in ("Coverage", "Coverage floor", "Coverage tests (unit-1)"):
        recorded.keep(name)
    recorded.evidence[f"actions/jobs/{build}/steps/2/logs"] = {"lines": recorded.log("Coverage", 2)}
    old = next(row for row in recorded.github[TOTALS]["artifacts"] if row["created_at"] < coverage["completed_at"])
    new = next(row for row in recorded.github[TOTALS]["artifacts"] if row is not old)
    old.update({key: new[key] for key in ("id", "digest", "size_in_bytes")})
    recorded.github[TOTALS].update(total_count=1, artifacts=[old])
    for row in recorded.github[ARTIFACTS]["artifacts"]:
        if row["name"] == "coverage-data-unit-1":
            row["created_at"] = recorded.job("Coverage tests (unit-1)", 1)["completed_at"]
    assert verdict["started_at"] > "2026-12-22T20:07:00Z"
    assert recorded.verify() == "Whole-project coverage measured by full PR CI"
    assert recorded.notes[0].startswith("Attempt 2 decides. Ran again: Build, CI OK;")


def failed_job_shown_as_kept(recorded):
    recorded.keep("Coverage tests (unit-1)")


def red_latest_attempt(recorded):
    recorded.job("macOS tests")["conclusion"] = "failure"


def job_missing_from_the_latest_attempt(recorded):
    page = recorded.github[SECOND]
    page["jobs"] = [job for job in page["jobs"] if job["name"] != "Secret scan"]
    page["total_count"] -= 1


def coverage_kept_although_a_part_ran_again(recorded):
    recorded.job("Coverage", 1).update(conclusion="success")
    recorded.keep("Coverage")


def verdict_kept_from_the_first_attempt(recorded):
    recorded.job("CI OK", 1).update(conclusion="success")
    recorded.keep("CI OK")


def verdict_before_the_last_job_ended(recorded):
    recorded.job("Coverage floor")["completed_at"] = "2026-12-22T20:12:30Z"


def only_the_total_of_the_failed_coverage(recorded):
    page = recorded.github[TOTALS]
    page["artifacts"] = [min(page["artifacts"], key=lambda row: row["created_at"])]
    page["total_count"] = 1


def upload_names_the_total_of_the_failed_coverage(recorded):
    old = min(recorded.github[TOTALS]["artifacts"], key=lambda row: row["created_at"])["id"]
    lines = recorded.log("Coverage", 13)
    lines[:] = [line.rsplit(" ", 1)[0] + f" {old}" for line in lines]


def more_totals_than_attempts(recorded):
    page = recorded.github[TOTALS]
    page["artifacts"].append(page["artifacts"][0] | {"id": 1})
    page["total_count"] = 3


def coverage_data_of_the_failed_part(recorded):
    data = next(row for row in recorded.github[ARTIFACTS]["artifacts"] if row["name"] == "coverage-data-unit-1")
    data["created_at"] = recorded.job("Coverage tests (unit-1)", 1)["completed_at"]


def coverage_data_of_no_part(recorded):
    page = recorded.github[ARTIFACTS]
    page["artifacts"].append(page["artifacts"][0] | {"id": 1, "name": "coverage-data-other"})
    page["total_count"] += 1


def repeated_job_on_another_commit(recorded):
    lines = recorded.log("Coverage tests (unit-1)", 3)
    lines[:] = [line.replace(recorded.merge, OTHER) for line in lines]


def repeated_job_without_a_readable_checkout(recorded):
    lines = recorded.log("Coverage", 2)
    lines[:] = [line for line in lines if "Syncing repository" not in line]


def first_attempt_of_another_head(recorded):
    recorded.github[f"actions/runs/{RUN}/attempts/1"]["head_sha"] = OTHER


def first_attempt_that_was_green(recorded):
    recorded.github[f"actions/runs/{RUN}/attempts/1"]["conclusion"] = "success"


def fourth_attempt(recorded):
    recorded.github[f"actions/runs/{RUN}"]["run_attempt"] = 4


def another_base(recorded):
    recorded.github["git/ref/heads/main"]["object"]["sha"] = OTHER


@pytest.mark.parametrize(
    ("defect", "why"),
    [
        (failed_job_shown_as_kept, "outside its attempt"),
        (red_latest_attempt, "required conclusion"),
        (job_missing_from_the_latest_attempt, "inventory differs"),
        (coverage_kept_although_a_part_ran_again, "before a part of it was repeated"),
        (verdict_kept_from_the_first_attempt, "did not judge the whole run again"),
        (verdict_before_the_last_job_ended, "did not judge the whole run again"),
        (only_the_total_of_the_failed_coverage, "not from its job's latest attempt"),
        (upload_names_the_total_of_the_failed_coverage, "does not bind the live immutable artifact"),
        (more_totals_than_attempts, "one coverage artifact from its own attempt"),
        (coverage_data_of_the_failed_part, "not from its job's latest attempt"),
        (coverage_data_of_no_part, "without its counted part"),
        (repeated_job_on_another_commit, "tested another merge commit"),
        (repeated_job_without_a_readable_checkout, "ambiguous checkout"),
        (first_attempt_of_another_head, "canonical CI workflow"),
        (first_attempt_that_was_green, "not a failed attempt"),
        (fourth_attempt, "up to attempt 3"),
        (another_base, "stale tested base"),
    ],
)
def test_nothing_of_an_earlier_failure_and_no_other_source_ever_counts(recorded, defect, why):
    defect(recorded)
    with pytest.raises(recorded.fg.CandidateError, match=why):
        recorded.verify()


def test_a_repeated_job_may_check_out_another_repository_beside_the_tested_merge(recorded):
    job = recorded.job("Coverage floor")
    job["steps"].insert(
        0, {"name": "Run actions/checkout@abc", "number": 9, "status": "completed", "conclusion": "success"}
    )
    lines = [f"2026-12-22T20:11:39Z Syncing repository: {recorded.fg.REPOSITORY}-plugins"]
    recorded.evidence[f"actions/jobs/{job['id']}/steps/9/logs"] = {"lines": lines}
    assert recorded.verify() == "Whole-project coverage measured by full PR CI"


def repeat_the_sonar_scan(recorded, checked_out):
    """The scan failed in attempt 1 and ran again: the one job that checks out the head, not the merge (ci.yml)."""
    recorded.job("Sonar scan", 1)["conclusion"] = "failure"
    job = recorded.job("Sonar scan")
    job.update(started_at="2026-12-22T20:06:30Z", completed_at="2026-12-22T20:08:30Z", runner_id=7, runner_name="x 7")
    recorded.evidence[f"actions/jobs/{job['id']}/steps/2/logs"] = {
        "lines": [
            f"2026-12-22T20:06:31Z Syncing repository: {recorded.fg.REPOSITORY}",
            "2026-12-22T20:06:32Z [command]/usr/bin/git log -1 --format=%H",
            f"2026-12-22T20:06:32Z {checked_out}",
        ]
    }


def test_a_repeated_sonar_scan_counts_when_it_scanned_the_head(recorded):
    repeat_the_sonar_scan(recorded, recorded.pull["head"]["sha"])
    assert recorded.verify() == "Whole-project coverage measured by full PR CI"
    assert "Sonar scan" in recorded.notes[0]


@pytest.mark.parametrize("other", ["merge", "another commit"])
def test_a_repeated_sonar_scan_of_anything_but_the_head_is_refused(recorded, other):
    repeat_the_sonar_scan(recorded, recorded.merge if other == "merge" else OTHER)
    with pytest.raises(recorded.fg.CandidateError, match="repeated job Sonar scan tested another head"):
        recorded.verify()


def test_only_the_sonar_scan_may_check_out_the_head(recorded):
    lines = recorded.log("Coverage tests (unit-1)", 3)
    lines[:] = [line.replace(recorded.merge, recorded.pull["head"]["sha"]) for line in lines]
    with pytest.raises(recorded.fg.CandidateError, match="tested another merge commit"):
        recorded.verify()


def test_focused_main_evidence_still_needs_its_first_attempt(recorded):
    gate = recorded.fg.Gate(recorded.fg.REPOSITORY, "", recorded.pull["head"]["sha"], "fictional")
    with pytest.raises(recorded.fg.CandidateError, match="successful original attempt"):
        recorded.fg.verify_main(gate, RUN, "a" * 40, "{}", recorded.read)
