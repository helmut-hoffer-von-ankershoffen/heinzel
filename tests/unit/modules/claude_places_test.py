"""The person's list of places: which MCP servers there are, what each needs, and the presses on a row (ADR 0216)."""

import json
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Credentials
from heinzel.modules.system.claude import _connections
from heinzel.modules.system.claude._catalogue import OFFERS
from heinzel.modules.system.claude._client import McpClientError
from heinzel.modules.system.claude._diary import plain
from heinzel.modules.system.claude._own_list import OwnList
from heinzel.modules.system.claude._places import PlacesHere, places_of
from heinzel.modules.system.claude._remote_sign_ins import SignInBook
from heinzel.services.session._tool_places import McpPlace, McpPlaces
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.unit.modules.claude_servers_stay_test import FAKE, SECRET, WORDS, Desk, until
from tests.unit.modules.claude_sign_in_test import Keychain

pytestmark = pytest.mark.unit

LIBRARY = "https://mcp.town-library.example/v1"
KNOWN = {offer.name for offer in OFFERS}


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Which remote servers hz turned to; none of them is there."""
    asked = list[str]()

    class Nobody:
        def __init__(self, _name: str, launch: object, _sign_ins: object = None) -> None:
            self.on_change = None
            self._url = launch.url

        def start(self) -> None:
            asked.append(self._url)
            msg = "The MCP server there could not be reached (URLError)"
            raise McpClientError(msg)

        def stop(self) -> None:
            """Nothing runs."""

    monkeypatch.setattr(_connections, "HttpClient", Nobody)
    return asked


@pytest.fixture
def desk(tmp_path) -> Iterator[Desk]:
    desk = Desk(tmp_path)
    yield desk
    for each in desk.made:
        each.stop_all()


def here(desk: Desk, *, service: bool = False) -> PlacesHere:
    servers = desk.process(service=service)
    servers.sign_ins = SignInBook(desk.store.path.parent, Credentials(Keychain()))
    return PlacesHere(servers)


def row(places: PlacesHere, name: str) -> McpPlace:
    (found,) = [each for each in places.places() if each.name == name]
    return found


def codex(desk: Desk, text: str) -> None:
    (desk.home / ".codex").mkdir(parents=True, exist_ok=True)
    (desk.home / ".codex" / "config.toml").write_text(text)


def test_the_places_hz_knows_are_listed_and_none_is_asked(desk, asked):
    places = here(desk, service=True)
    rows = places.places()
    assert {each.name for each in rows} == KNOWN
    assert {each.name: each.state for each in rows if each.name in {"PubMed", "Strava", "Slack"}} == {
        "PubMed": "off",
        "Strava": "not-possible",
        "Slack": "not-possible",
    }
    assert row(places, "Strava").why == "Strava lets in only apps it knows; hz isn't one yet. Use it in the Claude app."
    assert row(places, "Slack").why == (
        "Slack lets in only apps it knows; hz isn't one yet. Add the Slack plugin in Settings with an app of your own."
    )
    assert {each.namespace for each in rows} == {""}
    assert asked == []
    order = [each.state for each in rows]
    assert order == sorted(order, key=["sign-in", "off", "not-possible"].index)


def test_a_server_of_the_claude_app_is_ready_and_its_tools_are_counted_once_it_answered(desk):
    desk.has(words={})
    places = here(desk)
    first = row(places, "words")
    assert (first.source, first.state, first.tools, first.namespace, first.letter) == (
        "claude",
        "unknown",
        None,
        "words",
        "W",
    )
    assert places.places()[0].name == "words"  # what can be used comes first
    places.refresh(first.place)
    assert (row(places, "words").state, row(places, "words").tools) == ("ready", 4)


def test_the_service_asks_a_place_that_never_answered_beside_the_list_and_only_once(desk):
    desk.has(words={})
    places = here(desk, service=True)
    assert row(places, "words").state in {"unknown", "ready"}
    assert until(lambda: row(places, "words").state == "ready")
    row(places, "words")
    assert len(desk.seen("start")) == 1


def test_a_refresh_says_what_came_and_went(desk, tmp_path):
    more = tmp_path / "more"
    more.write_text("renew remind")
    desk.has(words={"FAKE_MCP_MORE": str(more)})
    places = here(desk)
    place = row(places, "words").place
    assert places.refresh(place).came == []  # the first look has nothing to compare with
    more.write_text("remind write")
    renewed = places.refresh(place)
    assert (renewed.came, renewed.went, renewed.changing) == (["write"], ["renew"], [])


def test_a_new_tool_that_changes_something_is_named_apart(desk, monkeypatch):
    desk.has(words={})
    looks = {"readOnlyHint": True}
    offered = [{"name": "find", "annotations": looks}]
    monkeypatch.setattr(_connections, "list_tools", lambda _client: list(offered))
    places = here(desk)
    place = row(places, "words").place
    places.refresh(place)
    offered += [{"name": "look", "annotations": looks}, {"name": "send"}]
    renewed = places.refresh(place)
    assert (renewed.came, renewed.changing) == (["look", "send"], ["send"])


def test_switching_off_takes_the_tools_from_every_heinzel_and_ends_the_server(desk):
    desk.has(words={})
    places = here(desk)
    place = row(places, "words").place
    found = places._servers
    assert found.call(WORDS, "lookup", {"word": "a"})
    places.switch(place, on=False)
    assert (row(places, "words").state, found.tools()) == ("off", [])
    assert [each.running for each in found.diagnostics() if each.name == "words"] in ([], [False])
    with pytest.raises(HeinzelError, match="That place is off"):
        places.refresh(place)
    places.switch(place, on=True)
    assert row(here(desk), "words").state == "ready"


def test_a_place_leads_to_the_name_of_its_server_among_the_tools(desk):
    desk.has(words={}, books={"FAKE_MCP_AFTER": "counts"})
    places = here(desk)
    place = row(places, "words").place
    assert places.servers(frozenset({place, "mcp-0"})) == {"words"}
    places.switch(place, on=False)
    assert places.servers(frozenset({place})) == frozenset()


def test_a_server_of_codex_is_off_until_the_person_switches_it_on(desk):
    codex(desk, f'[mcp_servers.words]\ncommand = "python3"\nargs = ["{FAKE}"]\n[mcp_servers.gone]\nenabled = false\n')
    places = here(desk)
    first = row(places, "words")
    assert (first.source, first.state) == ("codex", "off")
    assert places._servers.tools() == []
    assert "gone" not in {each.name for each in places.places()}
    places.switch(first.place, on=True)
    assert row(here(desk), "words").state == "unknown"
    places.switch(first.place, on=False)
    assert row(here(desk), "words").state == "off"


def test_a_server_both_apps_have_is_one_place(desk):
    desk.home.mkdir(parents=True)
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"town": {"type": "http", "url": LIBRARY}}}))
    codex(desk, f'[mcp_servers.town]\nurl = "{LIBRARY}/"\n')
    (only,) = [each for each in here(desk).places() if each.name == "town"]
    assert (only.source, only.state) == ("claude", "unknown")


def test_two_servers_with_one_name_are_told_apart_or_neither_is_used(desk):
    desk.has(words={})
    codex(desk, f'[mcp_servers.words]\nurl = "{LIBRARY}"\n')
    names = {each.name: each.state for each in here(desk).places() if each.name not in KNOWN}
    assert names == {"words": "unknown", "words-2": "off"}
    desk.has(words={}, Words={"FAKE_MCP_AFTER": "counts"})
    both = [each for each in here(desk).places() if each.name.lower() == "words"]
    assert [each.state for each in both] == ["not-possible", "not-possible"]
    assert both[0].why == "Another place has the same name. Give one of them another name there."


def test_removing_a_place_of_another_app_hides_it_and_leaves_that_app_alone(desk):
    desk.has(words={})
    before = (desk.home / ".claude.json").read_bytes()
    places = here(desk)
    place = row(places, "words").place
    places.remove(place)
    assert "words" not in {each.name for each in places.places()}
    assert (places.hidden(), places._servers.tools()) == ([(place, "words")], [])
    assert (desk.home / ".claude.json").read_bytes() == before
    places.show(place)
    assert (row(places, "words").state, places.hidden()) == ("unknown", [])


def test_a_known_place_is_switched_on_with_one_press_and_comes_back_off_once_removed(desk, asked):
    places = here(desk)
    place = row(places, "PubMed").place
    places.switch(place, on=True)
    first = row(here(desk), "PubMed")
    assert (first.place, first.state, first.source, first.namespace) == (place, "unknown", "known", "PubMed")
    places.switch(place, on=False)
    assert row(places, "PubMed").state == "off"
    places.remove(place)
    assert places.hidden() == [(place, "PubMed")]
    places.show(place)
    assert row(places, "PubMed").state == "off"
    assert asked == []


def test_a_place_hz_cannot_use_is_not_switched_on(desk):
    places = here(desk)
    with pytest.raises(HeinzelError, match="Slack lets in only apps it knows"):
        places.switch(row(places, "Slack").place, on=True)
    with pytest.raises(HeinzelError, match="no such place"):
        places.switch("mcp-0", on=True)


def test_a_place_is_added_by_its_address_and_named_after_it(desk, asked):
    places = here(desk)
    places.add("mcp.town-library.example/v1/", None)
    first = row(places, "Town Library")
    assert (first.source, first.letter, first.last_fault[0]) == ("added", "TL", "hz could not reach it.")
    assert asked == [LIBRARY]
    places.add(LIBRARY, "Again")
    assert "Again" not in {each.name for each in places.places()}
    places.add("https://books.example/mcp", "Town Library")
    assert row(places, "Town Library 2").state == "unknown"
    places.remove(first.place)
    assert places.hidden() == []  # nothing else knows it, so it is gone
    assert "Town Library" not in {each.name for each in places.places()}


@pytest.mark.parametrize(
    ("address", "why"),
    [
        ("http://mcp.town-library.example", "no address of an MCP server"),
        ("https://localhost/mcp", "no address of an MCP server"),
        ("https://town library.example", "no address of an MCP server"),
        ("file:///etc/hosts", "no address of an MCP server"),
        ("https://ada:secret@books.example/mcp", "There is a key in that address"),
        ("https://books.example/mcp?api_key=made-up", "There is a key in that address"),
        ("https://mcp.slack.com/mcp", "Slack lets in only apps it knows"),
    ],
)
def test_an_address_hz_cannot_use_is_refused_and_nothing_is_kept(desk, asked, address, why):
    places = here(desk)
    with pytest.raises(HeinzelError, match=why):
        places.add(address, None)
    assert (OwnList(desk.store.path.parent).read().mine, asked) == ([], [])


def test_adding_a_place_that_was_switched_off_switches_it_on(desk, asked):
    desk.home.mkdir(parents=True)
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"town": {"type": "http", "url": LIBRARY}}}))
    places = here(desk)
    place = row(places, "town").place
    places.switch(place, on=False)
    places.remove(place)
    places.add(LIBRARY, None)
    assert (row(places, "town").state, places.hidden()) == ("unknown", [])


@pytest.fixture
def closed_door(desk) -> Iterator[list[str]]:
    """A remote server in Claude's settings that wants a sign-in."""
    knocks = list[str]()

    class Door(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            knocks.append(self.headers.get("Authorization", ""))
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            return

    httpd = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    desk.home.mkdir(parents=True, exist_ok=True)
    entry = {"type": "http", "url": f"http://127.0.0.1:{httpd.server_address[1]}/mcp"}
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"door": entry}}))
    yield knocks
    httpd.shutdown()
    httpd.server_close()


