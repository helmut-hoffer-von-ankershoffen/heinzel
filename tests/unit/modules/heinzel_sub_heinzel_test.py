"""What a sub-Heinzel knows of the Heinzel that sent it, and of the person (plan step 89, ADR 0228)."""

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel import _helper_profile, _local_model, _search_ways, _user_chat
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._older_in_memory import profile_of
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
        monkeypatch.setattr(_helper_profile, "facts_of", lambda *_a: FACT)
        monkeypatch.setattr(_user_chat, "_person_watches", lambda: True)  # asked in the app
        # The strictest rule of the card: whatever words go out after private data wait for a press.
        monkeypatch.setattr(_search_ways, "tells_now", lambda *_a: True)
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


@pytest.mark.parametrize(
    ("role", "language"),
    [("Schreibt jeden Morgen den Brief für dich.", "German"), ("Writes the brief for you every day.", "English")],
)
def test_it_is_told_its_heinzels_name_role_jobs_and_language(desk, monkeypatch, role, language):
    journal = JobJournal(desk.crud)
    journal.set_role(desk.session, role)
    when = JobWhen(every_minutes=60)
    job = HeinzelJob(job_id="job-larch", title="Larch report", task="Count the larches.", when=when)
    journal.save(desk.session, job, Author(birth=True))
    name = profile_of(desk.crud, desk.session).name
    sent = Sent(desk, monkeypatch, asks=False)
    desk.ask("one", "Larch?")
    assert f"You are a sub-Heinzel of {name}, made for this one task." in sent.first
    for told in (f'"your_name": "{name}"', role, "Larch report", "every hour"):
        assert told in sent.first
    assert f"Answer in {language}, your person's language" in sent.first


def test_after_it_looked_the_person_up_its_search_waits_on_a_card(desk, monkeypatch):
    sent = Sent(desk, monkeypatch, asks=True)
    desk.ask("one")
    assert sent.heard[0] == FACT
    assert sent.heard[1].startswith("Not searched:"), sent.heard
    assert sent.went == []


def _mac(monkeypatch, *, problem: str = "") -> list[tuple[str, str]]:
    """A stand-in for the small model on this Mac; no model is there and none is fetched."""
    asked: list[tuple[str, str]] = []

    def ask(_kernel, task, context, _shape, **_how):
        asked.append((task, context))
        return _local_model.Local(problem=problem) if problem else _local_model.Local(text="Three bills.", by="open")

    monkeypatch.setattr(_local_model, "ask", ask)
    monkeypatch.setattr(_local_model, "offered", lambda _kernel: "headings and short summaries.")
    return asked


def _hand_down(desk, model: str = "this-mac") -> tuple[list[str], list[str]]:
    """Have one task handed to `this-mac`; what the Heinzel heard, and how its tool described itself."""
    heard, about = list[str](), list[str]()

    def respond(messages, info):
        if bench.helps(info):
            return say(info, "the big one did it")
        about.extend(tool.description or "" for tool in info.function_tools if tool.name == bench.HELPER)
        if not bench.answered(messages):
            return bench.ask_helpers("sum these up", model=model, context="three letters")
        heard[:] = bench.results(messages)
        return say(info, "done")

    desk.respond = respond
    desk.ask("one")
    return heard, about


@pytest.mark.parametrize("model", ["this-mac", " this-mac "], ids=["as-named", "with-spaces"])
def test_small_work_goes_to_the_model_of_this_mac_and_the_answer_says_whose_it_is(desk, monkeypatch, model):
    asked = _mac(monkeypatch)
    heard, about = _hand_down(desk, model)
    assert asked == [("sum these up", "three letters")]
    assert "Answered by the small model on this Mac" in heard[0]
    assert heard[0].endswith("Three bills.")
    assert 'model` "this-mac"' in about[0]
    assert "headings and short summaries. Its answer" in about[0]


def test_what_the_small_model_cannot_do_the_heinzels_own_ai_does(desk, monkeypatch):
    _mac(monkeypatch, problem="too-long")
    heard, _ = _hand_down(desk)
    assert "the big one did it" in heard[0]
    assert "Answered by the small model" not in heard[0]
    assert "The small model on this Mac could not do this, so the task went to your own AI" in heard[0]
