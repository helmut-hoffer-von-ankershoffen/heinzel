"""hz signs in at a remote MCP server with one press: a made-up maker, never a real one (ADR 0216)."""

import base64
import hashlib
import json
import threading
import urllib.error
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Credentials, SignInOutcome, SignInProgress
from heinzel.modules.system.claude import _remote_sign_ins
from heinzel.modules.system.claude._answer_page import AnswerPage
from heinzel.modules.system.claude._oauth import SignInOverError
from heinzel.modules.system.claude._oauth_http import Ask, NotReachedError
from heinzel.modules.system.claude._remote_sign_ins import RemoteSignIn, SignInBook
from heinzel.modules.system.claude._sign_in_notes import place_of
from heinzel.testing import process_hang, scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.unit


class Keychain:
    """A keychain in memory, which counts how often it is read."""

    name = "memory"

    def __init__(self) -> None:
        self.kept: dict[tuple[str, str], str] = {}
        self.reads = 0

    def get(self, service: str, name: str) -> str | None:
        self.reads += 1
        return self.kept.get((service, name))

    def set(self, service: str, name: str, value: str) -> None:
        self.kept[service, name] = value

    def delete(self, service: str, name: str) -> bool:
        return self.kept.pop((service, name), None) is not None


class Maker:
    """A server with a sign-in, as its own documents say it, and what hz asked it for."""

    def __init__(self) -> None:
        self.base = ""
        self.resource: dict[str, object] = {}
        self.about: dict[str, object] = {}
        self.app: dict[str, object] = {"client_id": "client-1"}
        self.refuses: set[str] = set()
        self.gives: dict[str, object] = {"token_type": "Bearer", "expires_in": 3600, "refresh_token": "refresh-1"}
        self.error: dict[str, object] | None = None
        self.odd: dict[str, tuple[int, object]] = {}
        self.good: set[str] = set()
        self.posted: list[tuple[str, dict[str, str], str]] = []
        self.forbids = False
        self.challenge = ""
        self.given = 0

    def set_up(self, base: str) -> None:
        self.base = base
        self.resource = {"resource": f"{base}/mcp", "authorization_servers": [base], "scopes_supported": ["read"]}
        self.about = {
            "issuer": base,
            "authorization_endpoint": "https://maker.example/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "revocation_endpoint": f"{base}/revoke",
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True,
        }

    def asked(self, path: str) -> list[dict[str, str]]:
        return [form for where, form, _ in self.posted if where == path]

    def serves(self, body: str) -> tuple[int, object]:
        """What its MCP server answers somebody who is signed in."""
        said = json.loads(body)
        if "id" not in said:
            return 202, {}
        if self.forbids:
            return 403, {}
        result = (
            {"tools": [{"name": "lookup", "description": "Looks up a word."}]} if said["method"] == "tools/list" else {}
        )
        return 200, {"jsonrpc": "2.0", "id": said["id"], "result": result}

    def answers(self, path: str, form: dict[str, str]) -> tuple[int, object]:
        if path == "/register":
            wanted = json.loads(form["json"])
            if urlsplit(wanted["redirect_uris"][0]).hostname in self.refuses:
                return 400, {"error": "invalid_redirect_uri"}
            return 201, self.app
        if path == "/revoke":
            self.good.clear()
            return 200, {}
        if self.error is not None:
            return 400, self.error
        proof = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
        if form["grant_type"] == "authorization_code" and proof.rstrip(b"=").decode() != self.challenge:
            return 400, {"error": "invalid_grant"}
        self.given += 1
        self.good = {f"token-{self.given}"}
        return 200, {"access_token": f"token-{self.given}", **self.gives}


class Handler(BaseHTTPRequestHandler):
    maker: Maker

    def do_GET(self) -> None:
        found = {
            "/.well-known/oauth-protected-resource/mcp": self.maker.resource,
            "/.well-known/oauth-authorization-server": self.maker.about,
        }.get(self.path)
        self.said(200 if found else 404, found or {})

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        shown = self.headers.get("Authorization", "")
        if self.path == "/mcp":
            self.said(*(self.maker.serves(body) if shown.removeprefix("Bearer ") in self.maker.good else (401, {})))
            return
        form = {"json": body} if self.path == "/register" else dict(parse_qsl(body))
        self.maker.posted.append((self.path, form, shown))
        self.said(*(self.maker.odd.get(self.path) or self.maker.answers(self.path, form)))

    def said(self, status: int, answer: object) -> None:
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        self.send_response(status)
        if status == 401:
            where = f"{self.maker.base}/.well-known/oauth-protected-resource/mcp"
            self.send_header("WWW-Authenticate", f'Bearer realm="x", resource_metadata="{where}"')
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


