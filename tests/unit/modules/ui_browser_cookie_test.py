"""Chrome cookie import (ADR 0173) on a synthetic Chrome folder and a fake desktop: no real profile, no Keychain."""

import importlib
import json
import logging
import sys
from contextlib import contextmanager

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Caller, CallIdentity, CurrentUser, OperationLet, Prompter, calling, chat_tools
from heinzel.kernel._browser import BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._browser_relay import relay
from heinzel.kernel._exposure import API_PRIVATE, MCP_HTTP, MCP_STDIO, exposed
from heinzel.kernel._identity import LOCAL_PERMISSIONS
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.ui.browser.cookie import _chrome, _crypto, _grants, _keychain
from heinzel.modules.ui.browser.cookie import consent_list as cli_consent_list
from heinzel.modules.ui.browser.cookie._grants import NotGrantedError
from heinzel.modules.ui.browser.cookie._service import (
    AGENTS_ACT,
    ALWAYS_ALLOW,
    CookieImport,
    NotThePersonError,
    forward,
    wire_cookie,
)
from heinzel.modules.ui.browser.cookie._sites import category_of, site_of
from heinzel.testing.transports import CliHarness
from tests._fake_chrome import EXPIRES, FUTURE, NOW, PASSWORD, SECRETS, encrypt, fixture_cipher, make_chrome

pytestmark = pytest.mark.unit

_service = importlib.import_module("heinzel.modules.ui.browser.cookie._service")  # the package names a function so

QUALNAME = "ui.browser.cookie"


GRANT = "g" * 43


class Desktop:
    """The desktop's cookie end of the bridge: its dialog answers `allow`; keeps what it was given, refuses `refuse`.

    It checks nothing of the grant itself, so every refusal the tests see is this process's own.
    """

    def __init__(self) -> None:
        self.commands: list[BrowserCommand] = []
        self.store: dict[tuple[str, str], dict] = {}
        self.refuse: set[str] = set()
        self.allow = True
        self.asked: list[dict] = []
        self.fail_after: int | None = None

    def handed(self, action: str = "cookies_set") -> list[BrowserCommand]:
        return [command for command in self.commands if command.action == action]

    def __call__(self, command: BrowserCommand) -> dict:
        self.commands.append(command)
        assert command.kind == "person"
        if command.action == "cookies_consent":
            self.asked.append(dict(command.arguments))
            return {"allowed": True, "grant": GRANT} if self.allow else {"allowed": False}
        if command.action in {"cookies_end", "cookies_probe"}:
            return {}
        if self.fail_after is not None and len(self.handed()) > self.fail_after:
            msg = "The desktop app did not answer in time."
            raise BrowserError(msg, code="timeout")
        cookies = command.arguments["cookies"]
        if command.action == "cookies_set":
            failed = []
            for index, cookie in enumerate(cookies):
                if cookie["name"] in self.refuse:
                    failed.append(index)
                else:
                    self.store[cookie["url"], cookie["name"]] = dict(cookie)
            return {"set": len(cookies) - len(failed), "failed": failed}
        assert command.action == "cookies_remove"
        for cookie in cookies:
            self.store.pop((cookie["url"], cookie["name"]), None)
        return {"removed": len(cookies)}


class Password:
    """The fake Keychain: counts the asks and keeps what it handed out, to see it wiped."""

    def __init__(self) -> None:
        self.asked = 0
        self.given: list[bytearray] = []

    def __call__(self) -> bytearray:
        self.asked += 1
        self.given.append(bytearray(PASSWORD))
        return self.given[-1]


@pytest.fixture
def chrome(tmp_path):
    return make_chrome(tmp_path)


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def password():
    return Password()


@pytest.fixture
def service(kernel, chrome, password):
    made = CookieImport(
        kernel, chrome=chrome, system="darwin", password=password, cipher=fixture_cipher, clock=lambda: NOW
    )
    kernel.bind(CookieImport, made)
    return made


@pytest.fixture
def desktop(kernel):
    desktop = Desktop()
    bridge = kernel.resolve(BrowserBridge)
    bridge.connect(desktop)
    yield desktop
    bridge.disconnect(desktop)


