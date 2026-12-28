"""Chrome cookie import (ADR 0173, ADR 0189) with fake apps and made-up cookies: no Chrome folder, no Keychain."""

import json
import logging
import re
from contextlib import contextmanager
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.kernel import Caller, CallIdentity, CurrentUser, OperationLet, Prompter, calling, chat_tools
from heinzel.kernel._browser import BrowserBridge, BrowserCommand, BrowserError
from heinzel.kernel._browser_relay import relay
from heinzel.kernel._exposure import API_PRIVATE, MCP_HTTP, MCP_STDIO, exposed
from heinzel.kernel._identity import LOCAL_PERMISSIONS
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.ui.browser import cookie
from heinzel.modules.ui.browser.cookie import _grants
from heinzel.modules.ui.browser.cookie import consent_list as cli_consent_list
from heinzel.modules.ui.browser.cookie._app_list import UPDATE_APP
from heinzel.modules.ui.browser.cookie._grants import NotGrantedError
from heinzel.modules.ui.browser.cookie._service import (
    AGENTS_ACT,
    REMOVE_PYTHON,
    CookieImport,
    NotThePersonError,
    forward,
)
from heinzel.modules.ui.browser.cookie._sites import category_of, site_of
from heinzel.services.core._cookie_bridge import APP_COOKIES, COOKIES, CookieBridge
from heinzel.testing.transports import CliHarness
from tests._fake_chrome import FUTURE, NOW, PAST, ROWS, SECRETS

pytestmark = pytest.mark.unit

QUALNAME = "ui.browser.cookie"


GRANT = "g" * 43
LISTS = ("cookies_profiles", "cookies_sites")


class App:
    """The Mac app's end of its bridge: its dialog answers `allow`, it imports `rows` by itself and answers names.

    It checks nothing of an import's or a removal's grant itself, so every refusal of one the tests see is this
    process's own. A list it shows as the real one does: only for the live grant of a press (`shows`). `lists`: whether
    it can; an app up to 0.9.99rc70 only imports.
    """

    def __init__(self, rows=ROWS, *, lists: bool = True) -> None:
        self.rows = rows
        self.lists = lists
        self.shows = True
        self.shown_for: str | None = None
        """The live grant to show lists."""
        self.pressed = 0
        """How often it asked the person whether it may show them."""
        self.listing: dict | None = None
        """What it answers to a request for a list instead of the list."""
        self.commands: list[BrowserCommand] = []
        self.store: set[tuple[str, str]] = set()
        self.allow = True
        self.acknowledges = True
        self.answer: dict | None = None
        self.asked: list[dict] = []
        """Its questions about an import or a removal."""

    def handed(self, action: str) -> list[BrowserCommand]:
        return [command for command in self.commands if command.action == action]

    def __call__(self, command: BrowserCommand) -> dict:
        self.commands.append(command)
        assert (command.kind, command.actor) == ("person", "cookie-import")
        if command.action in LISTS or command.arguments.get("purpose") == "list":
            return self.show(command)
        if command.action == "cookies_consent":
            self.asked.append(dict(command.arguments))
            return {"allowed": True, "grant": GRANT} if self.allow else {"allowed": False}
        if command.action == "cookies_probe":
            return {"imports": True, "lists": True} if self.lists else {"imports": True}
        if command.action == "cookies_end" and command.arguments["grant"] == self.shown_for:
            self.shown_for = None
        if command.action == "cookies_ack" and not self.acknowledges:
            gone = "gone"
            raise BrowserError(gone, code="failed")
        if command.action == "cookies_import":
            return self.answer or self.imports(command.arguments["sites"])
        if command.action == "cookies_remove":
            self.store -= {(cookie["url"], cookie["name"]) for cookie in command.arguments["cookies"]}
        return {}

    def show(self, command: BrowserCommand) -> dict:
        """The question about lists, where each Show gives a new grant, and the lists for that grant alone."""
        if not self.lists:
            unknown = "Invalid cookie hand-over."
            raise BrowserError(unknown, code="invalid")
        if command.action == "cookies_consent":
            self.pressed += 1
            self.shown_for = f"shown-{self.pressed}".ljust(43, "s") if self.shows else None
            return {"allowed": True, "grant": self.shown_for} if self.shows else {"allowed": False}
        if command.arguments["grant"] != self.shown_for:
            return {"state": "ungranted"}
        return self.listing if self.listing is not None else self.listed(command)

    def listed(self, command: BrowserCommand) -> dict:
        if command.action == "cookies_profiles":
            names = [{"id": "Default", "name": "Person"}, {"id": "Profile 1", "name": "Work"}]
            return {"state": "listed", "profiles": names}
        hosts = [site_of(row[0]) for row in self.rows if row[4] != PAST and not row[8]]
        sites = [{"site": site, "cookies": hosts.count(site)} for site in sorted({host for host in hosts if host})]
        return {"state": "listed", "sites": sites, "skipped": len(self.rows) - len(hosts)}

    def imports(self, sites: list[str]) -> dict:
        ledger, counts = [], {site: [0, 0] for site in sites}
        for host, name, _value, path, expires, secure, _http, _same, partitioned in self.rows:
            if (site := site_of(host)) not in counts:
                continue
            kept = expires != PAST and not partitioned
            counts[site][not kept] += 1
            if kept:
                url = f"{'https' if secure else 'http'}://{host.lstrip('.')}{path}"
                ledger.append({"url": url, "name": name, "domain": host, "path": path})
        self.store |= {(entry["url"], entry["name"]) for entry in ledger}
        return {
            "sites": [{"site": site, "imported": kept, "skipped": left} for site, (kept, left) in counts.items()],
            "ledger": ledger,
        }


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def service(kernel):
    made = CookieImport(kernel, system="darwin", clock=lambda: NOW)
    kernel.bind(CookieImport, made)
    return made


