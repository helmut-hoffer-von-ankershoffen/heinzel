"""One line of each Heinzel for a card of the Home Screen: what it said last and what it asks."""

import hashlib
import time
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, CurrentUser, HeinzelError, OperationLet
from heinzel.heads import web
from heinzel.modules.heinzel._job_models import DayAsk, HeinzelAsk
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._last_words import ASKED, ROOM, _asked, first_words, question_in
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import QUESTION_ASKED, MessageRequest, SessionMessage
from heinzel.modules.system.client._devices import Devices
from heinzel.testing import scaled

pytestmark = pytest.mark.integration
TOKEN = "last-words-session"


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("Three hotels fit.\n\nShall I ask the first one?", "Three hotels fit. Shall I ask the first one?"),
        ("## Today\n- **Dentist** at _nine_\n- [the bill](https://example.test/x)", "Today Dentist at nine the bill"),
        ("```python\nprint(1)\n```\nThat is the program.", "That is the program."),
        ("| Day | What |\n| --- | --- |\nNothing else.", "Day | What | Nothing else."),
        ("snake_case and 2 * 3 * 4 stay", "snake_case and 2 * 3 * 4 stay"),
        ("one\x00two\u202ethree", "one two three"),
        ("```\nnever closed", ""),
        ("", ""),
    ],
)
def test_a_message_becomes_one_plain_line(text, line):
    assert first_words(text) == line


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("Three hotels fit: A, B and C.\n\n**Shall I ask the first one?**", "Shall I ask the first one?"),
        ("Is it Monday? No, Tuesday. Which day suits you? Any is fine.", "Which day suits you?"),
        ("Tell me the day.", "Tell me the day."),
    ],
)
def test_a_question_is_shown_and_not_what_comes_before_it(text, question):
    assert question_in(text) == question


def test_every_kind_of_question_has_words_of_its_own():
    about = {name for name, field in HeinzelAsk.model_fields.items() if field.default is None}
    assert about - {"was", "look", "heard", "problem", "wanted_by", "servers"} == set(ASKED), (
        "a new kind of question says what it is about"
    )
    assert len(set(ASKED.values())) == len(ASKED)
    for kind in set(ASKED) - {"day"}:
        assert _asked(HeinzelAsk.model_construct(**{kind: kind})) == ASKED[kind]
    assert _asked(HeinzelAsk.model_construct(day=DayAsk(usd=5))) == ASKED["day"]
    assert _asked(HeinzelAsk.model_construct(day=DayAsk(go_on=True))) == "Its jobs used up the day. Go on?"


def test_a_long_message_ends_between_two_words():
    line = first_words("Donaudampfschiff " * 40)
    assert len(line) <= ROOM
    assert line.endswith("Donaudampfschiff…")
    assert len(first_words("x" * 5000)) == ROOM