@contextmanager
def person(kernel, authentication="web-session", kind="person"):
    user = kernel.resolve(CurrentUser)
    identity = CallIdentity(user.owner(), authentication, "local", "hz-local", LOCAL_PERMISSIONS)
    with user.using(identity), calling(Caller(kind, authentication)):
        yield


def run(kernel, name, **arguments):
    [operation] = [let for record, let in kernel.lets(OperationLet) if record.qualname == QUALNAME and let.name == name]
    return kernel.invoke(operation, **arguments)


# --- decryption ---


def test_chrome_values_decrypt_with_the_derived_key_and_are_bound_to_their_host():
    cipher = fixture_cipher()
    key = _crypto.derive_key(bytearray(PASSWORD))
    sealed = encrypt(PASSWORD, "mail.example.org", "secret-mail-session-1")
    assert _crypto.decrypt_value(cipher, key, sealed, "mail.example.org", 24) == "secret-mail-session-1"
    older = encrypt(PASSWORD, "mail.example.org", "older-value", version=23)
    assert _crypto.decrypt_value(cipher, key, older, "mail.example.org", 23) == "older-value"
    assert _crypto.decrypt_value(cipher, key, b"v11" + sealed[3:], "mail.example.org", 24) == "secret-mail-session-1"
    with pytest.raises(_crypto.UnreadableValueError, match="another host"):
        _crypto.decrypt_value(cipher, key, sealed, "evil.example.net", 24)
    with pytest.raises(_crypto.UnreadableValueError):
        _crypto.decrypt_value(cipher, _crypto.derive_key(bytearray(b"wrong")), sealed, "mail.example.org", 24)
    with pytest.raises(_crypto.UnreadableValueError, match="not an encrypted"):
        _crypto.decrypt_value(cipher, key, b"plain", "mail.example.org", 24)
    _crypto.wipe(key)
    assert key == bytearray(16)


@pytest.mark.skipif(sys.platform != "darwin", reason="CommonCrypto is the macOS cipher the import uses")
def test_the_product_cipher_is_macos_common_crypto():
    cipher = _crypto.common_crypto()
    key = _crypto.derive_key(bytearray(PASSWORD))
    sealed = encrypt(PASSWORD, "example.org", "value")
    assert _crypto.decrypt_value(cipher, key, sealed, "example.org", 24) == "value"
    with pytest.raises(ValueError, match="AES-128-CBC"):
        cipher(bytes(key), _crypto.IV, b"short")


# --- sites ---


@pytest.mark.parametrize(
    ("host", "site"),
    [
        (".example.org", "example.org"),
        ("mail.example.org", "example.org"),
        ("shop.example.co.uk", "example.co.uk"),
        ("person.github.io", "person.github.io"),
        ("bucket.s3.amazonaws.com", "bucket.s3.amazonaws.com"),
        ("127.0.0.1", "127.0.0.1"),
        ("localhost", "localhost"),
        ("", None),
        ("bad host", None),
        ("a..b", None),
    ],
)
def test_a_cookie_host_belongs_to_its_registrable_domain(host, site):
    assert site_of(host) == site


def test_mail_money_and_sign_in_sites_are_named():
    assert category_of("gmail.com") == "email"
    assert category_of("mybank.de") == "money"
    assert category_of("google.com") == "sign-in"
    assert category_of("example.org") is None


@pytest.mark.parametrize(
    "site",
    [
        "ing.de", "dkb.de", "comdirect.de", "chase.com", "hsbc.com", "schwab.com", "amazon.de", "google.de",
        "apple.de", "office.com", "live.de", "t-online.de", "elster.de", "gitlab.com", "linkedin.com",
        "amazon.co.uk", "paypal.co.uk",
    ],
)  # fmt: skip
def test_known_sensitive_names_are_named_on_every_ending(site):
    assert category_of(site) is not None


# --- profiles and the dry run ---