@contextmanager
def connected(bridge, link):
    bridge.connect(link)
    try:
        yield link
    finally:
        bridge.disconnect(link)


@pytest.fixture
def app(kernel):
    with connected(kernel.resolve(CookieBridge), App()) as app:
        yield app


@contextmanager
def person(kernel, authentication="web-session", kind="person"):
    user = kernel.resolve(CurrentUser)
    identity = CallIdentity(user.owner(), authentication, "local", "hz-local", LOCAL_PERMISSIONS)
    with user.using(identity), calling(Caller(kind, authentication)):
        yield


def run(kernel, name, **arguments):
    [operation] = [let for record, let in kernel.lets(OperationLet) if record.qualname == QUALNAME and let.name == name]
    return kernel.invoke(operation, **arguments)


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


def test_profiles_say_when_the_mac_app_is_connected_which_alone_imports(kernel, service, app):
    with person(kernel):
        assert run(kernel, "profiles").desktop is True
        kernel.resolve(CookieBridge).disconnect(app)
        with connected(kernel.resolve(BrowserBridge), App()):  # the desktop app, for agents' tabs
            assert run(kernel, "profiles").desktop is False


def test_the_dry_run_lists_sites_from_hosts_alone_without_the_keychain(kernel, service, app):
    with person(kernel):
        result = run(kernel, "preview", profile="Default")
    assert {(item.site, item.cookies, item.category) for item in result.sites} == {
        ("example.org", 3, None),
        ("example.co.uk", 1, None),
        ("google.com", 1, "sign-in"),
        ("mybank.de", 1, "money"),
    }
    assert result.skipped == 2  # expired, partitioned
    assert not any(secret in result.model_dump_json() for secret in SECRETS)


@pytest.mark.parametrize("system", ["linux", "win32", "freebsd"])
def test_other_systems_refuse_and_say_why(kernel, app, system):
    kernel.bind(CookieImport, CookieImport(kernel, system=system))
    with person(kernel):
        result = run(kernel, "profiles")
        assert not result.supported
        assert result.reason
        for ask in ({"name": "preview"}, {"name": "import", "site": ["example.org"]}):
            with pytest.raises(HeinzelError) as refused:
                run(kernel, **ask)
            assert str(refused.value) == result.reason
    assert not app.commands


# --- the import ---


