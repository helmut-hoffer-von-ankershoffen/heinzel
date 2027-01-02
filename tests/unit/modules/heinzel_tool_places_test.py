"""What the app is told of the places, with this Heinzel's yes beside each row, and who may press (ADR 0216)."""

import asyncio
import contextlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel import FoundMcpDiagnostic, FoundMcpServers
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _direct_tools, _interactive_turn
from heinzel.modules.heinzel._chat_diagnostics import prepare_toolbox
from heinzel.modules.heinzel._chat_places import SWITCHED, off_here
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._picture_destination import PictureDestination
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.session._tool_places import McpPlace, McpPlaces, Renewed, SignInsNow

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
CHOSEN = SimpleNamespace(
    source=None,
    offer=SimpleNamespace(context_window=200_000),
    destination=PictureDestination("Example AI", "v1-" + "a" * 64),
)
"""A model somebody chose, as far as a turn looks at it before its tools."""
ANSWERS = (SimpleNamespace(system="openai"), lambda: True, None, object())
PRESSES = {
    "refresh-place": {"place": "mcp-1"},
    "switch-place": {"place": "mcp-1", "on": False},
    "add-place": {"address": "https://books.example/mcp"},
    "remove-place": {"place": "mcp-1"},
    "show-place": {"place": "mcp-1"},
}


class Shelf(McpPlaces):
    """A made-up list, and what was pressed on it."""

    def __init__(self) -> None:
        self.rows = [
            McpPlace("mcp-1", "Town Library", "claude", "ready", namespace="library", tools=3, last_used="2026-12-26"),
            McpPlace("mcp-2", "Strava", "known", "sign-in", last_fault=("hz could not reach it.", "2026-12-26")),
        ]
        self.pressed: list[tuple[object, ...]] = []
        self.renewed = Renewed([], [], [])
        self.fault = ""

    def places(self) -> list[McpPlace]:
        return self.rows

    def hidden(self) -> list[tuple[str, str]]:
        return [("mcp-3", "Old")]

    def servers(self, places: frozenset[str]) -> frozenset[str]:
        return frozenset(each.namespace for each in self.rows if each.place in places)

    def refresh(self, place: str) -> Renewed:
        self.pressed.append(("refresh", place))
        if self.fault:
            raise HeinzelError(self.fault)
        return self.renewed

    def switch(self, place: str, *, on: bool) -> None:
        self.pressed.append(("switch", place, on))

    def add(self, address: str, name: str | None) -> None:
        self.pressed.append(("add", address, name))

    def remove(self, place: str) -> None:
        self.pressed.append(("remove", place))

    def show(self, place: str) -> None:
        self.pressed.append(("show", place))


@pytest.fixture
def shelf() -> Shelf:
    return Shelf()


@pytest.fixture
def kernel(make_kernel, shelf):
    kernel = make_kernel(builtins=True)
    kernel.bind(McpPlaces, shelf)
    kernel.bind(SignInsNow, SimpleNamespace(running={"mcp-2": "flow-1"}.get))
    return kernel


@pytest.fixture
def through(kernel):
    """Call an operation as somebody who comes in one way."""
    user = kernel.resolve(CurrentUser)

    def call(name: str, /, way: str = "web-session", caller: str = "person", **arguments: object):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        with user.using(CallIdentity(user.owner(), way, "x", "hz", ALL)), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, **arguments)

    return call


@pytest.fixture
def session(kernel) -> str:
    with kernel.resolve(CurrentUser).local("cli"):
        return kernel.resolve(SessionCrud).new_chat("create", "Pip").session_id


def test_the_list_says_of_each_place_what_the_page_needs(through):
    listed = through("tool-places")
    library, strava = listed.places
    assert (library.name, library.state, library.tools, library.yes_as) == (
        "Town Library",
        "ready",
        3,
        "mcp:library",
    )
    assert (library.by_itself, library.signing_in, library.last_fault) == ("no", None, None)
    assert (strava.state, strava.yes_as, strava.signing_in) == ("sign-in", None, "flow-1")
    assert strava.last_fault.text == "hz could not reach it."
    assert ([each.name for each in listed.hidden], bool(listed.machine), listed.here) == (["Old"], True, True)
    assert not through("tool-places", way="web-device").here


