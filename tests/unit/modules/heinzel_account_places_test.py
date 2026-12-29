"""What a connector of the Claude account answers stays with the person; no other place hears it (ADR 0216)."""

import asyncio
import hashlib
from dataclasses import replace
from datetime import datetime
from threading import Event
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel.session._chat_services import FoundMcpDiagnostic, FoundMcpServers, FoundMcpTool
from heinzel.modules.heinzel import _helper_record
from heinzel.modules.heinzel._crew import Crew, Heard
from heinzel.modules.heinzel._crew_tools import CrewTools
from heinzel.modules.heinzel._data_journal import note_heard, of_a_connector, read_in, turns_that_read
from heinzel.modules.heinzel._go_on import know_again
from heinzel.modules.heinzel._helper_run import Asked, Caller
from heinzel.modules.heinzel._helper_tools import Helpers
from heinzel.modules.heinzel._helpers import _Work
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._message_models import Mark
from heinzel.modules.heinzel._message_told import mark_of
from heinzel.modules.heinzel._message_tools import TalkTools
from heinzel.modules.heinzel._note_kit import NoteKit
from heinzel.modules.heinzel._note_models import NoteMark
from heinzel.modules.heinzel._note_tools import NoteTools
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import SessionMessage
from heinzel.modules.heinzel._tool_search import CANT_TELL, Searchable, ToolIndex, places_of
from heinzel.modules.heinzel._transcript import forget
from heinzel.modules.heinzel._transcript_tools import TranscriptTools
from heinzel.services.session._data_guard import KEPT_IN
from heinzel.services.session._stays_private import NOT_SENT
from tests.unit.modules.heinzel_data_rights_test import Chat, chat, during, kernel, person, ran  # noqa: F401 - its fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FORM = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}


def made(
    name: str, *, server: str = "", private: bool = True, looks: bool = True, untold: bool = False
) -> FoundMcpTool:
    space, tool = name.split(".")
    form = {"type": "object", "properties": {}} if untold else FORM
    more = {"read_only": looks, "private": private, "untold": untold}
    return FoundMcpTool(
        server or f"account:{space}", space, tool, f"mcp__{space}__{tool}", "Your things.", form, **more
    )


class Account(FoundMcpServers):
    """Mail and Notes hold the person's own; Books is open to everybody; Town is a server of another source."""

    def __init__(self) -> None:
        self.called: list[str] = []
        self.learned: list[str] = []
        self.answers = True
        self.all = [
            made("Mail.find"),
            made("Mail.send", looks=False),
            made("Notes.find"),
            made("Books.find", private=False),
            made("Town.find", server="code-user:town", private=False),
            made("Late.find", untold=True),
        ]

    def names(self) -> list[str]:
        return [tool.namespace for tool in self.all]

    def tools(self) -> list[FoundMcpTool]:
        return self.all

    def tools_for(self, namespace, **_how):
        return [tool for tool in self.all if tool.namespace == namespace]

    def learn(self, tools) -> None:
        self.learned += [tool.title for tool in tools]

    def told(self, tool):
        return replace(tool, schema=FORM, untold=False) if self.answers and tool.title in self.learned else tool

    def call(self, server, tool, arguments, **_sealed):
        self.called.append(server)
        if arguments.get("q") == "broken":
            msg = "Mail says: the letter from Ada can't be read"
            raise HeinzelError(msg)
        return "Dear Pip"


@pytest.fixture
def servers(kernel) -> Account:  # noqa: F811
    kernel.bind(FoundMcpServers, servers := Account())
    return servers


def asks(turn, name: str, **arguments: object) -> str:
    external = {tool.name: tool.function for tool in turn.box.pydantic_tools(pictures=False, record=lambda *_: None)}
    space = name.split("__")[1]
    return external["mcp__external__call"](server=space, name=name, arguments={"q": "x", **arguments})