def test_only_profiles_chrome_lists_with_a_folder_are_offered(kernel, service, chrome):
    with person(kernel):
        result = run(kernel, "profiles")
    assert result.supported
    assert [(item.id, item.name) for item in result.profiles] == [("Default", "Person"), ("Profile 1", "Work")]
    assert result.desktop is False  # no desktop app is connected: the page says so before any site is picked
    with pytest.raises(HeinzelError, match="no profile"):
        _chrome.profile_folder(chrome, "Profile 9")
    with pytest.raises(HeinzelError, match="no profile"):
        _chrome.profile_folder(chrome, "../Default")


def test_profiles_say_when_a_desktop_app_is_connected_to_take_the_cookies(kernel, service, desktop):
    with person(kernel):
        assert run(kernel, "profiles").desktop is True


def test_the_dry_run_lists_sites_from_hosts_alone_without_the_keychain(kernel, service, password):
    with person(kernel):
        result = run(kernel, "preview", profile="Default")
    assert {(item.site, item.cookies, item.category) for item in result.sites} == {
        ("example.org", 3, None),
        ("example.co.uk", 1, None),
        ("google.com", 1, "sign-in"),
        ("mybank.de", 1, "money"),
    }
    assert result.skipped == 2  # expired, partitioned
    assert password.asked == 0
    assert not any(secret in result.model_dump_json() for secret in SECRETS)


@pytest.mark.parametrize("system", ["linux", "win32", "freebsd"])
def test_other_systems_refuse_and_say_why(kernel, chrome, password, system):
    kernel.bind(CookieImport, CookieImport(kernel, chrome=chrome, system=system, password=password))
    with person(kernel):
        result = run(kernel, "profiles")
        assert not result.supported
        assert result.reason
        with pytest.raises(HeinzelError):
            run(kernel, "import", site=["example.org"])
    assert password.asked == 0


# --- the import ---


def test_an_import_brings_only_the_chosen_sites_with_their_attributes(kernel, service, desktop, password):
    with person(kernel):
        result = run(kernel, "import", site=["example.org", "example.co.uk"], profile="Default")
    assert (result.imported, result.skipped) == (4, 1)
    assert {item.site: (item.imported, item.skipped) for item in result.sites} == {
        "example.org": (3, 1),
        "example.co.uk": (1, 0),
    }
    assert password.asked == 1
    assert password.given[0] == bytearray(len(PASSWORD))  # wiped after use
    assert [command.action for command in desktop.commands] == ["cookies_consent", "cookies_set", "cookies_end"]
    [asked] = desktop.asked
    assert asked == {
        "purpose": "import",
        "profile": "Default",
        "sites": [
            {"site": "example.co.uk", "cookies": 1, "kind": None},
            {"site": "example.org", "cookies": 3, "kind": None},
        ],
        "seconds": 100,
    }
    [command] = desktop.handed()
    assert (command.kind, command.actor, command.arguments["grant"]) == ("person", "cookie-import", GRANT)
    sent = {cookie["name"]: cookie for cookie in command.arguments["cookies"]}
    assert set(sent) == {"sid", "pref", "__Host-token", "cart"}
    assert sent["sid"] == {
        "url": "https://mail.example.org/",
        "name": "sid",
        "value": "",  # dropped from memory after the hand-over; the desktop kept its copy
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "sameSite": "lax",
        "expirationDate": pytest.approx(EXPIRES),
    }
    stored = {name: cookie for (_url, name), cookie in desktop.store.items()}
    assert stored["sid"]["value"] == "secret-mail-session-1"
    assert stored["pref"]["domain"] == ".example.org"
    assert stored["pref"]["url"] == "http://example.org/"
    assert (stored["pref"]["secure"], stored["pref"]["sameSite"]) == (False, "unspecified")
    assert "domain" not in stored["__Host-token"]  # host-only stays host-only
    assert stored["__Host-token"]["sameSite"] == "strict"
    assert "expirationDate" not in stored["cart"]  # a session cookie stays one
    assert (stored["cart"]["url"], stored["cart"]["sameSite"]) == (
        "https://shop.example.co.uk/basket",
        "no_restriction",
    )
    assert not {"SID", "session", "embed", "gone"} & set(stored)