@pytest.fixture
def kernel(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    return make_kernel(builtins=True, config=Config(files=(), data={"capabilities": {"ai_access": "dummy"}}))


@pytest.fixture
def phone(kernel, tmp_path):
    client = TestClient(
        web.build(kernel, port=8000, token=TOKEN, devices=Devices(tmp_path / "devices"), static=None),
        base_url="http://127.0.0.1:8000",
    )
    session = {"Authorization": f"Bearer {TOKEN}"}
    paired = client.post("/api/_web/device", headers=session, json={"name": "phone"}).json()
    device = {"Authorization": f"Bearer {paired['token']}"}
    issued = client.post("/api/_web/widget-credential", headers=device).json()
    widget = {"Authorization": "Bearer " + issued["token"], "X-Hz-Workspace-Id": issued["workspace_id"]}
    return client, device, widget


def _new(client, device, name="words-one"):
    created = client.post("/api/heinzel/new-chat", headers=device, json={"request_id": name})
    assert created.status_code == 200, created.text
    return created.json()["session_id"]


def test_the_widget_hears_what_a_heinzel_asks_only_when_it_asks_for_words(phone):
    client, device, widget = phone
    session_id = _new(client, device)
    path = "/api/_web/widget-snapshot?version=2"
    before = client.get(path, headers=widget)
    assert "says" not in before.json()["roster"][0], "an app of before gets what it knows"
    row = client.get(path + "&words=1", headers=widget).json()["roster"][0]
    assert row["id"] == session_id
    assert (row["says"], row["wants"], row["said_by"], row["said_at"]) == ("", "", "heinzel", None)
    assert "says" not in client.get("/api/_web/widget-snapshot?words=1", headers=widget).json()["roster"][0]


def test_only_the_person_reads_the_lines(phone):
    client, device, widget = phone
    session_id = _new(client, device)
    path, asked = "/api/heinzel/last-words", {"session_ids": [session_id]}
    lines = client.get(path, headers=device, params=asked)
    assert lines.status_code == 200, lines.text
    assert [line["session_id"] for line in lines.json()] == [session_id]
    assert client.get(path, headers=widget, params=asked).status_code == 401
    unknown = "hz-" + "0" * 26
    both = client.get(path, headers=device, params={"session_ids": [unknown, session_id]})
    assert [line["session_id"] for line in both.json()] == [unknown, session_id], "a damaged chat takes no other's away"


@pytest.mark.parametrize("head", ["mcp-stdio", "self-chat", "daemon"])
def test_no_agent_reads_the_lines(kernel, head):
    last_words = next(let for _, let in kernel.lets(OperationLet) if let.name == "last-words")
    with kernel.resolve(CurrentUser).local("cli"):
        assert kernel.invoke(last_words, session_ids=[]) == []
    with kernel.resolve(CurrentUser).local(head), pytest.raises(HeinzelError, match="Only you read"):
        kernel.invoke(last_words, session_ids=[])


def test_the_line_is_the_latest_message_and_a_report_stays_in_the_chat(phone, kernel):
    client, device, widget = phone

    def rows():
        answer = client.get("/api/_web/widget-snapshot?version=2&words=1", headers=widget)
        assert answer.status_code == 200, answer.text
        return {row["id"]: row for row in answer.json()["roster"]}

    pip, crud = _new(client, device), kernel.resolve(SessionCrud)
    with kernel.resolve(CurrentUser).local("cli"):
        crud.accept(pip, MessageRequest(request_id="asked", text="Which **flights** fit?"))
        clock = {"name": "Tick", "role": "Tells the time.", "title": "The time", "task": "Say what time it is."}
        JobTools(crud, pip, kernel).dispatch("heinzel_propose", {**clock, "every_minutes": 60, "tell": "every-time"})
    row = rows()[pip]
    assert (row["says"], row["said_by"], row["wants"]) == ("Which flights fit?", "you", "May a new Heinzel start?")
    assert abs(row["said_at"] - time.time()) < scaled(60)
    assert (row["wrote_at"], row["question"]) == (row["said_at"], False)

    [ask] = client.get("/api/heinzel/jobs", headers=device, params={"session_id": pip}).json()["asks"]
    yes = {"session_id": pip, "ask_id": ask["ask_id"], "digest": ask["digest"], "yes": True}
    tick = client.post("/api/heinzel/answer-ask", headers=device, json=yes).json()["created"]
    until = time.monotonic() + scaled(30)
    while not (row := rows()[tick])["says"]:
        assert time.monotonic() < until, row
        time.sleep(scaled(0.1))
    assert (row["says"], row["said_by"]) == ("A report is ready.", "heinzel")
    assert rows()[tick]["wrote_at"] is None, "a job that ran is nobody's message"
    assert rows()[pip]["wants"] == ""


def _reply(crud, session, turn, text, status="completed"):
    """Record what a Heinzel answered, as a finished turn does; one that ends with a question mark asks."""
    name = "reply-" + hashlib.sha256(turn.encode()).hexdigest()
    now = datetime.now(UTC)
    reply = SessionMessage(id=name, seq=1, turn_id=turn, role="assistant", text=text, at=now, status=status)
    with crud.repository.control_writer(session) as writer:
        body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
        data = {"message_id": reply.id, **body.model_dump(mode="json")}
        writer.append("message.replied", key=turn, turn=turn, data=data)
        if text.endswith("?"):
            writer.append(QUESTION_ASKED, key=f"question-{turn}", turn=turn, data={"message_id": reply.id})


def test_a_single_heinzels_card_also_hears_what_was_said_before(phone, kernel):
    client, device, widget = phone
    mika, crud = _new(client, device), kernel.resolve(SessionCrud)

    def said(number, text, answer, status="completed"):
        with kernel.resolve(CurrentUser).local("cli"):
            crud.accept(mika, MessageRequest(request_id=f"said-{number}", text=text))
            _reply(crud, mika, f"turn-{number}", answer, status)

    said(1, "Hello", "Good morning.")
    said(2, "Which train to Hamburg?", "Half an ans", "failed")
    said(3, "Again, please.", "**Three** fit. Shall I book the one at 9:12?")
    path = "/api/_web/widget-snapshot?version=2&words=1"
    [row] = client.get(path, headers=widget).json()["roster"]
    assert (row["says"], row["question"], row["said_by"]) == ("Shall I book the one at 9:12?", True, "heinzel")
    # Oldest first, three at most, and nothing of an answer that failed.
    assert row["talk"] == [
        {"by": "heinzel", "words": "Good morning."},
        {"by": "you", "words": "Which train to Hamburg?"},
        {"by": "you", "words": "Again, please."},
    ]
    _new(client, device, name="words-two")
    rows = client.get(path, headers=widget).json()["roster"]
    assert len(rows) == 2
    assert not [row for row in rows if "talk" in row], "no card shows the talk of one among several"