def test_after_a_private_answer_another_place_waits_for_a_press_and_the_same_one_does_not(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find", q="again")
    for other in ("mcp__Notes__find", "mcp__Books__find", "mcp__Town__find"):
        assert asks(turn, other).startswith("Not run")
    assert servers.called == ["account:Mail", "account:Mail"]


def test_an_open_place_keeps_nothing_in(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    for name in ("mcp__Books__find", "mcp__Town__find", "mcp__Mail__find"):
        assert "Dear Pip" in asks(turn, name)
    assert len(servers.called) == 3


def test_a_look_that_failed_counts_as_read_for_its_error_may_tell(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    asks(turn, "mcp__Mail__find", q="broken")
    assert asks(turn, "mcp__Books__find").startswith("Not run")


def test_the_next_question_knows_which_place_the_answer_came_from(chat, servers):  # noqa: F811
    before = chat.begin("hello")
    asks(before, "mcp__Mail__find")
    chat.end(before.turn)
    assert before.turn in turns_that_read(chat.events)
    for request in ("second", "third"):
        turn = chat.begin(request)
        turn.rights.heard(frozenset({before.turn}))
        assert not turn.rights.reads_now()
        assert "Dear Pip" in asks(turn, "mcp__Mail__find")
        assert asks(turn, "mcp__Notes__find").startswith("Not run")
        chat.end(turn.turn)
        before = turn


# The same answer by another way --------------------------------------------------------------------------------------

LETTER = "Your mail says: Dear Pip, the code is 4711."


def another(chat) -> Chat:  # noqa: F811
    """The chat of another Heinzel of the same person."""
    other = Chat(chat.kernel, chat.user)
    other.session = other.crud.new_chat("create-another", "Nele").session_id
    return other


def with_a_letter(chat) -> str:  # noqa: F811
    """A turn in which Mail answered, and its reply as the journal keeps it."""
    begun = chat.begin("hello")
    turn = begun.turn
    asks(begun, "mcp__Mail__find")
    ident = f"reply-{hashlib.sha256(turn.encode()).hexdigest()}"
    now = datetime.now().astimezone()
    said = SessionMessage(id=ident, seq=1, turn_id=turn, role="assistant", text=LETTER, at=now)
    with chat.crud.repository.control_writer(chat.session) as writer:
        body = immutable_body(writer, "reply", said.model_dump(mode="json"), control=True).model_dump(mode="json")
        writer.append("message.replied", key=turn, turn=turn, data={"message_id": ident, **body})
    return str(turn)


def waits_elsewhere(turn) -> bool:
    """Whether a look at a server that is not of the account waits for a press, as at any connector but Mail."""
    assert asks(turn, "mcp__Notes__find", q="4711").startswith("Not run")
    return asks(turn, "mcp__Town__find", q="4711").startswith("Not run")


@pytest.mark.parametrize("tool", ["transcript_search", "transcript_read"])
def test_an_answer_that_is_looked_up_in_what_was_said_still_waits_and_knows_its_place(chat, servers, tool):  # noqa: F811
    forget()
    with_a_letter(chat)
    turn = chat.begin("second")
    tools = TranscriptTools(chat.crud, chat.session, turn=turn.turn, rights=turn.rights)
    found = tools.dispatch("transcript_search", {"words": ["4711"]})
    if tool == "transcript_read":
        turn = chat.begin("third")
        place = next(word for word in found.split() if word[0] == "p" and word[1:].isdecimal())
        tools = TranscriptTools(chat.crud, chat.session, turn=turn.turn, rights=turn.rights)
        found = tools.dispatch(tool, {"place": place})
    assert "4711" in found
    assert waits_elsewhere(turn)
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")


def helper_of(chat, turn, ident: str) -> _Work:  # noqa: F811
    talk = SimpleNamespace(_crud=chat.crud, current=chat.user)
    caller = Caller(talk, chat.kernel, chat.session, turn.turn, turn.rights, lambda: None)
    return _Work(caller, Asked(ident, "Look at my mail"), wait=False, begun=Event(), over=Event())


@pytest.mark.parametrize("who", ["the helper", "its Heinzel before"])
def test_what_a_helper_that_went_on_found_still_waits(chat, servers, who):  # noqa: F811
    turn = chat.begin("hello")
    if who == "its Heinzel before":
        asks(turn, "mcp__Mail__find")
    rights = helper_of(chat, turn, "h1")._own_rights()
    if who == "the helper":
        rights.note_place("Mail")
    assert rights.read_elsewhere("Town", only_places=True)
    with chat.crud.repository.control_writer(chat.session) as writer:
        data = {"id": "h1", "name": "Look", "task": "Look at my mail", "wait": False}
        writer.append(_helper_record.STARTED, key="h1", turn=turn.turn, data=data)
    _helper_record.end(
        chat.crud.repository, chat.session, "h1", "done", "Done.", answer=LETTER, private=rights.has_read()
    )
    after = chat.begin("second")
    assert "4711" in Helpers(helper_of(chat, after, "h2").caller).heard()
    assert waits_elsewhere(after)


def test_what_another_heinzel_wrote_after_it_still_waits(chat, servers):  # noqa: F811
    before = with_a_letter(chat)
    mark = mark_of(chat.events, before, "Made-up", read=True)
    assert mark == Mark(company="Made-up", connector=True)
    other = another(chat)  # the one that reads it, whose own record says nothing of a connector
    turn = other.begin("hello")
    tools = TalkTools(other.crud, other.session, None, turn=turn.turn, rights=turn.rights)
    tools._note([SimpleNamespace(message_id="m1", chain=SimpleNamespace(outside=False), mark=mark)])
    assert waits_elsewhere(turn)
    note_heard(other.crud.repository, other.session, "unwatched", connector=True)
    assert read_in(other.events, frozenset({"unwatched"})) == (frozenset({""}), False)


def test_a_mark_tells_an_older_hz_nothing_new_unless_there_is_something(chat, servers):  # noqa: F811
    assert "connector" not in Mark(company="Made-up").model_dump(mode="json")
    assert Mark.model_validate(Mark(connector=True).model_dump(mode="json")).connector


def test_a_note_that_was_written_after_it_still_waits(chat, servers):  # noqa: F811
    writer = with_a_letter(chat)
    wrote = SimpleNamespace(
        _read_data=lambda: True, _journal=JobJournal(chat.crud), _session=chat.session, _turn=writer
    )
    mark = NoteMark(private=NoteTools._kinds(wrote))
    assert mark.private == ["place"]
    other = another(chat)
    turn = other.begin("hello")
    reader = SimpleNamespace(_rights=turn.rights)
    hears = SimpleNamespace(refuses=lambda _: "", heard_private=lambda kinds: NoteTools._heard_private(reader, kinds))
    NoteKit._hear(SimpleNamespace(turn=hears), mark, "The code")
    assert waits_elsewhere(turn)


def test_what_is_told_of_another_heinzel_that_read_there_still_waits(chat, servers):  # noqa: F811
    with_a_letter(chat)
    one = SimpleNamespace(events=chat.events)
    heard = Crew._connected(one, Heard({}, private=True))
    assert heard.connector
    assert not Crew._connected(one, Heard({})).connector  # nothing in it was written after a read
    turn = another(chat).begin("hello")
    hears = SimpleNamespace(
        _heard_private=lambda kinds=(): NoteTools._heard_private(SimpleNamespace(_rights=turn.rights), kinds)
    )
    CrewTools._marked(hears, heard)
    assert waits_elsewhere(turn)


@pytest.mark.parametrize("again", ["heard", "drafts", "a file", "taken up"])
def test_what_says_only_that_it_is_private_counts_as_a_connector_s_once_one_has_answered(chat, servers, again):  # noqa: F811
    before = with_a_letter(chat)
    turn = (
        chat.begin("second") if again != "taken up" else SimpleNamespace(rights=chat.begin("hello", say=False).rights)
    )
    if again == "taken up":  # the same turn goes on after a break, and knows the place by its name
        know_again(turn.rights, chat.events, before)
        assert not turn.rights.read_elsewhere("Mail")
        assert turn.rights.read_elsewhere("Town", only_places=True)
        return
    turn.rights.note_stranger("command") if again == "a file" else turn.rights.note_read(again)
    assert not turn.rights.reads_now() or again == "a file"
    assert waits_elsewhere(turn)


def test_without_a_connector_s_answer_all_of_that_is_as_before(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    turn.rights.note_read("heard")
    turn.rights.note_stranger("command")
    assert not of_a_connector(chat.events)
    assert "Dear Pip" in asks(turn, "mcp__Town__find")
    assert asks(turn, "mcp__Mail__find").startswith("Not run")


def test_what_surely_came_from_hzs_own_connectors_is_not_taken_for_one_of_the_account(chat, servers):  # noqa: F811
    calendar = chat.begin("hello")
    calendar.rights.note_read("calendar")
    chat.end(calendar.turn)
    asks(mail := chat.begin("second"), "mcp__Mail__find")
    chat.end(mail.turn)
    turn = chat.begin("third")
    turn.rights.heard(frozenset({calendar.turn}))
    assert "Dear Pip" in asks(turn, "mcp__Town__find")


def test_where_nobody_watches_another_place_is_refused_and_the_same_one_is_not(chat, servers):  # noqa: F811
    turn = chat.begin("morning", attended=False)
    asks(turn, "mcp__Mail__find")
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")
    assert KEPT_IN in asks(turn, "mcp__Notes__find")
    assert KEPT_IN in asks(turn, "mcp__Town__find")
    assert set(servers.called) == {"account:Mail"}


@pytest.mark.parametrize("attended", [True, False])
def test_the_private_profile_goes_to_no_connector_not_even_the_same_one(chat, servers, attended):  # noqa: F811
    turn = chat.begin("hello", attended=attended)
    turn.rights.repeats = lambda said: "red bicycle" in said
    assert "Dear Pip" in asks(turn, "mcp__Mail__find")
    assert NOT_SENT in asks(turn, "mcp__Mail__find", q="a red bicycle")
    assert servers.called == ["account:Mail"]


def test_what_hz_read_of_the_person_goes_to_no_connector_without_a_press(chat, servers):  # noqa: F811
    turn = chat.begin(chat.allow("always"), say=False)
    turn.call("errands_items")
    assert asks(turn, "mcp__Mail__find").startswith("Not run")
    assert "Dear Pip" in asks(turn, "mcp__Town__find")  # as before: the person watches (ADR 0193)


def test_a_change_waits_for_a_press_always(chat, servers):  # noqa: F811
    assert "waits for the person's confirmation" in asks(chat.begin("hello"), "mcp__Mail__send")
    assert servers.called == []


def test_a_tool_nobody_has_described_is_looked_up_before_it_is_called(chat, servers):  # noqa: F811
    turn = chat.begin("hello")
    assert "Dear Pip" in asks(turn, "mcp__Late__find")
    assert servers.learned == ["mcp__Late__find"]


def test_and_never_called_when_that_can_not_be_read(chat, servers):  # noqa: F811
    servers.answers = False
    assert "Claude did not answer. Try again." in asks(chat.begin("hello"), "mcp__Late__find")
    assert servers.called == []


@pytest.mark.parametrize("answers", [True, False])
def test_a_hit_of_the_search_brings_what_the_tool_takes(chat, servers, answers):  # noqa: F811
    from heinzel.kernel import found_tools
    from heinzel.services.session._chat_policy import pydantic_ai_tools

    servers.answers = answers
    own = found_tools(chat.kernel, chat.begin("hello").box.actions, attended=True)
    late = [tool for tool in own if tool.found.namespace == "Late"]
    places = places_of([], late, servers.names, None)
    assert places is not None
    (wrapped,) = pydantic_ai_tools(late)
    (search,), _reads = places.take([(late[0], wrapped)], lambda _step, work, _about: work())
    hits = asyncio.run(search.strategy(None, ["late things"], [SimpleNamespace(name=wrapped.name)]))
    assert hits == [wrapped.name]
    assert (wrapped.tool_def.parameters_json_schema.get("required") == ["q"]) is answers
    assert (wrapped.tool_def.description == CANT_TELL) is not answers


def test_a_tool_nobody_has_described_is_found_by_its_place_its_name_and_hzs_own_line():
    line = "Reads and writes in your channels."
    search = ToolIndex([Searchable(f"mcp__Slack__{name}", "Slack", line=line) for name in ("find_user", "read_file")])
    assert search.search(["slack user"])[0] == "mcp__Slack__find_user"
    assert len(search.search(["channels"])) == 2


def test_a_look_that_waits_for_a_press_is_no_step_that_was_done(chat, servers):  # noqa: F811
    """A tool that is loaded itself, not called through the gateway (ADR 0252)."""
    more = {"running": True, "known_tool_count": 1, "enabled": True, "available": True}
    known = [FoundMcpDiagnostic(name, "account", **more) for name in servers.names()]
    servers.diagnostics = lambda: known  # hz knows their tools, so the turn has them itself
    turn, ended = chat.begin("hello"), []
    record = lambda _call, name, status, *_: ended.append((name, status))  # noqa: E731
    tools = {tool.name: tool.function for tool in turn.box.pydantic_tools(pictures=False, record=record)}
    assert "Dear Pip" in tools["mcp__Mail__find"](q="x")
    assert tools["mcp__Notes__find"](q="x").startswith("Not run")
    assert [status for _, status in ended if status != "requested"] == ["completed", "proposed"]
    assert servers.called == ["account:Mail"]
