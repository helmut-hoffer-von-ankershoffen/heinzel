"""The app's tests draw what hz really answers about a Heinzel's jobs, not what somebody typed for them (ADR 0194).

`web/src/test/heinzelJobsAnswer.json` is that answer, with the parts that are other ones each time replaced. When the
core's shape changes, this test says so and writes the new answer; the app's own tests then show what it breaks there.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, CurrentUser, Kernel
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.testing.transports import WebHarness

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
RECORDED = Path(__file__).parents[2] / "web/src/test/heinzelJobsAnswer.json"
PIP = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
_WIDE = 120
"""Where Biome breaks a line (`lineWidth` in web/biome.json), so that a list and the comma after it still fit."""
FIXED = {
    "zone": "Europe/Berlin",
    "home": "/Users/ada",
    "readable": ["calendar", "work-items"],
    "service": False,
    "folders": False,
}
"""What is another one on each machine."""
CLOCK = {
    "name": "Tick",
    "role": "Tells you the time every hour.",
    "title": "The time",
    "task": "Say what time it is now.",
    "every_minutes": 60,
    "tell": "every-time",
}


@pytest.fixture
def kernel(make_kernel, monkeypatch) -> Kernel:
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    return make_kernel(builtins=True, config=Config(files=(), data={"capabilities": {"ai_access": "dummy"}}))


def _settled(text: str, session: str) -> str:
    """The answer without what differs each time: ids, moments, and the machine."""
    text = text.replace(session, PIP)
    for number, ask in enumerate(dict.fromkeys(re.findall(r"ask-[0-9a-f]{32}", text)), start=1):
        text = text.replace(ask, f"ask-{number}")
    return re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+(?:Z|[+-]\d\d:\d\d)", "2026-03-04T12:00:00Z", text)


def _as_the_linter_wants_it(answer: object) -> str:
    """Biome puts a list of plain values on one line when it fits; `json.dumps` gives each a line of its own."""

    def on_one_line(found: re.Match[str]) -> str:
        line = f"{found[1]}[{re.sub(r',\n *', ', ', found[2])}]"
        return line if len(line) < _WIDE else found[0]

    text = json.dumps(answer, indent=2, ensure_ascii=False)
    return re.sub(r"(?m)^(.*)\[\n *([^\[\]{}]*?)\n *\]", on_one_line, text) + "\n"


def test_the_app_is_tested_with_the_answer_of_this_hz(kernel):
    app = WebHarness(kernel, token=TOKEN, port=8962).client()

    def post(client: TestClient, path: str, **body):
        answer = client.post(f"/api/heinzel/{path}", headers=AUTH, json=body)
        assert answer.status_code == 200, answer.text
        return answer.json()

    pip = post(app, "new-chat", request_id="make-pip", name="Pip")["session_id"]
    post(
        app, "save-job", session_id=pip, title="Look after the blog", task="Say whether the blog is well.", at=["07:25"]
    )
    with kernel.resolve(CurrentUser).local("cli"):  # what the Heinzel does in its chat
        JobTools(kernel.resolve(SessionCrud), pip, kernel).dispatch("heinzel:propose", CLOCK)
    post(app, "ask-access", session_id=pip, access={"may": [{"kind": "read", "data": "calendar"}]})
    answer = app.get("/api/heinzel/jobs", headers=AUTH, params={"session_id": pip})
    assert answer.status_code == 200, answer.text
    now = json.loads(_settled(answer.text, pip))
    assert set(now) >= set(FIXED)
    now |= FIXED
    if not RECORDED.is_file() or json.loads(RECORDED.read_text(encoding="utf-8")) != now:
        RECORDED.write_text(_as_the_linter_wants_it(now), encoding="utf-8")
        pytest.fail(
            f"hz answers something else now; look at {RECORDED.name}, run `npx biome format --write "
            f"src/test/{RECORDED.name}` in web, then the app's tests and this again"
        )


def test_the_record_is_written_as_the_linter_wants_it():
    recorded = RECORDED.read_text(encoding="utf-8")
    assert _as_the_linter_wants_it(json.loads(recorded)) == recorded
