"""`hz shot`: whose pages, which page, which browser, what the page may ask for, and the file."""

import errno
import json
import re
import stat
import sys
from pathlib import Path

import psutil
import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.shot._find import find_browser
from heinzel.modules.shot._gate import STAND_IN, Gate
from heinzel.modules.shot._models import Look, Shot, Taken
from heinzel.modules.shot._page import PAGES, file_name, page_path, pane_id, with_pane
from heinzel.modules.shot._picture import take_picture
from heinzel.modules.shot._pipe import arguments
from heinzel.modules.shot._service import NOT_RUNNING, take
from heinzel.modules.shot._who import NOT_YOU, require_no_service, require_person
from heinzel.spec._picture_sessions import END, OPEN, PictureSession, PictureSessions

pytestmark = pytest.mark.unit

TOKEN = "k" * 43
PORT = 4711
PNG = b"\x89PNG\r\n\x1a\n"


# Which page -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ("doctor/activity", "/doctor/activity"),
        ("/heinzel/", "/heinzel"),
        ("acme/board", "/plugins/acme/board"),
        ("acme/board/?week=1", "/plugins/acme/board?week=1"),
        ("plugins/acme/board", "/plugins/acme/board"),
        ("?settings=plugins", "/?settings=plugins"),
        ("/", "/"),
        ("", "/"),
        ("settings?q=acme%20one#top", "/settings?q=acme%20one#top"),
        ("heinzel?next=https://acme.example", "/heinzel?next=https://acme.example"),
    ],
)
def test_a_page_is_a_path_inside_hz(given, path):
    assert page_path(given, {"/plugins/acme/board"}) == path


def test_the_apps_own_pages_are_known():
    """`PAGES` names what the app has a route for, so a mistyped page is refused and not photographed."""
    routes = (Path(__file__).parents[3] / "web/src/App.tsx").read_text(encoding="utf-8")
    named = {path.split("/")[0] for path in re.findall(r'\{ path: "([^"]+)"', routes)}
    assert named - {"*", "plugins"} == PAGES


@pytest.mark.parametrize(
    "given",
    [
        "https://acme.example/",
        "http://127.0.0.1:8737/heinzel",
        "//acme.example/heinzel",
        "/\\acme.example",
        "file:///etc/hosts",
        "javascript:alert(1)",
        "data:text/html,hello",
        "view-source:heinzel",
        "../heinzel",
        "heinzel/%2e%2e/api",
        "heinzel%0d%0aX: 1",
        "a b",
        "api/system/state",
        "API/system/state",
        "%61pi/system/state",
        "plugin-assets/acme/x.html",
        "plugins/acme/other",
        "acme",
        "heinzl",
        "heinzel#token=abc",
        "http://[",
    ],
)
def test_an_address_or_what_is_no_page_is_refused(given):
    with pytest.raises(HeinzelError, match="is no page of hz"):
        page_path(given, {"/plugins/acme/board"})


PANES = {"acme:library", "acme.films:library", "acme:queue"}


@pytest.mark.parametrize(
    ("name", "path", "pane"),
    [
        ("acme:library", "/", "acme:library"),
        ("queue", "/", "acme:queue"),
        ("library", "/plugins/acme/board", "acme:library"),  # the one of the page's own plugin comes first
        ("library", "/plugins/acme/films/board?week=1", "acme.films:library"),
    ],
)
def test_a_pane_is_named_in_full_or_by_its_view_alone(name, path, pane):
    assert pane_id(name, path, PANES) == pane


@pytest.mark.parametrize("name", ["library", "acme:nothing", "", "terminal"])
def test_a_pane_that_is_none_or_not_clear_is_refused_with_the_names(name):
    with pytest.raises(HeinzelError, match=r"`acme\.films:library`, `acme:library`, `acme:queue`"):
        pane_id(name, "/heinzel", PANES)
    with pytest.raises(HeinzelError, match="No plugin here has a footer pane"):
        pane_id(name, "/heinzel", set())


