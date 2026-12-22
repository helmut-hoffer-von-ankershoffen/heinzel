"""The Sonar scan job asks again after an error, and passes only with the gate of exactly this run's analysis."""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.unit

TOKEN = "made-up-token"
TASK, ANALYSIS = "task-1", "analysis-1"
DONE = {"task": {"id": TASK, "status": "SUCCESS", "analysisId": ANALYSIS}}
OK = {"projectStatus": {"status": "OK", "conditions": []}}
RED = {
    "projectStatus": {
        "status": "ERROR",
        "conditions": [
            {"status": "OK", "metricKey": "new_security_rating", "comparator": "GT", "errorThreshold": "1"},
            {
                "status": "ERROR",
                "metricKey": "new_duplicated_lines_density",
                "comparator": "GT",
                "errorThreshold": "3",
                "actualValue": "4.2",
            },
            {
                "status": "ERROR",
                "metricKey": "new_security_hotspots_reviewed",
                "comparator": "LT",
                "errorThreshold": "100",
                "actualValue": "50.0",
            },
        ],
    }
}
BROKEN = (500, {"errors": [{"msg": "An unexpected error occurred. Please try again later."}]})


def _task(status, **fields):
    return {"task": {"id": TASK, "status": status, **fields}}


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import sonar_gate

    return sonar_gate


@pytest.fixture
def ask(gate, tmp_path):
    """Run the script against a fake SonarCloud: each list is answered in order, its last entry for ever."""
    servers = []

    def run(tasks, gates=(OK,), report=f"projectKey=thing\nceTaskId={TASK}\n"):
        answers = {"/api/ce/task": list(tasks), "/api/qualitygates/project_status": list(gates)}
        seen, now = [], [0.0]

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                url = urllib.parse.urlsplit(self.path)
                seen.append((url.path, dict(urllib.parse.parse_qsl(url.query)), self.headers["Authorization"]))
                queue = answers.get(url.path, [(404, {})])
                answer = queue.pop(0) if len(queue) > 1 else queue[0]
                status, body = answer if isinstance(answer, tuple) else (200, answer)
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args):
                pass

        server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        path = tmp_path / gate.REPORT
        path.parent.mkdir(exist_ok=True)
        if report is not None:
            path.write_text(report, encoding="utf-8")

        def connect(token):
            address = f"http://127.0.0.1:{server.server_port}"
            return gate.Sonar(token, address, lambda: now[0], lambda seconds: now.__setitem__(0, now[0] + seconds))

        return gate.main({"RUNNER_TEMP": str(tmp_path), "SONAR_TOKEN": TOKEN}, connect), seen, now[0]

    yield run
    for server in servers:
        server.shutdown()
        server.server_close()


def test_errors_and_a_running_task_are_asked_again(ask, capsys):
    not_json, too_many = (200, b"<html>"), (429, {})
    tasks = [BROKEN, not_json, {"errors": []}, _task("PENDING"), _task("IN_PROGRESS"), BROKEN, DONE]
    code, seen, waited = ask(tasks, [BROKEN, too_many, OK])
    assert code == 0
    assert waited == 40
    assert [(path, query) for path, query, _ in seen] == [("/api/ce/task", {"id": TASK})] * 7 + [
        ("/api/qualitygates/project_status", {"analysisId": ANALYSIS})
    ] * 3
    assert {sent for _, _, sent in seen} == {f"Bearer {TOKEN}"}
    out = capsys.readouterr().out
    assert "HTTP 500" in out
    assert "::error" not in out
    assert TOKEN not in out


@pytest.mark.parametrize("status", ["FAILED", "CANCELED"])
def test_a_failed_or_cancelled_task_is_red_at_once(ask, capsys, status):
    code, seen, waited = ask([_task(status, analysisId=ANALYSIS)])
    assert (code, len(seen), waited) == (1, 1, 0)
    assert f"ended as {status}" in capsys.readouterr().out


def test_a_red_gate_names_each_failed_condition(ask, capsys):
    code, seen, _ = ask([DONE], [RED])
    assert (code, len(seen)) == (1, 2)
    out = capsys.readouterr().out
    assert "new duplicated lines density is 4.2, must be at most 3" in out
    assert "new security hotspots reviewed is 50.0, must be at least 100" in out
    assert "security rating" not in out


@pytest.mark.parametrize("status", ["WARN", "NONE", ""])
def test_any_gate_but_ok_is_red(ask, status):
    assert ask([DONE], [{"projectStatus": {"status": status}}])[0] == 1


@pytest.mark.parametrize(
    ("tasks", "gates"),
    [
        ([_task("IN_PROGRESS")], [OK]),
        ([_task("SUCCESS")], [OK]),  # finished, but it names no analysis
        ([_task("NEW_STATE", analysisId=ANALYSIS)], [OK]),
        ([BROKEN], [OK]),
        ([DONE], [BROKEN]),
        ([DONE], [{"projectStatus": {}}]),
    ],
)
def test_no_result_in_time_is_red(gate, ask, capsys, tasks, gates):
    code, _, waited = ask(tasks, gates)
    assert code == 2
    assert gate.LIMIT - 2 * gate.PAUSE <= waited <= gate.LIMIT == 600
    assert "no result within 10 minutes" in capsys.readouterr().out


def test_another_runs_task_never_counts(ask, capsys):
    other = {"task": {"id": "task-2", "status": "SUCCESS", "analysisId": "analysis-2"}}
    code, seen, _ = ask([other])
    assert code == 2
    assert {path for path, _, _ in seen} == {"/api/ce/task"}  # its gate is not even asked for
    assert "another task" in capsys.readouterr().out


@pytest.mark.parametrize("report", [None, "", "projectKey=thing\nceTaskId=\n"])
def test_without_a_task_nothing_is_asked(ask, report):
    code, seen, _ = ask([DONE], report=report)
    assert (code, seen) == (2, [])


def test_a_redirect_never_carries_the_token_on(ask):
    code, seen, _ = ask([(302, {})])
    assert code == 2
    assert {path for path, _, _ in seen} == {"/api/ce/task"}


def test_without_a_token_or_folder_it_is_red(gate, tmp_path):
    assert gate.main({"RUNNER_TEMP": str(tmp_path)}) == 2
    assert gate.main({"SONAR_TOKEN": TOKEN}) == 2


def test_the_token_goes_to_sonarcloud_only(gate):
    assert gate.Sonar(TOKEN).server == gate.SERVER == "https://sonarcloud.io"
