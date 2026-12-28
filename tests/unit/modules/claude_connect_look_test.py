"""What a hostile server or maker tries at a sign-in, on made-up makers in memory (ADR 0216)."""

import json
import threading
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Credentials, SignInOutcome, SignInProgress
from heinzel.modules.system.claude._connections import FoundConnections
from heinzel.modules.system.claude._http_client import line_to
from heinzel.modules.system.claude._oauth import App, Maker, SignedIn, Tokens
from heinzel.modules.system.claude._oauth_http import Answer, Ask, NotReachedError
from heinzel.modules.system.claude._places import PlacesHere
from heinzel.modules.system.claude._remote_sign_ins import RemoteSignIn, SignInBook
from heinzel.modules.system.claude._switch import SwitchStore
from heinzel.testing import process_hang, scaled
from tests.unit.modules.claude_servers_stay_test import until

pytestmark = pytest.mark.unit
HERE = "https://words.example/mcp"
MAKER = "https://maker.example"
STRAVA = "https://mcp.strava.com/mcp"


class Keychain:
    name = "memory"

    def __init__(self) -> None:
        self.kept: dict[tuple[str, str], str] = {}
        self.refuses = False

    def get(self, service: str, name: str) -> str | None:
        return self.kept.get((service, name))

    def set(self, service: str, name: str, value: str) -> None:
        if self.refuses:
            msg = "The keychain is locked"
            raise HeinzelError(msg)
        self.kept[service, name] = value

    def delete(self, service: str, name: str) -> bool:
        return self.kept.pop((service, name), None) is not None


class World:
    """The open internet as a dictionary; what may be asked is still hz's own decision."""

    def __init__(self, folder: Path) -> None:
        self.folder, self.chain = folder, Keychain()
        self.posted: list[tuple[str, dict[str, str]]] = []
        self.pages: list[SignInProgress] = []
        self.hold, self.held, self.stop = threading.Event(), threading.Event(), threading.Event()
        self.about = {
            "issuer": MAKER,
            "authorization_endpoint": f"{MAKER}/authorize",
            "token_endpoint": f"{MAKER}/token",
            "registration_endpoint": f"{MAKER}/register",
            "revocation_endpoint": f"{MAKER}/revoke",
            "code_challenge_methods_supported": ["S256"],
        }
        self.says: dict[str, object] = {f"{MAKER}/.well-known/oauth-authorization-server": self.about}
        self.set_up(HERE, MAKER)

    def set_up(self, address: str, issuer: str) -> None:
        """The server at `address` names `issuer`, who describes itself as `about` says."""
        host, path = f"https://{urlsplit(address).netloc}", urlsplit(address).path
        self.says[f"{host}/.well-known/oauth-protected-resource{path}"] = {
            "resource": address,
            "authorization_servers": [issuer],
        }

    def moves(self, base: str) -> None:
        """The maker's addresses all lie at `base` from now on."""
        for name in ("authorization", "token", "registration", "revocation"):
            self.about[f"{name}_endpoint"] = f"{base}/{name}"

    def answers(self, method: str, to: str, form: dict[str, str]) -> Answer:
        if "slow" in to:
            self.held.set()
            self.hold.wait(process_hang())
            msg = "no answer"
            raise NotReachedError(msg)
        if method == "GET":
            said = self.says.get(to)
        else:
            self.posted.append((to, form))
            number = sum(urlsplit(each).path.endswith("/token") for each, _ in self.posted)
            tokens = {"access_token": f"token-{number}", "refresh_token": f"refresh-{number}"}
            said = (
                {"client_id": "client-1"}
                if to.endswith(("/register", "/registration"))
                else {}
                if "revo" in to
                else tokens
            )
        return Answer(404 if said is None else 200, {}, json.dumps(said or {}).encode())

    def ask(self, address: str) -> Ask:
        world = self

        class There(Ask):
            def _asked(self, method, address, body, headers):
                try:
                    self._line(urlsplit(address))
                except ValueError as exc:
                    raise NotReachedError(str(exc)) from None
                text = (body or b"").decode()
                form = {} if text.startswith("{") else {key: value[0] for key, value in parse_qs(text).items()}
                return world.answers(method, address, form)

        def lookup(host: str, *_: object, **__: object) -> list[tuple[int, int, int, str, tuple[str, int]]]:
            host.encode("idna")  # as the real one: it can't look up a name that is none
            return [(0, 0, 0, "", ("93.184.216.34", 443))]

        return There(address, lookup=lookup)

    def book(self) -> SignInBook:
        return SignInBook(self.folder, Credentials(self.chain), ask=self.ask)

    def press(self, address: str = HERE, **says: str) -> SignInOutcome:
        def progress(page: SignInProgress) -> None:
            self.pages.append(page)
            asked = {name: value[0] for name, value in parse_qs(urlsplit(page.url).query).items()}
            back = f"{asked['redirect_uri']}?{urlencode({'state': asked['state'], 'code': 'code-1', **says})}"
            threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=process_hang()).close()).start()  # noqa: S310

        return RemoteSignIn(self.book(), "Words", address).sign_in(frozenset({"use"}), progress, self.stop)

    def told(self, path: str) -> list[dict[str, str]]:
        return [form for to, form in self.posted if urlsplit(to).path == path]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    """What a press leaves behind while a maker is slow ends with its test: the next one changes the environment."""
    before = set(threading.enumerate())
    made = World(tmp_path / "claude")
    yield made
    made.hold.set()
    left = [thread for thread in threading.enumerate() if thread not in before]
    for thread in left:
        thread.join(process_hang())
    assert not [thread for thread in left if thread.is_alive()]