def test_a_pane_is_opened_by_the_address():
    assert with_pane("/", "acme:queue") == "/?panel=acme:queue"
    assert with_pane("/plugins/acme/board?week=1&panel=help#top", "acme:queue") == (
        "/plugins/acme/board?week=1&panel=acme:queue#top"
    )


def test_the_app_still_marks_its_open_pane():
    """What the picture's scripts look for: the pane says whose it is and where it lies (`Shell`)."""
    shell = (Path(__file__).parents[3] / "web/src/layout/Shell.tsx").read_text(encoding="utf-8")
    for mark in ("data-active={selectedPanel}", 'data-placement={beside ? "beside" : "below"}', "workspace-panel "):
        assert mark in shell


def test_the_file_is_named_after_the_page():
    assert file_name("/plugins/acme/board?a=1", width=440, dark=True) == "hz-acme-board-a-1-440-dark.png"
    assert file_name("/", width=1280, dark=False) == "hz-start-1280.png"


# What the page may ask for --------------------------------------------------------------------------------------------


def test_a_read_of_hz_goes_on_with_the_real_token_in_place_of_the_stand_in():
    gate = Gate(PORT, TOKEN)
    url = f"http://127.0.0.1:{PORT}/api/heinzel/list"
    sent = gate.headers("GET", url, {"Authorization": f"Bearer {STAND_IN}", "Accept": "*/*"})
    assert sent == {"Authorization": f"Bearer {TOKEN}", "Accept": "*/*"}
    assert gate.headers("GET", url, {"X-Said": STAND_IN}) == {"X-Said": STAND_IN}  # nowhere else
    assert gate.refused == gate.foreign == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "get"])
def test_a_request_that_could_change_something_is_refused_and_named_once(method):
    gate = Gate(PORT, TOKEN)
    for _again in range(2):
        assert gate.headers(method, f"http://127.0.0.1:{PORT}/api/heinzel/add?x=1", {}) is None
    assert gate.refused == [f"{method} /api/heinzel/add"]


@pytest.mark.parametrize(
    "url",
    [
        "https://acme.example/x.js",
        f"http://localhost:{PORT}/api/x",
        "http://127.0.0.1:4712/",
        f"https://127.0.0.1:{PORT}/",
        f"http://127.0.0.1:{PORT}@acme.example/",
        f"ws://127.0.0.1:{PORT}/api/terminal",
        "file:///etc/hosts",
    ],
)
def test_nothing_but_hzs_own_server_is_asked(url):
    gate = Gate(PORT, TOKEN)
    assert gate.headers("GET", url, {"Authorization": f"Bearer {STAND_IN}"}) is None
    assert len(gate.foreign) == 1


def test_neither_the_gate_nor_the_session_shows_its_token():
    assert TOKEN not in repr(Gate(PORT, TOKEN)) + repr(PictureSession(PORT, TOKEN, 1))


# The browser ----------------------------------------------------------------------------------------------------------


def test_chrome_is_found_first_and_then_its_relatives(tmp_path):
    def install(folder: Path, name: str) -> Path:
        program = folder / f"{name}.app" / "Contents" / "MacOS" / name
        program.parent.mkdir(parents=True)
        program.touch()
        return program

    here, own = tmp_path / "Applications", tmp_path / "home"
    with pytest.raises(HeinzelError, match="No browser here"):
        find_browser("darwin", (here, own))
    microsoft = install(here, "Microsoft Edge")
    assert find_browser("darwin", (here, own)) == microsoft
    chrome = install(own, "Google Chrome")
    assert find_browser("darwin", (here, own)) == chrome


def test_elsewhere_the_search_path_is_asked():
    assert find_browser("linux", which={"chromium": "/usr/bin/chromium"}.get) == Path("/usr/bin/chromium")
    with pytest.raises(HeinzelError, match="No browser here"):
        find_browser("linux", which=lambda _name: None)


def test_the_browser_is_started_without_a_window_a_port_or_a_way_out(tmp_path):
    said = arguments(Path("/x/chrome"), tmp_path, PORT)
    assert "--headless=new" in said
    assert "--remote-debugging-pipe" in said
    assert not any("remote-debugging-port" in word for word in said)
    assert "--proxy-server=http://127.0.0.1:9" in said
    assert f"--proxy-bypass-list=<-loopback>;127.0.0.1:{PORT}" in said
    assert "--webrtc-ip-handling-policy=disable_non_proxied_udp" in said


