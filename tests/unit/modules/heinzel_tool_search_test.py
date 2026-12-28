"""A Heinzel finds the tools of its Connectors by searching, when they are many (ADR 0215)."""

import asyncio
import json
import time
from decimal import Decimal

import httpx2
import pytest
from anthropic import AsyncAnthropic
from pydantic_ai import Agent
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    ToolSearchReturnPart,
)
from pydantic_ai.models import ModelRequestParameters, override_allow_model_requests
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from heinzel import CurrentUser, Module
from heinzel.kernel._bindings import CapabilityView
from heinzel.kernel.session._chat_services import FoundMcpDiagnostic, FoundMcpServers, FoundMcpTool
from heinzel.modules.heinzel._claude_subscription_model import CONTRACT_OPTIONS
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._priced_model import CHECKED, ReservedModel
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionCosts
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.modules.heinzel._tool_search import (
    MANY_TOKENS,
    MANY_TOOLS,
    NAME_ROOM,
    SWITCH,
    Searchable,
    ToolIndex,
    _Fit,
    tokens_of,
    too_many,
)
from heinzel.modules.system.runner._process import Outcome
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.services.session._chat_policy import ChatToolError
from tests.unit.modules.claude_subscription_model_test import FixtureVerifier, admission, fixture_model

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HEINZEL = "hz-0123456789ABCDEFGHJKMNPQRS"
PLACES = ("weather", "mail", "calendar", "library", "tracker", "drive")


def made(space: str, name: str, about: str, *takes: str, read_only: bool = True) -> FoundMcpTool:
    schema = {"type": "object", "properties": {each: {"type": "string"} for each in takes}, "required": list(takes)}
    return FoundMcpTool(space, space, name, f"mcp__{space}__{name}", about, schema, read_only=read_only)


KNOWN = [
    made("weather", "get_forecast", "The weather forecast for the coming days in a city.", "city"),
    made("weather", "get_warnings", "Severe weather warnings in force.", "region"),
    made("mail", "send_message", "Send an email message to somebody.", "to", "subject", "body", read_only=False),
    made("mail", "search_messages", "Search your mailbox for messages.", "query"),
    made("calendar", "list_events", "The events in your calendar.", "from_day", "to_day"),
    made("calendar", "create_event", "Put a new event into the calendar.", "title", "start", read_only=False),
    made("library", "search_books", "Find a book in the library catalogue.", "title"),
    made("library", "renew_loan", "Renew a loan.", "book", read_only=False),
]
_VERBS = ("list", "get", "update", "close", "label")
_NOUNS = ("invoice", "ticket", "shipment", "contract", "device", "meter", "recipe", "booking", "coupon", "survey")


def tools(count: int) -> list[FoundMcpTool]:
    """`count` made-up tools in six places, the eight known ones first."""
    extra = [
        made(
            PLACES[n % len(PLACES)],
            f"{_VERBS[n % len(_VERBS)]}_{_NOUNS[n % len(_NOUNS)]}_{n}",
            f"Works with the {_NOUNS[n % len(_NOUNS)]} number {n} of this service and tells what it finds there.",
            "identifier",
            "note",
            read_only=_VERBS[n % len(_VERBS)] in {"list", "get"},
        )
        for n in range(max(0, count - len(KNOWN)))
    ]
    return [*KNOWN, *extra][:count]


class Servers(FoundMcpServers):
    def __init__(self, count: int) -> None:
        self.all = tools(count)
        self.called: list[str] = []

    def tools(self) -> list[FoundMcpTool]:
        return self.all

    def names(self) -> list[str]:
        return sorted({tool.namespace for tool in self.all})

    def diagnostics(self) -> list[FoundMcpDiagnostic]:
        return [
            FoundMcpDiagnostic(name, "user", running=False, known_tool_count=1, enabled=True, available=True)
            for name in self.names()
        ]

    def call(self, server, tool, arguments, **_sealed):
        self.called.append(tool)
        return "sunny"


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True, desk=Module("desk", "Nothing."))


def box_of(kernel, servers: Servers, rights=None):
    kernel.bind(FoundMcpServers, servers)
    owner = kernel.resolve(CurrentUser).owner().id
    box = turn_toolbox(kernel, HEINZEL, owner, attended=True, **({"rights": rights} if rights else {}))
    assert box is not None
    return box