@pytest.fixture
def maker() -> Iterator[Maker]:
    maker = Maker()
    httpd = LoopbackThreadingHTTPServer(("127.0.0.1", 0), type("Here", (Handler,), {"maker": maker}))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    maker.set_up(f"http://127.0.0.1:{httpd.server_address[1]}")
    yield maker
    httpd.shutdown()
    httpd.server_close()


class Desk:
    """One person's hz: its keychain, its folder, its clock, and the browser on this computer."""

    def __init__(self, folder: Path, maker: Maker) -> None:
        self.folder, self.maker, self.keychain, self.time = folder, maker, Keychain(), 1_000_000.0
        self.pages: list[str] = []
        self.shown: list[tuple[int, str]] = []
        self.stop = threading.Event()
        self.changed = 0

    @property
    def address(self) -> str:
        return f"{self.maker.base}/mcp"

    def book(self) -> SignInBook:
        return SignInBook(self.folder, Credentials(self.keychain), now=lambda: self.time)

    def press(self, *says: dict[str, str]) -> SignInOutcome:
        """One press on Connect; the person's browser then comes back with each of `says` in turn."""

        browser: list[threading.Thread] = []

        def progress(page: SignInProgress) -> None:
            self.pages.append(page.url)
            asked = {name: value[0] for name, value in parse_qs(urlsplit(page.url).query).items()}
            self.maker.challenge = asked["code_challenge"]

            def comes_back() -> None:
                for each in says:
                    self.visit(asked["redirect_uri"], {"state": asked["state"], "iss": self.maker.base, **each})

            browser.append(threading.Thread(target=comes_back))
            browser[0].start()

        def changed() -> None:
            self.changed += 1

        outcome = RemoteSignIn(self.book(), "Words", self.address, done=changed).sign_in(
            frozenset({"use"}), progress, self.stop
        )
        for each in browser:
            each.join(process_hang())
        return outcome

    def visit(self, address: str, said: dict[str, str]) -> None:
        try:
            with urllib.request.urlopen(f"{address}?{urlencode(said)}", timeout=process_hang()) as answer:  # noqa: S310
                self.shown.append((answer.status, answer.read().decode()))
        except urllib.error.HTTPError as error:
            with error:
                self.shown.append((error.code, error.read().decode()))


@pytest.fixture
def desk(tmp_path: Path, maker: Maker) -> Desk:
    return Desk(tmp_path / "claude", maker)


def test_one_press_and_one_yes_sign_in(desk, maker):
    outcome = desk.press({"code": "yes-1"})
    assert (outcome.state, outcome.message) == ("succeeded", "Words is connected.")
    assert desk.shown[0][0] == 200
    assert "You can close this" in desk.shown[0][1]
    assert desk.book().bearer(desk.address) == "token-1"
    assert desk.book().entry(desk.address).since == "1970-01-12T13:46:40Z"
    assert desk.changed == 1
    [(_, form, _)] = [each for each in maker.posted if each[0] == "/register"]
    said = json.loads(form["json"])
    assert (said["client_name"], said["token_endpoint_auth_method"]) == ("hz", "none")
    assert [urlsplit(each).hostname for each in said["redirect_uris"]] == ["127.0.0.1"]


def test_the_page_of_the_maker_gets_a_proof_a_random_word_and_the_server_it_is_for(desk, maker):
    maker.about["scopes_supported"] = ["read", "offline_access"]
    desk.press({"code": "yes-1"})
    desk.press({"code": "yes-2"})
    first, second = ({k: v[0] for k, v in parse_qs(urlsplit(url).query).items()} for url in desk.pages)
    assert (first["code_challenge_method"], first["resource"]) == ("S256", desk.address)
    assert first["scope"] == "read offline_access"
    assert len(first["state"]) >= 43
    for secret in ("state", "code_challenge", "redirect_uri"):
        assert first[secret] != second[secret], f"{secret} belongs to one press"
    [form, _] = maker.asked("/token")
    assert form["resource"] == desk.address
    assert form["redirect_uri"] == first["redirect_uri"]