STANDS_IN = '''#!{python}
"""A browser's side of the pipe: it asks for what a page would, and tells what it was answered."""
import base64, json, os, sys
port = {port}
high, heard = 0, open({log!r}, "w")
def tell(message): os.write(4, json.dumps(message).encode() + bytes(1))
def read():
    rest = b""
    while chunk := os.read(3, 65536):
        *whole, rest = (rest + chunk).split(bytes(1))
        yield from map(json.loads, whole)
def pause(number, method, path):
    headers = {{"Authorization": "Bearer hzd_picture"}}
    request = {{"method": method, "url": f"http://127.0.0.1:{{port}}{{path}}", "headers": headers}}
    tell({{"method": "Fetch.requestPaused", "params": {{"requestId": number, "request": request}}}})
print(json.dumps({{"argv": sys.argv, "environ": dict(os.environ)}}), file=heard, flush=True)
for message in read():
    print(json.dumps(message), file=heard, flush=True)
    method, result = message["method"], {{}}
    if method == "Target.createBrowserContext": result = {{"browserContextId": "c"}}
    if method == "Target.createTarget": result = {{"targetId": "t"}}
    if method == "Target.attachToTarget": result = {{"sessionId": "s"}}
    if method == "Browser.getVersion": result = {{"userAgent": "HeadlessChrome/1"}}
    if method == "Page.navigate":
        for kind in {begins}:
            info = {{"targetId": kind, "type": kind, "url": ""}}
            tell({{"method": "Target.attachedToTarget", "params": {{"sessionId": "in-" + kind, "targetInfo": info}}}})
        pause("one", "GET", "/api/heinzel/list")
        pause("two", "POST", "/api/heinzel/add")
        if {dies}: sys.exit(1)
    if method == "Emulation.setDeviceMetricsOverride": high = message["params"]["height"]
    if method == "Runtime.evaluate":
        ready = "readyState" in message["params"]["expression"]
        result = {{"result": {{"value": True if ready else {missing}}}}}
    if method == "Page.captureScreenshot": result = {{"data": base64.b64encode(b"a picture").decode()}}
    tell({{"id": message["id"], "result": result}})
print("over", file=heard, flush=True)
'''


@pytest.fixture
def stands_in(tmp_path):
    def create(*, dies: bool = False, missing: str = "0", begins: tuple[str, ...] = ()) -> tuple[Path, Path]:
        """`missing`: how much of the page does not fit into a window `high`; `begins`: its frames and workers."""
        program, log = tmp_path / "browser", tmp_path / "heard"
        program.write_text(
            STANDS_IN.format(python=sys.executable, port=PORT, log=str(log), dies=dies, missing=missing, begins=begins)
        )
        program.chmod(0o700)
        return program, log

    return create


def test_the_picture_comes_through_the_pipe_and_the_token_goes_nowhere_else(stands_in, monkeypatch):
    monkeypatch.setenv("ACME_SECRET", "not for a browser")
    program, log = stands_in()
    before = {child.pid for child in psutil.Process().children()}  # an earlier test may have left one
    taken = take_picture(program, PORT, TOKEN, "/heinzel", Look(width=440, dark=True, language="de"))
    assert taken.png == b"a picture"
    assert taken.notes == ("Refused, because a picture only looks: POST /api/heinzel/add.",)
    started, *heard = [json.loads(line) for line in log.read_text().splitlines() if line != "over"]
    assert TOKEN not in json.dumps(started)
    assert "ACME_SECRET" not in started["environ"]
    folder = next(word for word in started["argv"] if word.startswith("--user-data-dir=")).partition("=")[2]
    assert not Path(folder).exists()
    [one] = [m for m in heard if m["method"] == "Fetch.continueRequest"]
    assert {"name": "Authorization", "value": f"Bearer {TOKEN}"} in one["params"]["headers"]
    [two] = [m for m in heard if m["method"] == "Fetch.failRequest"]
    assert (one["params"]["requestId"], two["params"]["requestId"]) == ("one", "two")
    assert TOKEN not in json.dumps([m for m in heard if m is not one])
    names = [m["method"] for m in heard]
    assert names.index("Fetch.enable") < names.index("Target.createTarget") < names.index("Page.navigate")
    size = next(m["params"] for m in heard if m["method"] == "Emulation.setDeviceMetricsOverride")
    assert (size["width"], size["mobile"]) == (440, True)
    assert log.read_text().endswith("over\n")  # it saw its pipe close and ended by itself
    assert not {child.pid for child in psutil.Process().children()} - before