def test_the_mac_app_imports_the_chosen_sites_and_hz_keeps_their_names(kernel, service, app):
    with person(kernel):
        result = run(kernel, "import", site=["example.org", "example.co.uk"], profile="Default")
    assert (result.imported, result.skipped) == (4, 1)
    assert {item.site: (item.imported, item.skipped) for item in result.sites} == {
        "example.org": (3, 1),
        "example.co.uk": (1, 0),
    }
    assert [command.action for command in app.commands] == [
        "cookies_probe",
        "cookies_consent",  # whether it may look which sites there are; the page brought no grant for that
        "cookies_sites",
        "cookies_end",
        "cookies_consent",
        "cookies_import",
        "cookies_ack",  # after the ledger file is written: only then the app lets the cookies stay
        "cookies_end",
    ]
    assert app.asked == [
        {
            "purpose": "import",
            "profile": "Default",
            "sites": [
                {"site": "example.co.uk", "cookies": 1, "kind": None},
                {"site": "example.org", "cookies": 3, "kind": None},
            ],
            "seconds": 100,
        }
    ]
    [asked] = app.handed("cookies_import")
    assert asked.arguments == {"grant": GRANT, "profile": "Default", "sites": ["example.co.uk", "example.org"]}
    assert not any(secret in json.dumps([command.arguments for command in app.commands]) for secret in SECRETS)


def test_an_app_too_old_to_ask_the_person_first_shows_and_imports_nothing(kernel, service, app):
    app.lists = False
    with person(kernel):
        profiles = run(kernel, "profiles")
        assert (profiles.supported, profiles.reason, profiles.desktop) == (True, UPDATE_APP, True)
        for ask in ({"name": "preview"}, {"name": "import", "site": ["example.org"]}):
            with pytest.raises(BrowserError) as refused:
                run(kernel, **ask)
            assert str(refused.value) == UPDATE_APP
    assert {command.action for command in app.commands} == {"cookies_probe"}


def test_a_site_outside_the_profile_or_malformed_is_refused_before_the_app_asks_the_person(kernel, service, app):
    with person(kernel):
        with pytest.raises(HeinzelError, match="as the dry run lists it"):
            run(kernel, "import", site=["mail.example.org"])
        assert not app.commands
        with pytest.raises(HeinzelError, match=r"no cookies to import for wolpertinger\.net"):
            run(kernel, "import", site=["wolpertinger.net"])
    assert not app.asked


@pytest.mark.parametrize("other", [None, BrowserBridge])
def test_without_the_mac_app_nothing_is_imported_whatever_else_is_open(kernel, service, other):
    with person(kernel), connected(kernel.resolve(other or CookieBridge), App()) as desktop:
        if other is None:
            kernel.resolve(CookieBridge).disconnect(desktop)
        with pytest.raises(BrowserError, match="imported by the Heinzel Mac app alone"):
            run(kernel, "import", site=["example.org"])
    assert not desktop.commands


def test_the_terminal_asks_first_and_no_means_nothing_happens(kernel, service, app):
    with person(kernel, "cli"), pytest.raises(HeinzelError, match="Nothing was imported"):
        run(kernel, "import", site=["example.org"])  # no terminal: the base prompter answers nobody
    assert not app.commands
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
def test_agents_tokens_devices_and_the_daemon_are_refused(kernel, app, authentication, kind):
    with person(kernel, authentication, kind):
        for name, arguments in [
            ("status", {}),
            ("profiles", {}),
            ("preview", {}),
            ("import", {"site": ["example.org"]}),
            ("imported", {}),
            ("remove", {"every": True}),
        ]:
            with pytest.raises(NotThePersonError):
                run(kernel, name, **arguments)
    assert not app.commands


def test_without_any_caller_a_plugin_call_is_refused(kernel, service):
    user = kernel.resolve(CurrentUser)
    with user.local("cli"), pytest.raises(NotThePersonError):  # an identity, but no head named the person as caller
        service.preview("Default")
    with pytest.raises(NotThePersonError):
        service.import_sites("Default", ["example.org"])


def test_no_agent_ever_sees_the_operations_as_tools(kernel):
    for head in (MCP_STDIO, MCP_HTTP, API_PRIVATE):
        assert not [item for item in exposed(kernel, head) if item.record.qualname == QUALNAME]
    session = kernel.resolve(ChatService).open(None).id
    assert not [tool for tool in chat_tools(kernel, session) if "cookies" in tool.name]