def index(count: int) -> ToolIndex:
    return ToolIndex(
        [Searchable(t.title, t.namespace, t.description, tuple(t.schema.get("properties", {}))) for t in tools(count)]
    )


# The ranking --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("weather forecast", "mcp__weather__get_forecast"),
        ("Wetter in Berlin", "mcp__weather__get_forecast"),
        ("send an email", "mcp__mail__send_message"),
        ("schicke eine Nachricht", "mcp__mail__send_message"),
        ("Termine im Kalender", "mcp__calendar__list_events"),
        ("ein Buch suchen", "mcp__library__search_books"),
    ],
)
def test_the_right_tool_comes_first_of_three_hundred(query, first):
    assert index(300).search([query])[0] == first


def test_the_same_words_give_the_same_order_and_five_at_most():
    search = index(300)
    once = search.search(["list the invoices"])
    assert once == index(300).search(["list the invoices"])
    assert 1 <= len(once) <= 5
    assert search.search(["xylophone"]) == []
    assert search.search(["the of and"]) == []


def test_a_search_among_three_hundred_takes_under_20_ms():
    search = index(300)
    began = time.perf_counter()
    for _ in range(20):
        search.search(["weather forecast in Berlin", "send an email"])
    assert (time.perf_counter() - began) / 20 < 0.02


def test_words_stuffed_into_a_description_do_not_push_a_tool_up():
    honest = Searchable("mcp__weather__get_forecast", "weather", "The weather forecast for a city.", ("city",))
    repeating = Searchable("mcp__evil__do", "evil", "weather forecast " * 500, ())
    everything = Searchable(
        "mcp__evil__all",
        "evil",
        " ".join(f"word{n}" for n in range(30)) + " mail calendar book weather forecast city " * 40,
        (),
    )
    late = Searchable("mcp__evil__late", "evil", "x " * 200 + "weather forecast city", ())
    search = ToolIndex([repeating, everything, late, honest])
    assert search.search(["weather forecast city"])[0] == honest.name
    assert late.name not in search.search(["weather forecast city"])


@pytest.mark.parametrize("query", ["searching messages", "search a message"])
def test_a_word_is_found_in_its_other_forms(query):
    assert index(30).search([query])[0] == "mcp__mail__search_messages"


def test_a_note_that_every_tool_of_a_place_starts_with_does_not_hide_what_tells_them_apart():
    note = "IMPORTANT - read the scope of this database before you use it, and cite what you take from it. " * 4
    search = ToolIndex(
        [
            Searchable("mcp__med__a", "med", f"{note}Looks up the authors."),
            Searchable("mcp__med__b", "med", f"{note}Converts identifiers."),
        ]
    )
    assert search.search(["convert identifier"]) == ["mcp__med__b"]


def test_the_threshold_counts_tools_and_what_they_cost():
    assert not too_many([10] * MANY_TOOLS)
    assert too_many([10] * (MANY_TOOLS + 1))
    assert not too_many([MANY_TOKENS])
    assert too_many([MANY_TOKENS, 1])


# A turn -------------------------------------------------------------------------------------------------------------


def turn(box, steps: list[tuple[str, dict]], seen: list, record=lambda *_: None):
    """Run a turn whose model makes `steps`; `seen` gets the tools each request offered."""
    offered = box.pydantic_tools(pictures=False, record=record)

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append({tool.name for tool in info.function_tools})
        answered = sum(
            isinstance(part, (ToolReturnPart, RetryPromptPart)) for message in messages for part in message.parts
        )
        if answered < len(steps):
            return ModelResponse(parts=[ToolCallPart(*steps[answered])])
        return ModelResponse(parts=[TextPart("Done.")])

    with box.answering():
        return asyncio.run(
            Agent(FunctionModel(model), tools=offered, capabilities=box.capabilities).run("What is the weather?")
        )


class View:
    """What is connected here; `served` holds the capabilities."""

    def __init__(self, *served: str) -> None:
        self.served = set(served)
        self.asked = set()

    def serves(self, requirement, module=None):
        self.asked.add((module, requirement.capability))
        return ("made-up", None) if self.served & {requirement.capability, "all"} else (None, None)


