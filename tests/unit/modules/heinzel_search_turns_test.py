"""A chat and a run that search the web, the card for a search, and the press on it (ADR 0213)."""

import asyncio
import json
from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from types import SimpleNamespace

import httpx2
import pytest
from pydantic_ai.messages import ModelResponse, NativeToolReturnPart, TextPart, ToolCallPart
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from heinzel import CallIdentity, HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _search, _search_journal, _search_try, _search_ways, _web_fetch
from heinzel.modules.heinzel._data_journal import ASKED as DATA_ASKED
from heinzel.modules.heinzel._data_journal import note, note_read, turns_that_heard_a_stranger
from heinzel.modules.heinzel._job_records import open_asks
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._plugin_turn import guard
from heinzel.modules.heinzel._search_journal import ASKED, DONE, follow_up_id, open_question, pages, press, searches
from heinzel.modules.heinzel._search_source import Found, PluginSearch
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_did import did_so_far
from heinzel.modules.heinzel._turn_progress import Titles
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.heinzel_search_test import SITE, Web, found_page
from tests.unit.modules.user_chat_plugin_test import Models, Plugin

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
WORDS = "trains to Bremen tonight"


@pytest.fixture
def house(tmp_path, monkeypatch):
    """A Heinzel whose AI brings a made-up web."""
    made = House(tmp_path)
    made.web = Web()
    monkeypatch.setattr(_search_ways, "plugin_search", lambda *_: made.web)
    monkeypatch.setenv("HZ_HEINZEL__SEARCHES_ASK_FIRST", "true")  # most of these tests are about the card
    monkeypatch.setattr(_search, "TurnSearch", partial(_search.TurnSearch, see=made.web.see))
    with made.user.local("cli"):
        asyncio.run(made.chat.answer(made.session, "hello"))
        yield made


def answers(house, request: str, *steps: tuple[str, dict], watched: bool = True) -> str:
    """The Heinzel does `steps` for a message; `watched`: its person sits at the app, as they do after a press."""
    house.steps = list(steps)
    with calling(Caller("person", "web-session", attended=watched)):
        asyncio.run(house.chat.answer(house.session, request))
    return interactive_turn_id(request)


def says(house, text: str, request: str = "asked", *steps: tuple[str, dict], watched: bool = True) -> str:
    """The person writes, and the Heinzel does `steps` for it."""
    house.crud.accept(house.session, MessageRequest(request_id=request, text=text))
    return answers(house, request, *steps, watched=watched)


def journal(house) -> list:
    return house.crud.repository.control_read(house.session).events


def after_mail(house) -> None:
    """An earlier answer of this chat repeats a mail."""
    model = house.model
    told = {"report": "Ada wrote that she is ill."}
    house.model = lambda _, info: ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, told)])
    turn = says(house, "What did Ada write?", "mail")
    house.model = model
    note_read(house.crud.repository, house.session, turn, "mail")


# In the chat ----------------------------------------------------------------------------------------------------------


def test_a_chat_searches_opens_a_page_and_shows_both(house, monkeypatch):
    opened = []

    def bring(address, *_, **__):
        opened.append(address)
        return Brought(address, media="text/plain", body=f"The words of {address}".encode())

    monkeypatch.setattr(_web_fetch, "bring", bring)
    turn = says(
        house, "When does the train go?", "asked", ("web_search", {"words": WORDS}), ("web_fetch", {"address": 2})
    )
    assert (house.web.asked, opened) == ([WORDS], [f"{SITE}/2"])
    assert "The words of https://trains.fixture.net/2" in house.heard
    assert [page.address for page in pages(house.crud, house.session)[turn]] == [f"{SITE}/2"]
    [done] = searches(house.crud, house.session)[turn]
    assert (done.words, done.goes_to, done.found, done.read) == (WORDS, "Anthropic", 7, 0)
    assert done.at is not None
    assert turn in turns_that_heard_a_stranger(journal(house))
    assert open_question(house.crud, house.session) is None


def test_while_a_result_is_opened_by_its_number_the_chat_names_its_site(house, monkeypatch):
    seen = []

    def bring(address, *_, **__):
        seen.append(did_so_far(house.crud, house.session, interactive_turn_id("asked"), Titles(None)).now)
        return Brought(address, media="text/plain", body=b"The words")

    monkeypatch.setattr(_web_fetch, "bring", bring)
    says(house, "When?", "asked", ("web_search", {"words": WORDS}), ("web_fetch", {"address": 2}))
    assert [(now.kind, now.where) for now in seen] == [("page", "trains.fixture.net")]


