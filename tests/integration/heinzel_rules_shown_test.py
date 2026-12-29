"""Before the first answer a person reads what the AI is then told of who it is and what it does (ADR 0242)."""

import pytest

from heinzel import Config
from heinzel.modules.heinzel._crew_schemas import CREW_SAYS
from heinzel.modules.heinzel._turn_talk import HOW
from heinzel.modules.heinzel._who_made_it import CREATOR, CREATOR_HERE
from tests.integration.chat_test import AUTH, web_client

pytestmark = pytest.mark.integration


def behind_the_tools(rules: str) -> str:
    """Without the words about tools around it: only a turn knows its Connectors and what goes through `use_tool`."""
    return rules[rules.index(HOW) : rules.index(CREW_SAYS) + len(CREW_SAYS)]


@pytest.mark.parametrize("name", [CREATOR, "Ada Lovelace"])
def test_what_is_read_before_the_first_answer_is_what_the_ai_is_then_told(make_kernel, tmp_path, monkeypatch, name):
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", "dummy")
    monkeypatch.setenv("HZ_ORG__NAME", name)
    client = web_client(make_kernel(builtins=True, config=Config.load(tmp_path)), tmp_path)

    def press(what: str, **body: object) -> dict:
        done = client.post(f"/api/heinzel/{what}", headers=AUTH, json=body)
        assert done.status_code == 200, done.text
        return done.json()

    heinzel = press("new-chat", request_id="new")["session_id"]

    def rules() -> tuple[str, str]:
        read = client.get("/api/heinzel/context-text", headers=AUTH, params={"session_id": heinzel, "ref": "rules"})
        assert read.status_code == 200, read.text
        return read.json()["kept"], read.json()["text"]

    press("chat", session_id=heinzel, request_id="one", message="Good morning, how are you?")
    kept, before = rules()
    assert kept == "today"
    press("answer-chat", session_id=heinzel, request_id="one")
    kept, given = rules()
    assert kept == "exact"
    assert CREW_SAYS in before
    assert behind_the_tools(before) == behind_the_tools(given)
    assert (CREATOR_HERE["English"] in given) == (name == CREATOR)
