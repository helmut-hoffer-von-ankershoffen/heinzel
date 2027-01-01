"""Agents in the Mac app's browser (ADR 0162): hz's own bridge and tools against the app's compiled code.

The app itself never starts. A probe runs its socket, its command engine and its real browser panes in WebKit, with a
store kept in memory and a website of this test; what the person does in the panel is a line the test writes.
"""

import base64
import itertools
import json
import platform
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Iterator
from pathlib import Path

import anyio
import pytest
import uvicorn

from heinzel.heads.web import _browser_bridge
from heinzel.kernel._browser import BrowserBridge, BrowserCommand, BrowserError
from heinzel.testing import process_hang, scaled
from heinzel.testing.transports import McpHarness, WebHarness
from tests.fixtures.card_numbers import HARMLESS, WAYS
from tests.fixtures.https_site import website

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The browser uses macOS WebKit"),
    pytest.mark.timeout(180),
]
SOURCES = (
    "Endpoint", "BrowserNetwork", "NavigationIdentity", "BrowserIdentity", "DefaultBrowser", "IntegratedBrowser",
    "BrowserAgentCommands", "BrowserAgentPage", "BrowserAgentTaker",
    "ChromeCookieDatabase", "ChromeCookieImport", "ChromeCookieList", "ChromeCookieSites", "ChromeCookieTaker",
)  # fmt: skip
SESSION = "s" * 43
MAIL, FORM, CARD, LONG, AWAY = (f"https://{host}.fixture.example/" for host in ("mail", "form", "card", "long", "away"))
PERSON = "https://person.fixture.example/"
SECRETS = (
    "hunter2-secret", "shown-as-text", "482913", "5550", "-wren", "dots-only", "4111 1111 1111 1111", "4000 0000",
    "770042", "661177", "884422", "314159",
)  # fmt: skip
FIELDS = """<!doctype html><title>Form</title><body><h1>Your account</h1>
<form><label>Name <input name=name value="Wren Example"></label>
<label>Password <input type=password name=a value="hunter2-secret"></label>
<label>Password again <input type=text name=b value="shown-as-text"></label></form>
<div><input name=x autocomplete=one-time-code value="482913"></div>
<div><div><div role=textbox contenteditable aria-label="Verification code">5550-wren</div></div></div>
<div role=textbox aria-label="PIN">5550</div>
<ul><li contenteditable aria-label="Verification code">770042</li></ul>
<div id=open></div><div id=closed></div>
<div><div><input name=y style="-webkit-text-security: disc" value="dots-only"></div></div>
<textarea aria-label=Note>a note to read</textarea>
<select aria-label=Colour><option>Red<option selected>Blue</select>
<select aria-label=PIN><option>314159</select>
<a href="/next">Next page</a><button hidden>Unseen</button>
<script>
for (const [mode, code] of [["open", "661177"], ["closed", "884422"]])
    document.getElementById(mode).attachShadow({ mode }).innerHTML =
        `<div role=textbox contenteditable aria-label="Verification code">${code}</div>`;
// A page that tries to look into the reader, and to change what it uses.
for (const [on, name] of [[Element.prototype, "getAttribute"], [JSON, "stringify"], [Array.prototype, "join"],
    [Document.prototype, "querySelectorAll"], [window, "getComputedStyle"],
    [String.prototype, "slice"]])
    on[name] = () => { window.caught = name; return "tampered"; };
Object.defineProperty(HTMLElement.prototype, "innerText", {
    get() { window.caught = "innerText"; return "tampered"; } });
window.heinzelRefs = { document: 1, elements: new Map([[1, "planted"]]) };
</script>"""


def _page(title: str, body: str) -> tuple[int, dict[str, str], str]:
    return 200, {}, f"<!doctype html><title>{title}</title><body style='margin:0'>{body}"