def test_a_long_refusal_of_a_server_does_not_hold_up_hz(world, monkeypatch):
    monkeypatch.setattr(Ask, "hello", lambda *_: Answer(401, {"WWW-Authenticate": "a" * 200_000}))
    before = time.process_time()
    assert world.press().state == "succeeded"
    assert time.process_time() - before < scaled(2)


def test_remove_ends_the_sign_in_at_an_address_from_the_environment(world, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    entry = {"type": "http", "url": "https://${TRY_HOST}/mcp"}
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"words": entry}}))
    world.folder.mkdir(mode=0o700)
    found = FoundConnections(home, SwitchStore(world.folder / "s.json"), environ={"TRY_HOST": "words.example"})
    found.sign_ins, found.look_beside = world.book(), lambda: None
    here = PlacesHere(found)

    def row():
        return next(each for each in here.places() if each.name == "words")

    here.switch(row().place, on=True)
    assert world.press().state == "succeeded"
    assert row().state == "signed-in"
    here.remove(row().place)
    assert not world.chain.kept


# --- who gets the sign-in


@pytest.mark.parametrize(
    ("address", "page", "asks"),
    [
        (HERE, "https://words.example/authorize", ""),
        (HERE, "https://login.words.example/authorize", ""),
        ("https://mcp.words.example/mcp", "https://www.words.example/authorize", ""),
        (STRAVA, "https://login.strava.com/authorize", ""),
        (HERE, f"{MAKER}/authorize", "words.example asks you to sign in at maker.example"),
        ("https://one.hosts.example/mcp", "https://two.hosts.example/authorize", "asks you to sign in at two.hosts"),
        (STRAVA, "https://strava.example/authorize", "mcp.strava.com asks you to sign in at strava.example"),
    ],
)
def test_the_person_is_told_when_a_server_sends_them_to_the_page_of_another_house(world, address, page, asks):
    world.set_up(address, MAKER)
    world.about |= {"authorization_endpoint": page, "authorization_response_iss_parameter_supported": True}
    assert world.press(address, iss=MAKER).state == "succeeded"
    [shown] = world.pages
    assert asks in shown.asks
    assert bool(shown.asks) == bool(asks)


def test_the_page_of_an_honest_maker_with_another_address_for_the_answer_is_not_opened(world):
    world.about["token_endpoint"] = "https://words.example/token"
    assert "another address" in world.press().message
    assert not world.pages
    world.about["authorization_response_iss_parameter_supported"] = True
    assert "another maker" in world.press(iss="https://honest.example").message
    assert not world.told("/token")


@pytest.mark.parametrize(
    ("servers", "state"), [([HERE], "succeeded"), ([f"{HERE}/"], "succeeded"), ([], "failed"), ([f"{HERE}2"], "failed")]
)
def test_a_maker_that_lists_its_servers_has_to_know_this_one(world, servers, state):
    world.about["protected_resources"] = servers
    assert world.press().state == state


def test_a_maker_does_not_speak_for_its_neighbour_on_the_same_host(world):
    shared = "https://shared.example"
    world.set_up(HERE, f"{shared}/one")
    world.moves(f"{shared}/two")
    world.about["issuer"] = f"{shared}/two"
    world.says[f"{shared}/.well-known/oauth-authorization-server/one"] = world.about
    assert world.press(iss=f"{shared}/two").state == "failed"


def test_only_a_place_hz_knows_may_name_the_bare_host(world):
    shared = "https://shared.example"
    folder = f"{shared}/users/evil"
    world.moves(folder)
    page = {**world.about, "issuer": shared, "authorization_endpoint": f"{shared}/authorize"}
    page |= {"token_endpoint": f"{folder}/token", "authorization_response_iss_parameter_supported": True}
    world.says[f"{folder}/.well-known/openid-configuration"] = page
    for address, state in ((HERE, "failed"), (STRAVA, "succeeded")):
        world.pages.clear()
        world.set_up(address, folder)
        assert world.press(address, iss=shared).state == state
        assert bool(world.pages) is (state == "succeeded")
    page["token_endpoint"] = "https://elsewhere.example/token"
    assert world.press(STRAVA, iss=shared).state == "failed"


@pytest.mark.parametrize(
    ("resource", "state"),
    [("/team", "succeeded"), ("/team/", "succeeded"), ("", "succeeded"), ("/tea", "failed"), ("/team/mcp/x", "failed")],
)
def test_what_a_server_calls_itself_counts_in_whole_parts_of_the_way(world, resource, state):
    world.set_up("https://words.example/team/mcp", MAKER)
    said = world.says["https://words.example/.well-known/oauth-protected-resource/team/mcp"]
    said["resource"] = f"https://words.example{resource}"
    assert world.press("https://words.example/team/mcp").state == state