def test_a_site_outside_the_profile_or_malformed_is_refused_before_the_keychain(kernel, service, desktop, password):
    with person(kernel):
        with pytest.raises(HeinzelError, match=r"no cookies to import for wolpertinger\.net"):
            run(kernel, "import", site=["wolpertinger.net"])
        with pytest.raises(HeinzelError, match="as the dry run lists it"):
            run(kernel, "import", site=["mail.example.org"])
    assert password.asked == 0
    assert not desktop.commands


def test_without_the_desktop_app_nothing_is_read_from_the_keychain(kernel, service, password):
    with person(kernel), pytest.raises(HeinzelError, match="desktop app"):
        run(kernel, "import", site=["example.org"])
    assert password.asked == 0


def test_the_terminal_asks_first_and_no_means_nothing_happens(kernel, service, desktop, password):
    with person(kernel, "cli"), pytest.raises(HeinzelError, match="Nothing was imported"):
        run(kernel, "import", site=["example.org"])  # no terminal: the base prompter answers nobody
    assert password.asked == 0
    assert not desktop.commands
    asked: list[list[str]] = []

    def yes(chosen):
        asked.append(chosen)
        return True

    with person(kernel, "cli"):
        result = service.import_sites("Default", ["example.org"], yes)
    assert asked == [["example.org"]]
    assert result.imported == 3


@pytest.mark.parametrize(
    ("authentication", "kind"),
    [
        ("web-session", "heinzel"),  # a Heinzel's turn the person started in the web app
        ("mcp-stdio", "local-agent"),
        ("api-bearer", "token"),
        ("api-bearer", "person"),  # a token, even the owner's own
        ("web-device", "person"),  # a paired phone or the widget
        ("daemon", "daemon"),
        ("self-chat", "heinzel"),
    ],
)
@pytest.mark.usefixtures("service")
def test_agents_tokens_devices_and_the_daemon_are_refused(kernel, desktop, password, authentication, kind):
    with person(kernel, authentication, kind):
        for name, arguments in [
            ("profiles", {}),
            ("preview", {}),
            ("import", {"site": ["example.org"]}),
            ("imported", {}),
            ("remove", {"every": True}),
        ]:
            with pytest.raises(NotThePersonError):
                run(kernel, name, **arguments)
    assert password.asked == 0
    assert not desktop.commands


def test_without_any_caller_a_plugin_call_is_refused(kernel, service, password):
    user = kernel.resolve(CurrentUser)
    with user.local("cli"), pytest.raises(NotThePersonError):  # an identity, but no head named the person as caller
        service.preview("Default")
    with pytest.raises(NotThePersonError):
        service.import_sites("Default", ["example.org"])
    assert password.asked == 0


def test_no_agent_ever_sees_the_operations_as_tools(kernel):
    for head in (MCP_STDIO, MCP_HTTP, API_PRIVATE):
        assert not [item for item in exposed(kernel, head) if item.record.qualname == QUALNAME]
    session = kernel.resolve(ChatService).open(None).id
    assert not [tool for tool in chat_tools(kernel, session) if "cookies" in tool.name]


def test_values_are_in_no_log_result_or_ledger(kernel, service, desktop, caplog):
    caplog.set_level(logging.DEBUG)
    with person(kernel):
        outputs = [
            run(kernel, "preview").model_dump_json(),
            run(kernel, "import", site=["example.org", "google.com", "mybank.de"]).model_dump_json(),
            run(kernel, "imported").model_dump_json(),
        ]
    ledger = (kernel.settings.state_dir / "ui" / "browser-cookies.json").read_text()
    assert (kernel.settings.state_dir / "ui" / "browser-cookies.json").stat().st_mode & 0o777 == 0o600
    seen = "\n".join([*outputs, ledger, caplog.text, *(repr(record.__dict__) for record in caplog.records)])
    assert not [secret for secret in SECRETS if secret in seen]
    assert PASSWORD.decode() not in seen
    [line] = [record for record in caplog.records if record.getMessage() == "browser.cookie.import"]
    assert "sid" not in repr(line.__dict__)
    cookie = _chrome.read(service._chrome / "Default", values=True)[1][0]
    assert "secret" not in repr(cookie)


