"""Connect on a row of the list: the connectors' sign-in runs it, and the row says what came of it (ADR 0216)."""

import json
from collections.abc import Iterator
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest

from heinzel import HeinzelError
from heinzel.kernel import FLOW_ENDED, Credentials, ScriptedPrompter
from heinzel.modules.system.claude._places import PlacesHere
from heinzel.modules.system.claude._remote_sign_ins import SignInBook
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.modules.system.connector import SignInFlow, SignIns
from heinzel.services.session._tool_places import GONE, McpPlace, McpPlaces, SignInsNow
from heinzel.testing import process_hang
from tests.unit.modules.claude_servers_stay_test import Desk, until
from tests.unit.modules.claude_sign_in_test import Keychain, Maker, maker

__all__ = ["maker"]  # the made-up maker is a fixture of this file, too

pytestmark = pytest.mark.unit


class House:
    """One person's hz with a place that wants a sign-in, set up in Claude's settings."""

    def __init__(self, desk: Desk, maker: Maker, kernel) -> None:
        self.maker, self.keychain, self.address = maker, Keychain(), f"{maker.base}/mcp"
        self.settings = desk.home / ".claude.json"
        self.settings.parent.mkdir(parents=True)
        self.settings.write_text(json.dumps({"mcpServers": {"words": {"type": "http", "url": self.address}}}))
        self.servers = desk.process(service=True)
        self.servers.sign_ins = SignInBook(desk.store.path.parent, Credentials(self.keychain))
        self.places, self.place = PlacesHere(self.servers), place_of(self.address)
        kernel.bind(McpPlaces, self.places)
        self.sign_ins = kernel.resolve(SignIns)
        self.sign_ins.opener = self.says_yes

    def says_yes(self, page: str) -> None:
        """The person's browser: a yes at the maker, which sends it back to hz."""
        asked = {name: value[0] for name, value in parse_qs(urlsplit(page).query).items()}
        self.maker.challenge = asked["code_challenge"]
        back = urlencode({"code": "yes", "state": asked["state"], "iss": self.maker.base})
        with urlopen(f"{asked['redirect_uri']}?{back}", timeout=process_hang()) as answer:  # noqa: S310
            assert answer.status == 200

    def row(self) -> McpPlace:
        [row] = [each for each in self.places.places() if each.place == self.place]
        return row

    def press(self) -> SignInFlow:
        """Connect: it starts, and runs until the maker's page is known."""
        started = self.sign_ins.connect(self.place, frozenset(), wait=False, prompter=ScriptedPrompter([]))
        assert until(lambda: self.sign_ins.flow(started.id).progress is not None)
        return started

    def connect(self) -> SignInFlow:
        started = self.press()
        self.sign_ins.open(started.id)
        assert until(lambda: self.sign_ins.flow(started.id).state in FLOW_ENDED)
        return self.sign_ins.flow(started.id)


@pytest.fixture
def house(tmp_path, maker, make_kernel) -> Iterator[House]:
    desk = Desk(tmp_path)
    yield House(desk, maker, make_kernel(builtins=True))
    for each in desk.made:
        each.stop_all()


def test_a_place_that_wants_a_sign_in_says_so_on_its_row(house):
    house.places.places()
    assert until(lambda: house.row().state == "sign-in")
    assert (house.row().why, house.row().last_fault, house.row().tools) == ("", None, None)


def test_one_press_and_a_yes_connect_the_place_and_its_tools_are_there(house, make_kernel):
    ended = house.connect()
    assert (ended.state, ended.message, ended.connector) == ("succeeded", "words is connected.", house.place)
    assert (house.row().state, bool(house.row().since)) == ("signed-in", True)
    assert until(lambda: house.row().tools == 1)
    assert house.row().last_fault is None  # "it needs your sign-in" is over
    assert [tool.name for tool in house.servers.tools()] == ["lookup"]
    assert house.settings.read_text().count("token") == 0


def test_the_row_says_which_sign_in_runs_there_until_it_ends(house):
    now = house.sign_ins
    assert isinstance(now, SignInsNow)
    assert now.running(house.place) is None
    started = house.press()
    assert now.running(house.place) == started.id
    now.cancel(started.id)
    assert now.running(house.place) is None
    assert house.keychain.kept == {}


def test_disconnect_forgets_the_sign_in_and_the_row_stays(house):
    house.connect()
    assert until(lambda: house.row().tools == 1)
    access = house.sign_ins.disconnect(house.place, "words")
    assert (access.status.signed_in, house.keychain.kept, house.maker.good) == (False, {}, set())
    assert (house.row().state, house.row().since, house.row().tools) == ("sign-in", None, None)
    assert house.servers.tools() == []


def test_a_place_that_is_taken_off_the_list_is_signed_out_first(house):
    house.connect()
    before = house.settings.read_bytes()
    house.places.remove(house.place)
    assert (house.keychain.kept, house.maker.good) == ({}, set())
    assert house.settings.read_bytes() == before
    assert house.place not in {each.place for each in house.places.places()}


def test_a_place_that_takes_no_sign_in_of_hz_any_more_waits_for_another_press(house):
    house.connect()
    assert until(lambda: house.row().tools == 1)
    house.maker.gives["access_token"] = "one-the-server-never-takes"
    house.maker.good.clear()
    with pytest.raises(HeinzelError, match="needs your sign-in"):
        house.places.refresh(house.place)
    assert (house.row().state, house.row().why) == ("expired", "The sign-in there has ended.")
    posted = len(house.maker.posted)
    [tool] = house.servers.tools()  # it stays on offer, so that the Heinzel can say what is missing
    with pytest.raises(HeinzelError, match="sign-in there has ended; press Connect"):
        house.servers.call(tool.server, tool.name, {})
    assert len(house.maker.posted) == posted  # nobody is asked again before the press


def test_what_an_account_may_not_do_is_said_so_and_the_sign_in_stays(house):
    house.connect()
    assert until(lambda: house.row().tools == 1)
    house.maker.forbids = True
    with pytest.raises(HeinzelError, match="doesn't let your account do that"):
        house.places.refresh(house.place)
    row = house.row()
    assert row.last_fault is not None
    assert (row.state, row.last_fault[0]) == ("signed-in", "It doesn't let your account do that.")
    house.maker.forbids = False
    house.places.refresh(house.place)
    assert house.row().last_fault is None


def test_a_place_that_is_not_on_the_list_starts_nothing(house):
    with pytest.raises(HeinzelError, match=GONE):
        house.sign_ins.connect("mcp-0", frozenset(), wait=False, prompter=ScriptedPrompter([]))
    assert house.maker.posted == []
