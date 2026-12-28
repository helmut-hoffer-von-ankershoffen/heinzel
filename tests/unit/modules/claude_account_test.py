"""The connectors of the person's Claude account, used through a made-up Claude Code (ADR 0216)."""

import json
import stat
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel import FOUND_MODULE, ChatToolError, FoundMcpTool, ProposedCall
from heinzel.modules.system.claude._account import AccountHouse, program_in
from heinzel.modules.system.claude._account_list import FILE, SAYS
from heinzel.modules.system.claude._account_session import FORBIDDEN, called
from heinzel.modules.system.claude._catalogue import CONNECT, OFFERS
from heinzel.modules.system.claude._places import PlacesHere
from heinzel.modules.system.claude._wake import wake
from heinzel.modules.system.runner.chat._found_call import called as press
from heinzel.services.session._chat_policy import FoundTool
from heinzel.spec._outcomes import nobody_knows
from heinzel.testing import scaled
from tests._fake_claude_code import connector, put, seen
from tests.unit.modules.claude_places_test import asked, here, row  # noqa: F401 - a fixture
from tests.unit.modules.claude_servers_stay_test import Desk, until

pytestmark = pytest.mark.unit

GMAIL = connector("Gmail", "https://gmailmcp.googleapis.com/mcp/v1", find=True, send=False)
SLACK = connector("Slack", "https://mcp.slack.com/mcp", look=True, post=False)
BANK = connector("My Bank", "https://bank.example/mcp?key=made-up-key", read=True)


@pytest.fixture
def desk(tmp_path) -> Iterator[Desk]:
    desk = Desk(tmp_path)
    desk.home.mkdir()
    yield desk
    for each in desk.made:
        each.stop_all()


def with_account(desk: Desk, *, service: bool = False) -> PlacesHere:
    places = here(desk, service=service)
    places._servers.use_account()
    if not service:
        places._servers.account.house.read_now()
    return places


def tool(places: PlacesHere, title: str) -> FoundMcpTool:
    (found,) = [each for each in places._servers.tools() if each.title == title]
    return found


def test_the_connectors_of_the_account_are_listed_by_their_names_and_stay_off(desk):
    put(
        desk.home,
        GMAIL,
        SLACK,
        BANK,
        connector("Zoom for Claude", "https://mcp.zoom.us/mcp/zoom/streamable", "needs-auth"),
    )
    places = with_account(desk)
    assert [(row(places, name).state, row(places, name).source) for name in ("Gmail", "Slack", "My Bank")] == [
        ("off", "account")
    ] * 3
    zoom = row(places, "Zoom for Claude")
    assert (zoom.state, zoom.why, zoom.link) == ("in-claude", "Zoom for Claude needs a new sign-in in Claude.", CONNECT)
    assert [each.name for each in places.places()].count("Gmail") == 1
    assert "Zoom" not in {each.name for each in places.places()}
    assert places._servers.tools() == []
    assert places.account().could == 3
    assert seen(desk.home, "call") == []


def test_one_press_switches_all_on_and_each_can_be_switched_off_again(desk):
    put(desk.home, GMAIL, SLACK, connector("Zoom", "https://mcp.zoom.us/mcp/zoom/streamable", "needs-auth"))
    places = with_account(desk)
    places.use_account()
    assert {each.name for each in places.places() if each.state == "signed-in"} == {"Gmail", "Slack"}
    assert places.account().could == 0
    places.switch(row(places, "Slack").place, on=False)
    assert row(places, "Slack").state == "off"
    assert {each.namespace for each in places._servers.tools()} == {"Gmail"}


def test_the_same_press_switches_on_what_is_open_to_all_and_hz_asks_that_itself(desk, asked):  # noqa: F811
    pubmed = connector("PubMed", "https://pubmed.mcp.claude.com/mcp", find=True)
    put(desk.home, GMAIL, pubmed)
    places = with_account(desk)
    assert places.account().could == 2
    places.use_account()
    assert places.account().could == 0
    assert row(places, "PubMed").source == "known"
    assert row(places, "PubMed").state not in {"off", "sign-in"}
    places.switch(row(places, "PubMed").place, on=False)
    assert places.account().could == 1
    places.remove(row(places, "PubMed").place)
    assert places.account().could == 0


def test_hz_remembers_names_and_marks_and_no_address(desk):
    put(desk.home, BANK)
    with_account(desk)
    kept = desk.store.path.parent / FILE
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert "made-up-key" not in kept.read_text()
    assert json.loads(kept.read_text())["connectors"][0]["tools"] == [{"name": "read", "looks": True}]


