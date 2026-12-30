"""What a person sees when they look inside a chat: what it cost, and what the Heinzel can use there."""

from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel.session._chat_services import FoundMcpServers, FoundMcpTool
from heinzel.modules.heinzel._chat_tools import tool_places
from heinzel.modules.heinzel._inside import TYPICAL, ChatSoFar, ChatSums, price_levels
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


def used(model, fresh, cached=0, stored=0):
    return TurnUse(
        requests=1,
        model=model,
        input_tokens=fresh,
        cache_read_tokens=cached,
        cache_write_tokens=stored,
        output_tokens=9,
    )


def summed(talk, monkeypatch, *each):  # noqa: F811
    """What the sum says of the token cache after one answer for each of these."""
    whole, rest = SessionCrud.read_message, iter(each)
    said = {}

    def read(self, session, event):
        said.setdefault(event.seq, next(rest, None))
        return whole(self, session, event).model_copy(update={"used": said[event.seq]})

    for number in range(len(each)):
        talk.turn(number)
    monkeypatch.setattr(SessionCrud, "read_message", read)
    return ChatSums().of(talk.crud, talk.session, events(talk)).so_far


def test_the_token_cache_counts_what_was_read_from_it_anew_and_stored(talk, monkeypatch):  # noqa: F811
    so_far = summed(talk, monkeypatch, used("a", 100, 0, 900), used("a", 5, 1000, 20), used("a", 700))
    assert so_far.answers == 3
    assert so_far.cache.model_dump() == {
        "answers": 3,  # the last one says zeros, and its AI has told figures before
        "used": 1,
        "cached_tokens": 1000,
        "new_tokens": 1725,
        "stored_tokens": 920,
    }


def test_answers_that_say_nothing_of_a_cache_are_left_out_of_its_sum(talk, monkeypatch):  # noqa: F811
    so_far = summed(talk, monkeypatch, None, used("silent", 5000), used("a", 10, 90), used("silent", 5000))
    assert so_far.answers == 4
    assert (so_far.cache.answers, so_far.cache.cached_tokens, so_far.cache.new_tokens) == (1, 90, 10)


def test_an_answer_stopped_before_its_ai_said_a_word_is_no_figure_of_a_cache(talk, monkeypatch):  # noqa: F811
    """hz takes the most it can have been, as if a cache had kept it all, and names no model."""
    assert summed(talk, monkeypatch, used(None, 0, 0, 10_000)).cache is None


def test_a_chat_without_figures_of_a_cache_has_none(talk, monkeypatch):  # noqa: F811
    assert summed(talk, monkeypatch, None, used("silent", 5000)).cache is None


def test_a_chat_summed_by_an_older_hz_is_still_read():
    old = {"messages": 2, "answers": 1, "since": None, "seconds": 3, "cost_usd": 0, "covered_usd": 0, "unpriced": 0}
    assert ChatSoFar.model_validate(old).cache is None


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