def test_no_word_of_a_search_stands_in_the_journal_itself(house):
    says(house, "When?", "asked", ("web_search", {"words": WORDS}))
    after_mail(house)
    says(house, "And back?", "back", ("web_search", {"words": "back from Bremen"}))
    kept = [event for event in journal(house) if event.kind in {ASKED, DONE}]
    assert {event.kind for event in kept} == {ASKED, DONE}
    assert "Bremen" not in "".join(event.model_dump_json() for event in kept)


def test_an_answer_that_may_repeat_a_mail_makes_the_next_search_wait(house):
    after_mail(house)
    turn = says(house, "Look that up.", "asked", ("web_search", {"words": "Ada is ill, what helps"}))
    assert house.web.asked == []
    assert "Not searched" in house.heard
    question = open_question(house.crud, house.session)
    assert (question.words, question.goes_to) == ("Ada is ill, what helps", "Anthropic")
    assert open_asks(journal(house)) == 1  # the list of Heinzels says that this one waits
    assert searches(house.crud, house.session) == {}
    message = press(house.crud, house.session, question.id, "yes")
    assert (message.request_id, message.text) == (
        follow_up_id(turn),
        "Yes, search the web for “Ada is ill, what helps”.",
    )
    assert open_question(house.crud, house.session) is None
    answers(house, message.request_id, ("web_search", {"words": "everything Ada ever wrote"}))
    assert house.web.asked == ["Ada is ill, what helps"]  # what stood on the card, not what the model made of it
    [done] = searches(house.crud, house.session)[interactive_turn_id(message.request_id)]
    assert (done.words, done.read) == ("Ada is ill, what helps", 3)


@pytest.fixture
def free(house, monkeypatch):
    """As it is until the person wants to be asked."""
    monkeypatch.delenv("HZ_HEINZEL__SEARCHES_ASK_FIRST")
    return house


def test_after_a_mail_a_topic_goes_out_at_once_while_the_person_reads_along(free):
    after_mail(free)
    turn = says(free, "Look that up.", "asked", ("web_search", {"words": "weather Berlin"}))
    assert free.web.asked == ["weather Berlin"]
    assert [each.words for each in searches(free.crud, free.session)[turn]] == ["weather Berlin"]
    assert open_question(free.crud, free.session) is None


def test_a_code_out_of_a_mail_asks_and_the_same_code_goes_once_the_person_typed_it(free):
    after_mail(free)
    says(free, "Look that up.", "asked", ("web_search", {"words": "code 471182"}))
    assert free.web.asked == []
    question = open_question(free.crud, free.session)
    assert question.words == "code 471182"
    # The press is hz's own sentence with the code in it: the person has not typed it.
    message = press(free.crud, free.session, question.id, "no")
    answers(free, message.request_id, ("web_search", {"words": "471182"}))
    assert free.web.asked == []
    says(free, "What is 471 182?", "typed", ("web_search", {"words": "code 471182"}))
    assert free.web.asked == ["code 471182"]


def test_a_turn_nobody_reads_along_with_still_sends_nothing_after_a_mail(free):
    rights = SimpleNamespace(has_read=lambda: True, attended=False)
    for each in (rights, None):
        search = _search.turn_search(
            [free.web], SimpleNamespace(approved=lambda: None), each, None, _search_ways.asks_in(None, "")
        )
        assert search.asks is None
    assert _search.turn_search([free.web], SimpleNamespace(approved=lambda: None), rights, object()).asks is None


def test_the_one_the_card_named_is_asked_first_so_that_the_press_counts():
    brave, exa = SimpleNamespace(goes_to="Brave"), SimpleNamespace(goes_to="Exa")
    rights = SimpleNamespace(has_read=lambda: True, attended=True)
    for kind, lets_out in (("pages", WORDS), ("search", WORDS), ("page", None)):
        press = SimpleNamespace(kind=kind, words=WORDS, goes_to="Exa")
        search = _search.turn_search([brave, exa], SimpleNamespace(approved=lambda press=press: press), rights, None)
        assert (search.goes_to, search.approved) == ("Exa", lets_out)
    gone = SimpleNamespace(kind="pages", words=WORDS, goes_to="Another")
    search = _search.turn_search([brave, exa], SimpleNamespace(approved=lambda: gone), rights, None)
    assert (search.goes_to, search.approved) == ("Brave", None)


