"""A pull request's Mac job ends early, red, once a Linux test of the same run failed (scripts/linux_refused.py).

In the week to 25 December 2026 about a sixth of the Mac minutes of pull requests ran after Linux had refused the run.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import ClassVar

import pytest
import yaml

from heinzel.testing import scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.unit
JOBS = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
TEST = "Test (ubuntu-24.04, Python 3.15, unit-1)"
STEP = "Unit and integration tests (unit first, 4 workers, stop at the first failure)"
ASK = 'python3 -I scripts/linux_refused.py || [ "$?" -ne 3 ]'
ORDINARY = (
    "github.event_name == 'pull_request' && !startsWith(github.head_ref, 'release/') "
    "&& !startsWith(github.head_ref, 'integrate/') && !startsWith(github.head_ref, 'batch/')"
)


@pytest.fixture
def linux_refused(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO))
    from scripts import linux_refused

    return linux_refused


def job(name=TEST, step=STEP, *, conclusion="failure", step_conclusion="failure", attempt=1):
    steps = [{"name": "Set up job", "conclusion": "success"}, {"name": step, "conclusion": step_conclusion}]
    return {
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "run_attempt": attempt,
        "steps": steps,
    }


@pytest.mark.parametrize(
    ("name", "step"),
    [
        (TEST, STEP),
        ("Coverage tests (integration-2)", "Run make test-cover"),
        ("End-to-end web-2 (ubuntu-24.04)", "Run make test-e2e SUITE=web-2"),
    ],
)
def test_a_failed_linux_test_refuses_the_run(linux_refused, name, step):
    assert linux_refused.refusing([job(conclusion="success"), job(name, step)], 1) == [name]


@pytest.mark.parametrize(
    "row",
    [
        job(conclusion="success", step_conclusion="success"),
        job(conclusion="cancelled", step_conclusion="cancelled"),
        job(step_conclusion="cancelled"),  # GitHub lost the machine: a repeat clears it, no test failed
        job(step="Install what the tests need, and no more"),  # a download that failed says nothing about the change
        job("Sonar scan", "Wait for this analysis and its quality gate"),
        job("macOS tests", "Integration tests, sessions 1, 3, 5 and 7 (4 workers, stop at the first failure)"),
        {**job(), "status": "in_progress", "conclusion": None},
        {"name": TEST, "status": "queued", "conclusion": None, "run_attempt": 1, "steps": []},
        {"name": TEST, "status": "completed", "conclusion": "failure", "run_attempt": 1, "steps": None},
    ],
)
def test_nothing_else_does(linux_refused, row):
    assert linux_refused.refusing([row], 1) == []


def test_a_mac_job_somebody_repeats_by_itself_runs(linux_refused):
    """Its attempt keeps the red Linux job of the one before."""
    assert linux_refused.refusing([job(attempt=1)], 2) == []
    assert linux_refused.refusing([job(attempt=2)], 2) == [TEST]


def test_the_names_are_those_of_jobs_and_steps_that_ci_ok_requires(linux_refused):
    needed = {re.sub(r"\$\{\{.*", "", JOBS[name]["name"]): JOBS[name] for name in JOBS["ci-ok"]["needs"]}
    for prefix in linux_refused.JOBS:
        assert prefix in needed, prefix
        steps = [step.get("name") or f"Run {step.get('run', '')}" for step in needed[prefix]["steps"]]
        assert any(step.startswith(linux_refused.STEPS) for step in steps), prefix


def test_the_macs_own_python_can_read_it():
    ast.parse((REPO / "scripts/linux_refused.py").read_text(encoding="utf-8"), feature_version=(3, 9))


class _GitHub(BaseHTTPRequestHandler):
    pages: ClassVar[list[list[dict]]] = []
    status = 200
    asked: ClassVar[list[tuple[str, str | None]]] = []

    def do_GET(self):
        self.asked.append((self.path, self.headers.get("Authorization")))
        page = int(re.search(r"[?&]page=(\d+)", self.path)[1])
        rows = self.pages[page - 1] if page <= len(self.pages) else []
        body = json.dumps({"total_count": sum(map(len, self.pages)), "jobs": rows}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def _run_step(pages, status=200, **changed):
    """The workflow's own line, against a made-up GitHub."""
    handler = type("GitHub", (_GitHub,), {"pages": pages, "status": status, "asked": []})
    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = {
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        "GH_TOKEN": "made-up",
        "GITHUB_API_URL": f"http://127.0.0.1:{server.server_port}",
        "GITHUB_REPOSITORY": "someone/something",
        "GITHUB_RUN_ID": "7",
        "GITHUB_RUN_ATTEMPT": "1",
        **changed,
    }
    try:
        done = subprocess.run(
            ["bash", "-e", "-c", ASK],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            timeout=scaled(30),
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    return done, handler.asked


def test_the_step_ends_red_and_names_the_linux_job_also_from_the_second_page():
    done, asked = _run_step([[job(conclusion="success")] * 30, [job()]])
    assert done.returncode == 1
    assert "::error" in done.stdout
    assert TEST in done.stdout
    assert [auth for _, auth in asked] == ["Bearer made-up"] * 2
    path = "/repos/someone/something/actions/runs/7/attempts/1/jobs"
    assert [address for address, _ in asked] == [f"{path}?per_page=30&page={page}" for page in (1, 2)]


def test_the_step_still_reads_five_hundred_jobs():
    green = [job(conclusion="success")] * 30
    done, asked = _run_step([*[green] * 16, [*green[:19], job()]])
    assert (done.returncode, len(asked)) == (1, 17)


def test_the_step_lets_the_job_go_on_when_linux_is_green_or_nobody_answers():
    assert _run_step([[job(conclusion="success")]])[0].returncode == 0
    refused, _ = _run_step([[job()]], status=500)
    assert refused.returncode == 0
    assert "goes on" in refused.stdout
    assert _run_step([[job()]], GITHUB_API_URL="http://127.0.0.1:1")[0].returncode == 0
    assert _run_step([[job()]], GITHUB_RUN_ATTEMPT="")[0].returncode == 0


@pytest.mark.parametrize(
    "name", ["macos-tests", "macos-units", "macos-units-second", "macos-web", "macos-supervised", "macos-apps"]
)
def test_every_mac_job_of_an_ordinary_pull_request_asks_before_it_costs_minutes(name):
    steps = JOBS[name]["steps"]
    assert steps[0]["uses"].startswith("actions/checkout@")
    ask = steps[1]
    assert ask["run"] == ASK
    assert ask["if"] == ORDINARY  # never main, a release candidate, an integration pull request or a batch
    assert ask["env"] == {"GH_TOKEN": "${{ github.token }}"}
    assert JOBS[name]["permissions"] == {"actions": "read", "contents": "read"}
    # When it ends red, no later step runs: each needs the success of one before it.
    for step in steps[2:]:
        condition = step.get("if")
        if condition is None or condition == "failure()" or step.get("id") == "meanwhile":
            continue  # success() is implied; a failed run keeps its screenshots (there are none); asking is cheap
        assert re.search(r"steps\.[\w-]+\.outcome == 'success'", condition), step.get("name")


def test_the_second_long_session_asks_again():
    steps = JOBS["macos-units"]["steps"]
    [again] = [n for n, step in enumerate(steps) if step.get("run") == ASK and n > 1]
    assert steps[again]["if"] == f"${{{{ !cancelled() && {ORDINARY} }}}}"
    assert steps[again + 1]["env"]["INTEGRATION_SESSIONS"] == "2 4 6"
    assert f"steps.{steps[again]['id']}.outcome != 'failure'" in steps[again + 1]["if"]