def test_a_cookie_the_browser_refuses_is_counted_and_not_remembered(kernel, service, desktop):
    desktop.refuse = {"pref"}
    with person(kernel):
        result = run(kernel, "import", site=["example.org"])
        assert (result.imported, result.skipped) == (2, 2)
        assert run(kernel, "imported").sites[0].cookies == 2


# --- the undo ---


def test_each_site_is_taken_out_again_on_its_own(kernel, service, desktop):
    with person(kernel):
        run(kernel, "import", site=["example.org", "example.co.uk"])
        assert [(item.site, item.cookies) for item in run(kernel, "imported").sites] == [
            ("example.co.uk", 1),
            ("example.org", 3),
        ]
        assert next(item for item in run(kernel, "preview").sites if item.site == "example.org").imported
        removed = run(kernel, "remove", site=["example.org"])
        assert (removed.sites, removed.cookies) == (["example.org"], 3)
        assert {name for (_url, name) in desktop.store} == {"cart"}
        assert [item.site for item in run(kernel, "imported").sites] == ["example.co.uk"]
        with pytest.raises(HeinzelError, match=r"No cookies were imported for example\.org"):
            run(kernel, "remove", site=["example.org"])
        assert run(kernel, "remove", every=True).sites == ["example.co.uk"]
        assert not desktop.store
        assert not run(kernel, "imported").sites
    last = desktop.handed("cookies_remove")[-1]
    assert last.arguments == {"grant": GRANT, "cookies": [{"url": "https://shop.example.co.uk/basket", "name": "cart"}]}
    assert desktop.asked[-1] == {
        "purpose": "remove",
        "sites": [{"site": "example.co.uk", "cookies": 1, "kind": None}],
        "seconds": 100,
    }


# --- the terminal's hand-over through the relay ---


def test_the_terminal_hands_the_cookies_to_the_process_with_the_desktop(make_kernel, kernel, chrome, password, desktop):
    terminal = make_kernel(builtins=True)
    made = CookieImport(
        terminal, chrome=chrome, system="darwin", password=password, cipher=fixture_cipher, clock=lambda: NOW
    )
    with person(terminal, "cli"):
        result = made.import_sites("Default", ["example.org"], lambda _chosen: True)
        assert result.imported == 3
        assert {name for (_url, name) in desktop.store} == {"sid", "pref", "__Host-token"}
        assert made.remove(["example.org"]).cookies == 3
    assert not desktop.store


GOOD = wire_cookie(
    _chrome.ChromeCookie(
        host=".example.org", name="n", path="/", expires=None, secure=True, http_only=False, same_site=1,
        partitioned=False,
    ),
    "v",
)  # fmt: skip
SITE = [{"site": "example.org", "cookies": 1, "kind": None}]


def consent(kernel, purpose="import", sites=SITE):
    return forward(kernel, "cookies_consent", {"purpose": purpose, "sites": sites, "seconds": 100})