def test_a_server_that_asks_for_a_sign_in_says_so_and_is_left_alone_until_the_person_presses(desk, closed_door):
    places = here(desk)
    assert row(places, "door").state == "unknown"
    assert places._servers.tools() == []
    knocked = len(closed_door)
    first = row(here(desk), "door")
    assert (first.state, first.last_fault, first.namespace) == ("sign-in", None, "")
    assert here(desk)._servers.tools() == []
    assert len(closed_door) == knocked > 0
    with pytest.raises(HeinzelError, match="needs your sign-in: press Connect"):
        places.refresh(first.place)
    assert len(closed_door) > knocked


def test_the_last_use_and_the_last_fault_stand_on_the_row_without_the_servers_words(desk):
    desk.has(words={})
    places = here(desk)
    assert row(places, "words").last_used is None
    places._servers.call(WORDS, "lookup", {"word": SECRET})
    with pytest.raises(HeinzelError):
        places._servers.call(WORDS, "fail", {})
    last = row(here(desk), "words")
    assert last.last_used
    assert last.last_fault == ("It refused what was asked.", last.last_fault[1])
    places._servers.call(WORDS, "lookup", {"word": SECRET})
    assert row(here(desk), "words").last_fault is None  # it answers again
    assert SECRET not in (desk.store.path.parent / "diary.json").read_text()


