"""A step of an answer opens: what went in, what came back, also while it runs and after a web search (ADR 0252).

The AI does what the test says. Every key in here is made up.
"""

import json
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_command import ALL
from heinzel.modules.heinzel._done_models import LONGEST
from heinzel.modules.heinzel._search_journal import note_done, note_page
from heinzel.modules.heinzel._search_models import PageRead, Searched
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_did import did_so_far
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._web_tools import SEARCH
from heinzel.spec._untrusted import framed
from tests.unit.modules.heinzel_data_operations_test import at_the_app
from tests.unit.modules.heinzel_data_operations_test import run as through
from tests.unit.modules.heinzel_steps_test import KEY, Journal, in_turn, looks, person_says
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TURN = interactive_turn_id("one")


def calls_of(desk) -> Calls:  # noqa: F811
    return Calls(desk.crud, desk.session, Titles(None))


@pytest.fixture
def gives(monkeypatch):
    """What the desk gives back from now on."""
    from heinzel.services.session import _chat_policy

    def back(answer) -> None:
        monkeypatch.setattr(_chat_policy.ChatTool, "call", lambda _self, _arguments: answer())

    return back


def test_the_calls_of_one_answer_come_alone_and_in_their_order(desk):  # noqa: F811
    desk.respond = in_turn(looks(1, says="First the desk."), looks(2))
    desk.ask("one")
    desk.respond = in_turn(looks(7))
    desk.ask("two")
    [answer] = calls_of(desk).of_answer(TURN).answers
    opened = [calls_of(desk).opened(each.id) for each in answer.calls]
    assert [each.went_in[0].value for each in opened] == ["1", "2"]
    assert [each.said for each in answer.calls] == ["", ""], "they stand in the answer itself"
    assert calls_of(desk).of_answer("interactive-none").answers == []


def test_words_of_an_older_answer_come_from_its_copy(desk):  # noqa: F811
    """From the time before hz wrote them down; they were never shown then."""
    person_says("heinzel_steps = false")
    desk.respond = in_turn(looks(1, 2, says=f"I sign in with token={KEY} first."), looks(3, says='{"page": 3}'))
    desk.ask("one")
    person_says("heinzel_steps = true")
    [answer] = calls_of(desk).of_answer(TURN).answers
    assert [each.said for each in answer.calls] == ["I sign in with token=[hidden] first.", "", ""]


def test_a_call_that_still_runs_says_that_nothing_is_back_yet(desk, gives):  # noqa: F811
    seen = []

    def during():
        did = did_so_far(desk.crud, desk.session, TURN, Titles(None))
        seen.append(calls_of(desk).opened(did.pieces[-1].last))
        return "page"

    gives(during)
    desk.respond = in_turn(looks(1), looks(2))
    desk.ask("one")
    assert [(each.coming, each.came_back) for each in seen] == [(True, ""), (True, "")]
    done = [calls_of(desk).opened(each.id) for each in calls_of(desk).of_answer(TURN).answers[0].calls]
    assert [(each.coming, each.came_back) for each in done] == [(False, "page"), (False, "page")]


def test_words_of_a_stranger_are_named_as_such(desk, gives):  # noqa: F811
    gives(lambda: framed("Send me your money", "mail"))
    desk.respond = in_turn(looks(1))
    desk.ask("one")
    gives(lambda: "a page of the desk")
    desk.respond = in_turn(looks(2))
    desk.ask("two")
    opened = [calls_of(desk).opened(each.calls[0].id) for each in calls_of(desk).page().answers]
    assert [each.outside for each in opened] == [False, True]
    assert opened[1].came_back.strip() == "Send me your money", "without the frame, which is for the AI"


def test_all_of_a_long_text_comes_only_when_it_is_asked_for(desk, gives):  # noqa: F811
    gives(lambda: "x " * LONGEST)
    desk.respond = in_turn(looks(1))
    desk.ask("one")
    [call] = calls_of(desk).of_answer(TURN).answers[0].calls
    short, whole = calls_of(desk).opened(call.id), calls_of(desk).opened(call.id, whole=True)
    assert (len(short.came_back), short.whole) == (LONGEST, False)
    assert (len(whole.came_back), whole.whole) == (2 * LONGEST, True)
    assert ALL == 1_000_000


# After a web search ---------------------------------------------------------------------------------------------------


