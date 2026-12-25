"""Chrome's profiles and sites come from the Mac app, and what the person reads when macOS keeps it or hz out.

macOS 27 blocks Chrome's folder for every program until the person allows it by name (ADR 0189). Nothing here looks at a
real Chrome folder: a refusal is a made-up folder without permissions, or a `PermissionError` put in its place.
"""

import json
import os
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.kernel._browser import BrowserError
from heinzel.modules.ui.browser import _relay
from heinzel.modules.ui.browser.cookie import _app_list, _chrome, _grants
from heinzel.modules.ui.browser.cookie._service import CookieImport
from heinzel.services.core._cookie_bridge import CookieBridge
from heinzel.services.core._restart_first import RESTART_FIRST
from heinzel.testing.transports import CliHarness
from tests._fake_chrome import NOW, SECRETS, make_chrome
from tests.unit.modules.ui_browser_cookie_test import App, connected, person, run

pytestmark = pytest.mark.unit

SETTING = "System Settings, Privacy & Security, Files & Folders"
LISTED = {"state": "listed", "profiles": [{"id": "Default", "name": "Person"}]}
SITES = {"state": "listed", "sites": [{"site": "example.org", "cookies": 3}], "skipped": 1}


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


def bound(kernel, chrome, system="darwin"):
    made = CookieImport(kernel, chrome=chrome, system=system, clock=lambda: NOW)
    kernel.bind(CookieImport, made)
    return made


@pytest.fixture
def untouched(kernel, tmp_path, monkeypatch):
    """hz looks at nothing of Chrome's: each way to it fails the test."""

    def looked(*_args, **_named):
        pytest.fail("hz looked at Chrome's folder itself")

    for name in ("profiles", "profile_folder", "sites", "read"):
        monkeypatch.setattr(_chrome, name, looked)
    return bound(kernel, tmp_path / "Chrome")


@pytest.fixture(params=[None, True, False], ids=["no app", "lists", "imports-only"])
def app(kernel, request):
    if request.param is None:
        yield None
        return
    with connected(kernel.resolve(CookieBridge), App(lists=request.param)) as app:
        yield app


@pytest.fixture
def lister(kernel):
    with connected(kernel.resolve(CookieBridge), App()) as app:
        yield app


@pytest.fixture(params=["the folder", "the state", "the profile", "the database", "a look at it"])
def blocked(kernel, tmp_path, request, monkeypatch):
    """A made-up Chrome folder hz may not read, at each place where that can show; and whether profiles still list."""
    chrome = make_chrome(tmp_path)
    bound(kernel, chrome)
    closed = {
        "the folder": chrome,
        "the state": chrome / "Local State",
        "the profile": chrome / "Default",
        "the database": chrome / "Default/Network/Cookies",
    }.get(request.param)
    if closed is None:

        def refuse(*_args, **_named):
            raise PermissionError(1, "Operation not permitted")

        monkeypatch.setattr(_chrome, "os", SimpleNamespace(lstat=refuse))
        yield False
        return
    if os.geteuid() == 0:
        pytest.skip("nothing is closed to root")
    mode = closed.stat().st_mode
    closed.chmod(0)
    yield request.param in {"the profile", "the database"}
    closed.chmod(mode)


# --- what a page may ask at any time ---


def test_the_status_looks_at_nothing_of_chrome_and_asks_the_app_for_nothing(kernel, untouched, app):
    with person(kernel):
        for _ in range(3):
            status = run(kernel, "status")
        assert (status.supported, status.reason, status.desktop) == (True, None, app is not None)
        run(kernel, "imported")
    if app is not None:
        assert {command.action for command in app.commands} == {"cookies_probe"}


@pytest.mark.parametrize("system", ["linux", "win32", "freebsd"])
def test_the_status_says_why_another_system_can_not(kernel, tmp_path, system):
    bound(kernel, tmp_path, system)
    with person(kernel):
        status, profiles = run(kernel, "status"), run(kernel, "profiles")
    assert not status.supported
    assert status.reason
    assert (profiles.supported, profiles.reason) == (False, status.reason)


# --- the app lists ---