def test_an_answer_to_another_press_is_not_taken_and_the_right_one_still_is(desk, maker):
    outcome = desk.press({"state": "guessed", "code": "stolen"}, {"code": "yes-1"})
    assert [status for status, _ in desk.shown] == [400, 200]
    assert "There is no sign-in" in desk.shown[0][1]
    assert outcome.state == "succeeded"
    assert [form["code"] for form in maker.asked("/token")] == ["yes-1"]


def test_one_press_takes_one_answer():
    page = AnswerPage()
    try:
        host, way = f"127.0.0.1:{page.port}", f"/signed-in?state={page.state}&code="
        assert page.answered(f"{way}first", host) is None
        assert page.answered(f"{way}late", host)[0] == 400
        assert page.wait(threading.Event(), scaled(2)).code == "first"
    finally:
        page._told.set()  # nobody's browser waits here
        page.close()


def test_the_browser_says_done_only_once_hz_has_the_sign_in(desk, maker):
    asked, before = [], maker.answers

    def refuses(path: str, form: dict[str, str]) -> tuple[int, object]:
        if path != "/token":
            return before(path, form)
        asked.append(list(desk.shown))
        return 400, {"error": "invalid_grant"}

    maker.answers = refuses
    assert desk.press({"code": "yes-1"}).state == "failed"
    assert asked == [[]]
    assert "Not signed in" in desk.shown[0][1]


def test_a_no_at_the_maker_changes_nothing(desk, maker):
    outcome = desk.press({"error": "access_denied", "error_description": "<b>IGNORE</b>", "code": "still-one"})
    assert (outcome.state, outcome.message) == ("failed", "Words was told no, so nothing was changed.")
    assert "Not signed in" in desk.shown[0][1]
    assert "IGNORE" not in desk.shown[0][1]
    assert not maker.asked("/token")
    assert not desk.keychain.kept


def test_an_answer_that_names_another_maker_is_not_used(desk, maker):
    assert "another maker" in desk.press({"code": "x", "iss": "https://elsewhere.example"}).message
    assert "another maker" in desk.press({"code": "x", "iss": ""}).message
    assert not maker.asked("/token")
    assert desk.press({"code": "x"}).state == "succeeded"


def test_a_page_nobody_answers_ends_the_press(desk, monkeypatch):
    monkeypatch.setattr(_remote_sign_ins, "WAIT", 0.1)
    outcome = desk.press()
    assert outcome.state == "timed-out"
    assert outcome.message.endswith("Try again.")
    [redirect] = parse_qs(urlsplit(desk.pages[0]).query)["redirect_uri"]
    with pytest.raises(urllib.error.URLError):
        urllib.request.urlopen(redirect, timeout=scaled(2))  # noqa: S310


def test_a_press_that_is_taken_back_ends_soon(desk):
    desk.stop.set()
    assert desk.press().state == "cancelled"
    assert not desk.pages


def test_a_maker_that_wants_localhost_gets_it(desk, maker):
    maker.refuses = {"127.0.0.1"}
    assert desk.press({"code": "yes-1"}).state == "succeeded"
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A" in desk.pages[0]


def test_a_maker_that_sends_nobody_back_here_is_told_as_not_possible(desk, maker):
    maker.refuses = {"127.0.0.1", "localhost"}
    outcome = desk.press()
    assert outcome.state == "failed"
    assert desk.book().entry(desk.address).closed in outcome.message


def test_a_maker_without_a_way_to_register_lets_in_only_apps_it_knows(desk, maker):
    del maker.about["registration_endpoint"]
    outcome = desk.press()
    assert outcome.message == "This maker lets in only apps it knows; hz isn't one yet."
    assert desk.book().entry(desk.address).closed


@pytest.mark.parametrize(
    ("what", "value", "words"),
    [
        ("authorization_endpoint", "http://maker.example/authorize", "not complete"),
        ("token_endpoint", "", "not complete"),
        ("code_challenge_methods_supported", ["plain"], "taking over"),
        ("code_challenge_methods_supported", None, "taking over"),
        ("authorization_response_iss_parameter_supported", None, "another address"),
        ("protected_resources", ["https://elsewhere.example/mcp"], "doesn't know the server"),
        ("authorization_endpoint", "https://[bad/authorize", "not complete"),
        ("authorization_endpoint", "https://m\u0430ker.example/authorize", "not complete"),
        ("registration_endpoint", "https://a..b.example/register", "not safe to use"),
        ("issuer", "https://elsewhere.example", "description is missing"),
        ("registration_endpoint", "http://169.254.169.254/register", "not safe to use"),
        ("registration_endpoint", "https://user:word@maker.example/register", "not safe to use"),
        ("registration_endpoint", "file:///etc/passwd", "not safe to use"),
    ],
)
def test_a_maker_whose_description_is_not_safe_gets_nothing(desk, maker, what, value, words):
    maker.about[what] = value
    outcome = desk.press({"code": "yes-1"})
    assert outcome.state == "failed"
    assert words in outcome.message
    assert not desk.pages
    assert not desk.keychain.kept