def test_hz_never_reads_a_value_and_writes_none_down(kernel, service, app, caplog):
    caplog.set_level(logging.DEBUG)
    with person(kernel):
        outputs = [
            run(kernel, "preview").model_dump_json(),
            run(kernel, "import", site=["example.org", "google.com", "mybank.de"]).model_dump_json(),
            run(kernel, "imported").model_dump_json(),
        ]
    ledger = kernel.settings.state_dir / "ui" / "browser-cookies-app.json"
    assert ledger.stat().st_mode & 0o777 == 0o600
    seen = "\n".join([*outputs, ledger.read_text(), caplog.text, *(repr(record.__dict__) for record in caplog.records)])
    assert not [secret for secret in SECRETS if secret in seen]
    [line] = [record for record in caplog.records if record.getMessage() == "browser.cookie.import"]
    assert "sid" not in repr(line.__dict__)


# --- the undo ---


def test_each_site_is_taken_out_again_on_its_own(kernel, service, app):
    with person(kernel):
        run(kernel, "import", site=["example.org", "example.co.uk"])
        assert [(item.site, item.cookies) for item in run(kernel, "imported").sites] == [
            ("example.co.uk", 1),
            ("example.org", 3),
        ]
        assert next(item for item in run(kernel, "preview").sites if item.site == "example.org").imported
        removed = run(kernel, "remove", site=["example.org"])
        assert (removed.sites, removed.cookies) == (["example.org"], 3)
        assert {name for (_url, name) in app.store} == {"cart"}
        assert [item.site for item in run(kernel, "imported").sites] == ["example.co.uk"]
        with pytest.raises(HeinzelError, match=r"No cookies were imported for example\.org"):
            run(kernel, "remove", site=["example.org"])
        assert run(kernel, "remove", every=True).sites == ["example.co.uk"]
        assert not app.store
        assert not run(kernel, "imported").sites
    last = app.handed("cookies_remove")[-1]
    assert last.arguments == {"grant": GRANT, "cookies": [{"url": "https://shop.example.co.uk/basket", "name": "cart"}]}
    assert app.asked[-1] == {
        "purpose": "remove",
        "sites": [{"site": "example.co.uk", "cookies": 1, "kind": None}],
        "seconds": 100,
    }


def older(kernel, *sites: str) -> None:
    """The list of what an hz before the Mac app's import handed to the desktop app's browser."""
    path = kernel.settings.state_dir / "ui" / "browser-cookies.json"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    cookie = {"name": "old", "path": "/"}
    held = {site: [cookie | {"url": f"https://{site}/", "domain": site}] for site in sites}
    was = {"profile": "Default", "at": "2026-12-01T10:00:00Z"}
    entries = {site: was | {"cookies": found} for site, found in held.items()}
    path.touch(mode=0o600)
    path.write_text(json.dumps({"version": 1, "sites": entries}))


def test_what_an_older_hz_imported_is_removed_by_the_app_that_holds_it(kernel, service, app):
    older(kernel, "example.org", "mybank.de")
    with person(kernel):
        run(kernel, "import", site=["example.org"])  # into the Mac app's browser; the older one keeps its own
        assert {item.site: item.cookies for item in run(kernel, "imported").sites} == {"example.org": 4, "mybank.de": 1}
        with pytest.raises(BrowserError, match=r"example\.org are in the built-in browser of the Heinzel desktop app"):
            run(kernel, "remove", site=["example.org"])
        assert len(app.store) == 3, "nothing is removed while one of the two is not open"
        with connected(kernel.resolve(BrowserBridge), App()) as desktop:
            assert run(kernel, "remove", site=["example.org"]).cookies == 4
            assert not app.store
            [taken] = desktop.handed("cookies_remove")
            assert taken.arguments["cookies"] == [{"url": "https://example.org/", "name": "old"}]
            assert run(kernel, "remove", every=True).sites == ["mybank.de"]
        assert not run(kernel, "imported").sites
    assert [command.action for command in desktop.commands if "import" in str(command.arguments)] == []