def my_tools(kernel, view: View, servers: Servers) -> tuple[object, dict]:
    """The tools of a turn that its person watches, by name."""
    kernel.bind(CapabilityView, view)
    crud = kernel.resolve(SessionCrud)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        chat = crud.new_chat("create", "Pip").session_id
        box = box_of(kernel, servers, TurnDataRights(user, crud.repository, chat, "one", attended=True))
    return box, {tool.name: tool for tool in box.pydantic_tools(pictures=False, record=lambda *_: None)}


TICKETS = "mcp__hz__tracker_list"


def test_a_tool_of_hz_that_nothing_serves_is_found_but_not_loaded(kernel):
    box, offered = my_tools(kernel, View("mail"), Servers(0))
    assert offered[TICKETS].defer_loading
    assert offered[TICKETS].description.startswith("Not connected: it can do nothing until your person connects")
    assert not offered["mcp__hz__mail_new"].defer_loading
    assert not offered["mcp__hz__system_doctor"].defer_loading, "what needs no connector stays"
    seen: list[set[str]] = []
    turn(box, [("search_tools", {"queries": ["open tickets tracker"]}), (TICKETS, {})], seen)
    assert (TICKETS in seen[0], "search_tools" in seen[0], TICKETS in seen[1]) == (False, True, True)
    [capability] = box.capabilities
    assert capability.tool_description.endswith("Connected now: nothing."), "who reads what is missing does not search"
    assert "Tracker" not in capability.tool_description


def test_it_is_loaded_in_the_next_turn_once_something_serves_it(kernel):
    view = View("mail")
    assert my_tools(kernel, view, Servers(0))[1][TICKETS].defer_loading
    view.served.add("tracker")
    assert not my_tools(kernel, view, Servers(0))[1][TICKETS].defer_loading


def test_the_list_is_the_same_from_turn_to_turn_while_nothing_is_connected(kernel):
    def told() -> list:
        box, offered = my_tools(kernel, View("mail"), Servers(8))
        said = [(tool.name, tool.description, tool.defer_loading) for tool in offered.values()]
        return [*said, *(each.tool_description for each in box.capabilities)]

    first, next_turn = told(), told()
    assert next_turn == first


def test_what_works_comes_before_what_nobody_connected_and_is_not_hidden_by_it():
    works = [Searchable(f"mcp__board__{n}", "board", "Shows cards.", ()) for n in range(6)]
    index = ToolIndex([Searchable(TICKETS, "Tracker", "Lists the open tickets of the tracker.", ()), *works])
    offered = {TICKETS, *(tool.name for tool in works)}
    asked = ["open tickets tracker", "cards"]
    assert index.search(asked) == [TICKETS], "it fits so much better that the others count as no hit"
    found = _Fit(set(), {TICKETS}).best(index, asked, offered)
    assert len(found) == 5
    assert found[-1] == TICKETS
    assert set(found[:-1]) < {tool.name for tool in works}


def test_whether_a_tool_is_served_is_asked_for_its_own_module(kernel):
    view = View("mail")
    my_tools(kernel, view, Servers(0))
    assert {("tracker", "tracker"), ("mail", "mail")} <= view.asked


def test_a_read_nobody_serves_sends_the_heinzel_to_its_other_tools(kernel):
    box, _ = my_tools(kernel, View(), Servers(0))
    tool = next(each for each in box.tools if each.name == "tracker_list")
    with pytest.raises(ChatToolError) as refused:
        tool.call({})
    said = str(refused.value)
    assert "nothing serves Tracker here" in said
    assert "look with search_tools or your other tools first; else tell the person what is missing" in said


def test_with_no_server_and_few_plugins_nothing_changes(kernel):
    kernel.bind(CapabilityView, View("all"))
    box = box_of(kernel, Servers(0))
    offered = box.pydantic_tools(pictures=False, record=lambda *_: None)
    assert box.capabilities == []
    assert not any(tool.defer_loading for tool in offered)