@pytest.mark.parametrize(
    ("missing", "height", "scale", "said"),
    [
        ("max(0, 5000 - high)", 5001, 2, None),
        ("max(0, 12000 - high)", 12001, 1, None),
        ("max(0, 90000 - high)", 16000, 1, "The page is longer than one picture"),
        ("42", 900, 2, None),  # a part with a height of its own that scrolls
        ("high", 900, 2, "A part of the page is always as high as the window"),  # a pane below the page
        ("max(0, 2000 - high) + high", 900, 2, "A part of the page is always as high as the window"),
    ],
)
def test_the_picture_is_as_high_as_the_page(stands_in, missing, height, scale, said):
    program, log = stands_in(missing=missing)
    taken = take_picture(program, PORT, TOKEN, "/heinzel", Look())
    assert (taken.height, taken.scale) == (height, scale)
    notes = [note for note in taken.notes if not note.startswith("Refused")]
    assert [note.startswith(said or "") for note in notes] == ([True] if said else [])
    sizes = [json.loads(line)["params"] for line in log.read_text().splitlines() if "setDeviceMetrics" in line]
    assert (sizes[-1]["height"], sizes[-1]["deviceScaleFactor"]) == (height, scale)


def test_the_page_is_opened_with_the_pane_and_scrolled_to_it_and_nothing_is_pressed(stands_in):
    program, log = stands_in()
    take_picture(program, PORT, TOKEN, "/?panel=acme:queue", Look(width=744, pane="acme:queue"))
    heard = [json.loads(line) for line in log.read_text().splitlines() if line != "over"][1:]
    scripts = [m["params"]["expression"] for m in heard if m["method"] == "Runtime.evaluate"]
    assert scripts
    assert all('"acme:queue"' in script for script in scripts)
    assert any("scrollIntoView" in script for script in scripts)
    assert not [m["method"] for m in heard if m["method"].startswith("Input.")]
    assert not [script for script in scripts if "click" in script or "dispatchEvent" in script]


def test_every_frame_and_worker_gets_what_the_page_has_before_it_goes_on(stands_in):
    """A sandboxed frame has a process of its own, where a call could send what the page read past the gate."""
    program, log = stands_in(begins=("iframe", "worker"))
    take_picture(program, PORT, TOKEN, "/heinzel", Look())
    heard = [json.loads(line) for line in log.read_text().splitlines() if line != "over"][1:]
    page = [m for m in heard if m.get("sessionId") == "s"]
    source = next(m["params"]["source"] for m in page if m["method"] == "Page.addScriptToEvaluateOnNewDocument")
    assert "RTCPeerConnection" in source
    every = {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}
    assert next(m["params"] for m in page if m["method"] == "Target.setAutoAttach") == every
    for kind in ("iframe", "worker"):
        told = [m for m in heard if m.get("sessionId") == f"in-{kind}"]
        assert told[-1]["method"] == "Runtime.runIfWaitingForDebugger"
        assert every in [m["params"] for m in told]  # and what begins inside it
        assert {"expression": source} in [m["params"] for m in told]
    assert {"source": source} in [m["params"] for m in heard if m.get("sessionId") == "in-iframe"]


def test_a_height_that_was_asked_for_stays(stands_in):
    program, _ = stands_in(missing="5000")
    assert take_picture(program, PORT, TOKEN, "/heinzel", Look(height=640)).height == 640


