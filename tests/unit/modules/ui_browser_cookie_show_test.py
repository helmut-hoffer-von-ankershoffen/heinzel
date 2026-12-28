"""Who gets the sites Chrome has sign-ins for: whoever the person pressed Show for, and nobody else (ADR 0189).

Each row is a way to ask hz for them: a program on the relay socket, a script that runs the command, a page on another
computer, a paired phone, another website, a second page. The app is a stand-in that shows a list as the real one does,
only for the live grant of a press; that the real one does is `apple_chrome_cookie_import_test.py`.
"""

import json
import logging
import subprocess
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, Kernel, Settings
from heinzel.heads.cli import _command
from heinzel.heads.web._sign_ins import SignIns
from heinzel.kernel import discover
from heinzel.modules.ui.browser.cookie import _app_list, _grants
from heinzel.modules.ui.browser.cookie._service import CookieImport
from heinzel.services.core._cookie_bridge import CookieBridge
from heinzel.services.core._private_control import private_socket_directory
from heinzel.testing import process_hang
from heinzel.testing.transports import CliHarness, WebHarness
from tests._fake_chrome import NOW
from tests.unit.modules.ui_browser_cookie_test import App, connected, person, run

pytestmark = pytest.mark.unit

FAR = "hz.example.ts.net"
FOREIGN = "f" * 43
LOCAL = "http://127.0.0.1:8000"
TOKEN = "t" * 43
NAMES = ("example.org", "example.co.uk", "google.com", "mybank.de", "Person", "Work")
"""What the stand-in's Chrome has."""


@pytest.fixture
def kernel():
    """The `ui` modules alone: a web app of every built-in module has hundreds of routes and costs most of the limit."""
    settings = Config.empty().settings(Settings, "hz")
    settings = settings.model_copy(update={"ui_allowed_origins": frozenset({f"https://{FAR}"})})
    records = [record for record in discover(plugins=False)[0] if record.qualname.split(".")[0] == "ui"]
    made = Kernel(settings, records)
    made.bind(CookieImport, CookieImport(made, system="darwin", clock=lambda: NOW))
    return made


@pytest.fixture
def app(kernel):
    with connected(kernel.resolve(CookieBridge), App()) as app:
        yield app


def named(text: str) -> list[str]:
    return [name for name in NAMES if name in text]


PROGRAM = textwrap.dedent(
    """
    import json, pathlib, socket, sys
    state = pathlib.Path(sys.argv[1])
    name = json.loads((state / "ui/browser-relay.json").read_text())["socket"]
    [path] = pathlib.Path(sys.argv[2]).rglob(name)
    for tool, arguments in json.loads(sys.argv[3]):
        s = socket.socket(socket.AF_UNIX)
        s.connect(str(path))
        ask = {"kind": "cookies-app", "session": "", "tool": tool, "arguments": arguments}
        s.sendall(json.dumps(ask).encode() + b"\\n")
        print(s.makefile().readline().strip())
    """
)


def program(kernel, *requests) -> list[dict]:
    """What a program of the same person hears that has no token and nothing of hz, only the relay socket."""
    state = kernel.settings.state_dir
    folder = private_socket_directory(state / "ui")
    said = subprocess.run(
        [sys.executable, "-I", "-c", PROGRAM, str(state), str(folder), json.dumps(requests)],
        capture_output=True, text=True, check=True, timeout=process_hang(),
    )  # fmt: skip
    return [json.loads(line) for line in said.stdout.splitlines()]


def test_a_program_on_the_relay_gets_no_list_without_a_press_of_its_own(kernel, app):
    with person(kernel):  # the person looks at their sites in Settings, so there is a live grant
        page = run(kernel, "profiles")
    assert page.grant
    ask = {"purpose": "list", "seconds": 100}
    app.shows = False
    heard = program(
        kernel,
        ("cookies_profiles", {}),
        ("cookies_sites", {"profile": "Default"}),
        ("cookies_profiles", {"grant": FOREIGN}),
        ("cookies_sites", {"grant": FOREIGN, "profile": "Default"}),
        ("cookies_consent", ask),
    )
    assert heard == [
        {"error": _grants.WRONG_SHAPE},
        {"error": _grants.WRONG_SHAPE},
        {"result": {"state": "ungranted"}},
        {"result": {"state": "ungranted"}},
        {"result": {"allowed": False}},
    ]
    assert app.pressed == 2, "the window came up for its question and the person said no"


def test_a_script_without_a_terminal_brings_no_window_up(kernel, app):
    for words in (
        ["profiles"],
        ["preview"],
        ["preview", "--json"],
        ["profiles", "--json"],
        ["preview", "--grant", FOREIGN],
    ):
        said = CliHarness(kernel).invoke(["ui", "browser", "cookie", *words])
        assert said.exit_code != 0
        assert "only to a person at a terminal" in " ".join(said.output.split())
        assert not named(said.output)
    assert not app.commands


