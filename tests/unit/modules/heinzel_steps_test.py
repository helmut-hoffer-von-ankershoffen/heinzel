"""An answer is a row of pieces, words and the steps behind them, in every window and after a reload (ADR 0252).

The AI does what the test says. Every key in here is made up.
"""

import os
import threading
import time
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

from heinzel import CurrentUser
from heinzel.kernel import exposed
from heinzel.modules.heinzel._chat_rules import SPEAK
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_reader import for_its_reader, for_who_waited
from heinzel.modules.heinzel._said_language import _STEPS, step_title
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._step_kinds import KINDS, SAID, kind_of
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_did import did_so_far
from heinzel.modules.heinzel._turn_progress import _UNKNOWN, _WORDS, Titles
from heinzel.modules.heinzel._turn_said import MOST_LETTERS, words_beside
from heinzel.spec._chat_tool_contracts import HEAD
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_places_test import LIBRARY, Reader, library
from tests.unit.modules.heinzel_job_places_test import look as at_the_library
from tests.unit.modules.long_turn_test import LOOK, desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import run  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

KEY = "sk-ant-api03-Zz9Yy8Xx7Ww6Vv5Uu4Tt3"


def looks(*pages: int, says: str = "") -> ModelResponse:
    """The AI looks at pages of the desk, all at once, and may say something before that."""
    words = [TextPart(says)] if says else []
    return ModelResponse(parts=[*words, *(ToolCallPart(LOOK, {"page": page}) for page in pages)])


def in_turn(*answers: ModelResponse):
    """An AI that gives these answers one after the other, and then its last words."""
    left = list(answers)
    return lambda _messages, info: left.pop(0) if left else say(info, "All looked at.")


def answers_of(desk):  # noqa: F811
    """The answers of the chat as the page gets them."""
    return [each for each in desk.crud.snapshot(desk.session).messages if each.role == "assistant"]


def pieces(did) -> list[tuple[str, dict[str, int]]]:
    return [(piece.said, {each.kind: each.count for each in piece.steps}) for piece in did.pieces]


def person_says(text: str) -> None:
    own = Path(os.environ["HZ_CONFIG_HOME"]) / "config.toml"
    own.parent.mkdir(parents=True, exist_ok=True)
    own.write_text(f"[hz]\n{text}\n")


class Journal:
    """Writes what one answer did, as a turn writes it."""

    def __init__(self, desk, request: str = "one", text: str = "Look the hotels up") -> None:  # noqa: F811
        self.desk, self.turn, self.calls, self.said = desk, interactive_turn_id(request), 0, 0
        desk.crud.accept(desk.session, MessageRequest(request_id=request, text=text))
        self.note("interactive.started", key=self.turn, message_id=request)

    def note(self, kind: str, *, key: str | None = None, body=None, **data) -> None:
        with self.desk.crud.repository.control_writer(self.desk.session) as writer:
            if body is not None:
                data |= immutable_body(writer, "made", body, control=True).model_dump(mode="json")
            writer.append(kind, key=key, turn=self.turn, data=data)

    def step(self, tool: str, status: str = "completed", **data) -> int:
        """One call from its beginning to its end; its number in the turn."""
        self.calls += 1
        self.note("interactive.tool", key=f"{self.turn}-{self.calls}-requested", tool=tool, status="requested")
        if status != "requested":
            self.ends(self.calls, tool, status, **data)
        return self.calls

    def ends(self, call: int, tool: str, status: str = "completed", **data) -> None:
        self.note("interactive.tool", key=f"{self.turn}-{call}-{status}", tool=tool, status=status, **data)

    def says(self, text: str) -> None:
        self.said += 1
        self.note(SAID, key=f"{self.turn}-said-{self.said}", body=text)

    def so_far(self):
        return did_so_far(self.desk.crud, self.desk.session, self.turn, Titles(None))


# Words and steps, from a real turn ------------------------------------------------------------------------------------