def test_a_browser_that_stops_is_said_plainly(stands_in):
    program, _ = stands_in(dies=True)
    with pytest.raises(HeinzelError, match="The browser stopped"):
        take_picture(program, PORT, TOKEN, "/heinzel", Look())


def test_a_program_that_is_none_is_said_plainly(tmp_path):
    with pytest.raises(HeinzelError, match="can't be started"):
        take_picture(tmp_path / "none", PORT, TOKEN, "/heinzel", Look())


# Who takes it ---------------------------------------------------------------------------------------------------------


class Process:
    """One process above the command."""

    def __init__(self, *command: str, terminal: str | None = None, pid: int = 5) -> None:
        self.pid, self._command, self._terminal = pid, list(command), terminal

    def cmdline(self) -> list[str]:
        if not self._command:
            raise psutil.AccessDenied(self.pid)
        return self._command

    def terminal(self) -> str | None:
        return self._terminal


def test_only_the_command_line_takes_a_picture(tmp_path):
    user = CurrentUser(tmp_path)
    with user.local("cli"):
        require_person(user)
    for other in ("daemon", "mcp-stdio"):
        with user.local(other), pytest.raises(HeinzelError, match="Only you"):
            require_person(user)
    with pytest.raises(HeinzelError, match="Only you"):
        require_person(user)


HZ = Process("/x/bin/python3", "/x/bin/hz", "shot", "heinzel")


@pytest.mark.parametrize(
    "service",
    [
        ("/x/heinzel/bin/python3", "-m", "heinzel", "system", "daemon", "serve"),
        ("/x/bin/python3", "/x/bin/hz", "system", "daemon", "tick"),
        ("/x/bin/python3", "/x/bin/hz", "ui", "serve", "--port", "1"),
        ("/x/bin/python3", "-m", "heinzel", "system", "daemon", "run-job", "acme:look"),  # its service may be gone
        ("/x/bin/python3", "/x/bin/hz", "mcp", "serve"),
        ("/x/bin/python3", "/x/bin/hz", "system", "serve", "mcp"),
        ("/x/bin/python3", "/x/bin/hz", "system", "serve", "daemon"),
        ("/x/bin/python3", "/x/bin/hz", "system", "serve", "api", "--port", "1"),
    ],
)
def test_a_program_that_a_service_of_hz_started_takes_none(service):
    with pytest.raises(HeinzelError, match="Only you"):
        require_no_service(None, lambda: [HZ, Process("/bin/sh", "-c", "hz shot"), Process(*service), Process()])


def test_a_service_is_known_by_its_number_too():
    with pytest.raises(HeinzelError, match="Only you"):
        require_no_service(77, lambda: [HZ, Process("renamed", pid=77)])


def test_a_terminal_in_hz_is_the_persons_own():
    shell = Process("/bin/zsh", terminal="/dev/ttys001")
    require_no_service(77, lambda: [HZ, shell, Process("renamed", pid=77)])
    require_no_service(77, lambda: [HZ, Process("/Applications/Editor"), Process()])


# From the call to the file --------------------------------------------------------------------------------------------


class Server:
    """The web server's side of the private socket."""

    def __init__(self, answer: dict[str, object] | None) -> None:
        self.answer, self.asked = answer, list[str]()

    def __call__(self, command: str) -> dict[str, object] | None:
        self.asked.append(command)
        return self.answer


@pytest.fixture
def user(tmp_path):
    user = CurrentUser(tmp_path / "state")
    with user.local("cli"):
        yield user


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr("heinzel.modules.shot._service.require_no_service", lambda _server: None)
    return Server({"port": PORT, "pid": 1, OPEN: TOKEN})


def picture(*_args: object) -> Taken:
    return Taken(PNG + b"rest", 1200, 2, ("A note.",))


def shoot(user: CurrentUser, server: Server, out: Path, look: Look, taker=picture) -> Shot:
    return take(user, PictureSessions(server), "heinzel", look, out, find=lambda: Path("/x"), taker=taker)