# --- the terminal's hand-over through the relay ---


def test_the_terminal_reaches_the_app_through_the_process_that_holds_its_bridge(make_kernel, kernel, app):
    terminal = make_kernel(builtins=True)
    made = CookieImport(terminal, system="darwin", clock=lambda: NOW)
    with person(terminal, "cli"):
        assert made.import_sites("Default", ["example.org"], lambda _chosen: True).imported == 3
        assert {name for (_url, name) in app.store} == {"sid", "pref", "__Host-token"}
        assert made.remove(["example.org"]).cookies == 3
    assert not app.store


GONE = {"url": "https://example.org/", "name": "n"}
SITE = [{"site": "example.org", "cookies": 1, "kind": None}]
IMPORT = {"profile": "Default", "sites": ["example.org"]}


def consent(kernel, purpose="import", sites=SITE, *, app=True):
    return forward(kernel, "cookies_consent", {"purpose": purpose, "sites": sites, "seconds": 100}, app=app)


def test_the_relay_end_passes_only_well_formed_cookie_hand_overs_and_never_a_value(kernel, app):
    assert forward(kernel, "cookies_probe", {}, app=True)["imports"] is True
    grant = consent(kernel)["grant"]
    assert forward(kernel, "cookies_import", {"grant": grant, **IMPORT}, app=True)["sites"][0]["imported"] == 3
    value = {**GONE, "value": "x", "path": "/", "secure": True, "httpOnly": True, "sameSite": "lax"}
    for action, arguments in [
        ("click", {}),
        ("cookies_profiles", {}),
        ("cookies_profiles", {"grant": GRANT, "profile": "Default"}),
        ("cookies_sites", {"grant": GRANT}),
        ("cookies_sites", {"profile": "Default"}),
        ("cookies_sites", {"grant": GRANT, "profile": "../Default"}),
        ("cookies_sites", {"grant": GRANT, "profile": "Default", "names": True}),
        ("cookies_consent", {"purpose": "list", "seconds": 101}),
        ("cookies_consent", {"purpose": "list", "seconds": 100, "sites": SITE}),
        ("cookies_set", {"grant": grant, "cookies": [value]}),  # what an older hz handed over: there is no such command
        ("cookies_import", {"grant": grant, **IMPORT, "cookies": [value]}),
        ("cookies_import", {"grant": grant, "profile": "../Default", "sites": ["example.org"]}),
        ("cookies_import", {"grant": grant, "profile": "Default", "sites": []}),
        ("cookies_remove", {"grant": grant, "cookies": [value]}),
        ("cookies_consent", {"purpose": "import", "sites": [], "seconds": 100}),
        ("cookies_consent", {"purpose": "import", "sites": SITE, "seconds": 1000}),
    ]:
        with pytest.raises(HeinzelError):
            forward(kernel, action, arguments, app=True)
    assert [command.action for command in app.commands] == ["cookies_probe", "cookies_consent", "cookies_import"]


def test_the_desktop_app_is_never_asked_to_list_or_import(kernel):
    with connected(kernel.resolve(BrowserBridge), App()) as desktop:
        for action, arguments in [
            ("cookies_profiles", {"grant": GRANT}),
            ("cookies_sites", {"grant": GRANT, "profile": "Default"}),
            ("cookies_consent", {"purpose": "list", "seconds": 100}),
            ("cookies_consent", {"purpose": "import", "sites": SITE, "seconds": 100}),
            ("cookies_import", {"grant": GRANT, **IMPORT}),
        ]:
            with pytest.raises(HeinzelError, match="imported by the Heinzel Mac app alone"):
                forward(kernel, action, arguments)
            assert "error" in (relay(kernel.settings.state_dir, COOKIES, "", action, arguments) or {})
    assert not desktop.commands


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("cookies_import", IMPORT),  # no grant at all
        ("cookies_import", {"grant": "f" * 43, **IMPORT}),  # a made-up one
        ("cookies_remove", {"cookies": [GONE]}),
        ("cookies_remove", {"grant": "f" * 43, "cookies": [GONE]}),
    ],
)
def test_a_forged_local_hand_over_over_the_relay_socket_is_refused(kernel, app, action, arguments):
    """Any process of this user reaches the relay socket; without the dialog's grant it changes nothing."""
    answer = relay(kernel.settings.state_dir, APP_COOKIES, "", action, arguments)
    assert answer is not None
    assert "error" in answer
    assert "result" not in answer
    assert not app.commands