def test_words_and_steps_stand_in_the_order_in_which_they_came(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, 2, says="I look at the first two pages."), looks(3), looks(4, says="One is left."))
    answer = desk.ask("one", "Look at the desk")
    assert answer.text == "All looked at."
    [shown] = answers_of(desk)
    assert pieces(shown.did) == [("I look at the first two pages.", {"tool": 3}), ("One is left.", {"tool": 1})]
    first, second = shown.did.pieces
    assert first.first < first.last < second.first == second.last
    assert (shown.did.language, shown.did.now, first.failed, first.running) == ("English", None, 0, 0)
    assert "One is left." not in answer.model_dump_json(), "the stored answer is what it was"
    assert for_who_waited(desk.crud, desk.session, answer).did == shown.did, "the window that waited gets the same"


def test_words_are_there_before_the_step_behind_them_begins(desk, monkeypatch):  # noqa: F811
    seen = []
    from heinzel.services.session import _chat_policy

    def during(_self, _arguments):
        seen.append(did_so_far(desk.crud, desk.session, interactive_turn_id("one"), Titles(None)))
        return "a page"

    monkeypatch.setattr(_chat_policy.ChatTool, "call", during)
    desk.respond = in_turn(looks(1, says="First the desk."))
    desk.ask("one")
    [then] = seen
    assert pieces(then) == [("First the desk.", {"tool": 1})]
    assert (then.pieces[0].running, then.now.kind) == (1, "tool")


def test_a_key_in_the_words_is_kept_nowhere(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, says=f"I sign in with token={KEY} now, and then I look at the page."))
    desk.ask("one")
    [said] = desk.events(SAID)
    assert KEY not in said.model_dump_json()
    folder = desk.chat._tools_kernel.settings.state_dir
    kept = [each for each in folder.rglob(f"*{said.data['body_id']}*") if each.is_file()]
    assert kept
    assert not any(KEY in each.read_text(encoding="utf-8") for each in kept)
    [shown] = answers_of(desk)
    assert KEY not in shown.model_dump_json()
    assert shown.did.pieces[0].said.startswith("I sign in with token=[hidden]")


@pytest.mark.parametrize("text", ['{"page": 1}', '[{"page": 1}]', '```json\n{"page": 1}\n```', "Done", " \n "])
def test_what_is_no_sentence_is_not_kept(desk, text):  # noqa: F811
    desk.respond = in_turn(looks(1, says=text))
    desk.ask("one")
    assert desk.events(SAID) == []


def test_words_that_only_go_with_the_answer_are_none_on_the_way():
    answer = ModelResponse(parts=[TextPart("Here it is, all of it."), ToolCallPart("final_result", {})])
    assert words_beside(answer, frozenset({"final_result"})) == ""
    assert words_beside(answer, frozenset()) == "Here it is, all of it."


def test_a_very_long_text_is_cut(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, says="word " * 5000))
    desk.ask("one")
    [shown] = answers_of(desk)
    assert len(shown.did.pieces[0].said) <= MOST_LETTERS


def test_the_answer_comes_also_when_its_words_cannot_be_written(desk, monkeypatch):  # noqa: F811
    def full(*_what, **_more):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("heinzel.modules.heinzel._turn_said.immutable_body", full)
    desk.respond = in_turn(looks(1, says="First the desk."))
    assert desk.ask("one").text == "All looked at."


def test_switched_off_there_are_no_words_and_no_groups_but_the_step_it_is_at(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, says="First the desk."))
    desk.ask("one")
    assert SPEAK in desk.asked[0].instructions
    person_says("heinzel_steps = false")
    [shown] = answers_of(desk)
    assert shown.did is None
    desk.respond = in_turn(looks(1, says="First the desk."))
    before = len(desk.asked)
    desk.ask("two")
    assert SPEAK not in desk.asked[before].instructions
    assert len(desk.events(SAID)) == 1, "only of the answer from before"
    journal = Journal(desk, "three")
    journal.says("Not to be seen.")
    journal.step("web:search", "requested")
    did = journal.so_far()
    assert (did.pieces, did.now.kind) == ([], "search")


class Speaks(Reader):
    """A Heinzel with a job that says something beside each of its steps."""

    def model(self, messages, info):
        said = super().model(messages, info)
        last = said.parts[0].tool_name == info.output_tools[0].name
        return said if last else ModelResponse(parts=[TextPart("First the books."), *said.parts])