def test_a_person_at_a_terminal_is_asked_each_time_and_sees_no_grant(kernel, app, monkeypatch):
    monkeypatch.setattr(_command, "has_terminal", lambda: True)
    terminal = CliHarness(kernel)
    for count, command in enumerate(("profiles", "preview"), start=1):
        said = terminal.invoke(["ui", "browser", "cookie", command])
        assert said.exit_code == 0
        assert " ".join(said.output.split()).startswith("The Heinzel Mac app now asks you in its own window")
        assert named(said.output)
        assert "shown-" not in said.output
        assert (app.pressed, app.shown_for) == (count, None), "the grant ends with its command"
    app.shows = False
    said = terminal.invoke(["ui", "browser", "cookie", "preview"])
    assert said.exit_code != 0
    assert _app_list.NOT_SHOWN in " ".join(said.output.split())
    app.shows, app.listing = True, {"state": "blocked"}
    for command in ("profiles", "preview"):
        said = terminal.invoke(["ui", "browser", "cookie", command])
        assert " ".join(said.output.split()).count("allow it in System Settings, Privacy & Security") == 1
        assert (said.exit_code == 0) == (command == "profiles")
        assert app.shown_for is None


@pytest.fixture
def ask(kernel):
    """Ask hz's web server as `who`, with the sign-in that one has; the answer's status and text."""
    web = WebHarness(kernel, token=TOKEN, port=8000, sign_ins=lambda devices: SignIns(TOKEN, devices))
    server, devices, links = web.app, web.devices, web.sign_ins
    proxied = {"x-forwarded-for": "100.64.0.9", "x-forwarded-proto": "https"}
    here, far = TestClient(server, base_url=LOCAL), TestClient(server, base_url=f"https://{FAR}")
    known = {
        "a page here": (here, TOKEN, {}),
        "another page here": (here, TOKEN, {}),
        "a link opened on another computer": (far, links.new(), proxied),
        "a paired phone": (far, devices.pair("a phone")[1], proxied),
        "another website": (here, TOKEN, {"sec-fetch-site": "cross-site"}),
    }

    def asking(who, name, **body):
        client, token, headers = known[who]
        said = client.post(
            f"/api/ui/browser/cookie/{name}", json=body, headers={"authorization": f"Bearer {token}", **headers}
        )
        return said.status_code, said.text

    return asking


@pytest.mark.parametrize("who", ["a paired phone", "another website"])
def test_a_phone_and_another_website_bring_no_window_up(ask, app, who):
    for name, body in (("profiles", {}), ("preview", {"profile": "Default"}), ("preview", {"grant": FOREIGN})):
        status, text = ask(who, name, **body)
        assert status in {400, 403}
        assert not named(text)
        assert ("paired devices" in text) == (who == "a paired phone")
    assert not app.commands


@pytest.mark.parametrize("who", ["another page here", "a link opened on another computer"])
@pytest.mark.parametrize("grant", [{}, {"grant": FOREIGN}], ids=["none", "foreign"])
def test_another_page_gets_nothing_from_the_press_for_the_first(ask, app, who, grant):
    page = json.loads(ask("a page here", "profiles")[1])
    assert named(json.dumps(page))
    app.shows = False  # nobody presses for the other one: its window closes
    status, text = ask(who, "profiles", **grant)
    assert (status, json.loads(text)["reason"], json.loads(text)["grant"]) == (200, _app_list.NOT_SHOWN, None)
    assert not named(text)
    status, text = ask(who, "preview", profile="Default", **grant)
    assert status == 400
    assert not named(text)
    assert page["grant"] not in text
    assert app.pressed == 3, "each one asked the person anew"


@pytest.mark.parametrize("name", ["profiles", "preview"])
def test_no_address_asks_for_a_list_so_none_holds_a_grant(kernel, app, name):
    server = WebHarness(kernel, token=TOKEN, port=8000).client()
    said = server.get(
        f"/api/ui/browser/cookie/{name}", params={"grant": FOREIGN}, headers={"authorization": f"Bearer {TOKEN}"}
    )
    assert said.status_code == 405
    assert not app.commands


@pytest.mark.parametrize(("name", "body"), [("preview", {}), ("import", {"site": ["example.org"]})])
def test_a_grant_past_its_five_minutes_shows_nothing_more(ask, app, name, body):
    page = json.loads(ask("a page here", "profiles")[1])
    app.shown_for = None  # the app forgets it after five minutes
    app.shows = False
    status, text = ask("a page here", name, profile="Default", grant=page["grant"], **body)
    assert status == 400
    assert not named(text)
    assert (app.pressed, app.asked) == (2, [])


def test_hz_keeps_no_grant_and_writes_none_down(ask, app, kernel, caplog):
    caplog.set_level(logging.DEBUG)
    grant = json.loads(ask("a page here", "profiles")[1])["grant"]
    assert json.loads(ask("a page here", "preview", profile="Default", grant=grant)[1])["grant"] == grant
    assert ask("a page here", "import", site=["example.org"], profile="Default", grant=grant)[0] == 200
    assert app.pressed == 1
    book = _grants.book_of(kernel.resolve(CookieBridge))
    assert book._grant is None or book._grant.token != grant
    state = kernel.settings.state_dir
    written = [path for path in state.rglob("*") if path.is_file() and grant.encode() in path.read_bytes()]
    assert written == []
    assert grant not in caplog.text + "".join(repr(record.__dict__) for record in caplog.records)