def test_the_relay_end_passes_only_well_formed_cookie_hand_overs(kernel, desktop):
    assert forward(kernel, "cookies_probe", {}) == {}
    grant = consent(kernel)["grant"]
    assert forward(kernel, "cookies_set", {"grant": grant, "cookies": [GOOD]})["set"] == 1
    for action, arguments in [
        ("click", {}),
        ("cookies_set", {"grant": grant, "cookies": [GOOD | {"url": "javascript:alert(1)"}]}),
        ("cookies_set", {"grant": grant, "cookies": [GOOD | {"extra": 1}]}),
        ("cookies_set", {"grant": grant, "cookies": []}),
        ("cookies_remove", {"grant": grant, "cookies": [{"url": "https://example.org/", "name": "n", "value": "v"}]}),
        ("cookies_consent", {"purpose": "import", "sites": [], "seconds": 100}),
        ("cookies_consent", {"purpose": "import", "sites": SITE, "seconds": 1000}),
    ]:
        with pytest.raises(HeinzelError):
            forward(kernel, action, arguments)
    assert [command.action for command in desktop.commands] == ["cookies_probe", "cookies_consent", "cookies_set"]
    assert json.dumps(desktop.commands[-1].arguments)


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("cookies_set", {"cookies": [GOOD]}),  # no grant at all
        ("cookies_set", {"grant": "f" * 43, "cookies": [GOOD]}),  # a made-up one
        ("cookies_remove", {"cookies": [{"url": "https://example.org/", "name": "n"}]}),
        ("cookies_remove", {"grant": "f" * 43, "cookies": [{"url": "https://example.org/", "name": "n"}]}),
    ],
)
def test_a_forged_local_hand_over_over_the_relay_socket_is_refused(kernel, desktop, action, arguments):
    """Any process of this user reaches the relay socket; without the dialog's grant it changes nothing."""
    answer = relay(kernel.settings.state_dir, "cookies", "", action, arguments)
    assert answer is not None
    assert "error" in answer
    assert "result" not in answer
    assert not desktop.handed("cookies_set")
    assert not desktop.handed("cookies_remove")
    assert not desktop.store


def test_a_grant_covers_only_its_sites_its_purpose_and_one_hand_over(kernel, desktop):
    grant = consent(kernel)["grant"]
    bank = GOOD | {"url": "https://www.mybank.de/"}
    del bank["domain"]
    for arguments in (
        {"grant": grant, "cookies": [bank]},  # another site
        {
            "grant": grant,
            "cookies": [GOOD | {"url": "https://example.org.evil.test/", "domain": ".example.org.evil.test"}],
        },
    ):
        with pytest.raises(NotGrantedError):
            forward(kernel, "cookies_set", arguments)
    with pytest.raises(NotGrantedError):  # an import grant removes nothing
        forward(kernel, "cookies_remove", {"grant": grant, "cookies": [{"url": "https://example.org/", "name": "n"}]})
    forward(kernel, "cookies_end", {"grant": grant})
    with pytest.raises(NotGrantedError):  # one-time: gone with its hand-over
        forward(kernel, "cookies_set", {"grant": grant, "cookies": [GOOD]})
    assert not desktop.handed("cookies_set")
    # Also through the relay socket, a refused grant is an error, never a result.
    answer = relay(kernel.settings.state_dir, "cookies", "", "cookies_set", {"grant": grant, "cookies": [GOOD]})
    assert answer == {"error": _grants.NO_GRANT}


def test_a_grant_ends_after_its_time(kernel, desktop, monkeypatch):
    grant = consent(kernel)["grant"]
    now = _grants.time.monotonic()
    monkeypatch.setattr(_grants.time, "monotonic", lambda: now + _grants.GRANT_SECONDS + 1)
    with pytest.raises(NotGrantedError):
        forward(kernel, "cookies_set", {"grant": grant, "cookies": [GOOD]})


def test_a_no_in_the_desktop_dialog_imports_and_removes_nothing(kernel, service, desktop, password):
    desktop.allow = False
    with person(kernel), pytest.raises(HeinzelError, match="did not allow it in the desktop app"):
        run(kernel, "import", site=["example.org"])
    assert password.asked == 0  # the Keychain is asked only after the person's click
    assert not desktop.handed()
    desktop.allow = True
    with person(kernel):
        run(kernel, "import", site=["example.org"])
    desktop.allow = False
    with person(kernel), pytest.raises(HeinzelError, match="Nothing was removed"):
        run(kernel, "remove", every=True)
    assert not desktop.handed("cookies_remove")
    assert len(desktop.store) == 3


def test_a_typed_yes_on_a_terminal_does_not_complete_an_import(kernel, service, desktop, password):
    """A script that answers the terminal's y/N still meets the desktop's dialog, which it cannot answer."""
    desktop.allow = False
    with person(kernel, "cli"), pytest.raises(HeinzelError, match="did not allow it in the desktop app"):
        service.import_sites("Default", ["example.org"], lambda _chosen: True)
    assert password.asked == 0
    assert not desktop.store


