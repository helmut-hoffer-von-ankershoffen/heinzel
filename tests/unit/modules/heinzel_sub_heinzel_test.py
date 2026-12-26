"""What a sub-Heinzel knows of the Heinzel that sent it, and of the person (plan step 89, ADR 0228)."""

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel import _helper_profile, _search_ways
from heinzel.modules.heinzel._web_tools import SEARCH
from tests.unit.modules import heinzel_helper_test as bench
from tests.unit.modules.long_turn_test import say

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
desk, size = bench.desk, bench.size
FACT = "Ada does not eat fennel."
CHANGES = ("role_change", "job_change", "message_send", "think_change", "wake_me", "heinzel_change", "tag_join")


class Sent:
    """One sub-Heinzel, which looks up the person first if told to, then searches."""

    def __init__(self, desk, monkeypatch, *, asks: bool) -> None:
        self.asks, self.first, self.heard, self.offered = asks, "", list[str](), set[str]()
        self.went = list[str]()
        went = self.went

        class Web:
            goes_to = "Made-up Search"
            standing = type("S", (), {"key": "ok"})()

            def search(self, words, wish):
                went.append(words)
                return []

        monkeypatch.setattr(_search_ways, "service_search", lambda *_a: Web())
        monkeypatch.setattr(_search_ways, "own_search", lambda *_a: None)
        monkeypatch.setattr(_helper_profile, "facts_of", lambda _caller: FACT)
        desk.respond = self.respond
        self.desk = desk

    def respond(self, messages, info):
        if not bench.helps(info):
            return say(info, "done") if bench.answered(messages) else bench.ask_helpers("suggest a dinner")
        self.offered |= {tool.name for tool in info.function_tools}
        said = bench.results(messages)
        if not said:
            self.first = f"{info.instructions} {messages}"
            if self.asks:
                return ModelResponse(parts=[ToolCallPart(_helper_profile.FACTS, {})])
            return ModelResponse(parts=[ToolCallPart(SEARCH, {"words": "dinner"})])
        self.heard[:] = said
        if self.asks and len(said) == 1:
            return ModelResponse(parts=[ToolCallPart(SEARCH, {"words": "dinner without fennel"})])
        return say(info, "soup")


def test_it_knows_whose_it_is_and_that_it_ends_and_no_fact_of_the_person(desk, monkeypatch):
    sent = Sent(desk, monkeypatch, asks=False)
    desk.ask("one")
    assert "You are a sub-Heinzel of" in sent.first
    assert "you have no tomorrow" in sent.first
    assert "call known_about_person" in sent.first
    assert FACT not in sent.first
    assert sent.went == ["dinner"], "with the profile alone it searches without a card"
    assert not [name for name in sent.offered if name.endswith(CHANGES)], sent.offered


def test_after_it_looked_the_person_up_its_search_waits_on_a_card(desk, monkeypatch):
    sent = Sent(desk, monkeypatch, asks=True)
    desk.ask("one")
    assert sent.heard[0] == FACT
    assert sent.heard[1].startswith("Not searched:"), sent.heard
    assert sent.went == []