def test_a_grant_covers_only_its_sites_its_purpose_its_app_and_one_hand_over(kernel, app):
    grant = consent(kernel)["grant"]
    with pytest.raises(NotGrantedError):  # another site
        forward(kernel, "cookies_import", {"grant": grant, "profile": "Default", "sites": ["mybank.de"]}, app=True)
    with pytest.raises(NotGrantedError):  # an import grant removes nothing
        forward(kernel, "cookies_remove", {"grant": grant, "cookies": [GONE]}, app=True)
    grant = consent(kernel, "remove")["grant"]
    with pytest.raises(NotGrantedError):  # a site that only looks like it
        forward(
            kernel, "cookies_remove", {"grant": grant, "cookies": [GONE | {"url": "https://example.org.evil.test/"}]},
            app=True,
        )  # fmt: skip
    with connected(kernel.resolve(BrowserBridge), App()), pytest.raises(NotGrantedError):  # the other app's dialog
        forward(kernel, "cookies_remove", {"grant": grant, "cookies": [GONE]})
    forward(kernel, "cookies_end", {"grant": grant}, app=True)
    with pytest.raises(NotGrantedError):  # one-time: gone with its hand-over
        forward(kernel, "cookies_remove", {"grant": grant, "cookies": [GONE]}, app=True)
    assert not app.handed("cookies_remove")
    assert not app.handed("cookies_import")
    # Also through the relay socket, a refused grant is an error, never a result.
    answer = relay(kernel.settings.state_dir, APP_COOKIES, "", "cookies_remove", {"grant": grant, "cookies": [GONE]})
    assert answer == {"error": _grants.NO_GRANT}


def test_a_grant_ends_after_its_time(kernel, app, monkeypatch):
    grant = consent(kernel)["grant"]
    now = _grants.time.monotonic()
    monkeypatch.setattr(_grants.time, "monotonic", lambda: now + _grants.GRANT_SECONDS + 1)
    with pytest.raises(NotGrantedError):
        forward(kernel, "cookies_import", {"grant": grant, **IMPORT}, app=True)


def test_a_no_in_the_apps_dialog_imports_and_removes_nothing(kernel, service, app):
    app.allow = False
    with person(kernel), pytest.raises(HeinzelError, match="did not allow it in the app"):
        run(kernel, "import", site=["example.org"])
    assert not app.handed("cookies_import")
    app.allow = True
    with person(kernel):
        run(kernel, "import", site=["example.org"])
    app.allow = False
    with person(kernel), pytest.raises(HeinzelError, match="Nothing was removed"):
        run(kernel, "remove", every=True)
    assert not app.handed("cookies_remove")
    assert len(app.store) == 3


def test_a_typed_yes_on_a_terminal_does_not_complete_an_import(kernel, service, app):
    """A script that answers the terminal's y/N still meets the app's dialog, which it cannot answer."""
    app.allow = False
    with person(kernel, "cli"), pytest.raises(HeinzelError, match="did not allow it in the app"):
        service.import_sites("Default", ["example.org"], lambda _chosen: True)
    assert not app.store


def test_every_consent_says_agents_then_act_as_the_person_and_to_take_python_off_the_key(kernel, service, app):
    assert AGENTS_ACT == "Heinzels and other agents that use the built-in browser can then act as you on these sites."
    assert 'remove Python: Keychain Access, login, "Chrome Safe Storage", Access Control' in REMOVE_PYTHON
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
    assert REMOVE_PYTHON in text
    assert "mybank.de (bank or payments)" in text
    assert not app.commands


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