def test_a_hand_over_that_fails_half_way_keeps_an_undo_for_what_came_in(kernel, service, desktop, monkeypatch):
    monkeypatch.setattr(_service, "BATCH_BYTES", 1)  # one cookie per batch
    desktop.fail_after = 2  # the third batch times out
    with person(kernel), pytest.raises(BrowserError, match="in time"):
        run(kernel, "import", site=["example.org"])
    assert len(desktop.store) == 2
    desktop.fail_after = None
    with person(kernel):
        [entry] = run(kernel, "imported").sites
        assert (entry.site, entry.cookies) == ("example.org", 2)
        assert run(kernel, "remove", site=["example.org"]).cookies == 2
    assert not desktop.store
    assert desktop.commands[-1].action == "cookies_end"


def test_the_key_and_the_password_are_wiped_after_an_import(kernel, service, desktop, password, monkeypatch):
    keys: list[bytearray] = []
    derive = _crypto.derive_key

    def kept(given):
        keys.append(derive(given))
        return keys[-1]

    monkeypatch.setattr(_crypto, "derive_key", kept)
    with person(kernel):
        run(kernel, "import", site=["example.org"])
    assert keys == [bytearray(_crypto.KEY_LENGTH)]
    assert password.given == [bytearray(len(PASSWORD))]


def test_every_consent_says_agents_then_act_as_the_person_and_what_always_allow_means(kernel, service, desktop):
    assert AGENTS_ACT == "Heinzels and other agents that use the built-in browser can then act as you on these sites."
    assert '"Allow", not "Always Allow"' in ALWAYS_ALLOW
    assert cli_consent_list(["example.org", "mybank.de", "google.de", "gmail.com"]) == (
        "example.org, mybank.de (bank or payments), google.de (sign-in provider), gmail.com (email)"
    )
    said: list[str] = []

    class Terminal(Prompter):
        interactive = True

        def say(self, text: str) -> None:
            said.append(text)

        def confirm(self, question: str, *, default: bool = False) -> bool:
            said.append(question)
            return False

    [operation] = [
        let for record, let in kernel.lets(OperationLet) if record.qualname == QUALNAME and let.name == "import"
    ]
    with person(kernel, "cli"), pytest.raises(HeinzelError, match="Nothing was imported"):
        operation.func(service, Terminal(), ["example.org", "mybank.de"], "Default")
    text = "\n".join(said)
    assert AGENTS_ACT in text
    assert ALWAYS_ALLOW in text
    assert "mybank.de (bank or payments)" in text
    assert not desktop.commands


@pytest.mark.skipif(sys.platform != "darwin", reason="the macOS Keychain")
def test_the_keychain_answers_a_missing_item_with_a_clean_refusal():
    """A made-up item that does not exist: no prompt, no secret; never Chrome's own."""
    with pytest.raises(_keychain.KeychainRefusedError, match="no Safe Storage password"):
        _keychain.chrome_password("hz test item that does not exist 7f3c", "hz-test")


@pytest.mark.parametrize(
    ("status", "words"),
    [(-25300, "no Safe Storage password"), (-128, "did not allow"), (-25293, "did not allow"), (-1, "status -1")],
)
def test_each_keychain_status_has_its_own_refusal(status, words):
    assert words in _keychain._refusal(status)


@pytest.mark.parametrize(
    ("host", "site"),
    [
        ("www.kcb.co.ke", "kcb.co.ke"),
        ("shop.duka.co.ke", "duka.co.ke"),
        ("login.sars.gov.gh", "sars.gov.gh"),
        ("co.ke", None),  # a public suffix is nobody's site
        ("a.b.ck", "a.b.ck"),  # a wildcard rule, *.ck
        ("www.ck", "www.ck"),  # its exception, !www.ck
    ],
)
def test_no_site_groups_two_owners_under_a_public_suffix(host, site):
    assert site_of(host) == site