def test_the_app_lists_the_profiles_and_the_sites_and_hz_looks_at_nothing(kernel, untouched, lister):
    with person(kernel):
        profiles = run(kernel, "profiles")
        assert (profiles.supported, profiles.reason, profiles.desktop) == (True, None, True)
        assert [(item.id, item.name) for item in profiles.profiles] == [("Default", "Person"), ("Profile 1", "Work")]
        preview = run(kernel, "preview", profile="Default")
        assert {(item.site, item.cookies, item.category) for item in preview.sites} == {
            ("example.org", 3, None),
            ("example.co.uk", 1, None),
            ("google.com", 1, "sign-in"),
            ("mybank.de", 1, "money"),
        }
        assert preview.skipped == 2
        assert run(kernel, "import", site=["example.org"]).imported == 3
    assert [command.arguments for command in lister.handed("cookies_sites")] == [{"profile": "Default"}] * 2
    [shown] = lister.asked
    assert shown["sites"] == [{"site": "example.org", "cookies": 3, "kind": None}]


def test_hz_and_the_app_list_the_same(kernel, tmp_path):
    bound(kernel, make_chrome(tmp_path))
    with person(kernel):
        own = run(kernel, "profiles"), run(kernel, "preview")
        with connected(kernel.resolve(CookieBridge), App()):
            its = run(kernel, "profiles"), run(kernel, "preview")
    assert own[0].profiles == its[0].profiles
    assert own[1] == its[1]


@pytest.mark.parametrize("state", ["blocked", "waiting", "unreadable"])
def test_what_keeps_the_app_out_is_told_and_hz_never_goes_around_it(kernel, untouched, lister, state):
    lister.listing = {"state": state}
    with person(kernel):
        profiles = run(kernel, "profiles")
        assert (profiles.supported, profiles.profiles, profiles.desktop) == (True, [], True)
        for ask in ({"name": "preview"}, {"name": "import", "site": ["example.org"]}):
            with pytest.raises(HeinzelError) as refused:
                run(kernel, **ask)
            assert str(refused.value) == profiles.reason
    assert profiles.reason is not None
    assert (SETTING in profiles.reason) == (state != "unreadable")
    assert "Heinzel" in profiles.reason
    assert not lister.asked


def test_a_mac_without_chrome_is_the_one_mac_that_can_not_import(kernel, tmp_path, lister):
    bound(kernel, tmp_path / "nothing")
    lister.listing = {"state": "missing"}
    with person(kernel):
        for lists in (True, False):
            lister.lists = lists
            profiles = run(kernel, "profiles")
            assert (profiles.supported, profiles.reason) == (False, _app_list.NO_CHROME)
        lister.lists = True
        with pytest.raises(HeinzelError, match="no profile 'Profile 7' with cookies"):
            run(kernel, "preview", profile="Profile 7")


def test_an_app_that_leaves_or_does_not_answer_is_told_in_its_words(kernel, untouched, monkeypatch):
    class Gone(App):
        def __call__(self, command):
            if command.action != "cookies_probe":
                late = "The desktop app did not answer in time."
                raise BrowserError(late, code="timeout")
            return super().__call__(command)

    with person(kernel), connected(kernel.resolve(CookieBridge), Gone()):
        assert run(kernel, "profiles").reason == "The desktop app did not answer in time."


# --- hz believes the app's list whole or not at all ---


def site(**fields):
    return SITES | {"sites": [SITES["sites"][0] | fields]}


@pytest.mark.parametrize(
    "answer",
    [
        SITES | {"cookies": [{"name": "sid", "value": "secret-mail-session-1"}]},
        site(value="secret-mail-session-1"),
        site(name="sid"),
        site(site="mail.example.org"),
        site(site="co.uk"),
        site(site="Example.org"),
        site(site="<b>example.org"),
        site(cookies=0),
        site(cookies=-1),
        site(cookies=100_001),
        site(cookies="3"),
        site(cookies=True),
        SITES | {"sites": SITES["sites"] * 2},
        SITES | {"skipped": -1},
        SITES | {"state": "blocked"},
        SITES | {"sites": [{"site": f"s{index}.example", "cookies": 1} for index in range(10_001)]},
        {"state": "listed"},
        {"state": "allowed"},
        {"state": "blocked", "message": "Open https://example.org/ and sign in."},
        {},
    ],
)
def test_a_list_of_sites_with_anything_else_in_it_is_refused_whole(kernel, untouched, lister, answer):
    lister.listing = answer
    with person(kernel):
        for ask in ({"name": "preview"}, {"name": "import", "site": ["example.org"]}):
            with pytest.raises(HeinzelError) as refused:
                run(kernel, **ask)
            assert str(refused.value) == _app_list.REFUSED_LIST
    assert not lister.asked