def test_two_owners_under_one_generic_second_level_are_two_sites(kernel, service, app):
    app.rows = [
        ("www.kcb.co.ke", "sid", "made-up-1", "/", FUTURE, 1, 1, 1, False),
        ("shop.duka.co.ke", "sid", "made-up-2", "/", FUTURE, 1, 1, 1, False),
    ]
    with person(kernel):
        sites = {item.site for item in run(kernel, "preview").sites}
        assert {"kcb.co.ke", "duka.co.ke"} <= sites
        assert "co.ke" not in sites
        run(kernel, "import", site=["kcb.co.ke"])
    assert {url for url, _name in app.store} == {"https://www.kcb.co.ke/"}


def test_the_cli_head_with_a_piped_yes_imports_nothing(kernel, service, app):
    """`hz ui browser cookie import` with `y` on a pipe: no terminal, so the courtesy question already says no."""
    result = CliHarness(kernel).invoke(["ui", "browser", "cookie", "import", "example.org"], stdin="y\n")
    assert result.exit_code != 0
    assert "Nothing was imported" in result.output
    assert not app.commands


def test_the_dialog_gets_hz_s_own_kinds_sensitive_first_never_the_senders(kernel, app):
    sites = [{"site": "example.org", "cookies": 1, "kind": None}, {"site": "mybank.de", "cookies": 0, "kind": None}]
    forward(kernel, "cookies_consent", {"purpose": "import", "sites": sites, "seconds": 100}, app=True)
    assert app.asked[-1]["sites"] == [
        {"site": "mybank.de", "cookies": 0, "kind": "money"},  # marked, and first, whatever the sender said
        {"site": "example.org", "cookies": 1, "kind": None},
    ]
    forward(
        kernel,
        "cookies_consent",
        {"purpose": "import", "sites": [{"site": "example.org", "cookies": 1, "kind": "money"}], "seconds": 100},
        app=True,
    )
    assert app.asked[-1]["sites"] == [{"site": "example.org", "cookies": 1, "kind": None}]


def test_a_consent_with_a_26th_site_or_a_public_suffix_never_reaches_the_dialog(kernel, app):
    harmless = [{"site": f"site{index}.example.org", "cookies": 1, "kind": None} for index in range(25)]
    for sites in (
        [*harmless, {"site": "mybank.de", "cookies": 1, "kind": None}],  # a sensitive 26th, unmarked by the sender
        [{"site": "com", "cookies": 1, "kind": None}],
        [{"site": "co.ke", "cookies": 1, "kind": None}],
        [{"site": "www.mybank.de", "cookies": 1, "kind": None}],  # a host, not its site
        [{"site": "example.org", "cookies": 1, "kind": None}] * 2,
    ):
        with pytest.raises(HeinzelError):
            forward(kernel, "cookies_consent", {"purpose": "import", "sites": sites, "seconds": 100}, app=True)
        answer = relay(
            kernel.settings.state_dir,
            APP_COOKIES,
            "",
            "cookies_consent",
            {"purpose": "import", "sites": sites, "seconds": 100},
        )
        assert answer is not None
        assert "error" in answer
    assert not app.asked


def test_more_sites_than_one_dialog_shows_are_asked_in_parts(kernel, service, app):
    rows = [
        (f"www.site{index:02}.example", "sid", f"made-up-{index}", "/", FUTURE, 1, 1, 1, False) for index in range(30)
    ]
    app.rows = rows
    chosen = [f"site{index:02}.example" for index in range(30)]
    with person(kernel):
        assert run(kernel, "import", site=chosen).imported == 30
        assert [len(asked["sites"]) for asked in app.asked] == [25, 5]
        assert run(kernel, "remove", every=True).cookies == 30
    assert [len(asked["sites"]) for asked in app.asked] == [25, 5, 25, 5]
    assert not app.store


# --- what hz believes of the app's answer ---

LEDGER = {
    "example.org": [
        {"url": "https://mail.example.org/", "name": "sid", "domain": "mail.example.org", "path": "/"},
        {"url": "http://example.org/", "name": "pref", "domain": ".example.org", "path": "/"},
    ],
    "example.co.uk": [
        {"url": "https://shop.example.co.uk/basket", "name": "cart", "domain": "shop.example.co.uk", "path": "/basket"}
    ],
}