def test_two_owners_under_one_generic_second_level_are_two_sites(kernel, tmp_path, password, desktop):
    chrome = make_chrome(
        tmp_path,
        rows=[
            ("www.kcb.co.ke", "sid", "made-up-1", "/", FUTURE, 1, 1, 1, False),
            ("shop.duka.co.ke", "sid", "made-up-2", "/", FUTURE, 1, 1, 1, False),
        ],
    )
    made = CookieImport(
        kernel, chrome=chrome, system="darwin", password=password, cipher=fixture_cipher, clock=lambda: NOW
    )
    kernel.bind(CookieImport, made)
    with person(kernel):
        sites = {item.site for item in run(kernel, "preview").sites}
        assert {"kcb.co.ke", "duka.co.ke"} <= sites
        assert "co.ke" not in sites
        run(kernel, "import", site=["kcb.co.ke"])
    assert {url for url, _name in desktop.store} == {"https://www.kcb.co.ke/"}


def test_the_cli_head_with_a_piped_yes_imports_nothing(kernel, service, desktop, password):
    """`hz ui browser cookie import` with `y` on a pipe: no terminal, so the courtesy question already says no."""
    result = CliHarness(kernel).invoke(["ui", "browser", "cookie", "import", "example.org"], stdin="y\n")
    assert result.exit_code != 0
    assert "Nothing was imported" in result.output
    assert password.asked == 0
    assert not desktop.commands


def test_the_dialog_gets_hz_s_own_kinds_sensitive_first_never_the_senders(kernel, desktop):
    sites = [{"site": "example.org", "cookies": 1, "kind": None}, {"site": "mybank.de", "cookies": 0, "kind": None}]
    forward(kernel, "cookies_consent", {"purpose": "import", "sites": sites, "seconds": 100})
    assert desktop.asked[-1]["sites"] == [
        {"site": "mybank.de", "cookies": 0, "kind": "money"},  # marked, and first, whatever the sender said
        {"site": "example.org", "cookies": 1, "kind": None},
    ]
    forward(
        kernel,
        "cookies_consent",
        {"purpose": "import", "sites": [{"site": "example.org", "cookies": 1, "kind": "money"}], "seconds": 100},
    )
    assert desktop.asked[-1]["sites"] == [{"site": "example.org", "cookies": 1, "kind": None}]


def test_a_consent_with_a_26th_site_or_a_public_suffix_never_reaches_the_dialog(kernel, desktop):
    harmless = [{"site": f"site{index}.example.org", "cookies": 1, "kind": None} for index in range(25)]
    for sites in (
        [*harmless, {"site": "mybank.de", "cookies": 1, "kind": None}],  # a sensitive 26th, unmarked by the sender
        [{"site": "com", "cookies": 1, "kind": None}],
        [{"site": "co.ke", "cookies": 1, "kind": None}],
        [{"site": "www.mybank.de", "cookies": 1, "kind": None}],  # a host, not its site
        [{"site": "example.org", "cookies": 1, "kind": None}] * 2,
    ):
        with pytest.raises(HeinzelError):
            forward(kernel, "cookies_consent", {"purpose": "import", "sites": sites, "seconds": 100})
        answer = relay(
            kernel.settings.state_dir,
            "cookies",
            "",
            "cookies_consent",
            {"purpose": "import", "sites": sites, "seconds": 100},
        )
        assert answer is not None
        assert "error" in answer
    assert not desktop.asked


def test_more_sites_than_one_dialog_shows_are_asked_in_parts(kernel, tmp_path, password, desktop):
    rows = [
        (f"www.site{index:02}.example", "sid", f"made-up-{index}", "/", FUTURE, 1, 1, 1, False) for index in range(30)
    ]
    made = CookieImport(
        kernel, chrome=make_chrome(tmp_path, rows=rows), system="darwin", password=password, cipher=fixture_cipher,
        clock=lambda: NOW,
    )  # fmt: skip
    kernel.bind(CookieImport, made)
    chosen = [f"site{index:02}.example" for index in range(30)]
    with person(kernel):
        assert run(kernel, "import", site=chosen).imported == 30
        assert [len(asked["sites"]) for asked in desktop.asked] == [25, 5]
        assert run(kernel, "remove", every=True).cookies == 30
    assert [len(asked["sites"]) for asked in desktop.asked] == [25, 5, 25, 5]
    assert not desktop.store