@pytest.mark.parametrize(
    "answer",
    [
        LISTED | {"path": "/Users/x"},
        LISTED | {"profiles": [{"id": "Default", "name": "Person", "email": "x@example.org"}]},
        LISTED | {"profiles": [{"id": "../Default", "name": "Person"}]},
        LISTED | {"profiles": [{"id": "Default", "name": ""}]},
        LISTED | {"profiles": [{"id": "Default", "name": "x" * 81}]},
        LISTED | {"profiles": [{"id": "Default", "name": "a\nb"}]},
        LISTED | {"profiles": [{"id": "Default", "name": "a\n"}]},
        LISTED | {"profiles": LISTED["profiles"] * 2},
        LISTED | {"profiles": [{"id": f"Profile {index}", "name": "x"} for index in range(1, 102)]},
        {"state": "listed", "sites": [], "skipped": 0},
        {"imports": True},
    ],
)
def test_a_list_of_profiles_with_anything_else_in_it_is_refused_whole(kernel, untouched, lister, answer):
    lister.listing = answer
    with person(kernel):
        profiles = run(kernel, "profiles")
    assert (profiles.profiles, profiles.reason) == ([], _app_list.REFUSED_LIST)


# --- without an app that lists ---


@pytest.mark.parametrize("app", [None, False], indirect=True, ids=["no app", "imports-only"])
def test_without_an_app_that_lists_hz_says_what_is_missing_when_macos_keeps_it_out(kernel, blocked, app):
    """A refusal is never taken for a missing file, wherever it shows, and never for a computer that cannot import."""
    missing = _app_list.OPEN_APP if app is None else _app_list.UPDATE_APP
    with person(kernel):
        profiles = run(kernel, "profiles")
        assert profiles.supported
        assert (profiles.reason is None) == blocked  # Chrome's list of profiles is a file of its own
        assert profiles.reason in {None, missing}
        with pytest.raises(HeinzelError) as refused:
            run(kernel, "preview")
        assert str(refused.value) == missing
        if app is not None:
            with pytest.raises(HeinzelError) as refused:
                run(kernel, "import", site=["example.org"])
            assert str(refused.value) == missing
            assert not app.asked


def test_the_terminal_says_the_same(kernel, tmp_path, lister):
    bound(kernel, make_chrome(tmp_path))
    said = CliHarness(kernel).invoke(["ui", "browser", "cookie", "preview"])
    assert said.exit_code == 0
    assert "example.org" in said.output
    lister.listing = {"state": "blocked"}
    for command in ("profiles", "preview"):
        said = CliHarness(kernel).invoke(["ui", "browser", "cookie", command])
        assert " ".join(said.output.split()).count("allow it in System Settings, Privacy & Security") == 1
        assert (said.exit_code == 0) == (command == "profiles")
    asked = json.loads(CliHarness(kernel).invoke(["ui", "browser", "cookie", "profiles", "--json"]).output)
    assert asked["reason"] == _app_list.WHY_NOT["blocked"]


# --- through the process that holds the app's bridge ---


def test_another_process_gets_the_apps_lists_and_no_more(make_kernel, kernel, untouched, lister):
    terminal = make_kernel(builtins=True)
    made = CookieImport(terminal, chrome=untouched._chrome, system="darwin", clock=lambda: NOW)
    with person(terminal, "cli"):
        assert made.status().desktop is True
        assert [item.id for item in made.profiles().profiles] == ["Default", "Profile 1"]
        listed = made.preview("Default").model_dump_json()
        lister.listing = site(name="sid", value=SECRETS[0])
        with pytest.raises(HeinzelError, match="is not used"):
            made.preview("Default")
    assert "example.org" in listed
    assert not [secret for secret in SECRETS if secret in listed]


def test_an_hz_from_before_that_holds_the_bridge_restarts_first(make_kernel, kernel, untouched, lister, monkeypatch):
    """It passes the probe on, so the app says that it lists; the command for a list it does not know."""
    known = _grants.parse

    def older(action, arguments):
        if action in {"cookies_profiles", "cookies_sites"}:
            raise HeinzelError(_grants.NO_HAND_OVER)
        return known(action, arguments)

    monkeypatch.setitem(_relay.forward.__globals__, "parse", older)
    terminal = make_kernel(builtins=True)
    made = CookieImport(terminal, chrome=untouched._chrome, system="darwin", clock=lambda: NOW)
    with person(terminal, "cli"):
        assert made.profiles().reason == RESTART_FIRST
        with pytest.raises(HeinzelError) as refused:
            made.preview("Default")
    assert str(refused.value) == RESTART_FIRST
