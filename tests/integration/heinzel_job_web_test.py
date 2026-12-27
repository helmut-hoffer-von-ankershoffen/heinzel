"""A new Heinzel through the app: one press on its card, and its first run is on its way at once (ADR 0194)."""

import re
import time

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, CurrentUser, Kernel
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._session_crud import SessionCrud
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


CLOCK = {
    "name": "Tick",
    "role": "Tells you the time every hour.",
    "title": "The time",
    "task": "Say what time it is now.",
    "every_minutes": 60,
    "tell": "every-time",
}


def test_one_press_makes_the_heinzel_and_its_first_run_goes_on_by_itself(app, kernel):
    def post(path, **body):
        answer = app.post(f"/api/heinzel/{path}", headers=AUTH, json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    def jobs(session):
        return app.get("/api/heinzel/jobs", headers=AUTH, params={"session_id": session}).json()

    pip = post("new-chat", request_id="make-pip", name="Pip")["session_id"]
    with kernel.resolve(CurrentUser).local("cli"):  # what the Heinzel does in its chat
        JobTools(kernel.resolve(SessionCrud), pip, kernel).dispatch("heinzel_propose", CLOCK)
    [ask] = jobs(pip)["asks"]
    assert (ask["heinzel"]["name"], ask["heinzel"]["access"], ask["problem"]) == ("Tick", {"may": []}, None)
    after = post("answer-ask", session_id=pip, ask_id=ask["ask_id"], digest=ask["digest"], yes=True)
    assert (after["session_id"], after["asks"]) == (pip, [])
    tick = after["created"]
    [view] = jobs(tick)["jobs"]
    assert ":00:00" in view["next_run"]
    until = time.monotonic() + scaled(30)
    while (run := jobs(tick)["jobs"][0]["last_run"])["outcome"] == "running":
        assert time.monotonic() < until
        time.sleep(scaled(0.05))
    assert (run["reason"], run["outcome"]) == ("", "done")
    assert re.fullmatch(r"A sample from \d\d?:\d\d\. The real one comes at \d\d?:00:\n\n42", run["report"])
    chat = app.get("/api/heinzel/session", headers=AUTH, params={"session_id": tick}).json()
    line, report = chat["messages"][-2:]
    assert line["text"].startswith("The time, ")
    assert report["text"] == run["report"]
    assert (report["job_run"]["run_id"], report["job_run"]["outcome"]) == (run["run_id"], "done")
    again = post("run-job-now", session_id=tick, job_id=view["job"]["job_id"])
    assert again["run_id"] != run["run_id"]