@pytest.mark.usefixtures("without_commands")
def test_of_the_run_of_a_job_no_words_are_kept(make_kernel):
    """Its report is all it says; what it did stands there without words."""
    kernel = make_kernel(builtins=True, library=library([]))
    with kernel.resolve(CurrentUser).local("cli"):
        pip = Speaks(kernel)
        pip.steps = [at_the_library("library_due", most=2)]
        assert pip.look(MayTools(place=LIBRARY)).outcome == "done"
        events = pip.crud.repository.control_read(pip.session).events
    assert any(event.kind == "interactive.tool" for event in events), "the AI spoke beside a step that it took"
    assert [event for event in events if event.kind == SAID] == []


def test_no_agent_gets_them(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, says="First the desk."))
    desk.ask("one")
    assert answers_of(desk)[0].did is not None
    with desk.current.local("mcp-stdio"):
        events = desk.crud.repository.control_read(desk.session).events
        page = [event for event in events if event.kind == "message.replied"]
        assert [each.did for each in for_its_reader(desk.crud, desk.session, events, page)] == [None]
        assert for_who_waited(desk.crud, desk.session, answers_of(desk)[0].model_copy(update={"did": None})).did is None


# Steps by kind, from the journal --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("run", "command"),
        ("web:search", "search"),
        ("hz:web-search", "search"),
        ("web:fetch", "page"),
        ("web:read", "page"),
        ("file:read", "file-read"),
        ("file:make", "file-written"),
        ("picture:change", "file-written"),
        ("hz:helper", "helper"),
        ("access:ask", "question"),
        ("heinzel:propose", "question"),
        ("skill:propose-draft", "question"),
        ("note:read", "tool"),
        ("hz:org-agenda", "tool"),
        ("mcp:papers-find", "tool"),
        ("no name at all", "tool"),
    ],
)
def test_each_step_has_its_kind(name, kind):
    assert kind_of(name) == kind
    assert kind_of(name, asks=True) == "question"
    assert kind in KINDS


def test_a_group_counts_by_kind_and_says_what_failed_and_what_still_runs(desk):  # noqa: F811
    journal = Journal(desk)
    journal.step("order:again")  # hz's own word to the AI, and no step
    journal.step("web:fetch", about="hotel.example")
    journal.step("web:search")
    journal.step("web:fetch", "failed")
    journal.step("run", wrong=1)
    journal.says("Two are near the station.")
    journal.step("hz:org-agenda", proposed=True)
    call = journal.step("run", "requested")
    did = journal.so_far()
    assert [(each.kind, each.count) for each in did.pieces[0].steps] == [("command", 1), ("search", 1), ("page", 2)]
    assert (did.pieces[0].failed, did.pieces[0].running) == (2, 0)
    assert pieces(did)[1] == ("Two are near the station.", {"command": 1, "question": 1})
    assert (did.pieces[1].failed, did.pieces[1].running) == (0, 1)
    assert (did.now.kind, did.now.title) == ("command", "Run commands on this Mac")
    journal.ends(call, "run")
    assert journal.so_far().now is None, "between two steps it is at none, not at the last one"


def test_a_step_that_had_to_ask_first_is_a_question_and_no_failure(desk):  # noqa: F811
    journal = Journal(desk)
    call = journal.step("web:search", "requested")
    journal.note("search.asked", key="search-1", body={"words": "hotel", "goes_to": "Example"})
    journal.ends(call, "web:search", "denied")
    [piece] = journal.so_far().pieces
    assert ([each.kind for each in piece.steps], piece.failed) == (["question"], 0)
    [shown] = Calls(desk.crud, desk.session, Titles(None)).of_answer(journal.turn).answers[0].calls
    assert shown.status == "proposed"