def test_a_server_whose_entry_lacks_something_says_what(desk, monkeypatch):
    desk.home.mkdir(parents=True)
    entry = {"type": "http", "url": LIBRARY, "headers": {"X-Key": "${NOWHERE_SET}"}}
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"town": entry}}))
    found = row(here(desk), "town")
    assert found.state == "not-possible"
    assert "NOWHERE_SET" in found.why
    assert LIBRARY not in found.why


def test_a_damaged_list_uses_nothing_that_stood_on_it_and_a_press_says_so(desk, asked):
    places = here(desk)
    places.switch(row(places, "PubMed").place, on=True)
    path = desk.store.path.parent / "places.json"
    path.write_text("{")
    assert row(places, "PubMed").state == "off"
    with pytest.raises(HeinzelError, match="can't read your own list of places"):
        places.switch(row(places, "PubMed").place, on=True)
    assert path.read_text() == "{"


def test_what_hz_keeps_of_the_places_is_for_the_person_alone(desk, asked):
    places = here(desk)
    places.add(LIBRARY, None)
    kept = [path for path in desk.store.path.parent.iterdir() if path.suffix == ".json"]
    assert {path.name for path in kept} >= {"places.json", "diary.json"}
    assert {path.stat().st_mode & 0o077 for path in kept} == {0}