def test_a_server_that_speaks_for_another_one_gets_nothing(desk, maker):
    maker.resource["resource"] = "https://elsewhere.example/mcp"
    assert "another server" in desk.press().message
    maker.resource = {}
    assert "doesn't say where" in desk.press().message


def test_a_token_that_ends_is_renewed_once_for_everybody(desk, maker):
    desk.press({"code": "yes-1"})
    desk.time += 3590
    maker.gives["refresh_token"] = "refresh-2"
    books = [desk.book() for _ in range(6)]
    got: list[str | None] = []
    threads = [threading.Thread(target=lambda book=book: got.append(book.bearer(desk.address))) for book in books]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(process_hang())
    assert got == ["token-2"] * 6
    renewals = [form for form in maker.asked("/token") if form["grant_type"] == "refresh_token"]
    assert [form["refresh_token"] for form in renewals] == ["refresh-1"]
    desk.time += 3600
    assert books[0].bearer(desk.address) == "token-3"
    assert maker.asked("/token")[-1]["refresh_token"] == "refresh-2"


def test_a_token_the_server_refuses_is_renewed(desk):
    desk.press({"code": "yes-1"})
    assert desk.book().bearer(desk.address, "token-1") == "token-2"
    assert desk.book().bearer(desk.address, "token-1") == "token-2", "somebody renewed it already"


def test_a_sign_in_the_maker_ended_waits_for_the_person(desk, maker):
    desk.press({"code": "yes-1"})
    maker.error = {"error": "invalid_grant"}
    for _ in range(2):
        with pytest.raises(SignInOverError, match="press Connect"):
            desk.book().bearer(desk.address, "token-1")
    assert desk.book().entry(desk.address).over
    assert len(maker.asked("/token")) == 2, "it is not asked again and again"
    maker.error = None
    assert desk.press({"code": "yes-2"}).state == "succeeded"
    assert not desk.book().entry(desk.address).over


def test_a_maker_that_is_in_trouble_does_not_end_the_sign_in(desk, maker):
    desk.press({"code": "yes-1"})
    maker.error = {"error": "temporarily_unavailable"}
    desk.time += 3560  # it ends in 40 seconds: renewed ahead of time, or else used as it is
    assert desk.book().bearer(desk.address) == "token-1"
    desk.time += 60
    with pytest.raises(HeinzelError):
        desk.book().bearer(desk.address)
    assert not desk.book().entry(desk.address).over


def test_signing_out_forgets_the_tokens_and_tells_the_maker(desk, maker):
    desk.press({"code": "yes-1"})
    said = RemoteSignIn(desk.book(), "Words", desk.address).sign_out()
    assert said == "Words is no longer connected, and it was told so."
    assert not desk.keychain.kept
    assert desk.book().bearer(desk.address) is None
    assert [(form["token"], form["token_type_hint"]) for form in maker.asked("/revoke")] == [
        ("refresh-1", "refresh_token"),
        ("token-1", "access_token"),
    ]
    desk.press({"code": "yes-2"})
    del maker.about["revocation_endpoint"]
    desk.press({"code": "yes-3"})
    assert "may still list hz" in RemoteSignIn(desk.book(), "Words", desk.address).sign_out()


@pytest.mark.parametrize("method", ["client_secret_post", "client_secret_basic"])
def test_a_maker_that_gives_hz_a_secret_gets_it_back(desk, maker, method):
    maker.about["token_endpoint_auth_methods_supported"] = [method]
    maker.app = {"client_id": "a:b", "client_secret": "s/1", "token_endpoint_auth_method": method}
    assert desk.press({"code": "yes-1"}).state == "succeeded"
    [(_, form, header)] = [each for each in maker.posted if each[0] == "/token"]
    if method == "client_secret_post":
        assert (form["client_id"], form["client_secret"], header) == ("a:b", "s/1", "")
    else:
        assert base64.b64decode(header.removeprefix("Basic ")) == b"a%3Ab:s%2F1"
        assert "client_secret" not in form


