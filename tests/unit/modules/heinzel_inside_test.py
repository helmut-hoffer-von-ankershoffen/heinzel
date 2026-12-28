"""What a person sees when they look inside a chat: what it cost, and what the Heinzel can use there."""

from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel.session._chat_services import FoundMcpServers, FoundMcpTool
from heinzel.modules.heinzel._chat_tools import tool_places
from heinzel.modules.heinzel._inside import TYPICAL, ChatSums, price_levels
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_access import TalkModel, not_for_talks
from heinzel.modules.heinzel._turn_use import TurnUse
from tests.unit.modules.long_turn_test import desk, finish, look, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_stop_test import run  # noqa: F401 - a fixture
from tests.unit.modules.turn_summary_test import talk  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def events(talk):  # noqa: F811
    return talk.crud.repository.control_read(talk.session).events


def test_the_sum_reads_each_answer_once(talk, monkeypatch):  # noqa: F811
    read = []
    whole = SessionCrud.read_message

    def counted(self, session, event):
        read.append(event.seq)
        return whole(self, session, event)

    monkeypatch.setattr(SessionCrud, "read_message", counted)
    sums = ChatSums()
    talk.turn(0)
    first = sums.of(talk.crud, talk.session, events(talk)).so_far
    assert (first.messages, first.answers) == (2, 1)
    assert first.since is not None
    talk.turn(1)
    read.clear()
    second = sums.of(talk.crud, talk.session, events(talk)).so_far
    assert (second.messages, second.answers) == (4, 2)
    assert len(read) == 1
    assert sums.of(talk.crud, talk.session, events(talk)).so_far == second


def test_a_level_costs_what_the_last_answers_were_like(monkeypatch):
    asked = []

    def price(model, prices, *counts):
        asked.append((model, prices, counts))
        return 0.01

    monkeypatch.setattr("heinzel.services.ai._spent.price_of_counts", price)
    models = {
        "low": TalkModel("claude-sonnet-5-6", "Claude Sonnet 5.6", None, named=True),
        "auto": TalkModel("claude-sonnet-5-6", "Claude Sonnet 5.6", None, named=False),
    }
    used = [
        TurnUse(requests=1, input_tokens=100, cache_read_tokens=10, cache_write_tokens=4, output_tokens=40),
        TurnUse(requests=1, input_tokens=300, cache_read_tokens=30, cache_write_tokens=0, output_tokens=60),
    ]
    levels = price_levels(models, used)
    assert [(each.level, each.named, each.about_usd) for each in levels] == [("low", True, 0.01), ("auto", False, 0.01)]
    assert {counts for _model, _prices, counts in asked} == {(200, 20, 2, 50)}
    asked.clear()
    price_levels(models, [])
    assert {counts for _model, _prices, counts in asked} == {TYPICAL}


def test_quick_never_brings_the_model_that_is_kept_from_talks():
    assert not_for_talks("claude-haiku-4-5")
    assert not not_for_talks("claude-sonnet-5-6")


class Servers:
    """Two servers a person connected; only the wanted one is asked for its tools."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def names(self) -> list[str]:
        return ["recipes", "trains"]

    def diagnostics(self):
        row = {"enabled": True, "known_tool_count": 38, "title": None}
        return [SimpleNamespace(namespace="trains", **row), SimpleNamespace(namespace="recipes", **row)]

    def tools_for(self, name: str) -> list[FoundMcpTool]:
        self.asked.append(name)
        here = {"server": "Recipes", "namespace": name, "schema": {}, "title": ""}
        return [
            FoundMcpTool(name="find", description="Find a recipe. For the AI.", read_only=True, **here),
            FoundMcpTool(name="add", description="Add a recipe (use with care)", read_only=False, **here),
        ]


def test_what_it_can_use_comes_by_place_and_opens_no_server_unasked(make_kernel):
    kernel = make_kernel(builtins=True)
    servers = Servers()
    kernel.bind(FoundMcpServers, servers)
    current = kernel.resolve(CurrentUser)
    with current.local("cli"):
        crud = kernel.resolve(SessionCrud)
        session = crud.new_chat("create", "Pip").session_id
        places = {each.place: each for each in tool_places(kernel, current, crud, session).places}
        assert servers.asked == []
        assert places["mcp:recipes"].count == 38
        assert all(not each.tools for each in places.values())
        assert places["heinzels"].connected is False
        named = tool_places(kernel, current, crud, session, "mcp:recipes").places
        assert servers.asked == ["recipes"]
        tools = next(each for each in named if each.place == "mcp:recipes").tools
        assert [(each.title, each.does) for each in tools] == [("Find a recipe", "reads"), ("Add a recipe", "asks")]
        with pytest.raises(HeinzelError):
            tool_places(kernel, current, crud, "hz-ZZZZZZZZZZZZZZZZZZZZZZZZZZ")