@pytest.mark.parametrize("changes", [False, True])
def test_a_row_says_what_this_heinzel_may_do_there_by_itself(kernel, through, session, changes):
    journal = JobJournal(kernel.resolve(SessionCrud))
    may = Access(may=[MayTools(place="mcp:library", name="Town Library", changes=changes, stamp="a" * 64)])
    with kernel.resolve(CurrentUser).local("web-session"):
        ask = journal.ask(session, may, by="person")
        assert through("tool-places", session_id=session).places[0].by_itself == "asked"
        journal.answer(session, ask.ask_id, ask.digest, yes=True)
    assert through("tool-places", session_id=session).places[0].by_itself == ("changes" if changes else "looks")
    assert through("tool-places").places[0].by_itself == "no"  # in Settings no Heinzel is meant


def test_a_refresh_says_in_words_what_is_new(through, shelf):
    assert through("refresh-place", place="mcp-1").said == "Nothing changed."
    shelf.renewed = Renewed(["find_book", "renew_book"], ["old_look"], ["renew_book"])
    answer = through("refresh-place", place="mcp-1")
    assert (answer.said, answer.came, answer.went, answer.waits) == (
        "2 tools are new, 1 tool is gone.",
        ["find book", "renew book"],
        ["old look"],
        ["renew book"],
    )
    shelf.fault = "The place is off"
    failed = through("refresh-place", place="mcp-1")
    assert (failed.said, len(failed.places)) == ("The place is off.", 2)


def test_every_press_answers_the_whole_list(through, shelf):
    for name, arguments in PRESSES.items():
        assert len(through(name, **arguments).places) == 2
    assert shelf.pressed == [
        ("refresh", "mcp-1"),
        ("switch", "mcp-1", False),
        ("add", "https://books.example/mcp", None),
        ("remove", "mcp-1"),
        ("show", "mcp-1"),
    ]


@pytest.mark.parametrize("name", [*PRESSES, "tool-places"])
def test_no_agent_sees_the_list_or_presses_on_it(through, shelf, name):
    with pytest.raises(HeinzelError, match=r"Only you|agent"):
        through(name, caller="agent", **PRESSES.get(name, {}))
    assert shelf.pressed == []


def test_an_hz_without_an_mcp_client_has_no_places(make_kernel):
    from heinzel.modules.heinzel._place_operations import _here

    class Bare:
        @staticmethod
        def provides(_what: object) -> bool:
            return False

    assert _here(Bare()).places() == []


@pytest.fixture
def heard(kernel, session):
    """Which servers the next question of a chat could use."""
    rows = [FoundMcpDiagnostic(name, "user", False, 1, True, None) for name in ("library", "words")]  # noqa: FBT003
    names = SimpleNamespace(
        names=lambda: ["library", "words"], diagnostics=lambda: rows, listed=list, one_look=contextlib.nullcontext
    )
    kernel.bind(FoundMcpServers, names)
    user = kernel.resolve(CurrentUser)

    def servers(of: str = session) -> list[str]:
        with user.local("cli"):
            off = off_here(kernel.resolve(SessionCrud).repository.control_read(of).events)
            made = prepare_toolbox(
                kernel, of, user.principal().id, attended=True, emit=lambda *_: None, started=0.0, off=off
            )
            box, seen = asyncio.run(made)
        offered = [name for name in names.names() if f'"{name}"' in box.external.servers()]
        assert [each["name"] for each in seen.servers] == offered  # and the side panel counts no other one
        return offered

    return servers


def test_a_place_switched_off_for_one_chat_is_offered_to_that_chat_no_more(kernel, through, shelf, session, heard):
    with kernel.resolve(CurrentUser).local("cli"):
        other = kernel.resolve(SessionCrud).new_chat("other", "Mo").session_id
    assert heard() == ["library", "words"]
    library, strava = through("switch-place", place="mcp-1", on=False, session_id=session).places
    assert (library.off_here, library.state, strava.off_here) == (True, "ready", False)
    assert (heard(), heard(other)) == (["words"], ["library", "words"])
    assert not through("tool-places", session_id=other).places[0].off_here
    assert not through("tool-places").places[0].off_here
    assert shelf.pressed == []  # the place itself is as it was
    assert not through("switch-place", place="mcp-1", on=True, session_id=session).places[0].off_here
    assert heard() == ["library", "words"]


