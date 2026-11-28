"""Chrome cookie import (ADR 0172) on a synthetic Chrome folder and a fake desktop: no real profile, no Keychain."""

import json
import logging
import sys
from contextlib import contextmanager

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Caller, CallIdentity, CurrentUser, OperationLet, calling, chat_tools
from heinzel.kernel._browser import BrowserBridge, BrowserCommand
from heinzel.kernel._exposure import API_PRIVATE, MCP_HTTP, MCP_STDIO, exposed
from heinzel.kernel._identity import LOCAL_PERMISSIONS
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.ui.browser.cookies import _chrome, _crypto
from heinzel.modules.ui.browser.cookies._service import CookieImport, NotThePersonError, forward, wire_cookie
from heinzel.modules.ui.browser.cookies._sites import category_of, site_of
from tests._fake_chrome import NOW, PASSWORD, SECRETS, encrypt, fixture_cipher, make_chrome

pytestmark = pytest.mark.unit

QUALNAME = "ui.browser.cookies"


class Desktop:
    """The desktop's cookie end of the bridge: keeps what it was given, refuses what `refuse` names."""

    def __init__(self) -> None:
        self.commands: list[BrowserCommand] = []
        self.store: dict[tuple[str, str], dict] = {}
        self.refuse: set[str] = set()

    def __call__(self, command: BrowserCommand) -> dict:
        self.commands.append(command)
        assert command.kind == "person"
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


# --- profiles and the dry run ---


def test_only_profiles_chrome_lists_with_a_folder_are_offered(kernel, service, chrome):
    with person(kernel):
        result = run(kernel, "profiles")
    assert result.supported
    assert [(item.id, item.name) for item in result.profiles] == [("Default", "Person"), ("Profile 1", "Work")]
    with pytest.raises(HeinzelError, match="no profile"):
        _chrome.profile_folder(chrome, "Profile 9")
    with pytest.raises(HeinzelError, match="no profile"):
        _chrome.profile_folder(chrome, "../Default")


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
    [command] = desktop.commands
    assert (command.action, command.kind, command.actor) == ("cookies_set", "person", "cookie-import")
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
        "expirationDate": pytest.approx(NOW + 86_400 * 30),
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
    [line] = [record for record in caplog.records if record.getMessage() == "browser.cookies.import"]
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
    assert desktop.commands[-1].action == "cookies_remove"
    assert desktop.commands[-1].arguments == {"cookies": [{"url": "https://shop.example.co.uk/basket", "name": "cart"}]}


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


def test_the_relay_end_passes_only_well_formed_cookie_hand_overs(kernel, desktop):
    good = wire_cookie(
        _chrome.ChromeCookie(
            host=".example.org", name="n", path="/", expires=None, secure=True, http_only=False, same_site=1,
            partitioned=False,
        ),
        "v",
    )  # fmt: skip
    assert forward(kernel, "cookies_set", {"cookies": [good]})["set"] == 1
    assert forward(kernel, "cookies_probe", {}) == {}
    for action, arguments in [
        ("click", {}),
        ("cookies_set", {"cookies": [good | {"url": "javascript:alert(1)"}]}),
        ("cookies_set", {"cookies": [good | {"extra": 1}]}),
        ("cookies_set", {"cookies": []}),
        ("cookies_remove", {"cookies": [{"url": "https://example.org/", "name": "n", "value": "v"}]}),
    ]:
        with pytest.raises(HeinzelError):
            forward(kernel, action, arguments)
    assert len(desktop.commands) == 1
    assert json.dumps(desktop.commands[0].arguments)
