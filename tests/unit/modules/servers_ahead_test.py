"""A chat that a person opens starts the MCP servers its Heinzel used last, and no other (ADR 0197)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import OperationLet
from heinzel.modules import heinzel
from heinzel.modules.heinzel import _level_operations, _servers_ahead
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.modules.system.claude import ClaudeService, _connections
from heinzel.modules.system.claude._client import McpClientError
from heinzel.modules.system.claude._wake import wake
from heinzel.services.session._tool_places import McpPlaces
from heinzel.testing import process_hang
from tests.unit.modules.claude_servers_stay_test import WORDS, Desk, names
from tests.unit.modules.heinzel_job_runs_test import house

__all__ = ["house"]

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)


@pytest.fixture
def desk(tmp_path) -> Iterator[Desk]:
    desk = Desk(tmp_path)
    desk.has(words={}, numbers={})
    yield desk
    for each in desk.made:
        each.stop_all()


def _woken(servers, *wanted: str) -> int:
    threads = wake(servers, frozenset(wanted))
    for thread in threads:
        thread.join(process_hang())
        assert not thread.is_alive()
    return len(threads)


def _running(servers) -> set[str]:
    return {row.name for row in servers.status() if row.running}


# ------------------------------------------------------------------------------------------------ which can be started


def test_only_the_named_server_runs_and_the_question_starts_none(desk):
    names(desk.process())
    service, before = desk.process(service=True), len(desk.seen("start"))
    assert _woken(service, "words", "gone") == 1
    assert _running(service) == {"words"}
    assert _woken(service, "words") == 1
    assert service.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")
    assert len(desk.seen("start")) == before + 1


def test_a_server_hz_does_not_know_or_that_was_switched_off_stays_off(desk):
    service = desk.process(service=True)
    assert _woken(service, "words") == 0  # it never said what it offers
    names(desk.process())
    ClaudeService(desk.home, desk.store).switch(WORDS, on=False)
    assert _woken(service, "words") == 0


def test_another_program_behind_the_name_is_not_started(desk):
    names(desk.process())
    desk.has(words={"FAKE_MCP_AFTER": "counts"}, numbers={})
    assert _woken(desk.process(service=True), "words", "numbers") == 1


def test_one_that_does_not_start_is_not_tried_again_ahead_but_by_the_question(desk, monkeypatch):
    names(desk.process())
    service = desk.process(service=True)
    real = _connections.StdioClient.start

    def fails(_client) -> None:
        msg = "The MCP server words did not start"
        raise McpClientError(msg)

    monkeypatch.setattr(_connections.StdioClient, "start", fails)
    assert _woken(service, "words") == 1
    assert _running(service) == set()
    monkeypatch.setattr(_connections.StdioClient, "start", real)
    assert _woken(service, "words") == 0
    assert service.call(WORDS, "lookup", {"word": "a"}).startswith("lookup:")  # no pause holds it up


def test_one_that_waits_for_a_sign_in_is_left_alone(desk):
    names(desk.process())
    service = desk.process(service=True)
    service.sign_ins = SimpleNamespace(waits=lambda _launch: True)
    assert _woken(service, "words") == 0


def test_an_hz_without_places_wakes_none():
    assert McpPlaces().wake(frozenset({"words"})) is None


# ------------------------------------------------------------------------------------------------ which were used last


def _call(server: str, name: str, *, days: float = 0, status: str = "completed", tool: str = "") -> SimpleNamespace:
    data = {"tool": tool or activity_name(f"mcp__{server}__{name}"), "status": status, "about": f"{server} {name}"}
    return SimpleNamespace(kind="interactive.tool", ts=NOW - timedelta(days=days), data=data)


def test_the_newest_come_first_and_the_old_the_failed_and_the_searches_do_not_count():
    events = [
        _call("long-ago", "read", days=8),
        _call("Library_2", "find_book", days=3),
        _call("weather", "now", days=2),
        _call("broken", "read", days=1, status="failed"),
        _call("tram", "times", days=1, tool="mcp:external-search"),
        _call("weather", "now"),
        SimpleNamespace(kind="interactive.tool", ts=NOW, data={"tool": "hz:web-fetch", "status": "completed"}),
        SimpleNamespace(kind="message.accepted", ts=NOW, data={}),
    ]
    assert _servers_ahead.used_last(events, NOW) == ["weather", "Library_2"]


def test_three_at_most():
    events = [_call(f"server{number}", "read") for number in range(5)]
    assert _servers_ahead.used_last(events, NOW) == ["server4", "server3", "server2"]


# ------------------------------------------------------------------------------------------------ when


class Places(McpPlaces):
    def __init__(self, current: CurrentUser) -> None:
        self.current, self.woken = current, []

    def servers(self, places):
        return frozenset({"weather"}) if "mcp-1" in places else frozenset()

    def wake(self, names):
        self.woken.append((set(names), self.current.context().authentication))


@pytest.fixture
def places(house, monkeypatch):
    monkeypatch.setattr(_servers_ahead, "_looked", {})
    return Places(house.chat.current)


def _kernel(places) -> SimpleNamespace:
    return SimpleNamespace(provides=lambda _kind: places is not None, resolve=lambda _kind: places)


def _wake(house, places) -> bool:
    thread = _servers_ahead.wake_servers(_kernel(places), house.crud, house.session)
    if thread is not None:
        thread.join(process_hang())
        assert not thread.is_alive()
    return thread is not None


def _used(house, server: str, name: str) -> None:
    data = {
        "tool": activity_name(f"mcp__{server}__{name}"),
        "status": "completed",
        "about": f"{server} {name}",
    }
    with house.crud.repository.control_writer(house.session) as writer:
        writer.append("interactive.tool", key=f"turn-direct-{server}-completed", turn="turn", data=data)


def test_what_this_heinzel_used_is_started_once_as_the_person_who_looks(house, places):
    _used(house, "weather", "now")
    _used(house, "library", "find")
    assert _wake(house, places)
    assert not _wake(house, places)  # the page asks again with each look at its window
    assert places.woken == [({"weather", "library"}, house.chat.current.context().authentication)]


def test_what_is_off_in_this_chat_is_not_started(house, places):
    _used(house, "weather", "now")
    with house.crud.repository.control_writer(house.session) as writer:
        writer.append("chat.place-switched", data={"place": "mcp-1", "on": False})
    assert _wake(house, places)
    assert places.woken == []


def test_a_heinzel_that_used_none_a_retired_one_and_an_hz_without_places_start_nothing(house, places, monkeypatch):
    assert _wake(house, places)
    _used(house, "weather", "now")
    monkeypatch.setattr(_servers_ahead, "_looked", {})
    monkeypatch.setattr(_servers_ahead, "is_retired", lambda _events: True)
    assert _wake(house, places)
    assert not _wake(house, None)
    assert places.woken == []


def test_what_fails_is_left_to_the_question(house, places, monkeypatch):
    def fails(_names):
        msg = "The list of places can't be read"
        raise HeinzelError(msg)

    _used(house, "weather", "now")
    monkeypatch.setattr(places, "wake", fails)
    assert _wake(house, places)


@pytest.mark.parametrize("app", [True, False])
def test_only_a_chat_opened_in_the_app_starts_them(house, monkeypatch, app):
    begun = []
    monkeypatch.setattr(_level_operations, "is_in_the_app", lambda _current: app)
    monkeypatch.setattr(_level_operations, "load_ahead", lambda *_: None)
    monkeypatch.setattr(_level_operations, "wake_servers", lambda _kernel, _crud, session: begun.append(session))
    operations = {let.name: let.func for let in heinzel.module.lets if isinstance(let, OperationLet)}
    operations["level"](house.chat, house.crud, None, house.session)
    assert begun == ([house.session] if app else [])