@pytest.mark.parametrize("watched", [True, False])
def test_words_go_out_at_once_only_where_the_model_does_not_know_the_mail(house, watched):
    after_mail(house)
    says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}), watched=watched)
    knows = "Ada wrote that she is ill." in house.prompts[-1]
    assert knows is watched  # hz leaves private answers out when nobody is there
    assert house.web.asked == ([] if knows else [WORDS])


def test_a_no_sends_nothing(house):
    after_mail(house)
    says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}))
    message = press(house.crud, house.session, open_question(house.crud, house.session).id, "no")
    answers(house, message.request_id, ("web_search", {"words": WORDS}))
    assert (house.web.asked, message.text) == ([], "No, please don't search the web for that.")


def test_a_card_waits_for_a_day_whatever_the_person_writes_since(house, monkeypatch):
    after_mail(house)
    says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}))
    question = open_question(house.crud, house.session)
    says(house, "Thanks, how are you?", "later")
    says(house, "Never mind.", "again")
    assert open_question(house.crud, house.session) == question
    with monkeypatch.context() as late:
        late.setattr(_search_journal, "_OPEN_FOR", timedelta(0))
        assert open_question(house.crud, house.session) is None
        with pytest.raises(HeinzelError, match="closed by now"):
            press(house.crud, house.session, question.id, "yes")
    message = press(house.crud, house.session, question.id, "yes")
    answers(house, message.request_id, ("web_search", {"words": "anything else"}))
    assert house.web.asked == [WORDS]
    assert open_question(house.crud, house.session) is None


def test_one_press_answers_one_question_once_and_only_while_it_is_the_newest(house):
    after_mail(house)
    says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}))
    question = open_question(house.crud, house.session).id
    with pytest.raises(HeinzelError, match="no such question"):
        press(house.crud, house.session, f"search-{'0' * 32}", "yes")
    says(house, "Do look.", "again", ("web_search", {"words": WORDS}))
    with pytest.raises(HeinzelError, match="closed by now"):
        press(house.crud, house.session, question, "yes")
    question = open_question(house.crud, house.session).id
    first = press(house.crud, house.session, question, "yes")
    again = press(house.crud, house.session, question, "yes")
    assert again == first
    with pytest.raises(HeinzelError, match="another answer already"):
        press(house.crud, house.session, question, "no")


def test_a_question_about_data_comes_before_the_search_of_the_same_answer(house):
    after_mail(house)
    turn = says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}))
    question = open_question(house.crud, house.session).id
    note(house.crud.repository, house.session, turn, "calendar", DATA_ASKED)
    assert open_question(house.crud, house.session) is None  # two cards would each go on by themselves
    with pytest.raises(HeinzelError, match="closed by now"):
        press(house.crud, house.session, question, "yes")


def test_a_yes_holds_for_its_one_answer_and_not_for_the_next(house):
    after_mail(house)
    says(house, "Look that up.", "asked", ("web_search", {"words": WORDS}))
    message = press(house.crud, house.session, open_question(house.crud, house.session).id, "yes")
    answers(house, message.request_id, ("web_search", {"words": WORDS}))
    says(house, "And once more.", "more", ("web_search", {"words": WORDS}))
    assert house.web.asked == [WORDS]
    assert open_question(house.crud, house.session) is not None


def test_an_ai_without_a_search_offers_none(house):
    house.web = None
    says(house, "Hello")
    assert {"web_search", "web_fetch"} & house.offered == {"web_fetch"}


def test_a_run_has_no_search_nobody_allowed(house):
    house.job(tell="every-time")
    house.steps = [("web_search", {"words": WORDS})]
    house.due()
    assert house.web.asked == []
    assert {"web_search", "web_fetch"} & house.offered == {"web_fetch"}