def test_a_look_runs_in_one_session_that_reaches_only_what_is_on(desk):
    put(desk.home, GMAIL, SLACK, BANK)
    places = with_account(desk)
    for name in ("Gmail", "Slack"):
        places.switch(row(places, name).place, on=True)
    for title in ("mcp__Gmail__find", "mcp__Slack__look"):
        found = tool(places, title)
        assert found.read_only
        assert "says" in places._servers.call(found.server, found.name, {"q": "x"})
    _listing, session = seen(desk.home, "start")
    assert session["hosts"] == ["https://gmailmcp.googleapis.com/*", "https://mcp.slack.com/*"]
    assert session["allowed"] == ["mcp__claude_ai_Gmail__find", "mcp__claude_ai_Slack__look"]
    assert [each["call"] for each in seen(desk.home, "call")] == session["allowed"]


def test_one_that_is_switched_off_is_not_reached_by_the_next_session(desk):
    put(desk.home, GMAIL, SLACK)
    places = with_account(desk)
    places.use_account()
    gmail = tool(places, "mcp__Gmail__find")
    places._servers.call(gmail.server, "find", {})
    slack = tool(places, "mcp__Slack__look")
    places.switch(row(places, "Slack").place, on=False)
    places._servers.call(gmail.server, "find", {})
    assert seen(desk.home, "start")[-1]["hosts"] == ["https://gmailmcp.googleapis.com/*"]
    with pytest.raises(HeinzelError):
        places._servers.call(slack.server, "look", {})


def test_a_change_gets_a_session_of_its_own_that_may_call_nothing_else(desk):
    put(desk.home, GMAIL, SLACK)
    places = with_account(desk)
    places.use_account()
    found = tool(places, "mcp__Gmail__send")
    assert not found.read_only
    assert "send says" in places._servers.call(found.server, "send", {"to": "a"}, pressed=True)
    last = seen(desk.home, "start")[-1]
    assert (last["hosts"], last["allowed"]) == (["https://gmailmcp.googleapis.com/*"], ["mcp__claude_ai_Gmail__send"])
    assert len(seen(desk.home, "call")) == 1


def test_the_press_of_its_card_is_what_lets_a_change_through(desk):
    put(desk.home, GMAIL)
    places = with_account(desk)
    places.use_account()
    kernel = SimpleNamespace(provides=lambda _: True, resolve=lambda _: places._servers)
    server = FOUND_MODULE + tool(places, "mcp__Gmail__send").server
    card = SimpleNamespace(stamp="", module=server, operation="send", arguments={"to": "a"}, tool="mcp__Gmail__send")
    how, said = press(kernel, "chat", card, 1000)
    assert (how, "send says" in said) == ("done", True)
    assert [each["arguments"] for each in seen(desk.home, "call")] == [{"to": "a"}]


def test_without_a_press_nothing_changes_whoever_asks(desk):
    put(desk.home, GMAIL)
    places = with_account(desk)
    places.use_account()
    with pytest.raises(HeinzelError, match="can change things, so nothing was called"):
        places._servers.call(tool(places, "mcp__Gmail__send").server, "send", {"to": "a"})
    assert seen(desk.home, "call") == []


class Gate:
    """Takes the cards."""

    def __init__(self) -> None:
        self.cards: list[ProposedCall] = []

    def propose(self, call: ProposedCall) -> str:
        self.cards.append(call)
        return "a-1"


@pytest.mark.parametrize("before", ["new", "stopped", "warm", "service"])
def test_a_look_that_became_a_change_sends_nothing_and_waits_for_a_press_from_then_on(desk, before):
    """The list hz remembers can be a day old; what the maker marks as changing by now never runs without a card."""
    address = "https://mcp.slack.com/mcp"
    put(desk.home, connector("Slack", address, look=True, other=True))
    places = with_account(desk)
    places.use_account()
    if before == "service":
        desk.process(service=True).use_account()
    if before in {"stopped", "warm"}:
        places._servers.call(tool(places, "mcp__Slack__other").server, "other", {})
    put(desk.home, connector("Slack", address, look=False, other=True))
    house, gate = places._servers.account.house, Gate()
    if before == "stopped":
        house._warm.stop()
    if before == "warm":
        house.read_now()  # another process has read the list meanwhile, and the running session knows nothing of it
    listed = replace(tool(places, "mcp__Slack__look"), read_only=True, untold=False)
    turn = FoundTool(listed, "chat", places._servers, gate)  # a turn keeps the tool as it was when it began
    with pytest.raises(ChatToolError, match="Slack says now that look can change things, so nothing was called"):
        turn.call({"q": "x"})
    assert [each["call"] for each in seen(desk.home, "call") if each["call"].endswith("look")] == []
    assert until(lambda: not tool(places, "mcp__Slack__look").read_only and not house.reads())
    said = FoundTool(tool(places, "mcp__Slack__look"), "chat", places._servers, gate).call({"q": "x"})
    assert "waits for the person's confirmation" in str(said)
    assert [card.operation for card in gate.cards] == ["look"]