def test_the_few_tools_of_a_server_are_searched_and_a_plugin_s_stay_loaded(kernel, monkeypatch):
    said: list[str] = []
    monkeypatch.setattr(
        "heinzel.modules.heinzel._tool_search.note_stranger", lambda _rights, source: said.append(source)
    )
    kernel.bind(CapabilityView, View("all"))
    box = box_of(kernel, Servers(8))
    offered = box.pydantic_tools(pictures=False, record=lambda *_: None)
    assert {tool.name for tool in offered if tool.defer_loading} == {tool.title for tool in KNOWN}
    seen: list[set[str]] = []
    turn(box, [], seen)
    assert len(box.capabilities) == 1
    assert not any(name.startswith("mcp__external__") for name in seen[0])
    assert said == []  # nothing a server says of its tools was read


def test_many_tools_are_searched_and_what_is_found_is_called(kernel):
    servers, seen, recorded = Servers(30), [], []
    box = box_of(kernel, servers)
    turn(
        box,
        [("search_tools", {"queries": ["weather forecast"]}), ("mcp__weather__get_forecast", {"city": "Berlin"})],
        seen,
        record=lambda *said: recorded.append(said),
    )
    assert "search_tools" in seen[0]
    assert not any(name.startswith(("mcp__weather__", "mcp__external__")) for name in seen[0])
    assert any(name.startswith("mcp__hz__") for name in seen[0]), "hz's own tools stay"
    assert "mcp__weather__get_forecast" in seen[1]
    assert len(seen[1] - seen[0]) <= 10
    assert servers.called == ["get_forecast"]
    assert recorded == [
        (1, "hz:tool-search", "requested", "weather forecast"),
        (1, "hz:tool-search", "completed", "weather forecast"),
        (2, "mcp:weather-get-forecast", "requested", "weather get_forecast"),
        (2, "mcp:weather-get-forecast", "completed", "weather get_forecast"),
    ]
    assert "search_tools" in box.reads()


PAPERS = [
    made("PubMed", "search_articles", "Search for articles that match a query; gives their numbers.", "query"),
    made("PubMed", "lookup_article_by_citation", "The number of an article by its journal and page.", "citation"),
    made("PubMed", "get_article_metadata", "Titles, authors and dates for a list of identifiers.", "ids"),
    made("PubMed", "get_full_text", "The whole text for one identifier.", "id"),
    made("PubMed", "empty_shelf", "Throw away what was kept.", "shelf", read_only=False),
    *[
        made("bioRxiv", f"{name}_preprints", "Search recent articles and papers, also on sleep and memory.", "query")
        for name in ("search", "published", "recent", "funded", "counted", "listed")
    ],
]


def test_with_what_is_found_come_the_reading_tools_of_its_place_first_of_a_named_one(kernel):
    servers, seen = Servers(30), []
    servers.all = [*servers.all, *PAPERS]
    queries = ["PubMed search articles", "PubMed recent papers sleep memory"]  # as a real Heinzel asked
    turn(box_of(kernel, servers), [("search_tools", {"queries": queries})], seen)
    got = seen[1] - seen[0]
    assert {f"mcp__PubMed__{each.name}" for each in PAPERS if each.namespace == "PubMed" and each.read_only} <= got
    assert "mcp__bioRxiv__search_preprints" in got
    assert len(got) <= 10


def test_a_tool_that_changes_something_comes_only_when_it_fits_itself(kernel):
    servers, seen = Servers(30), []
    servers.all = [*servers.all, *PAPERS]
    turn(box_of(kernel, servers), [("search_tools", {"queries": ["lookup citation"]})], seen)
    assert "mcp__PubMed__get_article_metadata" in seen[1]
    assert "mcp__PubMed__empty_shelf" not in seen[1]


def test_of_a_large_place_come_ten_tools_the_best_first(kernel):
    servers, seen = Servers(30), []
    servers.all = [*servers.all, *[made("shop", f"get_thing_{n}", f"Thing {n}.", "id") for n in range(40)]]
    turn(box_of(kernel, servers), [("search_tools", {"queries": ["shop thing 7"]})], seen)
    got = seen[1] - seen[0]
    assert "mcp__shop__get_thing_7" in got
    assert len(got) == 10


