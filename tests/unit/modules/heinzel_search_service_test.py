"""The person's own search service: its key, its bill, its month, and that nothing it found is kept (ADR 0226)."""

import asyncio
import json
import logging
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import get_args, get_type_hints

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import HeinzelError, SearchService, WebResult, WebSearchError
from heinzel.modules.heinzel import _search, _search_service, _search_try, _search_ways
from heinzel.modules.heinzel._key_bills import billed
from heinzel.modules.heinzel._key_limit import first_of_month
from heinzel.modules.heinzel._key_total import KeyTotal
from heinzel.modules.heinzel._search_count import SearchCount
from heinzel.modules.heinzel._search_journal import JournalNotes, searches
from heinzel.modules.heinzel._search_models import HeinzelSearches, Searched, TurnSearches
from heinzel.modules.heinzel._search_render import render_searches
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.ai._sign_in import keep_key
from heinzel.spec._web_search import SearchFault, WebSearchSource
from tests.unit.cross_version_imports_test import Published, source_tree, swap_problems  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.heinzel_search_test import SITE, Web

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

WORDS = "trains to Bremen tonight"
KEY = "BSA-made-up-key-0123456789"
SECRET = "zzz-only-in-the-results"


class Service:
    """A made-up search service."""

    def __init__(self) -> None:
        self.key, self.fails, self.asked, self.left = KEY, None, [], None
        self.results = [
            WebResult(
                title=f"Trains {SECRET}",
                address=f"{SITE}/{SECRET}",
                text=f"In short {SECRET}",
                passages=[f"The last train goes at 22:14 {SECRET}"],
                age="2 days ago",
            ),
            WebResult(title="Another", address=f"{SITE}/named-by-the-answer"),
        ]

    def service(self):
        kept = "kept" if self.key else "missing"
        return SearchService(name="Brave Search", key=kept, key_page="https://keys.fixture.net", usd_each=0.005)

    def search(self, words, count, country, language, since):
        self.asked.append((words, count, country, language, since))
        if self.fails is not None:
            raise self.fails
        return self.results

    def keep_key(self, key):
        self.key = key

    def forget_key(self):
        self.key = ""


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A Heinzel with a search service and an AI that can search too."""
    made = House(tmp_path)
    made.web, made.service, made.root, made.most = Web(), Service(), tmp_path, 1000
    made.source = WebSearchSource("brave-search", "heinzel-brave", "0.1.0", made.service)
    # The try takes these two on its first use and keeps them: patched there first, it gets its own ones back.
    monkeypatch.setattr(_search_try, "bound", lambda _kernel: made.source)
    monkeypatch.setattr(_search_try, "month_max", lambda: made.most)
    monkeypatch.setattr(_search_ways, "plugin_search", lambda *_: made.web)
    monkeypatch.setattr(_search_ways, "bound", lambda _kernel: made.source)
    monkeypatch.setattr(_search_ways, "month_max", lambda: made.most)
    monkeypatch.setattr(_search, "TurnSearch", partial(_search.TurnSearch, see=made.web.see))
    with made.user.local("cli"):
        asyncio.run(made.chat.answer(made.session, "hello"))
        yield made


def asks(house, *steps, request="asked", text="When does the train go?") -> str:
    house.crud.accept(house.session, MessageRequest(request_id=request, text=text))
    house.steps = [("web_search", {"words": WORDS})] if not steps else list(steps)
    asyncio.run(house.chat.answer(house.session, request))
    return interactive_turn_id(request)


def bill(house) -> float:
    return billed(house.crud.repository.control_read(house.session).events, since=first_of_month())


def used(house) -> int:
    return SearchCount(house.crud.repository).used(first_of_month(), "brave-search")


def test_the_service_searches_and_the_person_sees_that_it_did(house):
    turn = asks(house, ("web_search", {"words": WORDS, "country": "de", "language": "DE", "since": "2026-12-01"}))
    assert house.service.asked == [(WORDS, 10, "DE", "de", "2026-12-01")]
    assert house.web.asked == []
    assert "The last train goes at 22:14" in house.heard
    [done] = searches(house.crud, house.session)[turn]
    assert (done.words, done.goes_to, done.found, done.why, done.instead) == (WORDS, "Brave Search", 2, "", "")


def test_nothing_it_found_is_on_the_disk_but_what_the_answer_says(house):
    link = f"{SITE}/named-by-the-answer"

    def model(messages, info):
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("web_search", {"words": WORDS})])
        assert SECRET in str(messages[-1])
        said = {"report": f"It goes at a quarter past ten, says [this page]({link})."}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, said)])

    house.model = model
    asks(house)
    files = [file for file in house.root.rglob("*") if file.is_file()]
    kept = {file.name: file.read_bytes() for file in files}
    assert any(WORDS.encode() in each for each in kept.values())  # the words do stand there
    assert [name for name, each in kept.items() if SECRET.encode() in each] == []
    assert link in house.messages()[-1][1]


def test_each_search_costs_half_a_cent_of_the_limit_and_one_of_the_month(house):
    asks(house, *[("web_search", {"words": f"{WORDS} {n}"}) for n in range(3)])
    assert (used(house), round(bill(house), 4)) == (3, 0.015)
    again = SearchCount(house.crud.repository)  # as after a restart
    assert again.used(first_of_month(), "brave-search") == 3


def test_once_the_month_is_used_up_the_ai_does_it_and_says_why(house):
    house.most = 1
    turn = asks(house, ("web_search", {"words": "one"}), ("web_search", {"words": "two"}))
    assert [words for words, *_ in house.service.asked] == ["one"]
    assert house.web.asked == ["two"]
    done = searches(house.crud, house.session)[turn][1]
    assert (done.goes_to, done.instead) == ("Anthropic", "Brave Search: your 1 searches of this month are used up")


@pytest.mark.parametrize(
    ("fault", "says", "counts"),
    [
        ("key-refused", "it did not take your key", 0),
        ("not-in-plan", "your plan there does not include this search", 0),
        ("refused", "it refused this search", 0),
        ("a-code-from-later", "it does not answer now", 1),  # what an older hz makes of a newer plugin's word
        ("used-up", "your searches there are used up for this month", 0),
        ("too-often", "it was asked too often just now", 0),
        ("no-answer", "it does not answer now", 1),
    ],
)
def test_a_refusal_is_one_plain_sentence_and_the_ai_takes_over(house, fault, says, counts):
    house.service.fails = WebSearchError(fault)
    turn = asks(house)
    assert house.web.asked == [WORDS]
    [done] = searches(house.crud, house.session)[turn]
    assert (done.goes_to, done.instead) == ("Anthropic", f"Brave Search: {says}")
    assert used(house) == counts  # what may be on the bill counts, what was refused does not
    assert round(bill(house), 4) == counts * 0.005


def test_a_reason_stands_once_below_an_answer_in_a_terminal(house):
    house.service.fails = WebSearchError("not-in-plan")
    turn = asks(house, *[("web_search", {"words": f"{WORDS} {n}"}) for n in range(3)])
    assert len(house.service.asked) == 1  # it would say the same again
    found = HeinzelSearches(
        session_id=house.session,
        question=None,
        turns=[TurnSearches(turn_id=turn, searched=searches(house.crud, house.session)[turn])],
    )
    said = render_searches(found).plain
    assert said.count("your plan there does not include this search") == 1
    assert said.count("Searched for:") == 3


@pytest.fixture
def tries(house):
    return partial(_search_try.try_key, None, house.crud)


def all_paid(house) -> float:
    return KeyTotal(house.crud.repository).spent(first_of_month())


@pytest.mark.parametrize(
    ("fails", "says", "counts"),
    [
        (None, "It works: Brave Search searched.", 1),
        ("key-refused", "The key is wrong: Brave Search did not take it.", 0),
        ("not-in-plan", "Your plan at Brave Search does not include this search. Choose a plan with it there.", 0),
        ("refused", "Brave Search refused this search.", 0),
        ("used-up", "Your searches at Brave Search are used up for this month.", 0),
        ("too-often", "Brave Search was asked too often just now. Try again in a moment.", 0),
        ("no-answer", "Brave Search gave no answer.", 1),
    ],
)
def test_a_try_of_the_key_is_one_paid_search_and_says_how_it_went(house, tries, fails, says, counts):
    house.service.fails = WebSearchError(fails) if fails else None
    before = all_paid(house)
    said = tries()
    assert (said.works, said.says) == (fails is None, says)
    assert house.service.asked == [("what is a larch", 10, "", "", "")]
    assert (used(house), round(all_paid(house) - before, 4)) == (counts, counts * 0.005)


def test_a_try_keeps_nothing_that_was_found(house, tries):
    assert SECRET not in tries().model_dump_json()
    kept = [file for file in house.root.rglob("*") if file.is_file()]
    assert [file.name for file in kept if SECRET.encode() in file.read_bytes()] == []


def test_a_try_is_not_made_without_a_key_or_past_the_month(house, tries):
    house.service.key = ""
    assert tries().says == "Brave Search has no key yet."
    house.service.key, house.most = KEY, 0
    assert tries().says == "Not tried: your 0 searches of this month are used up."
    assert house.service.asked == []


def test_a_try_is_not_made_past_the_limit_in_dollars(house, tries, monkeypatch):
    assert tries().works
    spent = all_paid(house)
    costs = house.crud.costs().model_copy(update={"all_month_max_usd": spent})
    monkeypatch.setattr(house.crud, "costs", lambda: costs)
    said = tries()
    assert (said.works, said.says) == (False, "Not tried: your limit in dollars for this month is reached.")
    assert len(house.service.asked) == 1
    assert (used(house), all_paid(house)) == (1, spent)  # the count is given back


def test_a_plugin_can_ask_hz_which_reasons_it_knows():
    # An older hz takes a reason it does not know for no answer, which is billed: Brave Search looks here first.
    known = get_args(get_type_hints(WebSearchError.__init__)["fault"])
    assert set(known) == set(get_args(SearchFault)) == set(_search_service._WHY)


def test_the_app_knows_the_reasons_the_key_can_mend():
    app = (Path(__file__).parents[3] / "web/src/heinzel/SearchedFor.tsx").read_text(encoding="utf-8")
    listed = app.partition("const KEY_REASONS")[2].partition("];")[0]
    mended = {fault for fault, why in _search_service._WHY.items() if f'"{why}"' in listed}
    assert mended == {"no-key", "key-refused", "not-in-plan", "refused"}
    assert listed.count('"') == 2 * len(mended)


def test_an_hz_updated_beneath_itself_still_has_its_search_settings(source_tree):  # noqa: F811 - the fixture
    """0.9.99rc92 holds these files from its start or its first search, and loads the others from the new version."""
    here = "heinzel.modules.heinzel."
    old = Published(
        resident={
            f"{here}_search_models": {
                *("MOST_SEARCHES", "MOST_READ", "MOST_WORDS", "MOST_ASKED", "Kind", "SearchQuestion", "Searched"),
                *("PageRead", "TurnSearches", "HeinzelSearches", "SearchStanding"),
            },
            f"{here}_search_operations": {"SearchAnswered", "register_search_operations"},
            f"{here}_search_service": {
                *("SECONDS", "MOST_TEXT", "MOST_PASSAGES", "MOST_PASSAGE", "standing_of", "taken", "ServiceSearch"),
            },
            "heinzel.spec._web_search": {
                *("BILLED", "SearchFault", "SearchService", "WebResult", "WebSearch", "WebSearchError"),
                "WebSearchSource",
            },
        },
        lazy=[
            (f"{here}_search_operations", f"{here}_search_standing", ["set_key", "standing"]),
            (f"{here}_search_operations", f"{here}_search_render", ["render_searches", "render_standing"]),
        ],
    )
    assert swap_problems(old, source_tree) == {}


def test_without_a_key_the_ai_does_it_and_the_service_hears_nothing(house):
    house.service.key = ""
    turn = asks(house)
    assert house.service.asked == []
    assert [each.goes_to for each in searches(house.crud, house.session)[turn]] == ["Anthropic"]


def test_where_the_ai_has_no_search_either_the_missing_key_is_the_reason(house):
    house.service.key, house.web = "", None
    asks(house)
    assert "Not found out: Brave Search: it has no key yet" in house.heard


def test_an_error_of_the_plugin_never_says_the_key_or_the_words(house, caplog):
    caplog.set_level(logging.DEBUG)
    house.service.fails = RuntimeError(f"GET /search?q={WORDS} X-Subscription-Token: {KEY}")
    turn = asks(house)
    record = json.dumps([each.model_dump(mode="json") for each in searches(house.crud, house.session)[turn]])
    assert KEY not in caplog.text + house.heard + record
    assert WORDS not in caplog.text


def test_a_key_that_can_not_be_kept_is_not_in_the_message(caplog):
    def refuse(key):
        msg = f"the keychain refused {key}"
        raise RuntimeError(msg)

    source = WebSearchSource("brave-search", "heinzel-brave", "0.1.0", SimpleNamespace(keep_key=refuse))
    with pytest.raises(HeinzelError) as said:
        keep_key(source, KEY)
    assert KEY not in str(said.value) + caplog.text


def test_a_service_that_hangs_is_left_behind(house, monkeypatch):
    monkeypatch.setattr(_search_service, "SECONDS", 0.05)
    house.service.search = lambda *_: __import__("time").sleep(0.5)
    turn = asks(house)
    [done] = searches(house.crud, house.session)[turn]
    assert done.instead == "Brave Search: it does not answer now"


@pytest.mark.parametrize(
    "answer", [None, "text", [{"title": "no address"}], [WebResult(title="x", address="file:///x")]]
)
def test_an_answer_that_is_none_is_not_taken_for_an_empty_web(house, answer):
    house.service.results = answer
    turn = asks(house)
    assert searches(house.crud, house.session)[turn][0].instead == "Brave Search: it does not answer now"


def test_three_helpers_of_one_answer_that_search_at_once_all_stand_in_the_record(house):
    turn = asks(house)
    three = [JournalNotes(house.crud, house.session, turn) for _ in range(3)]
    for n, helper in enumerate(three):  # each counts its own searches from one
        helper.done(1, Searched(words=f"helper {n}", goes_to="Brave Search", found=1))
    said = [each.words for each in searches(house.crud, house.session)[turn]]
    assert sorted(said) == ["helper 0", "helper 1", "helper 2", WORDS]
