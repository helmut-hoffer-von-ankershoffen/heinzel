"""A job through the app: asked for, approved with one press, tried at once, and its report in the chat (ADR 0194)."""

import time

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, Kernel
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def kernel(make_kernel, monkeypatch) -> Kernel:
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    return make_kernel(builtins=True, config=Config(files=(), data={"capabilities": {"ai_access": "dummy"}}))


@pytest.fixture
def app(kernel) -> TestClient:
    return WebHarness(kernel, token=TOKEN, port=8962).client()


def test_one_press_and_try_it_now_answers_at_once_while_the_run_goes_on(app, tmp_path):
    folder = tmp_path / "blog"
    folder.mkdir()

    def post(path, **body):
        answer = app.post(f"/api/heinzel/{path}", headers=AUTH, json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    session = post("new-chat", request_id="make-pip", name="Pip")["session_id"]
    look = {"says": "Whether it answers", "argv": ["python3", "-c", "import time; time.sleep(1); print('fine')"]}
    job = {
        "job_id": "blog",
        "title": "Look after my blog",
        "task": "Say whether the blog is well.",
        "when": {"times": ["08:00"]},
        "may": [{"kind": "commands", "folder": str(folder), "commands": [look]}],
    }
    ask = post("ask-job", session_id=session, job=job)
    jobs = post("answer-ask", session_id=session, ask_id=ask["ask_id"], digest=ask["digest"], yes=True)
    assert (jobs["jobs"][0]["state"], jobs["together_minutes"], jobs["asks"]) == ("on", 30, [])
    began = time.monotonic()
    run = post("run-job-now", session_id=session, job_id="blog")
    assert (run["outcome"], time.monotonic() - began < 1) == ("running", True)
    again = app.post("/api/heinzel/run-job-now", headers=AUTH, json={"session_id": session, "job_id": "blog"})
    assert "running already" in again.text
    seen = {"session_id": session, "run_id": run["run_id"]}
    until = time.monotonic() + scaled(30)
    while (now := app.get("/api/heinzel/job-run", headers=AUTH, params=seen).json())["outcome"] == "running":
        assert time.monotonic() < until
        time.sleep(scaled(0.05))
    assert now["reason"] == ""
    assert (now["outcome"], now["report"], now["answers"][0]["output"].strip()) == ("done", "42", "fine")
    chat = app.get("/api/heinzel/session", headers=AUTH, params={"session_id": session}).json()
    line, report = chat["messages"][-2:]
    assert line["text"].startswith("Look after my blog, tried at ")
    assert (report["text"], report["job_run"]["run_id"], report["job_run"]["outcome"]) == ("42", run["run_id"], "done")