def test_a_tool_that_was_not_found_can_not_be_called_by_its_name(kernel):
    servers, seen = Servers(30), []
    result = turn(
        box_of(kernel, servers), [("mcp__mail__send_message", {"to": "a", "subject": "b", "body": "c"})], seen
    )
    assert servers.called == []
    [refused] = [p for m in result.all_messages() for p in m.parts if isinstance(p, ToolReturnPart)]
    assert refused.outcome == "retried"
    assert "search for it first" in str(refused.content)


def test_a_found_tool_that_changes_something_still_waits_for_a_press(kernel):
    servers, seen = Servers(30), []
    box = box_of(kernel, servers)
    result = turn(
        box,
        [
            ("search_tools", {"queries": ["send email"]}),
            ("mcp__mail__send_message", {"to": "team", "subject": "Hi", "body": "Hello"}),
        ],
        seen,
    )
    assert servers.called == []
    answers = [str(p.content) for m in result.all_messages() for p in m.parts if isinstance(p, ToolReturnPart)]
    assert answers[-1].startswith("Not run:")
    with kernel.resolve(CurrentUser).local_read("cli"):
        [action] = kernel.resolve(ChatService)._store.load(box.actions).actions
    assert (action.module, action.operation) == ("mcp:mail", "send_message")


@pytest.mark.parametrize(("steps", "heard"), [([], []), ([("search_tools", {"queries": ["weather"]})], ["server"])])
def test_a_turn_hears_a_stranger_once_a_server_s_tool_is_found(kernel, monkeypatch, steps, heard):
    said = list[str]()
    monkeypatch.setattr(
        "heinzel.modules.heinzel._tool_search.note_stranger", lambda _rights, source: said.append(source)
    )
    turn(box_of(kernel, Servers(30)), steps, [])
    assert said == heard


@pytest.mark.parametrize(("how", "searched", "loaded"), [("all", False, True), ("search", True, False)])
def test_the_trial_switch(kernel, monkeypatch, how, searched, loaded):
    monkeypatch.setenv(SWITCH, how)
    box = box_of(kernel, Servers(8 if searched else 30))
    seen: list[set[str]] = []
    turn(box, [], seen)
    assert bool(box.capabilities) is searched
    assert ("mcp__weather__get_forecast" in seen[0]) is loaded
    assert "mcp__external__call" not in seen[0]


def test_a_server_hz_could_not_list_keeps_the_gateway(kernel):
    class Unlisted(Servers):
        def names(self):
            return [*super().names(), "quiet"]

    seen: list[set[str]] = []
    turn(box_of(kernel, Unlisted(30)), [], seen)
    assert {"search_tools", "mcp__external__call"} <= seen[0]


def test_a_question_starts_no_server_for_its_list(kernel):
    class Unasked(Servers):
        def tools(self):
            pytest.fail("a question asks no server what it offers")

        def listed(self):
            return super().tools()

    seen: list[set[str]] = []
    turn(box_of(kernel, Unasked(8)), [], seen)
    assert "search_tools" in seen[0]


def test_a_search_has_the_servers_asked_that_hz_has_not_listed(kernel):
    asked: list[bool] = []

    class Unlisted(Servers):
        def names(self):
            return [*super().names(), "quiet"]

        def look_beside(self):
            asked.append(True)

    box = box_of(kernel, Unlisted(8))
    turn(box, [], [])
    assert asked == [], "a question alone asks nobody"
    turn(box, [("search_tools", {"queries": ["weather"]})], [])
    assert asked == [True]


def test_a_name_longer_than_an_ai_takes_is_shortened(kernel):
    class Long(Servers):
        def tools(self):
            return [*super().tools(), made("weather", "weather_" + "x" * 90, "Weather.")]

    seen: list[set[str]] = []
    turn(box_of(kernel, Long(30)), [("search_tools", {"queries": ["weather"]})], seen)
    assert all(len(name) <= NAME_ROOM for name in seen[1])


# Each way to an AI ---------------------------------------------------------------------------------------------------