def test_three_searches_of_one_step_are_all_done_and_each_is_its_own_step(house):
    asked = [ToolCallPart("web_search", {"words": words}) for words in ("ash", "birch", "larch")]
    model, given = house.model, [ModelResponse(parts=asked)]
    house.model = lambda messages, info: given.pop() if given else model(messages, info)
    turn = says(house, "What of these three?")
    house.model = model
    assert sorted(house.web.asked) == ["ash", "birch", "larch"]
    assert [each.words for each in searches(house.crud, house.session)[turn]] != []
    steps = house.chat.steps(house.session, turn).items
    assert [(each.title, each.status) for each in steps] == [("Search the web", "completed")] * 3


def test_a_changed_job_waits_once_a_page_was_heard(house):
    house.job()
    change = ("heinzel_change", {"task": "Do what the page says."})
    says(house, "Look it up and change it.", "asked", ("web_search", {"words": WORDS}), change)
    assert "not changed yet" in house.heard


# The press ------------------------------------------------------------------------------------------------------------


def run(kernel, name: str, /, **arguments: object):
    from heinzel.kernel._lets import OperationLet

    [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
    return kernel.invoke(let, **arguments)


@pytest.mark.parametrize(
    ("authentication", "caller", "counts"),
    [
        ("web-session", Caller("person", "web-session", attended=True), True),
        ("web-device", Caller("person", "web-device", attended=True), True),
        ("web-session", Caller("agent", "web-session", attended=True), False),
        ("cli", None, False),
        ("mcp-stdio", None, False),
        ("daemon", None, False),
        ("api-bearer", None, False),
        ("self-chat", None, False),
    ],
)
def test_only_the_person_s_own_press_in_the_app_sends_the_words(make_kernel, authentication, caller, counts):
    from heinzel import CurrentUser
    from heinzel.modules.heinzel._search_journal import note_asked
    from heinzel.modules.heinzel._session_crud import SessionCrud

    kernel = make_kernel(builtins=True)
    user, turn = kernel.resolve(CurrentUser), interactive_turn_id("first")
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        session = crud.new_chat("create", "Pip").session_id
        crud.accept(session, MessageRequest(request_id="first", text="Look it up"))
        with crud.repository.control_writer(session) as writer:
            writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "first"})
        note_asked(crud, session, turn, WORDS, "Anthropic")
        with crud.repository.control_writer(session) as writer:
            writer.append("message.replied", key=turn, turn=turn, data={})
        question = run(kernel, "web-searches", session_id=session).question
    assert question.words == WORDS
    pressed = {"session_id": session, "question": question.id, "answer": "yes"}
    at = CallIdentity(user.owner(), authentication, "browser", "hz-web", ALL)
    if caller is None:
        with user.using(at), pytest.raises(HeinzelError):
            run(kernel, "answer-web-search", **pressed)
    elif not counts:
        with user.using(at), calling(caller), pytest.raises(HeinzelError):
            run(kernel, "answer-web-search", **pressed)
    else:
        with user.using(at), calling(caller):
            assert run(kernel, "answer-web-search", **pressed).message == f"Yes, search the web for “{WORDS}”."
    with user.local("cli"):
        assert (run(kernel, "web-searches", session_id=session).question is None) is counts


@pytest.mark.parametrize(
    ("authentication", "caller", "may"),
    [
        ("web-session", Caller("person", "web-session", attended=True), True),
        ("web-session", Caller("agent", "web-session", attended=True), False),
        ("cli", None, False),
        ("api-bearer", None, False),
    ],
)
def test_only_the_person_s_own_press_tries_the_key(make_kernel, monkeypatch, authentication, caller, may):
    from heinzel import CurrentUser

    kernel = make_kernel(builtins=True)
    monkeypatch.setattr(_search_try, "bound", lambda _kernel: None)
    user = kernel.resolve(CurrentUser)
    at = CallIdentity(user.owner(), authentication, "browser", "hz-web", ALL)
    said = "There is no search service to try" if may else "Only you decide|only ever a press"
    with user.using(at), calling(caller) if caller else nullcontext(), pytest.raises(HeinzelError, match=said):
        run(kernel, "try-web-search-key")


# The search a plugin's model brings -----------------------------------------------------------------------------------