def test_another_provider_of_servers_has_no_list():
    none = places_of(object())
    assert (type(none), none.places(), none.hidden()) == (McpPlaces, [], [])
    for press in (none.refresh, none.remove, none.show):
        with pytest.raises(HeinzelError, match="no such place"):
            press("mcp-0")


@pytest.mark.parametrize(
    ("wrote", "says", "files"),
    [
        (
            "error: unable to open database ~/Library/Messages/chat.db\nGrant Full Disk Access to your terminal",
            "macOS doesn't let it read your messages. Allow Heinzelmännchen Full Disk Access.",
            True,
        ),
        (
            "PermissionError: [Errno 1] Operation not permitted: '/Users/ada/Library/Calendars/Calendar.sqlitedb'",
            "macOS doesn't let it read what it needs. Allow Heinzelmännchen Full Disk Access.",
            True,
        ),
        ("listen: Operation not permitted", "Its program ended by itself. It said: listen: Operation not", False),
        ("Starting\n\nNo licence for ada@example.com\n", "Its program ended by itself. It said: No licence for", False),
        ("", "Its program ended by itself.", False),
    ],
)
def test_a_program_that_ends_at_once_says_why_in_its_own_last_line(desk, wrote, says, files):
    desk.home.mkdir()
    program = f"import sys; sys.stderr.write({wrote!r}); sys.exit(1)"
    entry = {"command": sys.executable, "args": ["-c", program]}
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"notes": entry}}))
    places = here(desk)
    with pytest.raises(HeinzelError):
        places.refresh(row(places, "notes").place)
    found = row(places, "notes")
    assert found.last_fault[0].startswith(says)
    assert "ada@example.com" not in found.last_fault[0]
    assert found.needs_files is files


@pytest.mark.parametrize("problem", ["The MCP server notes stopped", "The MCP server notes is not running"])
def test_a_program_that_was_gone_before_hz_wrote_to_it_says_the_same(problem):
    assert plain(problem) == "Its program ended by itself."
    assert plain(problem, "No licence") == "Its program ended by itself. It said: No licence"


def test_full_disk_access_is_opened_and_nothing_else(desk, monkeypatch):
    places, opened = here(desk), []
    places.opener = opened.append
    monkeypatch.setattr("sys.platform", "darwin")
    places.open_files()
    assert opened == ["x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles"]
    monkeypatch.setattr("sys.platform", "linux")
    with pytest.raises(HeinzelError):
        places.open_files()


def test_neither_hz_itself_nor_the_helper_of_codex_is_a_connector(desk):
    desk.home.mkdir()
    entry = {"command": "python", "args": ["-m", "heinzel", "system", "serve", "mcp"]}
    (desk.home / ".claude.json").write_text(json.dumps({"mcpServers": {"hz-try-out": entry}}))
    codex(desk, '[mcp_servers.node_repl]\ncommand = "/Applications/Codex.app/node_repl"\n')
    assert {each.name for each in here(desk).places()} == KNOWN