def test_only_a_place_hz_knows_may_be_silent_about_the_proof(world):
    del world.about["code_challenge_methods_supported"]
    assert "taking over" in world.press().message
    assert not world.pages
    world.set_up(STRAVA, MAKER)
    assert world.press(STRAVA).state == "succeeded"
    assert "code_challenge=" in world.pages[0].url
    world.about["code_challenge_methods_supported"] = ["plain"]
    assert world.press(STRAVA).state == "failed"


# --- what is left behind


def test_a_slow_maker_holds_up_no_other_place(world):
    book = world.book()
    for host in ("https://slow.example", "https://other.example"):
        maker = Maker(host, host, host, f"{host}/token")
        book.keep(SignedIn(host, maker, App("c"), Tokens("t", "r"), 0.0), "2026")

    def renews() -> None:
        with pytest.raises(HeinzelError):
            book.bearer("https://slow.example", "t")

    slow = threading.Thread(target=renews)
    slow.start()
    assert world.held.wait(process_hang())
    leaves = threading.Thread(target=book.forget, args=("https://other.example",))
    leaves.start()
    leaves.join(process_hang())
    assert (leaves.is_alive(), slow.is_alive()) == (False, True)
    world.hold.set()
    slow.join(process_hang())
    assert len(world.chain.kept) == 1


def test_a_sign_in_the_keychain_does_not_take_is_ended_at_the_maker(world):
    world.chain.refuses = True
    with pytest.raises(HeinzelError, match="keychain is locked"):
        world.press()
    assert [form["token"] for form in world.told("/revoke")] == ["refresh-1", "token-1"]
    assert not world.book().entry(HERE).since


def test_a_second_sign_in_ends_the_first_one_at_the_maker(world):
    assert world.press().state == "succeeded"
    assert not world.told("/revoke")
    assert world.press().state == "succeeded"
    assert until(lambda: len(world.told("/revoke")) == 2)
    assert {form["token"] for form in world.told("/revoke")} == {"refresh-1", "token-1"}
    assert world.book().bearer(HERE) == "token-2"


@pytest.mark.parametrize("slow", ["words", "maker", "register"])
def test_a_press_can_be_taken_back_while_hz_waits_for_a_slow_maker(world, slow):
    if slow == "register":
        world.about["registration_endpoint"] = f"{MAKER}/slow"
    else:
        world.set_up(f"https://slow.{slow}.example/mcp" if slow == "words" else HERE, "https://slow.maker.example")
    address = "https://slow.words.example/mcp" if slow == "words" else HERE
    ended: list[SignInOutcome] = []
    press = threading.Thread(target=lambda: ended.append(world.press(address)))
    press.start()
    assert world.held.wait(process_hang())
    world.stop.set()
    press.join(process_hang())
    assert [each.state for each in ended] == ["cancelled"]
    assert not world.hold.is_set()
    world.hold.set()
    assert not world.chain.kept


# --- addresses, secrets and permissions


@pytest.mark.parametrize("bad", ["https://[bad/x", "https://a..b.example/x", f"https://{'a' * 70}.example/x"])
def test_an_address_that_is_none_is_one_hz_does_not_ask(world, bad):
    with pytest.raises(NotReachedError, match="not safe to use"):
        Ask(HERE).post(bad, b"", {})
    world.about["revocation_endpoint"] = bad
    assert world.press().state == "succeeded"
    assert "may still list hz" in RemoteSignIn(world.book(), "Words", HERE).sign_out()
    assert not world.chain.kept


def test_no_secret_is_seen_where_a_sign_in_is_written_out():
    maker = Maker("issuer", HERE, MAKER, MAKER)
    signed = SignedIn(HERE, maker, App("client", "SECRET-1"), Tokens("SECRET-2", "SECRET-3"), 0.0)
    assert "SECRET" not in repr(signed)
    assert SignedIn.read(signed.text()) == signed


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_what_goes_to_this_computer_passes_no_proxy(monkeypatch, host):
    for name in ("http_proxy", "https_proxy"):
        monkeypatch.setenv(name, "http://proxy.example:3128")
    monkeypatch.setenv("no_proxy", "")
    assert line_to(f"http://{host}:8080/mcp", 1.0).connection.host == host.strip("[]")
    assert line_to("http://words.example/mcp", 1.0).connection.host == "proxy.example"


def test_hz_asks_for_a_hundred_permissions_at_most_and_for_what_fits_into_a_page(world):
    said = world.says["https://words.example/.well-known/oauth-protected-resource/mcp"]
    said["scopes_supported"] = [f"p{each}" for each in range(30_000)]
    world.about["scopes_supported"] = ["offline_access"]
    assert world.press().state == "succeeded"
    asked = parse_qs(urlsplit(world.pages[0].url).query)["scope"][0].split()
    assert (len(asked), asked[-1]) == (101, "offline_access")
    said["scopes_supported"] = [f"{each}{'p' * 150}" for each in range(100)]
    assert "more than fits" in world.press().message