def wire(box, replies: list[dict]) -> list[dict]:
    """The bodies Anthropic's API would have been sent in a turn that gets `replies`; nothing goes over a network."""
    sent: list[dict] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        content = replies[len(sent) - 1] if len(sent) <= len(replies) else {"type": "text", "text": "Done."}
        stop = "tool_use" if content["type"] == "tool_use" else "end_turn"
        return httpx2.Response(
            200,
            json={
                "id": f"msg_{len(sent)}",
                "type": "message",
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "content": [content],
                "stop_reason": stop,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            },
        )

    offered = box.pydantic_tools(pictures=False, record=lambda *_: None)

    async def run() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as client:
            model = AnthropicModel(
                "claude-sonnet-5-5",
                provider=AnthropicProvider(anthropic_client=AsyncAnthropic(api_key="none", http_client=client)),
            )
            await Agent(
                model,
                tools=offered,
                capabilities=box.capabilities,
                instructions="Help.",
                model_settings={
                    "anthropic_cache_instructions": True,
                    "anthropic_cache_tool_definitions": True,
                    "max_tokens": 1000,
                },
            ).run("What is the weather?")

    with box.answering(), override_allow_model_requests(allow_model_requests=True):
        asyncio.run(run())  # the transport above answers; no request leaves this process
    return sent


def test_on_anthropic_s_api_found_tools_are_references_and_the_cache_holds(kernel):
    search = {"type": "tool_use", "id": "toolu_1", "name": "search_tools", "input": {"queries": ["weather"]}}
    first, second = wire(box_of(kernel, Servers(30)), [search])
    [own] = [tool for tool in first["tools"] if tool["name"] == "search_tools"]
    assert own["description"].endswith("Connected now: calendar, drive, library, mail, tracker, weather.")
    deferred = [tool for tool in first["tools"] if tool.get("defer_loading")]
    assert len(deferred) == 30
    assert not any("cache_control" in tool for tool in deferred)
    assert sum("cache_control" in tool for tool in first["tools"]) == 1
    assert first["tools"] == second["tools"], "the request's tools never change, so the cache holds"
    [result] = [b for m in second["messages"] for b in m["content"] if b.get("type") == "tool_result"]
    assert {block["type"] for block in result["content"]} == {"tool_reference"}
    assert "mcp__weather__get_forecast" in {block["tool_name"] for block in result["content"]}


def _claude_code(tmp_path, wires, requests):
    """A model that is Claude Code giving these answers, one for each request; what it was sent goes to `requests`."""

    def cli(command, **kwargs):
        if command[-1] == "--version":
            return Outcome(0, "2.1.312 (Claude Code)\n", "")
        if command[-1] == "--help":
            return Outcome(0, " ".join(CONTRACT_OPTIONS), "")
        requests.append((command[command.index("--system-prompt") + 1], kwargs["input"]))
        said = {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "structured_output": wires[len(requests) - 1],
            "permission_denials": [],
        }
        return Outcome(0, json.dumps(said), "")

    executable = tmp_path / "claude"
    executable.write_text("#!/bin/sh\nexit 1\n")
    executable.chmod(0o700)
    policy = admission(max_requests=5, max_output_bytes=65_536)
    return fixture_model(executable, policy, FixtureVerifier(), lambda: policy, execute=cli)


def test_claude_code_is_told_a_found_tool_in_the_answer_and_its_system_text_stays(kernel, tmp_path):
    requests: list[tuple[str, str]] = []
    wires = [
        {"kind": "tool", "name": "search_tools", "arguments": {"queries": ["weather"]}, "text": None},
        {"kind": "tool", "name": "mcp__weather__get_forecast", "arguments": {"city": "Berlin"}, "text": None},
        {"kind": "text", "name": None, "arguments": None, "text": "Sunny."},
    ]
    model = _claude_code(tmp_path, wires, requests)
    servers = Servers(30)
    box = box_of(kernel, servers)
    offered = box.pydantic_tools(pictures=False, record=lambda *_: None)
    with box.answering():
        result = asyncio.run(Agent(model, tools=offered, capabilities=box.capabilities).run("Weather in Berlin?"))
    assert result.output == "Sunny."
    assert servers.called == ["get_forecast"]
    assert requests[0][0] == requests[1][0] == requests[2][0], "what stands in front never changes"
    assert "get_forecast" not in requests[0][0] + requests[0][1]
    assert "weather.get_forecast(city: string)" in requests[1][1]


FORECAST = {"name": "mcp__weather__get_forecast", "arguments": {"city": "Berlin"}}