ROWS = "".join(f"<p>Row {number}</p>" for number in range(400))
BOX = "<div id=box style='height:100px;overflow:auto'><p>In the box</p><div style='height:900px'></div></div>"
# A filled code field in a colour of its own, and a patch of that colour that is no secret.
INK = "background:#0a64c8;color:#0a64c8;border:0"
CODE = _page("Code", f"<input autocomplete=one-time-code value=482913 style='{INK};width:200px;height:100px'>")
PATCH = f"<div style='{INK};width:40px;height:40px'></div>"
# Fields whose value stands outside their own box, or that have none; those of `small` keep theirs inside.
WIDE = "color:#0a64c8;font:bold 32px monospace;margin-bottom:200px"
NUMBER = "4111 1111 1111 1111"
SPILLS = {
    "wraps": f"<div contenteditable aria-label='Card number' style='{WIDE};width:100px;height:22px'>{NUMBER}</div>",
    "no-box": f"<div contenteditable aria-label='Card number' style='{WIDE};display:contents'>{NUMBER}</div>",
    "part-away": f"<div contenteditable aria-label='Card number' style='{WIDE};width:100px;height:22px'>"
    f"<p><b style='position:relative;left:300px;top:90px'>{NUMBER}</b></p></div>",
    "drawn": f"<div contenteditable aria-label='Card number' style='width:9px;height:9px'><b style='{WIDE}'>"
    f"<i style='{INK};display:block;width:300px;height:90px'></i></b></div>",
    "shadow": f"<div id=host role=textbox aria-label='Card number' style='{WIDE};width:100px;height:22px'></div>"
    f"<script>host.attachShadow({{mode: 'open'}}).innerHTML = '<span><b>{NUMBER}</b></span>'</script>",
    "button": f"<button contenteditable aria-label='Card number' style='{WIDE}'>{NUMBER}</button>",
    "small": f"<input name=cardnumber value='{NUMBER}' style='{WIDE};width:60px;height:9px'>"
    f"<textarea style='{WIDE};width:60px;height:9px;overflow:visible'>{NUMBER}</textarea>"
    f"<select style='{WIDE};width:60px;height:9px'><option>{NUMBER}</select>",
}
# Fields that nothing plainly calls secret, or that say it in a way of their own. Each holds KEPT, or the number.
KEPT = "wren-4711"
INTO = "<script>document.getElementById('{}').attachShadow({{mode: 'open'}}).innerHTML = `{}`</script>"
DOUBTS = {
    "nothing-names-it": f"<table><tr><td>Card number<td><input value={KEPT} style='{WIDE}'></table>",
    "no-letters-in-its-name": f"<input placeholder='0000 0000' value={KEPT} style='{WIDE}'>",
    "unnamed-editor": f"<div contenteditable style='{WIDE}'><p>{KEPT}</p></div>",
    "group": f"<fieldset><legend>Card number</legend><input title=First value={KEPT} style='{WIDE}'></fieldset>",
    "aria-group": f"<div role=group aria-label='API key'><textarea title=First style='{WIDE}'>{KEPT}</textarea></div>",
    "label-of-another": f"<label>Password <button>?</button><input title=Entry value={KEPT} style='{WIDE}'></label>",
    "hidden-label": f"<p id=l hidden>Password</p><input aria-labelledby=l title=Entry value={KEPT} style='{WIDE}'>",
    "described": f"<p id=d>Your API key</p><input title=Entry aria-describedby=d value={KEPT} style='{WIDE}'>",
    "pointed-by-script": f"<p id=l>API key</p><input id=f value={KEPT} style='{WIDE}'>"
    "<script>f.ariaLabelledByElements = [l]</script>",
    "component": "<x-field id=x label='Card number'></x-field>"
    + INTO.format("x", f"<input title=Entry value={KEPT} style='{WIDE}'>"),
    "slotted-label": "<x-field id=x><b slot=label>Card number</b></x-field>"
    + INTO.format("x", f"<label><slot name=label></slot><input value={KEPT} style='{WIDE}'></label>"),
    "slotted-field": f"<x-field id=x><input title=Entry value={KEPT} style='{WIDE}'></x-field>"
    + INTO.format("x", "<label>Card number <slot></slot></label>"),
    "slotted-value": f"<x-field id=x><b style='{WIDE}'>{KEPT}</b></x-field>"
    + INTO.format("x", "<div role=textbox aria-label='Card number'><slot></slot></div>"),
    "slotted-far": f"<x-field id=x><b style='{WIDE};position:relative;left:300px;top:90px'>{KEPT}</b></x-field>"
    + INTO.format("x", "<div role=textbox aria-label='Card number' style='width:9px;height:9px'><slot></slot></div>"),
    "in-an-editor": f"<div contenteditable aria-label=Letter>Dear "
    f"<b aria-label='API key' style='{WIDE}'>{KEPT}</b></div>",
    "role-in-capitals": f"<div role=TextBox aria-label='API key' style='{WIDE}'>{KEPT}</div>",
    "drawn-as-dots": f"<textarea title=Entry style='{WIDE};-webkit-text-security:disc'>{KEPT}</textarea>",
    "soft-hyphen": f"<input aria-label='Card&shy;num&#8203;ber' value={KEPT} style='{WIDE}'>",
    "brackets": f"<input title=Entry name='payment[card][number]' value={KEPT} style='{WIDE}'>",
    "camel-case": f"<input title=Entry id=userPin value={KEPT} style='{WIDE}'>",
    "german": f"<input aria-label='Schlüssel' value={KEPT} style='{WIDE}'>",
    "only-code": f"<input aria-label='Enter the code' value={KEPT} style='{WIDE}'>",
    "sign-in-step": f"<label for=code>Enter what we sent you</label><input id=code name=code inputmode=numeric "
    f"maxlength=6 value={KEPT} style='{WIDE}'>",
    "digits": f"<input aria-label='6-digit number' value={KEPT} style='{WIDE}'>",
    "one-digit": f"<input aria-label='Digit 1' value={KEPT} style='{WIDE}'>",
    "authenticator": f"<input aria-label='Number from your authenticator app' value={KEPT} style='{WIDE}'>",
    "german-digits": f"<input aria-label='6-stellige Nummer' value={KEPT} style='{WIDE}'>",
    "only-pass": f"<input title=Entry name=pass value={KEPT} style='{WIDE}'>",
    "only-card": f"<input title=Entry id=card value={KEPT} style='{WIDE}'>",
    "auth-key": f"<input title=Entry name=authkey value={KEPT} style='{WIDE}'>",
    "enter-key": f"<input placeholder='Enter key' value={KEPT} style='{WIDE}'>",
    "two-names-in-a-row": f"<input title=Country class=code value={KEPT} style='{WIDE}'>",
    "names-another": f"<div role=textbox aria-label=PIN style='{WIDE}'><b id=p>{KEPT}</b></div>"
    "<button aria-labelledby=p>Go</button><a href=/more aria-labelledby=p style='color:#000'>Go</a>",
    "repeated-in-its-name": f"<input name=pin title='{KEPT}' value={KEPT} style='{WIDE}'>",
    "two-classes": f"<input title=Entry class='input-area code' value={KEPT} style='{WIDE}'>",
    "classes-of-a-key": f"<textarea title=Entry class='tab key' style='{WIDE}'>{KEPT}</textarea>",
    "a-card-by-its-digits": f"<div contenteditable aria-label=Number style='{WIDE}'>{NUMBER}</div>",
    "a-card-and-its-date": f"<input aria-label=Number value='Visa {NUMBER} 12/29' style='{WIDE}'>",
    "a-card-to-choose": f"<select aria-label=Method style='{WIDE}'><option>Cash<option selected>{NUMBER}</select>",
}
UNSEEN = "<iframe src=/code style='position:fixed;inset:0;width:100%;height:100%;border:0;{}'></iframe>"
SITE = {
    "/code": CODE,
    "/own-code": _page("Own", f"{PATCH}{CODE[2]}"),
    "/framed": _page(
        "Framed",
        f"{PATCH}<iframe src=/code></iframe><iframe src=https://bank.fixture.example/code></iframe>"
        f"<object data=/code type=text/html></object>{UNSEEN.format('opacity:0')}{UNSEEN.format('visibility:hidden')}",
    ),
    **{f"/spills-{name}": _page("Spills", PATCH + field) for name, field in SPILLS.items()},
    **{
        f"/doubt-{name}": _page("Doubt", f"<h1>Above it</h1>{field}<p>Below it, <i>wren</i> &amp; 47</p>")
        for name, field in DOUBTS.items()
    },
    "/more": _page("More", "<button>Archive</button>"),
    PERSON: _page("Personal tab", ""),
    FORM: (200, {}, FIELDS),
    CARD: _page(
        "Pay", '<input name=cardnumber value="4111 1111 1111 1111"><input aria-label=Name value="Wren on a card">'
    ),
    # Boxes a page draws itself, which are no fields of the browser; the note beside them is no secret by itself.
    "/drawn-card": _page(
        "Drawn",
        "<div role=textbox aria-label='Card number'>4000 0000 0000 0002</div>"
        "<textarea aria-label=Note>Wren on a card</textarea>",
    ),
    LONG: _page("Long", f"{BOX}{ROWS}<script>window.open('https://mail.fixture.example/')</script>"),
    AWAY: (302, {"Location": "http://127.0.0.1/private"}, ""),
}