def test_several_commands_of_one_call_count_each_and_the_line_names_the_site(desk):  # noqa: F811
    journal = Journal(desk)
    key = f"{journal.turn}-1"
    journal.note("interactive.tool", key=f"{key}-requested", tool="run", status="requested", commands=3)
    journal.ends(1, "run")
    where = {"tool": "web:fetch", "status": "requested", "about": "hotel.example"}
    journal.note("interactive.tool", key=f"{journal.turn}-2-requested", **where)
    did = journal.so_far()
    assert pieces(did) == [("", {"command": 3, "page": 1})]
    assert did.now.where == "hotel.example"


def test_a_step_that_hz_was_cut_off_in_does_not_run_for_ever(desk):  # noqa: F811
    journal = Journal(desk)
    journal.step("web:fetch", "requested")
    assert journal.so_far().pieces[0].running == 1
    journal.note("interactive.went-on", key=f"{journal.turn}-1", time=1)
    did = journal.so_far()
    assert (did.pieces[0].running, did.pieces[0].failed, did.now) == (0, 0, None)


def test_it_goes_on_in_the_words_of_the_person(desk):  # noqa: F811
    first = Journal(desk, "one", "Such mir bitte ein Hotel für morgen und sag, was es kostet")
    first.step("web:search", "requested")
    did = first.so_far()
    assert (did.language, did.now.title) == ("German", "Im Web suchen")
    short = Journal(desk, "two", "6:15")
    short.step("web:search")
    assert short.so_far().language == "German", "what tells no language leaves it as it was"
    later = Journal(desk, "three", "Please tell me what it is in the end, and when")
    later.step("web:search")
    assert later.so_far().language == "English"
    assert first.so_far().language == "German", "an earlier answer keeps its own"
    [call] = Calls(desk.crud, desk.session, Titles(None)).of_answer(first.turn).answers[0].calls
    assert call.title == "Im Web suchen"


def test_every_title_of_hz_has_a_german_twin():
    assert [title for title in {*_WORDS.values(), _UNKNOWN} if title not in _STEPS] == []
    assert step_title("German", "Look at one page on the desk") == "Look at one page on the desk", "a plugin's own"
    assert step_title("", "Search the web") == "Search the web"


def test_every_everyday_operation_of_hz_has_a_german_title(make_kernel):
    """Without a desk or a plugin: what is there is hz's own. A new title in English needs one in `_OPERATIONS`."""
    own = exposed(make_kernel(builtins=True), HEAD)
    titles = {each.name: each.operation.summary.rstrip(". ") for each in own if each.operation.audience == "everyday"}
    assert {"system_doctor", "system_update", "team_show", "heinzel_sessions", "ui_browser_click"} <= set(titles)
    assert [name for name, title in titles.items() if step_title("German", title) == title] == []


def test_a_long_answer_with_hundreds_of_steps_stays_quick(desk):  # noqa: F811
    journal = Journal(desk)
    with desk.crud.repository.control_writer(desk.session) as writer:
        for number in range(300):
            for status in ("requested", "completed"):
                data = {"tool": "web:fetch", "status": status}
                writer.append("interactive.tool", key=f"{journal.turn}-{number}-{status}", turn=journal.turn, data=data)
    for number in range(20):
        journal.says(f"This is sentence {number}.")
    began = time.process_time()
    did = journal.so_far()
    calls = Calls(desk.crud, desk.session, Titles(None)).of_answer(journal.turn).answers[0].calls
    assert time.process_time() - began < scaled(1)
    assert (did.pieces[0].steps[0].count, len(did.pieces), len(calls)) == (300, 21, 300)


def test_a_reload_in_the_middle_finds_the_same(desk, run):  # noqa: F811
    reached, go = threading.Event(), threading.Event()

    def respond(_messages, info):
        if len(desk.asked) == 1:
            return looks(1, says="First the desk.")
        reached.set()
        go.wait(scaled(10))
        return say(info, "Done with it.")

    desk.respond = respond
    reply = run("long")
    assert reached.wait(scaled(10))
    did = did_so_far(desk.crud, desk.session, interactive_turn_id("long"), Titles(None))
    assert pieces(did) == [("First the desk.", {"tool": 1})]
    go.set()
    reply.result(scaled(10))
    assert answers_of(desk)[0].did.pieces == did.pieces