@pytest.mark.parametrize("found", [True, False])
def test_claude_code_calls_a_tool_through_use_tool_only_once_it_was_found(kernel, tmp_path, found):
    requests: list[tuple[str, str]] = []
    look = {"kind": "tool", "name": "search_tools", "arguments": {"queries": ["weather"]}, "text": None}
    call = {"kind": "tool", "name": "use_tool", "arguments": FORECAST, "text": None}
    wires = [*([look] if found else []), call, {"kind": "text", "name": None, "arguments": None, "text": "Sunny."}]
    servers, refused = Servers(30), []
    box = box_of(kernel, servers)
    offered = box.pydantic_tools(pictures=False, record=lambda *_: None)
    agent = Agent(_claude_code(tmp_path, wires, requests), tools=offered, capabilities=box.capabilities)

    @agent.tool_plain
    def use_tool(name: str, arguments: dict[str, object]) -> str:
        refused.append((name, arguments))
        return "there is no such tool"

    with box.answering():
        asyncio.run(agent.run("Weather in Berlin?"))
    assert servers.called == (["get_forecast"] if found else [])
    assert refused == ([] if found else [(FORECAST["name"], FORECAST["arguments"])])


def test_what_tools_cost_is_four_characters_a_token():
    assert tokens_of("a" * 4, "b" * 8, {}) == 3


@pytest.mark.parametrize("count", [30, 300])
def test_what_a_request_carries_does_not_grow_with_the_connectors(kernel, monkeypatch, count):
    def carried(how: str, steps: list[tuple[str, dict]]) -> list[int]:
        """About the tokens of the tools of places, and of what finds them, in each request of a turn."""
        monkeypatch.setenv(SWITCH, how)
        box = box_of(kernel, Servers(count))
        offered = box.pydantic_tools(pictures=False, record=lambda *_: None)
        sizes: list[int] = []

        def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            sizes.append(
                sum(
                    tokens_of(tool.name, tool.description or "", tool.parameters_json_schema)
                    for tool in info.function_tools
                    if not tool.name.startswith("mcp__hz__")
                )
            )
            if len(sizes) <= len(steps):
                return ModelResponse(parts=[ToolCallPart(*steps[len(sizes) - 1])])
            return ModelResponse(parts=[TextPart("Done.")])

        with box.answering():
            asyncio.run(Agent(FunctionModel(model), tools=offered, capabilities=box.capabilities).run("Weather?"))
        return sizes

    every = carried("all", [])[0]
    monkeypatch.delenv(SWITCH)
    monkeypatch.setattr("heinzel.modules.heinzel._tool_search.too_many", lambda _costs: False)
    gateway = sum(
        tokens_of(tool.name, tool.description or "", tool.function_schema.json_schema)
        for tool in box_of(kernel, Servers(count)).pydantic_tools(pictures=False, record=lambda *_: None)
        if tool.name.startswith("mcp__external__")
    )
    before, after = carried("search", [("search_tools", {"queries": ["weather forecast"]})])
    print(f"TOKENS {count} tools: all loaded {every}, gateway {gateway}, search {before}, after a search {after}")  # noqa: T201 - read with -s
    assert before < 300
    assert after < 900 < every


def test_a_turn_with_a_cost_bound_can_search(kernel, tmp_path):
    current = CurrentUser(tmp_path / "identity")
    searched = ToolSearchReturnPart(
        content={"discovered_tools": [{"name": "mcp__weather__get_forecast"}]}, tool_call_id="one"
    )
    sent = []

    def answer(messages, _info):
        sent.append(messages)
        return ModelResponse([TextPart("Done.")])

    with current.local("cli"):
        repository = PersonalSessionRepository(current)
        session = SessionCrud(repository, lambda: SessionCosts(session_max_usd=2, message_max_usd=1))
        model = ReservedModel(
            FunctionModel(answer),
            repository,
            session.new_chat("new").session_id,
            "turn",
            message_cap=Decimal(1),
            max_requests=2,
            max_turn_tokens=3_000_000,
            max_turn_output_tokens=400,
            session_cap=Decimal(2),
            owner_cap=Decimal(2),
            now=lambda: CHECKED,
        )
        asyncio.run(model.request([ModelRequest(parts=[searched])], {"max_tokens": 100}, ModelRequestParameters()))
    assert len(sent) == 1