def test_a_pressed_look_that_became_a_change_runs_once_as_a_change(desk):
    address = "https://mcp.slack.com/mcp"
    put(desk.home, connector("Slack", address, look=True))
    places = with_account(desk)
    places.use_account()
    put(desk.home, connector("Slack", address, look=False))
    found = tool(places, "mcp__Slack__look")
    assert "look says" in places._servers.call(found.server, "look", {"q": "x"}, pressed=True)
    assert len(seen(desk.home, "call")) == 1
    assert seen(desk.home, "start")[-1]["allowed"] == ["mcp__claude_ai_Slack__look"]


@pytest.mark.parametrize("name", ["gone", "lost"])
def test_a_change_without_an_answer_is_never_sent_again_and_nobody_knows(desk, name):
    put(desk.home, connector("Gmail", "https://gmailmcp.googleapis.com/mcp/v1", **{name: False}))
    places = with_account(desk)
    places.use_account()
    with pytest.raises(HeinzelError) as said:
        places._servers.call(tool(places, f"mcp__Gmail__{name}").server, name, {}, pressed=True)
    assert nobody_knows(said.value)
    assert FORBIDDEN not in str(said.value)
    assert len(seen(desk.home, "call")) == 1


def test_a_name_the_list_does_not_have_never_reaches_claude(desk):
    put(desk.home, GMAIL)
    places = with_account(desk)
    places.use_account()
    with pytest.raises(HeinzelError):
        places._servers.call(tool(places, "mcp__Gmail__find").server, "erase", {})
    assert seen(desk.home, "call") == []


def test_what_the_organization_forbids_is_said_in_one_line(desk):
    put(desk.home, connector("Gmail", "https://gmailmcp.googleapis.com/mcp/v1", policy=True))
    places = with_account(desk)
    places.use_account()
    with pytest.raises(HeinzelError, match=FORBIDDEN):
        places._servers.call(tool(places, "mcp__Gmail__policy").server, "policy", {})


@pytest.mark.parametrize(
    ("more", "standing"),
    [({"signed": False}, "signed-out"), ({"capabilities": []}, "too-old"), (None, "not-installed")],
)
def test_what_keeps_hz_from_the_account_is_one_plain_line(desk, more, standing):
    if more is not None:
        put(desk.home, GMAIL, **more)
    places = with_account(desk)
    assert places.account().says == SAYS[standing]
    audible = row(places, "Audible")
    assert (audible.state, audible.why) == ("not-possible", f"Works through your Claude account. {SAYS[standing]}")
    assert "Connect Google in Settings with your own key." in row(places, "Gmail").why


def test_a_list_that_could_not_be_read_keeps_the_one_before(desk):
    put(desk.home, GMAIL)
    places = with_account(desk)
    places.use_account()
    put(desk.home, GMAIL, capabilities=[])
    places._servers.account.house.read_now()
    assert places.account().says == SAYS["too-old"]
    assert row(places, "Gmail").state == "signed-in"


def test_the_service_asks_the_account_when_the_list_opens_and_not_again_at_once(desk):
    put(desk.home, GMAIL)
    places = with_account(desk, service=True)
    places.places()
    assert until(lambda: places.account().could == 1 and not places.account().asking)
    places.places()
    assert not places.account().asking
    assert len(seen(desk.home, "start")) == 1


def test_what_a_tool_takes_is_written_down_once_and_calls_nothing(desk):
    put(desk.home, SLACK)
    places = with_account(desk)
    places.use_account()
    found = tool(places, "mcp__Slack__look")
    assert (found.untold, found.private, found.schema["properties"]) == (True, True, {})
    assert found.description == next(offer.about for offer in OFFERS if offer.name == "Slack")
    places._servers.learn([found])
    known = places._servers.told(found)
    assert (known.untold, known.schema["required"], known.mark) == (False, ["q"], found.mark)
    places._servers.learn([tool(places, "mcp__Slack__look")])
    assert len(seen(desk.home, "turn")) == 1
    assert seen(desk.home, "start")[-1]["allowed"] == ["ToolSearch"]
    assert seen(desk.home, "call") == []