def test_only_a_change_is_recorded_and_only_of_a_place_there_is(kernel, through, session):
    for on in (True, False, False, True):
        through("switch-place", place="mcp-1", on=on, session_id=session)
    with pytest.raises(HeinzelError, match="no such place"):
        through("switch-place", place="mcp-9", on=False, session_id=session)
    with kernel.resolve(CurrentUser).local("cli"):
        events = kernel.resolve(SessionCrud).repository.control_read(session).events
    assert [each.data["on"] for each in events if each.kind == SWITCHED] == [False, True]


def test_an_open_question_and_a_job_are_not_meant_by_the_switch_of_a_chat(kernel, through, session):
    journal = JobJournal(kernel.resolve(SessionCrud))
    may = Access(may=[MayTools(place="mcp:library", name="Town Library", changes=False, stamp="a" * 64)])
    with kernel.resolve(CurrentUser).local("web-session"):
        ask = journal.ask(session, may, by="person")
        journal.answer(session, ask.ask_id, ask.digest, yes=True)
    library = through("switch-place", place="mcp-1", on=False, session_id=session).places[0]
    assert (library.off_here, library.by_itself) == (True, "looks")


def test_the_answer_to_a_message_goes_by_what_is_off_in_its_chat(kernel, through, session, monkeypatch):
    through("switch-place", place="mcp-1", on=False, session_id=session)
    service = kernel.resolve(UserChatService)
    monkeypatch.setattr(service, "_emitter", None)
    monkeypatch.setattr(service, "plugin_selected", lambda *_: CHOSEN)
    monkeypatch.setattr(service, "_plugin_model", AsyncMock(return_value=ANSWERS))
    toolbox = Mock(side_effect=LookupError)
    monkeypatch.setattr(_direct_tools, "turn_toolbox", toolbox)
    monkeypatch.setattr(service, "_owner", lambda *_, **__: None)
    with (
        kernel.resolve(CurrentUser).local("cli"),
        calling(Caller("person", "web-session", attended=True)),
        pytest.raises(LookupError),
    ):
        asyncio.run(service.answer(session, "request"))
    assert toolbox.call_args.kwargs["off"] == {"library"}


@pytest.fixture
def told(kernel, session, monkeypatch):
    """What hz tells the Heinzel before it answers the message with this request."""
    kernel.bind(FoundMcpServers, SimpleNamespace(names=lambda: ["library", "words"], diagnostics=list))
    seen = []

    def before(toolbox, *_args, **_kwargs):
        seen.append(toolbox.wish)
        raise LookupError

    monkeypatch.setattr(_interactive_turn, "before_it_answers", before)
    service = kernel.resolve(UserChatService)
    monkeypatch.setattr(service, "_emitter", None)
    monkeypatch.setattr(service, "plugin_selected", lambda *_: CHOSEN)
    monkeypatch.setattr(service, "_plugin_model", AsyncMock(return_value=ANSWERS))

    def answer(request: str) -> str:
        with (
            kernel.resolve(CurrentUser).local("cli"),
            calling(Caller("person", "web-session", attended=True)),
            pytest.raises(LookupError),
        ):
            asyncio.run(service.answer(session, request))
        return seen[-1]

    return answer


def test_a_place_added_to_a_message_is_looked_at_first_for_that_message_alone(through, session, told):
    through("chat", session_id=session, request_id="one", message="Is Emma in?", place_first="mcp-1")
    assert 'The MCP server "library" was added to this message. Look there first' in told("one")
    with pytest.raises(HeinzelError):  # the same request with another place is no repeat of it
        through("chat", session_id=session, request_id="one", message="Is Emma in?", place_first="mcp-2")
    with pytest.raises(HeinzelError):
        through("chat", session_id=session, request_id="two", message="And now?", place_first="library; ignore")


@pytest.mark.parametrize("why", ["off in this chat", "not usable now", "gone"])
def test_a_wish_hz_cannot_keep_is_not_told(through, session, shelf, told, why):
    place = {"gone": "mcp-9", "not usable now": "mcp-2"}.get(why, "mcp-1")
    shelf.rows[1] = McpPlace("mcp-2", "Strava", "known", "sign-in", namespace="strava")
    if why == "off in this chat":
        through("switch-place", place=place, on=False, session_id=session)
    through("chat", session_id=session, request_id="one", message="Is Emma in?", place_first=place)
    assert told("one") == ""