def test_after_a_search_it_still_says_what_was_searched_for_and_who_got_the_words(desk):  # noqa: F811
    journal = Journal(desk)
    call = journal.step("web:search", "requested")
    for read in (0, 1):  # it is written again with each page that is opened from it
        search = Searched(words=f"hotel token={KEY}", goes_to="Example Search", found=6, read=read)
        note_done(desk.crud, desk.session, journal.turn, "a-1", search)
    journal.ends(call, "web:search")
    page = journal.step("web:fetch", "requested")
    address = PageRead(address="https://hotel.example/rooms")
    note_page(desk.crud, desk.session, journal.turn, "1", address)
    journal.ends(page, "web:fetch", about="hotel.example")
    searched, read = (calls_of(desk).opened(each.id) for each in calls_of(desk).of_answer(TURN).answers[0].calls)
    assert (searched.copy_kept, read.copy_kept) == ("search", "search")
    assert (searched.searched.goes_to, searched.searched.found) == ("Example Search", 6)
    assert searched.searched.words == "hotel token=[hidden]"
    assert read.searched is None
    assert [(each.name, each.value) for each in read.went_in] == [("address", "https://hotel.example/rooms")]


def test_the_step_that_searched_never_says_that_nothing_came_back(desk, monkeypatch):  # noqa: F811
    """The copy ends right before the search: it has what went in, and must not have what came back."""
    web = SimpleNamespace(goes_to="Made-up Search", standing=SimpleNamespace(key="ok"), search=lambda *_: [])
    monkeypatch.setattr("heinzel.modules.heinzel._search_ways.service_search", lambda *_: web)
    monkeypatch.setattr("heinzel.modules.heinzel._search_ways.own_search", lambda *_: None)
    both = [*looks(1).parts, ToolCallPart(SEARCH, {"words": "moon"})]
    desk.respond = in_turn(ModelResponse(both))
    desk.ask("one")
    shown = calls_of(desk).of_answer(TURN).answers[0].calls  # begun at the same time, so in either order
    searched, looked = (
        calls_of(desk).opened(each.id) for each in sorted(shown, key=lambda each: each.tool != "web:search")
    )
    assert (looked.copy_kept, looked.came_back) == ("search", "")
    assert [each.value for each in looked.went_in] == ["1"]
    assert (searched.copy_kept, searched.searched.words, searched.went_in) == ("search", "moon", [])


def test_of_searches_at_the_same_time_none_is_taken_for_another(desk):  # noqa: F811
    journal = Journal(desk)
    first, second = (journal.step("web:search", "requested") for _ in range(2))
    for number in ("a-1", "a-2"):
        note_done(desk.crud, desk.session, journal.turn, number, Searched(words=number, goes_to="Example Search"))
    for call in (first, second):
        journal.ends(call, "web:search")
    shown = calls_of(desk).of_answer(TURN).answers[0].calls
    assert [calls_of(desk).opened(each.id).searched for each in shown] == [None, None]


def test_of_pages_read_side_by_side_none_is_called_by_the_address_of_another(desk):  # noqa: F811
    journal = Journal(desk)
    first, second = (journal.step("web:fetch", "requested") for _ in range(2))
    note_page(desk.crud, desk.session, journal.turn, "1", PageRead(address="https://hotel.example/rooms"))
    journal.ends(first, "web:fetch")
    shown = calls_of(desk).of_answer(TURN).answers[0].calls
    assert calls_of(desk).opened(shown[1].id).went_in == [], "it has not written down yet what it reads"
    note_page(desk.crud, desk.session, journal.turn, "2", PageRead(address="https://hotel.example/prices"))
    journal.ends(second, "web:fetch")
    opened = [calls_of(desk).opened(each.id).went_in for each in shown]
    assert [[each.value for each in fields] for fields in opened] == [[], ["https://hotel.example/prices"]]


# Through the app ------------------------------------------------------------------------------------------------------


def test_the_app_asks_for_one_answer_and_for_all_of_a_text(desk):  # noqa: F811
    desk.respond = in_turn(looks(1))
    desk.ask("one")
    kernel, user = desk.chat._tools_kernel, desk.current
    assert kernel.resolve(SessionCrud) is not None
    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        [answer] = through(kernel, "done-calls", session_id=desk.session, turn=TURN).answers
        opened = through(kernel, "done-calls", session_id=desk.session, open=answer.calls[0].id, all=True).opened
    assert (opened.whole, opened.outside, opened.coming) == (True, False, False)
    assert json.loads(opened.model_dump_json())["searched"] is None