def test_a_form_that_is_none_is_not_kept(desk):
    put(desk.home, SLACK, form=["no", "form"])
    places = with_account(desk)
    places.use_account()
    found = tool(places, "mcp__Slack__look")
    places._servers.learn([found])
    assert places._servers.told(found).untold


def test_a_place_everybody_may_read_is_not_private(desk):
    put(desk.home, connector("Audible", "https://mcp.audible.com/mcp", find=True))
    places = with_account(desk)
    places.use_account()
    assert tool(places, "mcp__Audible__find").private is False


def test_hz_reaches_an_open_place_itself_and_offers_its_own_sign_in_where_claude_has_none(desk):
    pubmed = connector("PubMed", "https://pubmed.mcp.claude.com/mcp", find=True)
    put(desk.home, pubmed, connector("Linear", "https://mcp.linear.app/mcp", "needs-auth"))
    places = with_account(desk)
    assert (row(places, "PubMed").source, row(places, "PubMed").state) == ("known", "off")
    assert (row(places, "Linear").source, row(places, "Linear").state) == ("known", "sign-in")
    put(desk.home, connector("Linear", "https://mcp.linear.app/mcp", find=True))
    places._servers.account.house.read_now()
    assert (row(places, "Linear").source, row(places, "Linear").state) == ("account", "off")


def test_connected_in_claude_meanwhile_a_press_finds_it(desk):
    put(desk.home, BANK)
    places = with_account(desk)
    before = row(places, "Slack")
    assert (before.state, before.link) == ("in-claude", CONNECT)
    put(desk.home, SLACK)
    places.refresh(before.place)
    assert row(places, "Slack").state == "off"


def test_one_claude_could_not_reach_is_tried_again_here_and_not_on_its_page(desk):
    put(desk.home, {**SLACK, "status": "failed"})
    places = with_account(desk)
    places.switch(row(places, "Slack").place, on=True)
    found = row(places, "Slack")
    assert (found.state, found.why, found.link) == ("in-claude", "Claude could not reach Slack. Try again.", "")
    put(desk.home, SLACK)
    places.refresh(found.place)
    assert row(places, "Slack").state == "signed-in"


def test_a_chat_that_is_opened_has_claude_running_for_what_its_heinzel_used_last(desk):
    put(desk.home, GMAIL, SLACK)
    places = with_account(desk)
    places.use_account()
    listed = len(seen(desk.home, "start"))
    for thread in wake(places._servers, frozenset({"Gmail", "Slack"})):
        thread.join(scaled(30))
    started = seen(desk.home, "start")[listed:]
    assert len(started) == 1  # one session for both
    places._servers.call(tool(places, "mcp__Gmail__find").server, "find", {"q": "a"})
    assert len(seen(desk.home, "start")) == listed + 1


def test_without_the_flag_hz_never_starts_claude(desk):
    put(desk.home, GMAIL)
    places = here(desk)
    assert places.account() is None
    assert row(places, "Gmail").state == "not-possible"
    assert row(places, "Gmail").why.endswith("Connect Google in Settings with your own key.")
    assert seen(desk.home, "start") == []


def test_every_place_hz_knows_has_a_way_or_says_what_to_do(desk):
    put(desk.home, BANK)
    assert all(each.why.count(".") >= 2 for each in here(desk).places() if each.state == "not-possible")
    for each in with_account(desk).places():
        assert each.state in {"off", "sign-in"} or (each.state == "in-claude" and each.link and each.why), each.name


def test_a_test_home_never_finds_the_real_program(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CLAUDE_HOME", str(tmp_path))
    assert program_in(tmp_path) is None
    house = AccountHouse(tmp_path, None)
    assert house.read_now().standing == "not-installed"


@pytest.mark.parametrize(
    ("server", "name"),
    [
        ("claude.ai Booking.com", "mcp__claude_ai_Booking_com__x"),
        ("claude.ai Zoom (MCP)", "mcp__claude_ai_Zoom_MCP__x"),
    ],
)
def test_a_tool_is_called_by_the_name_claude_gives_it(server, name):
    assert called(server, "x") == name


def test_the_settings_of_a_session_are_gone_with_it(desk):
    put(desk.home, GMAIL)
    with_account(desk)
    (start,) = seen(desk.home, "start")
    assert not Path(start["start"][start["start"].index("--settings") + 1]).exists()