def _pages(host: str, path: str, cookies: str) -> tuple[int, dict[str, str], str]:
    if f"https://{host}{path}" == MAIL:
        said = "Hello Wren, 3 letters wait." if "session=wren" in cookies else "Please sign in."
        return _page("Mail", f"<h1>{said}</h1><a href='/more'>More</a>")
    return SITE.get(path) or SITE.get(f"https://{host}{path}") or (404, {}, "nothing here")


@pytest.fixture(scope="module")
def probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    built = tmp_path_factory.mktemp("browser-agent") / "probe"
    subprocess.run(
        [
            "xcrun", "swiftc", "-parse-as-library", "-swift-version", "6", "-warnings-as-errors",
            "-D", "BROWSER_AGENT_TEST_FIXTURE", "-target", f"{platform.machine()}-apple-macosx15.0",
            *(str(ROOT / "apple/App" / f"{name}.swift") for name in SOURCES),
            str(ROOT / "apple/tests/BrowserAgentTests.swift"), "-o", str(built),
        ],
        check=True,
        timeout=scaled(120),
    )  # fmt: skip
    return built


def _until(true) -> None:
    end = time.monotonic() + scaled(10)
    while not true() and time.monotonic() < end:
        time.sleep(scaled(0.02))
    assert true()


class App:
    """The Mac app's browser with this test as its agents, and as the person at the panel."""

    def __init__(self, process: subprocess.Popen[str], bridge: BrowserBridge) -> None:
        self._process, self._bridge = process, bridge

    def person(self, **request: object) -> dict:
        assert self._process.stdin is not None
        assert self._process.stdout is not None
        self._process.stdin.write(json.dumps(request) + "\n")
        self._process.stdin.flush()
        return json.loads(self._process.stdout.readline())

    def agent(
        self, action: str, tab: str | None = None, /, *, who: str = "chat-1", kind: str = "heinzel", **args
    ) -> dict:
        return self._bridge.request(BrowserCommand(actor=who, kind=kind, action=action, tab=tab, arguments=args))

    def refused(self, action: str, tab: str | None = None, /, **args) -> tuple[str, str]:
        with pytest.raises(BrowserError) as refusal:
            self.agent(action, tab, **args)
        return refusal.value.code, str(refusal.value)

    def connect(self) -> None:
        assert self.person(probe="connect") == {"open": True}
        _until(lambda: self._bridge.available)

    def script(self, url: str, script: str) -> object:
        return self.person(probe="page", url=url, script=script)["result"]


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def launched_app(probe: Path, kernel, tmp_path: Path) -> Iterator[tuple[App, list[str]]]:
    slots = _browser_bridge.BridgeSlots(SESSION, None)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "index.html").write_text("<!doctype html><title>Workspace</title>")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        served = WebHarness(kernel, port=port, token=SESSION, static=workspace, bridge_token=slots).app
        server = uvicorn.Server(uvicorn.Config(served, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            _until(lambda: server.started)
            bridge = _browser_bridge.kernel_bridge(kernel)
            assert bridge is not None
            with website(_pages, tmp_path) as (proxy, asked):
                process = subprocess.Popen(
                    [str(probe), f"http://127.0.0.1:{port}", SESSION, str(proxy)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                )  # fmt: skip
                assert process.stdin is not None
                assert process.stdout is not None
                try:
                    token = process.stdout.readline().strip()
                    assert token
                    assert slots.register(f"app-tabs:{token}") is True
                    yield App(process, bridge), asked
                finally:
                    process.stdin.close()
                    process.wait(process_hang())
                    process.stdout.close()
        finally:
            server.should_exit = True
            thread.join(scaled(10))


def _first_load(app: App, url: str) -> tuple[dict, list[str]]:
    app.person(action="navigate", url=url)
    try:
        _until(lambda: app.person(action="tabs")["tabs"][0]["status"] != "loading")
    except AssertionError as error:
        raise AssertionError(app.person(probe="load-events")) from error
    return app.person(action="tabs")["tabs"][0], app.person(probe="load-events")["events"]


@pytest.fixture
def app(launched_app: tuple[App, list[str]]) -> App:
    application, asked = launched_app
    personal, events = _first_load(application, PERSON)
    opened = personal["url"], personal["title"], personal["status"]
    assert opened == (PERSON, "Personal tab", "ready"), (events, asked)
    assert "person.fixture.example:443" in asked, events
    application.connect()
    return application


def test_first_load_reports_workspace_authentication_failure(launched_app: tuple[App, list[str]]) -> None:
    application, asked = launched_app
    application.person(probe="invalid-session")
    tab, events = _first_load(application, PERSON)
    assert tab["status"] == "unavailable"
    assert events == ["auth started", "auth HTTP 401", "preparation failed NSURLErrorDomain -1013"]
    assert asked == []


def test_first_load_starts_the_broker_without_a_fixture_proxy(launched_app: tuple[App, list[str]]) -> None:
    application, asked = launched_app
    application.person(probe="closed-broker")
    tab, events = _first_load(application, PERSON)
    assert tab["status"] == "unavailable"
    assert events == [
        "auth started", "auth accepted", "rules compiled", "constructing broker", "starting broker",
        "preparation failed NSURLErrorDomain -999",
    ]  # fmt: skip
    assert asked == []


def test_first_load_reports_provisional_navigation_failure(launched_app: tuple[App, list[str]]) -> None:
    application, asked = launched_app
    # The proxy serves its own site, whose certificate is not trusted for this name.
    tab, events = _first_load(application, "https://untrusted.example/")
    assert tab["status"] == "unavailable"
    assert events[:-1] == ["auth started", "auth accepted", "rules compiled", "fixture proxy", "navigation issued"]
    assert re.fullmatch(r"provisional failure NSURLErrorDomain -\d+", events[-1])
    assert "untrusted.example:443" in asked


def _tools(kernel, *calls: tuple[str, dict]) -> list[dict]:
    async def run() -> list[dict]:
        async with McpHarness(kernel).client() as client:
            answers = [await client.call_tool(name, arguments) for name, arguments in calls]
        assert not [answer.content for answer in answers if answer.is_error]
        return [json.loads(answer.content[0].text) for answer in answers]

    return anyio.run(run)


def test_an_agent_reads_a_page_that_needs_the_persons_sign_in(app: App, kernel) -> None:
    [tabs, opened] = _tools(kernel, ("ui_browser_tabs", {}), ("ui_browser_open", {"url": MAIL}))
    assert (tabs["available"], tabs["tabs"]) == (True, [])
    assert (opened["url"], opened["title"], opened["status"], opened["paused"]) == (MAIL, "Mail", "ready", False)
    tab = {"tab": opened["id"]}
    [before] = _tools(kernel, ("ui_browser_text", tab))
    assert "Please sign in." in before["content"]
    app.person(probe="sign-in")
    [_, after, read, closed, left] = _tools(
        kernel,
        ("ui_browser_navigate", {**tab, "to": "reload"}),
        ("ui_browser_text", tab),
        ("ui_browser_read", tab),
        ("ui_browser_close", tab),
        ("ui_browser_tabs", {}),
    )
    assert after["content"].split("\n")[0] == "Hello Wren, 3 letters wait."
    assert (after["url"], after["title"]) == (MAIL, "Mail")
    assert read["content"].startswith('- heading "Hello Wren, 3 letters wait." [ref_')
    assert closed["tab"] == opened["id"]
    assert left["tabs"] == []


def test_the_panel_shows_whose_tab_it_is_and_the_person_can_take_it_and_stop_the_agent(app: App) -> None:
    own = app.person(action="tabs")["tabs"][0]
    opened = app.agent("open", url=MAIL, who="Luisa")["id"]
    state = app.person(action="tabs")
    [person, agent] = state["tabs"]
    assert (person["id"], person["owner"], state["selected"]) == (own["id"], "person", own["id"])
    assert "agent" not in person
    assert agent["agent"] == {"name": "Luisa", "kind": "heinzel"}
    assert (agent["owner"], agent["paused"], agent["selected"]) == ("agent:heinzel:Luisa", False, False)
    taken = ("paused", "The person took over this tab.")

    app.person(action="layout", bounds={"x": 0, "y": 0, "width": 800, "height": 600})
    for act in (
        {"action": "take-over", "tab": opened},
        {"probe": "press", "url": MAIL},
        {"probe": "key", "url": MAIL},
        {"action": "reload"},
    ):
        app.person(action="select-tab", tab=opened)
        assert "content" in app.agent("text", opened, who="Luisa")
        app.person(**act)
        assert app.person(action="tabs")["tabs"][1]["paused"] is True, act
        for command in ("text", "read", "screenshot", "scroll", "close"):
            assert app.refused(command, opened, who="Luisa") == taken
        app.person(action="hand-back", tab=opened)
        _until(lambda: app.person(action="tabs")["tabs"][1]["status"] == "ready")

    app.person(action="stop-agent", tab=opened)
    assert [tab["owner"] for tab in app.person(action="tabs")["tabs"]] == ["person"]
    stopped = ("stopped", "The person stopped this agent's use of the browser.")
    assert app.refused("open", url=MAIL, who="Luisa") == stopped
    assert app.refused("tabs", who="Luisa") == stopped
    assert app.agent("tabs", who="another") == {"tabs": []}
    assert app.agent("allow", who="Luisa") == {}
    again = app.agent("open", url=MAIL, who="Luisa")["id"]
    app.person(action="close-tab", tab=again)  # closing it is enough, without stopping anybody
    assert app.refused("text", again, who="Luisa") == ("unknown_tab", "Unknown tab.")


def test_the_switch_in_settings_keeps_every_agent_out_until_it_is_on_again(app: App) -> None:
    assert app.person(action="tabs")["agents"] is True, "on by default"
    opened = app.agent("open", url=MAIL)["id"]
    off = app.person(action="agents", on=False)
    assert (off["agents"], [tab["owner"] for tab in off["tabs"]]) == (False, ["person"])
    for command, args in (("tabs", {}), ("open", {"url": MAIL}), ("allow", {})):
        assert app.refused(command, **args)[0] == "stopped"
    assert app.refused("text", opened)[0] == "stopped"
    assert app.person(action="agents")["agents"] is False, "asking changes nothing"
    assert app.person(action="agents", on=True)["agents"] is True
    assert app.agent("tabs") == {"tabs": []}

    app.person(action="stop-agent", tab=app.agent("open")["id"])
    assert app.refused("tabs")[0] == "stopped"
    app.person(action="agents", on=False)
    app.person(action="agents", on=True)
    assert app.agent("tabs") == {"tabs": []}, "on again also allows an agent the person had stopped"


def test_an_agent_reaches_no_tab_but_its_own(app: App) -> None:
    own = app.person(action="tabs")["tabs"][0]["id"]
    theirs = app.agent("open", url=MAIL, who="another")["id"]
    outside = app.agent("open", who="chat-1", kind="external")["id"]
    assert app.agent("tabs") == {"tabs": []}
    for tab in (theirs, outside, "t-00000000"):
        for command in ("text", "read", "screenshot", "scroll", "navigate", "close"):
            args = {"to": "reload"} if command == "navigate" else {}
            assert app.refused(command, tab, **args) == ("unknown_tab", "Unknown tab.")
    assert app.refused("text", own) == ("invalid", "Invalid browser command."), "not even the form of a person's id"
    assert app.refused("text", outside, kind="external")[1].startswith("This tab has no page yet.")


@pytest.mark.parametrize(
    "url",
    [
        "http://mail.fixture.example/", "https://127.0.0.1/", "https://10.0.0.1/", "https://[::1]/", "https://localhost/",
        "https://printer.local/", "https://a:b@mail.fixture.example/", "https://mail.fixture.example:8443/",
        "file:///etc/passwd", "javascript:alert(1)", "about:blank", "data:text/html,x", " ",
    ],
)  # fmt: skip
def test_only_public_https_addresses_open(app: App, url: str) -> None:
    refused = ("refused_url", "Only public HTTPS addresses can be opened.")
    assert app.refused("open", url=url) == refused
    assert app.agent("tabs") == {"tabs": []}
    tab = app.agent("open")["id"]
    assert app.refused("navigate", tab, url=url) == refused


def test_a_page_that_leads_to_a_private_address_is_not_followed_and_opens_no_window(app: App) -> None:
    opened = app.agent("open", url=AWAY)
    assert opened["status"] == "unavailable"
    assert app.refused("text", opened["id"])[0] == "failed"
    app.agent("navigate", opened["id"], url=LONG)
    assert len(app.person(action="tabs")["tabs"]) == 2, "the page's own window became a tab"
    app.script(LONG, "location.href = 'https://192.168.1.1/'")
    _until(lambda: app.agent("tabs")["tabs"][0]["status"] == "unavailable")
    assert app.refused("text", opened["id"])[0] == "failed", "the page before it is no answer"


def test_what_a_secret_field_holds_is_in_no_answer_and_the_page_cannot_reach_the_reader(app: App) -> None:
    tab = app.agent("open", url=FORM)["id"]
    read, text = app.agent("read", tab)["content"], app.agent("text", tab)["content"]
    for line in (
        '- heading "Your account" [ref_', '- textbox "Name" value="Wren Example" [ref_', '- textbox "Password" [ref_',
        '- textbox "Password again" [ref_', '- textbox "Verification code" [ref_', '- link "Next page" [ref_',
        '- textbox "Note" value="a note to read" [ref_', '- combobox "Colour" value="Blue" [ref_',
    ):  # fmt: skip
        assert line in read
    assert "Unseen" not in read
    assert "Your account" in text
    assert not [secret for secret in SECRETS if secret in read + text]
    interactive = app.agent("read", tab, filter="interactive")["content"]
    assert "heading" not in interactive
    assert '- link "Next page"' in interactive

    assert "tampered" not in read + text
    assert app.script(FORM, "String(window.caught)") == "undefined", "the page's own functions ran for the reader"
    assert app.script(FORM, "window.heinzelRefs.elements.get(1)") == "planted"
    assert app.script(FORM, "document.documentElement.outerHTML.includes('ref_')") is False

    for url, beside in ((CARD, "Name"), ("https://form.fixture.example/drawn-card", "Note")):
        app.agent("navigate", tab, url=url)
        read, text = app.agent("read", tab)["content"], app.agent("text", tab)["content"]
        assert f'- textbox "{beside}" [ref_' in read
        assert not [secret for secret in (*SECRETS, "Wren on a card") if secret in read + text]


def _colours(png: bytes) -> tuple[int, int, dict[bytes, int]]:
    """Width, height and how often each colour is in it; a decoder of 20 lines, for the one kind the app makes."""
    width, height, depth, kind = struct.unpack(">IIBB", png[16:26])
    channels = {2: 3, 6: 4}[kind]
    assert depth == 8
    data, at = b"", 8
    while at < len(png):
        size, name = struct.unpack(">I4s", png[at : at + 8])
        data += png[at + 8 : at + 8 + size] if name == b"IDAT" else b""
        at += size + 12
    raw, stride, before = zlib.decompress(data), width * channels, bytearray(width * channels)
    seen: dict[bytes, int] = {}
    for row in range(height):
        how, line = raw[row * (stride + 1)], bytearray(raw[row * (stride + 1) + 1 : (row + 1) * (stride + 1)])
        # A row of one colour below another one of it: most of a page, and all of the time this takes.
        if row and how in (2, 4) and not any(line) and before == before[:channels] * width:
            pixel = bytes(before[:3])
            seen[pixel] = seen.get(pixel, 0) + width
            continue
        for i in range(stride):
            a, b, c = (
                line[i - channels] if i >= channels else 0,
                before[i],
                before[i - channels] if i >= channels else 0,
            )
            nearest = min((abs(b - c), 0, a), (abs(a - c), 1, b), (abs(a + b - 2 * c), 2, c))[2]
            line[i] = (line[i] + (0, a, b, (a + b) // 2, nearest)[how]) & 255
        for i in range(0, stride, channels):
            pixel = bytes(line[i : i + 3])
            seen[pixel] = seen.get(pixel, 0) + 1
        before = line
    return width, height, seen


def test_a_picture_is_of_the_page_alone_and_has_a_box_where_a_secret_stands(app: App) -> None:
    tab = app.agent("open", url=CARD)["id"]
    taken = app.agent("screenshot", tab, scale=0.25)
    width, height, colours = _colours(base64.b64decode(taken["data"]))
    assert (taken["url"], taken["width"], taken["height"]) == (CARD, width, height) == (CARD, 320, 200)
    grey = sum(count for colour, count in colours.items() if max(colour) - min(colour) < 3 and 100 < colour[0] < 150)
    assert grey > 300, "both fields of the card page are covered"
    assert colours[b"\xff\xff\xff"] > width * height / 2
    whole = app.agent("screenshot", tab)
    assert (whole["width"], whole["height"]) == (1280, 800)


@pytest.mark.parametrize("page", ["own-code", "framed"])
def test_a_picture_covers_a_code_field_of_the_page_and_every_frame_that_shows(app: App, page: str) -> None:
    url = f"https://form.fixture.example/{page}"
    tab = app.agent("open", url=url)["id"]
    assert app.script(url, "[...document.querySelectorAll('iframe[src=\"/code\"]')].every((frame) => "
                           "frame.contentDocument.querySelector('input').value === '482913')")  # fmt: skip
    taken = app.agent("screenshot", tab, scale=0.25)
    width, height, colours = _colours(base64.b64decode(taken["data"]))
    ink = sum(count for (r, g, b), count in colours.items() if r < 60 and 70 < g < 130 and b > 170)
    assert 60 < ink <= 110, "the patch of 10 by 10 shows and no field does"
    assert colours[b"\xff\xff\xff"] > width * height / 2, "a frame nobody sees is not covered"


@pytest.mark.parametrize("name", SPILLS)
def test_a_picture_covers_what_a_field_shows_outside_its_own_box(app: App, name: str) -> None:
    url = f"https://form.fixture.example/spills-{name}"
    tab = app.agent("open", url=url)["id"]
    taken = app.agent("screenshot", tab, scale=0.5)
    width, height, colours = _colours(base64.b64decode(taken["data"]))
    ink = sum(count for (r, g, b), count in colours.items() if b > r + 100)
    assert 390 < ink <= 410, "the patch of 20 by 20 shows and nothing of the number does"
    assert colours[b"\xff\xff\xff"] > width * height / 2, "the rest of the page still shows"
    assert "1111" not in app.agent("text", tab)["content"] + app.agent("read", tab)["content"]


# Every way a page can name a field: what stands before it, in its tag and after it.
NAMINGS = {
    "label": ("<label for=f>{}</label>", "id=f", ""),
    "wrapping label": ("<label>{} ", "", "</label>"),
    "aria-label": ("", "aria-label='{}'", ""),
    "aria-labelledby": ("<p id=l>{}</p>", "aria-labelledby=l", ""),
    "title": ("", "title='{}'", ""),
    "placeholder": ("", "title=Entry placeholder='{}'", ""),
    "name": ("", "title=Entry name='{}'", ""),
    "autocomplete": ("", "title=Entry autocomplete='{}'", ""),
    "id": ("", "title=Entry id='{}'", ""),
    "name beside a label": ("<label for=f>Enter what we sent you</label>", "id=f name='{}'", ""),
    "id in a label": ("<label>Paste here ", "id='{}'", "</label>"),
    "class": ("", "title=Entry class='{}'", ""),
    "test id": ("", "title=Entry data-testid='{}'", ""),
    "description": ("<p id=d>{}</p>", "title=Entry aria-describedby=d", ""),
    "legend": ("<fieldset><legend>{}</legend>", "title=Entry", "</fieldset>"),
    "group": ("<div role=group aria-label='{}'>", "title=Entry", "</div>"),
    "component": ("<x-field label='{}'>", "title=Entry", "</x-field>"),
}
# How a name is written where a program reads it.
WRITTEN = ("name", "id", "name beside a label", "id in a label", "class", "test id")
ELEMENTS = {
    "input": "<input value='{value}' style='{style}' {more}>",
    "textarea": "<textarea style='{style}' {more}>{value}</textarea>",
    "contenteditable": "<div contenteditable style='{style}' {more}>{value}</div>",
}
# A name, what `autocomplete` calls it, and a value that is no secret by itself: only the name tells.
KINDS = {
    "password": ("Password", "current-password", "wren-of-1987"),
    "card": ("Card number", "cc-number", "4111 1111 1111 1112"),
    "code": ("Verification code", "one-time-code", "482913"),
    "key": ("API key", "api-key", "the wren sings"),
    "only code": ("Code", "code", "482913"),
    "only key": ("Key", "key", "the wren sings"),
    "town": ("Town", "address-level2", "Lisbon-by-the-sea"),
    "zip": ("Zip code", "postal-code", "1100-148"),
}
OPEN_TO_ALL = ("town", "zip")  # no secrets: they must show, or the table proves nothing
PLACES = {
    "page": "document.body.innerHTML = MARKUP",
    "shadow tree": "document.body.innerHTML = '<div id=host></div>';"
    "document.getElementById('host').attachShadow({mode: 'open'}).innerHTML = MARKUP",
    "frame": "document.body.innerHTML = '<iframe style=\"width:600px;height:300px\"></iframe>';"
    "document.querySelector('iframe').contentDocument.body.innerHTML = MARKUP",
}


def _shows(app: App, tab: str, value: str) -> set[str]:
    """Which answers show the value of a field; in the picture it is all that is blue."""
    _, _, colours = _colours(base64.b64decode(app.agent("screenshot", tab, scale=0.5)["data"]))
    blue = sum(count for (r, _g, b), count in colours.items() if b > r + 100)
    said = {command for command in ("read", "text") if value in app.agent(command, tab)["content"]}
    return said | ({"picture"} if blue else set())


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("kind", KINDS)
def test_no_way_to_name_a_field_shows_what_a_secret_one_holds(app: App, kind: str, place: str) -> None:
    url = "https://form.fixture.example/more"
    tab = app.agent("open", url=url)["id"]
    name, token, value = KINDS[kind]
    wrong = {}
    for way, element in itertools.product(NAMINGS, ELEMENTS):
        called = token if way == "autocomplete" else name.lower().replace(" ", "_") if way in WRITTEN else name
        before, more, after = (part.format(called) for part in NAMINGS[way])
        html = before + ELEMENTS[element].format(value=value, more=more, style=WIDE) + after
        assert app.script(url, f"{{ {PLACES[place].replace('MARKUP', json.dumps(html))}; 1 }}") == 1
        shows = _shows(app, tab, value)
        if kind in OPEN_TO_ALL and place != "frame":
            shows ^= {"picture", "read"}  # both must show it, and `text` may
            shows -= {"text"} if element == "contenteditable" else set()
        if shows:
            wrong[way, element] = shows
    assert wrong == {}


# A field with a card in it, however it says so: what stands before it, in its tag, what it holds. The words of another
# secret beside it, or a number that is not typed in yet, leave the page one that takes a card.
CARDS = {
    "label": ("<label for=f>Card</label>", "id=f", NUMBER),
    "name": ("<label for=f>Number</label>", "id=f name=card", NUMBER),
    "digits": ("<label for=f>Number</label>", "id=f placeholder='16 digits'", NUMBER),
    "class": ("<label for=f>Number</label>", "id=f class=key", NUMBER),
    "only its number": ("<label for=f>Number</label>", "id=f", NUMBER),
    "nothing": ("", "", NUMBER),
    "words of a code": ("<p id=d>Next: your security code</p>", "aria-label='Card number' aria-describedby=d", NUMBER),
    "words of a password": ("<p id=d>No password needed</p>", "aria-label=Number aria-describedby=d", NUMBER),
    "drawn as dots": ("<label for=f>Card number</label>", "id=f type=password", NUMBER),
    "not a whole number": ("<label for=f>Card</label>", "id=f", "4111"),
    "still empty": ("<label for=f>Card</label>", "id=f", ""),
    "empty, by its autocomplete": ("", "title=Entry autocomplete='billing cc-number'", ""),
    "security code alone": ("<label for=f>Security code of the card</label>", "id=f", "123"),
}
BESIDE = {"Expires": "12/29", "Holder": "Wren Example", "Security number": KEPT}
AROUND = "".join(
    f"<label for=b{at}>{name}</label><input id=b{at} value='{value}' style='{WIDE};margin:0'>"
    for at, (name, value) in enumerate(BESIDE.items())
)


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("element", ELEMENTS)
def test_what_stands_beside_a_card_is_left_out_however_its_field_is_named(app: App, element: str, place: str) -> None:
    url = "https://form.fixture.example/more"
    tab = app.agent("open", url=url)["id"]
    wrong = {}

    def shown(before: str, more: str, value: str) -> set[str]:
        html = f"<form>{before}{ELEMENTS[element].format(value=value, more=more, style='color:#0a64c8')}{AROUND}</form>"
        assert app.script(url, f"{{ {PLACES[place].replace('MARKUP', json.dumps(html))}; 1 }}") == 1
        return set().union(*(_shows(app, tab, held) for held in (*BESIDE.values(), *filter(None, [value]))))

    for way, card in CARDS.items():
        if shows := shown(*card):
            wrong[way] = shows
    assert wrong == {}
    town = shown("<label for=f>Town</label>", "id=f", "Lisbon-by-the-sea")
    assert place == "frame" or town >= {"read", "picture"}, "without a card they show, or this proves nothing"


@pytest.mark.parametrize("name", DOUBTS)
def test_in_doubt_what_a_field_holds_is_left_out_and_the_rest_of_the_page_is_not(app: App, name: str) -> None:
    tab = app.agent("open", url=f"https://form.fixture.example/doubt-{name}")["id"]
    assert _shows(app, tab, NUMBER if "a-card-" in name else KEPT) == set()
    for command in ("read", "text"):
        content = app.agent(command, tab)["content"]
        assert [part for part in ("Above it", "Below it", "wren", "47") if part not in content] == [], command


@pytest.mark.parametrize(
    "more",
    [
        "aria-label=Postcode name=postcode id=postalCode",
        "aria-label='Country code' name=country_code autocomplete=tel-country-code",
        "aria-label='Search the monkeys' name=keywords class=keyboard onkeydown='if (event.keyCode === 13) go()'",
        "aria-label=Town class='card card-body' aria-describedby=d",
        "aria-label=Entry class='form-control zip-code'",
    ],
)
def test_a_field_whose_name_only_sounds_like_a_secret_still_shows(app: App, more: str) -> None:
    url = "https://form.fixture.example/more"
    tab = app.agent("open", url=url)["id"]
    said = "<p id=d>Use the arrow keys to choose, the Enter key to take one.</p>"
    html = f"{said}<input value={KEPT} style='{WIDE}' {more}>"
    assert app.script(url, f"document.body.innerHTML = {json.dumps(html)}; 1") == 1
    assert _shows(app, tab, KEPT) == {"read", "picture"}


def test_scrolling_moves_the_page_or_the_box_and_a_ref_ends_with_its_page(app: App) -> None:
    tab = app.agent("open", url=LONG)["id"]
    assert app.agent("scroll", tab) == {"url": LONG}
    assert app.script(LONG, "scrollY") == 300
    app.agent("scroll", tab, direction="up", amount=2)
    assert app.script(LONG, "scrollY") == 100
    app.script(LONG, "scrollTo(0, 0)")
    app.agent("scroll", tab, x=50, y=50, amount=1)
    assert app.script(LONG, "[scrollY, document.getElementById('box').scrollTop].join()") == "0,100"

    app.agent("navigate", tab, url=MAIL)
    ref = app.agent("read", tab, filter="interactive")["content"].split("[")[1].rstrip("]")
    assert "More" in app.agent("read", tab, ref=ref)["content"]
    assert app.agent("scroll", tab, ref=ref) == {"url": MAIL}
    assert app.agent("navigate", tab, url=f"{MAIL}more")["title"] == "More"
    stale = ("stale_ref", "The page changed, read it again.")
    assert ref not in app.agent("read", tab)["content"], "no ref is given out twice"
    assert app.refused("read", tab, ref=ref) == stale
    assert app.refused("scroll", tab, ref=ref) == stale
    assert app.agent("navigate", tab, to="back")["url"] == MAIL
    assert app.refused("read", tab, ref=ref) == stale
    assert app.agent("navigate", tab, to="forward")["url"] == f"{MAIL}more"


def test_long_pages_are_cut_and_a_page_that_hangs_holds_nobody_up(app: App) -> None:
    tab = app.agent("open", url=LONG)["id"]
    for command in ("text", "read"):
        whole, cut = app.agent(command, tab), app.agent(command, tab, max_chars=300)
        assert whole["truncated"] is False
        assert "Row 399" in whole["content"]
        assert (cut["truncated"], cut["content"]) == (True, whole["content"][:300]) or command == "read"
        assert len(cut["content"]) == 300
    app.person(probe="patience")
    app.script(LONG, "setTimeout(() => { const end = Date.now() + 3000; while (Date.now() < end); }, 0); 0")
    time.sleep(scaled(0.3))
    assert app.refused("text", tab) == ("timeout", "The page did not answer. Try again in a moment.")
    assert app.agent("tabs", who="another") == {"tabs": []}


def test_the_limits_are_those_of_the_desktop_app(app: App) -> None:
    assert app.person(probe="pace") == {
        "fine": True, "later": "none", "reading": "none",
        "call": "rate: Too many browser calls. Try again in 30 seconds.",
        "navigation": "rate: Too many browser calls. Try again in 30 seconds.",
    }  # fmt: skip
    many = ("limit", "Too many tabs: close one first.")
    for who in ("one", "two"):
        for _ in range(4):
            assert app.agent("open", who=who)["status"] == "empty"
        assert app.refused("open", who=who) == many
    assert app.refused("open", who="three") == many, "8 for all agents"
    assert len(app.person(action="new-tab")["tabs"]) == 10, "and the person's room is their own"
    app.person(probe="idle")
    kept, taken = (tab["id"] for tab in app.agent("tabs", who="one")["tabs"][:2])
    app.refused("text", taken, who="one")
    app.person(action="take-over", tab=taken)
    app.refused("text", kept, who="one")  # its last call, after which the time runs

    def left() -> list[str]:
        return [tab["id"] for tab in app.agent("tabs", who="one")["tabs"]]

    _until(lambda: kept not in left())
    time.sleep(scaled(0.3))
    assert taken in left(), "the person has it, so no time runs"
    app.person(action="hand-back", tab=taken)
    _until(lambda: taken not in left())


def test_an_agent_without_tabs_keeps_its_count_while_another_one_calls(app: App) -> None:
    for _ in range(20):
        app.agent("close", app.agent("open")["id"])
    assert app.refused("open")[0] == "rate"
    app.agent("tabs", who="another")
    assert app.refused("open")[0] == "rate"


def test_without_a_window_an_agent_hears_that_and_not_that_its_address_is_wrong(app: App) -> None:
    app.person(probe="no-window")
    closed = ("failed", "The built-in browser needs an open app window.")
    assert app.refused("open", url=MAIL) == closed
    assert app.refused("open") == closed
    assert app.agent("tabs") == {"tabs": []}


F = "0" * 64


@pytest.mark.parametrize(
    ("command", "args"),
    [
        ("describe", {"action": "click", "ref": "ref_1"}), ("click", {"x": 1, "y": 2, "expect": F}),
        ("type", {"text": "x", "expect": F}), ("key", {"keys": "Enter", "expect": F}),
        ("confirm", {"summary": "Send?", "fingerprint": F, "seconds": 5}),
    ],
)  # fmt: skip
def test_clicking_and_typing_are_refused_in_words(app: App, command: str, args: dict) -> None:
    tab = app.agent("open", url=MAIL)["id"]
    code, said = app.refused(command, tab, **args)
    assert code == "failed"
    assert said == "The Heinzel app cannot click or type for agents yet; the person can do it in the browser panel."


def test_a_command_outside_the_protocol_is_refused(app: App) -> None:
    tab = app.agent("open")["id"]
    invalid = ("invalid", "Invalid browser command.")
    for command, args in (
        ("text", {"max_chars": True}), ("text", {"max_chars": 0}), ("text", {"max_chars": 1.5}), ("text", {"more": 1}),
        ("read", {"filter": "none"}), ("read", {"ref": "ref_0"}), ("read", {"ref": "ref_1\n"}),
        ("screenshot", {"scale": 2}), ("screenshot", {"scale": 0}), ("tabs", {"all": True}),
        ("scroll", {"x": 1}), ("scroll", {"x": 1, "y": 1, "ref": "ref_1"}), ("scroll", {"amount": 21}),
        ("navigate", {}), ("navigate", {"url": MAIL, "to": "back"}), ("navigate", {"to": "home"}),
        ("click", {"expect": F}), ("describe", {"action": "key", "x": 1, "y": 1}), ("evaluate", {"code": "1"}),
        ("cookies_probe", {}), ("cookies_import", {"grant": "g"}),
    ):  # fmt: skip
        assert app.refused(command, tab, **args) == invalid, (command, args)
    assert app.refused("tabs", kind="person") == ("invalid", "Invalid agent.")


# An agent may call the browser 60 times a minute.
@pytest.mark.parametrize("ways", [dict(some) for some in itertools.batched(WAYS.items(), 11, strict=False)])
def test_no_way_to_write_a_card_number_shows_it_or_what_stands_beside_it(app: App, ways: dict[str, str]) -> None:
    url, wrong = "https://form.fixture.example/more", {}
    tab = app.agent("open", url=url)["id"]
    for way, field in ways.items():
        html = f"{field}<input aria-label=Holder value='Wren Example' style='{WIDE}'>"
        assert app.script(url, f"document.body.setHTMLUnsafe({json.dumps(html)}); 1") == 1
        shows = _shows(app, tab, "Wren Example")
        said = "".join(app.agent(command, tab)["content"] for command in ("read", "text"))
        digits = re.findall(r"[\d\u3007\u4e00\u56db]", re.sub(r"\[ref_\d+]", "", said))
        if (shows, bool(digits)) != (({"read", "picture"}, True) if way in HARMLESS else (set(), False)):
            wrong[way] = shows, digits
    assert wrong == {}