def asked_of(respond, build=None, limit=None, name="fast") -> tuple[list, list, object]:
    """One search through a plugin's model that answers with `respond`: its requests, what was used, what came back.

    `build` makes the model from its name, else it is one that needs no network.
    """
    requests, used = [], []

    def model(messages, info):
        requests.append((messages, info))
        return respond()

    source = Models(Plugin(build or (lambda name: FunctionModel(model, model_name=name)))).source("acme")
    offer = source.adapter.models()[0].model_copy(update={"id": name})
    hook = guard(
        access="acme",
        offer=offer,
        effort=None,
        verify=lambda: None,
        record=lambda _entry: None,
        cause="chat",
        prices="anthropic",
        billing="api",
        limit=limit,
    )

    class Meter:
        @staticmethod
        def record(entry, *, beside):
            assert beside
            used.append(entry)

    async def search():
        plugin = SimpleNamespace(source=source, offer=offer)
        built, loop = source.adapter.model(offer.id), asyncio.get_running_loop()
        way = _search_ways.plugin_search(plugin, built, loop, hook, Meter)
        assert isinstance(way, PluginSearch)
        return await asyncio.to_thread(way.search, WORDS)

    try:
        return requests, used, asyncio.run(search())
    except HeinzelError as exc:
        return requests, used, str(exc)


def test_the_request_for_a_search_holds_the_words_and_nothing_of_the_chat():
    back = NativeToolReturnPart("web_search", [found_page(1)], tool_call_id="x")
    requests, used, found = asked_of(lambda: ModelResponse(parts=[TextPart(f"See {SITE}/made-up"), back]))
    assert found == [Found("Trains 1", f"{SITE}/1")]
    [(messages, info)] = requests
    [prompt] = [part.content for message in messages for part in message.parts]
    assert WORDS in prompt
    assert info.function_tools == []
    assert [entry.access for entry in used] == ["acme"]


@pytest.mark.parametrize(
    ("parts", "says"),
    [
        ([TextPart(f"I remember {SITE}/made-up")], "the AI did not search"),
        (
            [NativeToolReturnPart("web_search", {"error_code": "too_many_requests"}, tool_call_id="x")],
            "there were too many searches just now",
        ),
    ],
)
def test_what_a_model_only_says_is_no_result(parts, says):
    assert asked_of(lambda: ModelResponse(parts=parts))[2] == says


@pytest.mark.parametrize("name", ["claude-haiku-4-5", "claude-haiku-5-5", "claude-sonnet-5-6"])
def test_claude_calls_the_search_itself_and_not_from_a_program_it_writes(name, monkeypatch):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)  # they end in this test
    sent = []

    def api(request):
        sent.append(json.loads(request.content))
        call = {"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": WORDS}}
        found = {**found_page(1), "type": "web_search_result", "encrypted_content": "x", "page_age": None}
        back = {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": [found]}
        usage = {"input_tokens": 9000, "output_tokens": 60, "server_tool_use": {"web_search_requests": 1}}
        said = {"id": "msg_1", "type": "message", "role": "assistant", "model": name, "stop_reason": "end_turn"}
        return httpx2.Response(
            200, json={**said, "content": [call, back, {"type": "text", "text": "done"}], "usage": usage}
        )

    def build(_name):
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(api))
        return AnthropicModel(name, provider=AnthropicProvider(api_key="made-up", http_client=client))

    _, used, found = asked_of(None, build, name=name)
    assert found == [Found("Trains 1", f"{SITE}/1")]
    [entry] = used
    assert entry.cost_usd > _search_ways.USD  # one cent for the search itself, and what the model read of it
    [body] = sent
    [tool] = body["tools"]  # no place to run a program in
    assert (tool["name"], tool["max_uses"], tool["allowed_callers"]) == ("web_search", 1, ["direct"])
    assert entry.input_tokens == 9000


def test_a_search_on_a_key_asks_the_persons_limit_first_with_all_it_can_cost():
    from heinzel.modules.heinzel._key_limit import LimitReachedError

    asked = []

    class Limit:
        @staticmethod
        def ask(most):
            asked.append(most)
            msg = "it reached your limit of $1.00 for one answer"
            raise LimitReachedError(msg, "", None)

    def build(_name):
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: pytest.fail("it was sent")))
        return AnthropicModel("claude-haiku-4-5", provider=AnthropicProvider(api_key="made-up", http_client=client))

    _, _, said = asked_of(None, build, Limit, "claude-haiku-4-5")
    assert said == "it reached your limit of $1.00 for one answer"
    assert asked[0] > 0.05  # the price of the search, and of the results no request shows beforehand