def test_the_file_is_the_owners_alone_and_the_session_ends_with_it(user, server, tmp_path):
    out = tmp_path / "page.png"
    shot = shoot(user, server, out, Look(440, dark=True))
    assert (shot.file, shot.page, shot.width, shot.height, shot.scale) == (out, "/heinzel", 440, 1200, 2)
    assert shot.notes == ["A note."]
    assert out.read_bytes() == PNG + b"rest"
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert server.asked == [OPEN, f"{END} {TOKEN}"]
    assert TOKEN not in shot.model_dump_json()
    assert [file.name for file in tmp_path.glob("*.png")] == ["page.png"]


def test_a_pane_goes_into_the_address(user, server, tmp_path):
    seen: list[object] = []

    def looks(*args: object) -> Taken:
        seen.extend(args[3:])
        return picture()

    out = tmp_path / "pane.png"
    sessions = PictureSessions(server)
    shot = take(user, sessions, "", Look(744, pane="queue"), out, panes=PANES, find=lambda: Path("/x"), taker=looks)
    assert seen == ["/?panel=acme:queue", Look(744, pane="acme:queue")]
    assert shot.page == "/?panel=acme:queue"


def test_the_session_ends_when_the_picture_fails(user, server, tmp_path):
    def fails(*_args: object) -> Taken:
        msg = "The browser stopped"
        raise HeinzelError(msg)

    with pytest.raises(HeinzelError, match="The browser stopped"):
        shoot(user, server, tmp_path / "a.png", Look(), fails)
    assert server.asked == [OPEN, f"{END} {TOKEN}"]
    assert not list(tmp_path.glob("*.png"))


@pytest.mark.parametrize("answer", [None, {"error": "Unknown local web command."}, {"port": PORT, "pid": 1, OPEN: ""}])
def test_an_hz_that_does_not_run_or_is_too_old_is_said_plainly(user, server, tmp_path, answer):
    server.answer = answer
    with pytest.raises(HeinzelError) as said:
        shoot(user, server, tmp_path / "a.png", Look())
    assert str(said.value) == NOT_RUNNING


def test_nothing_is_ever_written_over_the_next_free_name_is_taken(user, server, tmp_path):
    notes, link = tmp_path / "notes.png", tmp_path / "link.png"
    notes.write_text("my notes")
    link.symlink_to(notes)
    first = shoot(user, server, notes, Look())
    assert (first.file, first.notes[-1]) == (tmp_path / "notes-2.png", f"{notes} was there already.")
    assert shoot(user, server, notes, Look()).file == tmp_path / "notes-3.png"
    assert shoot(user, server, link, Look()).file == tmp_path / "link-2.png"
    assert notes.read_text() == "my notes"
    assert link.is_symlink()


def test_a_file_that_appears_during_the_picture_stays(user, server, tmp_path):
    out = tmp_path / "page.png"

    def meanwhile(*_args: object) -> Taken:
        out.write_text("made meanwhile")
        return picture()

    assert shoot(user, server, out, Look(), meanwhile).file == tmp_path / "page-2.png"
    assert out.read_text() == "made meanwhile"


def test_a_picture_that_cannot_be_written_whole_leaves_nothing(user, server, tmp_path, monkeypatch):
    def full(_descriptor: int, _data: bytes) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("heinzel.modules.shot._service.os.write", full)
    with pytest.raises(HeinzelError, match="No space left on device"):
        shoot(user, server, tmp_path / "a.png", Look())
    assert not list(tmp_path.glob("*.png"))


def test_a_name_that_is_none_is_refused_before_anything_is_opened(user, server, tmp_path):
    for out, why in [(tmp_path / "a.txt", "ends in .png"), (tmp_path / "no/a.png", "folder")]:
        with pytest.raises(HeinzelError, match=why):
            shoot(user, server, out, Look())
    assert server.asked == []


def test_a_caller_who_may_not_opens_no_session(server, tmp_path):
    user = CurrentUser(tmp_path / "state")
    with user.local("daemon"), pytest.raises(HeinzelError) as said:
        shoot(user, server, tmp_path / "a.png", Look())
    assert str(said.value) == NOT_YOU
    assert server.asked == []
    assert not list(tmp_path.glob("*.png"))