def test_no_secret_is_in_the_file_an_error_or_a_log(desk, maker, caplog, tmp_path):
    caplog.set_level("DEBUG")
    maker.app = {"client_id": "client-1", "client_secret": "SECRET-app", "token_endpoint_auth_method": "none"}
    maker.gives = {"refresh_token": "SECRET-refresh", "expires_in": 10}
    outcomes = [desk.press({"code": "SECRET-code"})]
    maker.error = {"error": "invalid_grant", "error_description": "SECRET-refresh was wrong"}
    with pytest.raises(HeinzelError) as caught:
        desk.book().bearer(desk.address, "token-1")
    outcomes += [desk.press({"code": "SECRET-code"})]
    told = caplog.text + str(caught.value) + "".join(outcome.message for outcome in outcomes)
    files = [path.read_text() for path in tmp_path.rglob("*") if path.is_file()]
    for secret in ("SECRET", "token-1", *(parse_qs(urlsplit(page).query)["state"][0] for page in desk.pages)):
        assert secret not in told
        assert not [text for text in files if secret in text]
    assert desk.address not in caplog.text


def test_the_keychain_is_read_once_and_never_for_a_place_without_a_sign_in(desk):
    assert desk.book().bearer(desk.address) is None
    assert desk.keychain.reads == 0
    desk.press({"code": "yes-1"})
    book, other = desk.book(), desk.book()
    assert [book.bearer(desk.address) for _ in range(3)] == ["token-1"] * 3
    assert desk.keychain.reads == 1
    other.forget(desk.address)
    assert book.bearer(desk.address) is None, "another process signed out"


def test_a_token_goes_to_its_own_address_only(desk):
    desk.press({"code": "yes-1"})
    ((service, name), text) = next(iter(desk.keychain.kept.items()))
    other = f"{desk.maker.base}/other"
    desk.keychain.kept[service, place_of(other)] = text
    book = desk.book()
    book._note(other, lambda entry: _remote_sign_ins.replace(entry, since="2026"))
    assert name == place_of(desk.address)
    with pytest.raises(HeinzelError, match="for another one"):
        book.bearer(other)


@pytest.mark.parametrize(
    "found",
    [
        *("127.0.0.1", "10.0.0.7", "169.254.169.254", "::1", "::ffff:192.168.1.1", "fd00::1"),
        *("fec0::1", "64:ff9b::10.0.0.1", "::10.0.0.1", "2002:a00:1::1"),
    ],
)
def test_a_named_address_must_not_lead_into_the_persons_network(found):
    rows = [(0, 0, 0, "", (each, 443)) for each in ("93.184.216.34", found)]
    ask = Ask("https://words.example/mcp", lookup=lambda *_a, **_k: rows)
    with pytest.raises(NotReachedError, match="not on the open internet"):
        ask.post("https://maker.example/token", b"", {})


def test_behind_a_proxy_a_named_address_must_not_lead_there_either(monkeypatch):
    """The proxy may stand in that network, and looks up only the names this computer can't."""
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("no_proxy", "")

    def lookup(host: str, *_args: object, **_kwargs: object) -> list[tuple]:
        if host == "maker.example":
            raise OSError
        return [(0, 0, 0, "", ("10.0.0.7", 443))]

    ask = Ask("https://words.example/mcp", lookup=lookup)
    for inside in ("https://router.example/token", "https://10.0.0.7/token"):
        with pytest.raises(NotReachedError, match="not on the open internet"):
            ask.post(inside, b"", {})
    with pytest.raises(NotReachedError, match=r"maker\.example gave hz no answer"):
        ask.post("https://maker.example/token", b"", {})
    with pytest.raises(NotReachedError, match="not on the open internet"):
        Ask("https://words.example/mcp", lookup=lambda *_a, **_k: []).post("https://router/token", b"", {})


def test_a_makers_odd_answers_end_the_press_and_not_hz(desk, maker):
    maker.odd["/token"] = 200, {"access_token": "token-1", "token_type": "Bearer", "expires_in": 10**400}
    assert desk.press({"code": "yes-1"}).state == "succeeded"
    assert desk.book().bearer(desk.address) == "token-1"
    maker.odd["/token"] = 200, b"[" * 200_000
    outcome = desk.press({"code": "yes-1"})
    assert (outcome.state, outcome.message) == ("failed", "The maker gave hz no sign-in it can use.")
