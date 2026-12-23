"""The signed Mac app decrypts imported cookies itself (bead ei58y, flag `app_cookie_import`).

A synthetic Chrome folder and a fake app on the bridge: no real profile, no Keychain. With the flag on, this process
never asks for Chrome's password, never decrypts, and no frame it sends carries a cookie value.
"""

import ctypes
import json
import re
from pathlib import Path

import pytest

from heinzel import Config, HeinzelError
from heinzel.kernel._browser import BrowserBridge, BrowserCommand, BrowserError
from heinzel.modules.ui.browser.cookie import _app_import, _crypto, _keychain
from heinzel.modules.ui.browser.cookie._app_import import FEATURE, ONLY_MAC_APP, app_decrypts
from heinzel.modules.ui.browser.cookie._grants import NotGrantedError
from heinzel.modules.ui.browser.cookie._service import CookieImport, forward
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
        self.probe: dict = {"imports": True}
        self.acknowledges = True

    def __call__(self, command: BrowserCommand) -> dict:
        self.commands.append(command)
        if command.action == "cookies_consent":
            return {"allowed": True, "grant": GRANT}
        if command.action == "cookies_probe":
            return self.probe
        if command.action == "cookies_ack" and not self.acknowledges:
            gone = "gone"
            raise BrowserError(gone, code="failed")
        if command.action in {"cookies_end", "cookies_remove", "cookies_ack"}:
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
    return make_kernel(builtins=True, settings_=settings)


@pytest.fixture(autouse=True)
def flag(monkeypatch, settings):
    """The flag as the person's own files hold it; a test switches it with `flag["on"] = False`."""
    state = {"on": True}
    monkeypatch.setattr(
        _app_import,
        "_own_settings",
        lambda: settings.model_copy(update={"features": frozenset({FEATURE} if state["on"] else set())}),
    )
    return state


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
    assert [command.action for command in app.commands] == [
        "cookies_probe",
        "cookies_consent",
        "cookies_import",
        "cookies_ack",  # after the ledger file is written: only then the app lets the cookies stay
        "cookies_end",
    ]
    [acknowledged] = [command for command in app.commands if command.action == "cookies_ack"]
    assert acknowledged.arguments == {"grant": GRANT}
    ledger = json.loads((kernel.settings.state_dir / "ui" / "browser-cookies.json").read_text())
    assert {site["taker"] for site in ledger["sites"].values()} == {"mac-app"}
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
        assert "secret-" not in (kernel.settings.state_dir / "ui" / "browser-cookies.json").read_text()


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


def test_sign_ins_in_the_other_apps_browser_are_neither_removed_nor_imported_again_here(kernel, service, app, flag):
    # The Mac app and the desktop app each have a built-in browser. A removal through the wrong one would make the
    # ledger forget cookies that stay where they are.
    with person(kernel):
        run(kernel, "import", site=["example.org"], profile="Default")  # into the Mac app's browser
    app.commands.clear()
    app.probe = {}  # now the desktop app holds the bridge
    for on in (True, False):  # also after the flag was switched off again
        flag["on"] = on
        with person(kernel), pytest.raises(HeinzelError, match="built-in browser of the Heinzel Mac app"):
            run(kernel, "remove", site=["example.org"])
    assert {command.action for command in app.commands} == {"cookies_probe"}
    with person(kernel):
        assert [item.site for item in run(kernel, "imported").sites] == ["example.org"]

    flag["on"] = True
    app.probe = {"imports": True}  # the Mac app again: its own import is removed
    with person(kernel):
        assert run(kernel, "remove", site=["example.org"]).sites == ["example.org"]
        assert run(kernel, "imported").sites == []


def test_sign_ins_of_the_desktop_apps_browser_are_not_removed_through_the_mac_app(kernel, service, app):
    path = kernel.settings.state_dir / "ui" / "browser-cookies.json"
    with person(kernel):
        run(kernel, "import", site=["example.org"], profile="Default")
    document = json.loads(path.read_text())
    del document["sites"]["example.org"]["taker"]  # as the desktop app's import wrote it before the flag
    path.write_text(json.dumps(document))
    app.commands.clear()
    with person(kernel):
        with pytest.raises(HeinzelError, match="built-in browser of the Heinzel desktop app"):
            run(kernel, "remove", site=["example.org"])
        with pytest.raises(HeinzelError, match="built-in browser of the Heinzel desktop app"):
            run(kernel, "import", site=["example.org"], profile="Default")
    assert {command.action for command in app.commands} == {"cookies_probe"}


def test_a_desktop_that_does_not_import_by_itself_is_told_before_any_dialog(kernel, service, app):
    app.probe = {}  # the Electron desktop: it takes cookie values, which no longer exist outside the Mac app
    with person(kernel):
        profiles = run(kernel, "profiles")
        with pytest.raises(HeinzelError, match="imported by the Heinzel Mac app"):
            run(kernel, "import", site=["example.org"], profile="Default")
    assert (profiles.supported, profiles.reason, profiles.profiles) == (False, ONLY_MAC_APP, [])
    assert {command.action for command in app.commands} == {"cookies_probe"}


def test_with_the_flag_on_no_program_of_hz_reads_or_derives_chromes_key(kernel, tmp_path, monkeypatch, app):
    chrome = make_chrome(tmp_path)
    monkeypatch.setattr(ctypes, "CDLL", lambda *_args: pytest.fail("the Security framework was loaded"))
    with pytest.raises(_keychain.KeychainRefusedError, match="hz's own programs do not read that key"):
        _keychain.chrome_password()
    with pytest.raises(HeinzelError, match="do not read that key"):
        _crypto.derive_key(bytearray(b"made-up"))
    service = CookieImport(kernel, chrome=chrome, system="darwin")  # the real Keychain and cipher
    with pytest.raises(HeinzelError, match="do not read that key"):
        service._decrypt(chrome / "Default", frozenset({"example.org"}))


def test_the_flag_is_read_from_the_persons_own_files_and_is_off_when_they_cannot_be_read(monkeypatch, settings):
    monkeypatch.undo()  # the real `_own_settings`
    loaded = []

    class Own:
        def settings(self, model, section):
            return settings.model_copy(update={"features": frozenset({FEATURE})})

    monkeypatch.setattr(Config, "load", classmethod(lambda _cls, start: loaded.append(start) or Own()))
    assert app_decrypts() is True
    assert loaded == [Path.home()]  # never the folder hz runs in: a project's hz.toml switches nothing

    def unreadable(_cls, _start):
        raise OSError

    monkeypatch.setattr(Config, "load", classmethod(unreadable))
    assert app_decrypts() is False


def test_chromes_key_is_asked_for_in_one_guarded_file_of_hz_only():
    # The gate of ADR 0189: when `app_cookie_import` ships, `_keychain.py` and `_crypto.py` are deleted and this set
    # is empty. Until then the one file that asks macOS for Chrome's key refuses first while the flag is on.
    source = Path(_keychain.__file__).resolve().parents[4]
    assert source.name == "heinzel"
    asking = {
        path.relative_to(source).as_posix()
        for path in source.rglob("*.py")
        if re.search(r"SecItemCopyMatching|Chrome Safe Storage", path.read_text(encoding="utf-8"))
    }
    assert asking == {"modules/ui/browser/cookie/_keychain.py", "modules/ui/browser/cookie/_crypto.py"}
    text = Path(_keychain.__file__).read_text(encoding="utf-8")
    assert text.index("if app_decrypts():") < text.index("ctypes.CDLL(")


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
