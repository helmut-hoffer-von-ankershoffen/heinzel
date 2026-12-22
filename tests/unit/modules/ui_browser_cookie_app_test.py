"""The signed Mac app decrypts imported cookies itself (bead ei58y, flag `app_cookie_import`).

A synthetic Chrome folder and a fake app on the bridge: no real profile, no Keychain. With the flag on, this process
never asks for Chrome's password, never decrypts, and no frame it sends carries a cookie value.
"""

import json

import pytest

from heinzel import HeinzelError
from heinzel.kernel._browser import BrowserBridge, BrowserCommand
from heinzel.modules.ui.browser.cookie._app_import import FEATURE
from heinzel.modules.ui.browser.cookie._service import CookieImport, NotGrantedError, forward
from tests._fake_chrome import NOW, SECRETS, fixture_cipher, make_chrome
from tests.unit.modules.ui_browser_cookie_test import GRANT, Password, person, run

pytestmark = pytest.mark.unit

LEDGER = {
    "example.org": [
        {"url": "https://mail.example.org/", "name": "sid", "domain": "mail.example.org", "path": "/"},
        {"url": "http://example.org/", "name": "pref", "domain": ".example.org", "path": "/"},
    ],
    "example.co.uk": [
        {"url": "https://shop.example.co.uk/basket", "name": "cart", "domain": "shop.example.co.uk", "path": "/basket"}
    ],
}


class App:
    """The signed Mac app's end of the bridge: its dialog allows; it imports by itself and answers names only."""

    def __init__(self) -> None:
        self.commands: list[BrowserCommand] = []
        self.answer: dict | None = None

    def __call__(self, command: BrowserCommand) -> dict:
        self.commands.append(command)
        if command.action == "cookies_consent":
            return {"allowed": True, "grant": GRANT}
        if command.action in {"cookies_end", "cookies_probe", "cookies_remove"}:
            return {}
        assert command.action == "cookies_import"
        if self.answer is not None:
            return self.answer
        sites = command.arguments["sites"]
        return {
            "sites": [{"site": site, "imported": len(LEDGER[site]), "skipped": 1} for site in sites],
            "ledger": [entry for site in sites for entry in LEDGER[site]],
        }


@pytest.fixture
def kernel(make_kernel, settings):
    return make_kernel(builtins=True, settings_=settings.model_copy(update={"features": frozenset({FEATURE})}))


@pytest.fixture
def password():
    return Password()


@pytest.fixture
def cipher_calls():
    return []


@pytest.fixture
def service(kernel, tmp_path, password, cipher_calls):
    def cipher():
        cipher_calls.append(1)
        return fixture_cipher()

    made = CookieImport(
        kernel, chrome=make_chrome(tmp_path), system="darwin", password=password, cipher=cipher, clock=lambda: NOW
    )
    kernel.bind(CookieImport, made)
    return made


@pytest.fixture
def app(kernel):
    app = App()
    bridge = kernel.resolve(BrowserBridge)
    bridge.connect(app)
    yield app
    bridge.disconnect(app)


def test_the_app_imports_and_hz_never_asks_the_keychain_or_sees_a_value(kernel, service, app, password, cipher_calls):
    with person(kernel):
        result = run(kernel, "import", site=["example.org", "example.co.uk"], profile="Default")
        listed = run(kernel, "imported")
    assert (password.asked, cipher_calls) == (0, [])
    assert [command.action for command in app.commands] == ["cookies_consent", "cookies_import", "cookies_end"]
    [asked] = [command for command in app.commands if command.action == "cookies_import"]
    assert asked.arguments == {"grant": GRANT, "profile": "Default", "sites": ["example.co.uk", "example.org"]}
    assert {item.site: (item.imported, item.skipped) for item in result.sites} == {
        "example.org": (2, 1),
        "example.co.uk": (1, 1),
    }
    assert {item.site: item.cookies for item in listed.sites} == {"example.org": 2, "example.co.uk": 1}
    frames = json.dumps([command.arguments for command in app.commands])
    assert '"value"' not in frames
    assert not any(secret in frames for secret in SECRETS)


@pytest.mark.parametrize(
    "answer",
    [
        {"sites": [], "ledger": [{**LEDGER["example.org"][0], "value": "secret-mail-session-1"}]},
        {"sites": [{"site": "example.org", "imported": 1, "skipped": 0}], "ledger": LEDGER["example.co.uk"]},
        {
            "sites": [{"site": "example.org", "imported": 1, "skipped": 0}],
            "ledger": [{**LEDGER["example.org"][0], "domain": ".mybank.de"}],
        },
        {"sites": [{"site": "example.org", "imported": 5, "skipped": 0}], "ledger": LEDGER["example.org"]},
        {"sites": [{"site": "mybank.de", "imported": 0, "skipped": 0}], "ledger": []},
        {"sites": [], "ledger": [], "cookies": []},
    ],
    ids=["a-value", "another-site", "foreign-domain", "counts-lie", "unasked-site", "extra-field"],
)
def test_an_answer_beyond_names_of_the_asked_sites_is_refused_whole(kernel, service, app, answer):
    app.answer = answer
    with person(kernel), pytest.raises(HeinzelError, match="not counts and names alone"):
        run(kernel, "import", site=["example.org"], profile="Default")
    with person(kernel):
        assert run(kernel, "imported").sites == []


def test_with_the_flag_on_no_cookie_values_cross_the_bridge(kernel, app):
    forward(
        kernel, "cookies_consent", {"purpose": "import", "sites": [{"site": "example.org", "cookies": 1}], "seconds": 5}
    )
    cookie = {
        "url": "https://example.org/",
        "name": "sid",
        "value": "x",
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "sameSite": "lax",
    }
    with pytest.raises(NotGrantedError, match="imports these cookies itself"):
        forward(kernel, "cookies_set", {"grant": GRANT, "cookies": [cookie]})
    assert "cookies_set" not in [command.action for command in app.commands]


def test_an_import_request_needs_the_live_grant_for_its_sites(kernel, app):
    request = {"grant": GRANT, "profile": "Default", "sites": ["example.org"]}
    with pytest.raises(NotGrantedError):
        forward(kernel, "cookies_import", request)
    forward(
        kernel, "cookies_consent", {"purpose": "import", "sites": [{"site": "example.org", "cookies": 1}], "seconds": 5}
    )
    with pytest.raises(NotGrantedError):
        forward(kernel, "cookies_import", {**request, "sites": ["mybank.de"]})
    assert forward(kernel, "cookies_import", request)["ledger"] == LEDGER["example.org"]