@pytest.mark.parametrize(
    ("answer", "named"),
    [
        ({"sites": [], "ledger": [{**LEDGER["example.org"][0], "value": "secret-mail-session-1"}]}, {}),
        ({"sites": [{"site": "example.org", "imported": 1, "skipped": 0}], "ledger": LEDGER["example.co.uk"]}, {}),
        (
            {
                "sites": [{"site": "example.org", "imported": 1, "skipped": 0}],
                "ledger": [{**LEDGER["example.org"][0], "domain": ".mybank.de"}],
            },
            {},
        ),
        (
            {"sites": [{"site": "example.org", "imported": 5, "skipped": 0}], "ledger": LEDGER["example.org"]},
            {"example.org": 2},
        ),
        ({"sites": [{"site": "mybank.de", "imported": 0, "skipped": 0}], "ledger": []}, {}),
        ({"sites": [], "ledger": [], "cookies": []}, {}),
        (
            {
                "sites": [{"site": "example.org", "imported": 3, "skipped": 0}],
                "ledger": [
                    LEDGER["example.org"][0],
                    {"url": "https://a_b.example.org/", "name": "x", "domain": "a_b.example.org", "path": "/"},
                    {
                        "url": "https://bucket.s3.amazonaws.com/",
                        "name": "y",
                        "domain": "bucket.s3.amazonaws.com",
                        "path": "/",
                    },
                ],
            },
            {"example.org": 1},
        ),
    ],
    ids=["a-value", "another-site", "foreign-domain", "counts-lie", "unasked-site", "extra-field", "one-bad-entry"],
)
def test_a_refused_answer_is_believed_in_nothing_but_keeps_the_undo_of_what_it_names(
    kernel, service, app, answer, named
):
    # Refused whole: no count, no result. But a cookie the app says it wrote in an asked site may be in the browser
    # now, so its name is kept and the person can take it out again; nothing outside the asked sites, never a value.
    app.answer = answer
    with person(kernel), pytest.raises(HeinzelError, match="not counts and names alone"):
        run(kernel, "import", site=["example.org"], profile="Default")
    with person(kernel):
        assert {item.site: item.cookies for item in run(kernel, "imported").sites} == named
    if named:
        assert "secret-" not in (kernel.settings.state_dir / "ui" / "browser-cookies-app.json").read_text()


def test_a_refused_answer_is_never_acknowledged_so_the_app_takes_the_import_out_again(kernel, service, app):
    app.answer = {"sites": [{"site": "example.org", "imported": 5, "skipped": 0}], "ledger": LEDGER["example.org"]}
    with person(kernel), pytest.raises(HeinzelError):
        run(kernel, "import", site=["example.org"], profile="Default")
    assert [command.action for command in app.commands][-2:] == ["cookies_import", "cookies_end"]


def test_an_import_the_app_does_not_take_the_acknowledgement_of_is_told_as_taken_back(kernel, service, app):
    app.acknowledges = False
    with person(kernel), pytest.raises(HeinzelError, match="did not confirm this import"):
        run(kernel, "import", site=["example.org"], profile="Default")
    assert [command.action for command in app.commands][-1] == "cookies_end"


def test_no_program_of_hz_can_ask_for_chromes_key_or_open_its_values():
    """The gate of ADR 0189: only the signed Mac app does. The one text that names the item tells the person."""
    source = Path(cookie.__file__).resolve().parents[4]
    assert source.name == "heinzel"
    files = {path.relative_to(source).as_posix(): path.read_text(encoding="utf-8") for path in source.rglob("*.py")}
    asks = r"SecItemCopyMatching|SecKeychainFind|find-generic-password|saltysalt|CCCrypt|encrypted_value|cookies_set"
    found = {name: set(re.findall(asks, text)) for name, text in files.items() if re.search(asks, text)}
    # It reads only entries of a second hz's own name, in one file, and opens no window (`login_keychain_test.py`).
    assert found == {"modules/system/credential/_login_keychain.py": {"SecItemCopyMatching"}}
    named = {name: text.count("Chrome Safe Storage") for name, text in files.items() if "Chrome Safe Storage" in text}
    assert named == {"modules/ui/browser/cookie/_service.py": 1}
