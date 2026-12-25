"""Compile and run the signed app's Chrome import (bead ei58y) on a synthetic Chrome folder with a made-up password.

The Swift code decrypts what Python's fixture encrypted the way Chrome does, writes it, and answers Core names only;
Core's own check (`app_import`) takes that answer. No real Chrome profile and no real Keychain item is read.

The probe also runs the app's refusals (the grant bound to purpose, profile and sites and used once; no list without the
live grant of a press; the bridge taker with a fake dialog, Keychain and browser) and compares its site rules with
Core's on the whole Public Suffix List. Chrome's database is read into memory: a sandbox ends the probe at any write.
"""

import contextlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, WebSocket

from heinzel.heads.web import _browser_bridge
from heinzel.kernel import HeinzelError
from heinzel.kernel._browser import BrowserBridge, BrowserCommand
from heinzel.modules.ui.browser.cookie import _sites
from heinzel.modules.ui.browser.cookie._app_import import app_import
from heinzel.modules.ui.browser.cookie._app_list import WHY_NOT, NoChromeError, app_profiles, app_sites
from heinzel.testing import process_hang, scaled
from tests._fake_chrome import EXPIRES, FUTURE, NOW, PASSWORD, ROWS, SECRETS, make_chrome

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(120),
]


SOURCES = tuple(f"ChromeCookie{name}.swift" for name in ("Database", "Import", "List", "Sites", "Taker"))
LIST = ROOT / "src/heinzel/modules/ui/browser/cookie" / _sites.LIST


@pytest.fixture(scope="module")
def probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    built = tmp_path_factory.mktemp("probe") / "chrome-cookie-import"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            "-warnings-as-errors",
            *(str(ROOT / "apple/App" / name) for name in SOURCES),
            str(ROOT / "apple/tests/ChromeCookieImportTests.swift"),
            "-o",
            str(built),
        ],
        check=True,
        timeout=scaled(120),
    )
    return built


def _run(probe: Path, *arguments: str, text: str | None = None) -> str:
    done = subprocess.run(
        [str(probe), *arguments], check=True, capture_output=True, text=True, input=text, timeout=process_hang()
    )
    return done.stdout


def _import(probe: Path, chrome: Path, sites: list[str]) -> dict:
    return json.loads(_run(probe, "import", str(chrome), PASSWORD.decode(), str(NOW), str(LIST), json.dumps(sites)))


def test_the_app_decrypts_chrome_cookies_and_answers_core_names_only(probe: Path, tmp_path: Path) -> None:
    result = _import(probe, make_chrome(tmp_path), ["example.org", "example.co.uk"])
    written = {cookie["name"]: cookie for cookies in result["written"].values() for cookie in cookies}
    assert {name: cookie["value"] for name, cookie in written.items()} == {
        "sid": "secret-mail-session-1",
        "pref": "secret-pref-2",
        "__Host-token": "secret-host-token-3",
        "cart": "secret-cart-5",
    }
    assert written["sid"] == {
        "url": "https://mail.example.org/",
        "name": "sid",
        "value": "secret-mail-session-1",
        "path": "/",
        "secure": True,
        "httpOnly": True,
        "sameSite": "lax",
        "expirationDate": pytest.approx(EXPIRES),
    }
    assert written["pref"]["domain"] == ".example.org"
    assert "domain" not in written["__Host-token"]
    assert "expirationDate" not in written["cart"]

    answer = result["answer"]
    assert "value" not in json.dumps(answer)
    imported, entries = app_import(lambda _action, _arguments: answer, "Default", ["example.org", "example.co.uk"], "g")
    assert {item.site: (item.imported, item.skipped) for item in imported.sites} == {
        "example.org": (2, 2),  # pref refused by the browser, the expired one never read
        "example.co.uk": (1, 0),
    }
    assert {entry.name for items in entries.values() for entry in items} == {"sid", "__Host-token", "cart"}


def _list(probe: Path, chrome: Path, profile: str = "Default") -> dict:
    return json.loads(_run(probe, "list", str(chrome), str(NOW), str(LIST), profile))


def test_the_app_lists_what_core_takes_and_no_cookie(probe: Path, tmp_path: Path) -> None:
    more = [
        ("a_b.example", "own", "secret-own-10", "/", FUTURE, 1, 1, 1, False),  # no site name: hz could not take it
        (".co.uk", "suffix", "secret-suffix-11", "/", FUTURE, 1, 1, 1, False),
        ("10.0.0.1", "box", "secret-box-12", "/", FUTURE, 1, 1, 1, False),
    ]
    chrome = make_chrome(tmp_path, rows=[*ROWS, *more])
    state = json.loads((chrome / "Local State").read_text())
    named = {"Profile 1": "  Two\nlines\x9b2J\u202e\u2066  ", "Default": "", "Profile 9": "x" * 200}
    state["profile"]["info_cache"] = {folder: {"name": name} for folder, name in named.items()}
    (chrome / "Local State").write_text(json.dumps(state))
    answer = _list(probe, chrome)
    assert app_profiles(lambda *_: answer["profiles"]) == [
        ("Default", "Default"), ("Profile 1", "Twolines2J"), ("Profile 9", "x" * 80),
    ]  # fmt: skip
    counts, skipped = app_sites(lambda *_: answer["sites"], "Default")
    assert counts == {"example.org": 3, "example.co.uk": 1, "google.com": 1, "mybank.de": 1, "10.0.0.1": 1}
    assert skipped == 4  # expired, partitioned, one whose site has no name, one for a whole public suffix
    said = json.dumps(answer)
    assert not [secret for secret in SECRETS if secret in said]
    assert not [
        text for _host, name, value, path, *_ in [*ROWS, *more] for text in (f'"{name}"', value) if text in said
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="nothing is closed to root")
@pytest.mark.parametrize(
    ("closed", "profiles"),
    [
        ("", False),
        ("Local State", False),
        ("Default", True),
        ("Default/Network", True),
        ("Default/Network/Cookies", True),
    ],
)
def test_a_refusal_is_told_as_one_and_never_as_a_missing_chrome(
    probe: Path, tmp_path: Path, closed: str, profiles: bool
) -> None:
    chrome = make_chrome(tmp_path)
    place = chrome / closed
    mode = place.stat().st_mode
    place.chmod(0)
    try:
        answer = _list(probe, chrome)
    finally:
        place.chmod(mode)
    assert answer["sites"] == {"state": "blocked"}
    assert answer["profiles"]["state"] == ("listed" if profiles else "blocked")
    with pytest.raises(HeinzelError) as refused:
        app_sites(lambda *_: answer["sites"], "Default")
    assert str(refused.value) == WHY_NOT["blocked"]


def test_what_is_not_there_or_not_chromes_is_told_as_that(probe: Path, tmp_path: Path) -> None:
    nothing = _list(probe, tmp_path / "nothing")
    assert nothing == {"profiles": {"state": "missing"}, "sites": {"state": "missing"}}
    with pytest.raises(NoChromeError):
        app_profiles(lambda *_: nothing["profiles"])
    chrome = make_chrome(tmp_path)
    assert _list(probe, chrome, "Profile 1")["sites"] == {"state": "listed", "sites": [], "skipped": 0}  # never used
    assert _list(probe, chrome, "Profile 9")["sites"] == {"state": "missing"}  # a folder Chrome does not list
    (chrome / "Default/Network/Cookies").write_bytes(b"no database")
    assert _list(probe, chrome)["sites"] == {"state": "unreadable"}
    (chrome / "Local State").write_text("[")
    assert _list(probe, chrome)["profiles"] == {"state": "unreadable"}


def test_the_app_writes_only_what_core_can_name_and_nothing_of_another_owner(probe: Path, tmp_path: Path) -> None:
    # `s3.amazonaws.com` is a public suffix of its own (the list's private section): a host below it is another
    # owner's site, not a part of `amazonaws.com`. A host with `_` and a path over Core's limit have no ledger form.
    rows = [
        ("console.amazonaws.com", "own", "secret-own-1", "/", FUTURE, 1, 1, 1, False),
        ("bucket.s3.amazonaws.com", "foreign", "secret-foreign-2", "/", FUTURE, 1, 1, 1, False),
        (".s3.amazonaws.com", "suffix", "secret-suffix-3", "/", FUTURE, 1, 1, 1, False),
        ("example.org", "fine", "secret-fine-4", "/", FUTURE, 1, 1, 1, False),
        ("a_b.example.org", "underscore", "secret-underscore-5", "/", FUTURE, 1, 1, 1, False),
        ("example.org", "long", "secret-long-6", "/" + "p" * 1024, FUTURE, 1, 1, 1, False),
        ("example.org", "relative", "secret-relative-7", "no-slash", FUTURE, 1, 1, 1, False),
    ]
    sites = ["amazonaws.com", "example.org"]
    result = _import(probe, make_chrome(tmp_path, rows=rows), sites)
    assert {cookie["name"] for cookies in result["written"].values() for cookie in cookies} == {"own", "fine"}
    # Core takes the answer whole: every cookie in the browser has its undo record.
    imported, entries = app_import(lambda _action, _arguments: result["answer"], "Default", sites, "g")
    assert {item.site: (item.imported, item.skipped) for item in imported.sites} == {
        "amazonaws.com": (1, 0),
        "example.org": (1, 3),
    }
    assert {entry.name for items in entries.values() for entry in items} == {"own", "fine"}


def test_the_app_refuses_every_misuse_of_a_grant_and_of_the_bridge(probe: Path, tmp_path: Path) -> None:
    (tmp_path / "new").mkdir()
    (tmp_path / "old").mkdir()
    chrome = make_chrome(tmp_path / "new")
    old = make_chrome(tmp_path / "old", version=23)
    assert _run(probe, "checks", str(chrome), PASSWORD.decode(), str(NOW), str(LIST), str(old)).strip() == "ok"


def test_the_app_and_core_name_the_same_site_for_every_host(probe: Path) -> None:
    rules = _sites._rules()
    names = sorted(name for name in rules.exact | rules.wildcards | rules.exceptions if name.isascii())
    hosts = {form for name in names for form in (name, f"a.{name}", f"b.a.{name}", f".www.{name}")}
    hosts |= {
        "localhost", "10.0.0.1", "1.2.3.999", "01.2.3.4", "a_b.example.org", "EXAMPLE.org", "example.org.", "..x.org",
        "a..b.org", "", ".", "x", "bücher.de", "xn--bcher-kva.de", "www.ck", "a.www.ck", "b.c.ck", "-.com",
    }  # fmt: skip
    hosts = {host for host in hosts if "\n" not in host}
    answered = json.loads(_run(probe, "sites", str(LIST), text="\n".join(sorted(hosts)) + "\n"))
    expected = {host: _sites.site_of(host) for host in hosts}
    # The app compares hosts in ASCII only: a host Core would name but its ledger could not hold is no site there.
    expected = {host: site if host.isascii() else None for host, site in expected.items()}
    assert len(answered) == len(hosts) > 20_000
    assert {host: site for host, site in answered.items() if expected[host] != site} == {}


def test_a_linked_folder_and_a_value_without_its_host_are_no_cookies_of_chrome(probe: Path, tmp_path: Path) -> None:
    chrome = make_chrome(tmp_path)
    with contextlib.closing(sqlite3.connect(chrome / "Default/Network/Cookies")) as database:
        database.execute("UPDATE cookies SET value = 'planted', encrypted_value = x'' WHERE name = 'sid'")
        database.commit()
    result = _import(probe, chrome, ["example.org"])
    assert "sid" not in {cookie["name"] for cookies in result["written"].values() for cookie in cookies}
    assert "planted" not in json.dumps(result)
    (chrome / "Default/Network").rename(tmp_path / "elsewhere")
    (chrome / "Default/Network").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(subprocess.CalledProcessError) as refused:
        _import(probe, chrome, ["example.org"])
    assert "noDatabase" in refused.value.stderr


# --- Chrome's database is read, and written nowhere ---


SEALED = (
    "/usr/bin/sandbox-exec",
    "-p",
    # The loader itself opens /dev/dtracehelper and /dev/null; whoever writes anywhere else is ended there and then.
    '(version 1)(allow default)(deny file-write* (with send-signal SIGKILL))(allow file-write* (subpath "/dev"))',
)


def _sealed(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*SEALED, *command], capture_output=True, text=True, timeout=process_hang(), check=False)


@pytest.mark.parametrize("logged", [False, True], ids=["at rest", "with a log"])
def test_neither_a_list_nor_an_import_writes_a_file_anywhere(probe: Path, tmp_path: Path, logged: bool) -> None:
    """A copy, however short and in whatever folder, would hand every program what macOS keeps from it."""
    control = tmp_path / "control"
    assert _sealed("/usr/bin/touch", str(control)).returncode != 0, "the sandbox lets a write through"
    assert not control.exists()
    chrome = make_chrome(tmp_path)
    with contextlib.closing(sqlite3.connect(chrome / "Default/Network/Cookies")) as running:
        if logged:
            running.execute("PRAGMA journal_mode=WAL")
            running.execute("UPDATE cookies SET path = '/' WHERE name = 'cart'")
            running.commit()
        listed = _sealed(str(probe), "list", str(chrome), str(NOW), str(LIST), "Default")
        assert (listed.returncode, listed.stderr) == (0, "")
        assert len(json.loads(listed.stdout)["sites"]["sites"]) == 4
        brought = _sealed(
            str(probe), "import", str(chrome), PASSWORD.decode(), str(NOW), str(LIST), json.dumps(["example.org"])
        )
    assert (brought.returncode, brought.stderr) == (0, "")
    assert {cookie["name"] for cookie in json.loads(brought.stdout)["written"]["example.org"]} >= {"sid", "pref"}


ADD = (
    "INSERT INTO cookies (host_key, name, value, encrypted_value, path, expires_utc, has_expires, is_persistent, "
    "top_frame_site_key) VALUES (?, ?, '', x'00', '/', ?, 1, 1, '')"
)


def _sites_of(probe: Path, chrome: Path) -> dict[str, int]:
    return app_sites(lambda *_: _list(probe, chrome)["sites"], "Default")[0]


def test_a_chrome_in_the_middle_of_a_write_is_told_as_busy_and_listed_a_moment_later(
    probe: Path, tmp_path: Path
) -> None:
    chrome = make_chrome(tmp_path)
    before = _sites_of(probe, chrome)
    writer = sqlite3.connect(chrome / "Default/Network/Cookies", isolation_level=None)
    with contextlib.closing(writer):
        writer.execute("PRAGMA cache_size=1")  # so the unfinished pages are in the file already
        writer.execute("BEGIN")
        writer.executemany(ADD, [(f"s{number}.example", "n" * 200, FUTURE) for number in range(4000)])
        assert _list(probe, chrome)["sites"] == {"state": "unreadable"}
        writer.execute("ROLLBACK")
        assert _sites_of(probe, chrome) == before
        writer.execute("BEGIN")
        writer.executemany(ADD, [(f"s{number}.example", "n" * 200, FUTURE) for number in range(4000)])
        writer.execute("COMMIT")
        assert len(_sites_of(probe, chrome)) == len(before) + 4000


def test_sign_ins_that_are_only_in_the_log_so_far_are_listed(probe: Path, tmp_path: Path) -> None:
    chrome = make_chrome(tmp_path)
    before = _sites_of(probe, chrome)
    file = chrome / "Default/Network/Cookies"
    running, reader = (sqlite3.connect(file, isolation_level=None) for _ in range(2))
    with contextlib.closing(reader), contextlib.closing(running):
        running.execute("PRAGMA journal_mode=WAL")
        running.execute(ADD, ("new.example", "n", FUTURE))
        running.execute("DELETE FROM cookies WHERE name = 'session'")
        assert b"new.example" not in file.read_bytes(), "the row is in the log alone"
        now = {**before, "new.example": 1}
        del now["mybank.de"]
        assert _sites_of(probe, chrome) == now
        running.execute("PRAGMA cache_size=1")
        running.execute("BEGIN")  # what is in the log and not committed is not there yet
        running.executemany(ADD, [(f"s{number}.example", "n" * 200, FUTURE) for number in range(400)])
        assert _sites_of(probe, chrome) == now
        running.execute("ROLLBACK")
    assert _sites_of(probe, chrome) == now, "Chrome is closed, and its file still says that it had a log"


@pytest.mark.parametrize("beside", ["Cookies-wal", "Cookies-journal", "Cookies"])
def test_a_link_in_place_of_one_of_chromes_files_is_not_followed(probe: Path, tmp_path: Path, beside: str) -> None:
    chrome = make_chrome(tmp_path)
    place = chrome / "Default/Network" / beside
    if place.exists():
        place.rename(tmp_path / "elsewhere")
    else:
        (tmp_path / "elsewhere").write_bytes(b"x" * 100)
    place.symlink_to(tmp_path / "elsewhere")
    answer = _list(probe, chrome)["sites"]
    nothing = {"state": "listed", "sites": [], "skipped": 0}
    assert answer == (nothing if beside == "Cookies" else {"state": "unreadable"})


def test_at_launch_only_the_copies_an_older_app_left_are_removed(probe: Path, tmp_path: Path) -> None:
    temporary, other = tmp_path / "temporary", tmp_path / "other"
    left = "chrome-cookies-0E984725-C51C-4BF4-9960-E1C80E27ABA0"
    kept = [
        "chrome-cookies-",
        "chrome-cookies-mine",
        "chrome-cookies-3e984725-c51c-4bf4-9960-e1c80e27aba0",
        "chrome-cookies-0E984725-C51C-4BF4-9960-E1C80E27ABA0-2",
        "my-chrome-cookies-0E984725-C51C-4BF4-9960-E1C80E27ABA0",
        "hz-chrome-abc",
    ]
    for name in (left, *kept):
        (temporary / name).mkdir(parents=True)
        (temporary / name / "Cookies").write_text("made up")
    other.mkdir()
    (other / "Cookies").write_text("made up")
    (temporary / left / "link").symlink_to(other)
    linked, file = (f"chrome-cookies-{digit * 8}-C51C-4BF4-9960-E1C80E27ABA0" for digit in "12")
    (temporary / linked).symlink_to(other)
    (temporary / file).write_text("made up")
    _run(probe, "clean", str(temporary))
    assert {place.name for place in temporary.iterdir()} == {*kept, linked, file}
    assert (other / "Cookies").read_text() == "made up"


@contextlib.contextmanager
def _listening(app: FastAPI, port: int = 0):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    _until(lambda: server.started)
    try:
        yield server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.should_exit = True
        thread.join(scaled(10))


@contextlib.contextmanager
def _app(probe: Path, port: int):
    """The app's end of the socket; its first line is the token of its attach."""
    app = subprocess.Popen(
        [str(probe), "socket", f"http://127.0.0.1:{port}", str(LIST)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    assert app.stdin is not None
    assert app.stdout is not None
    try:
        yield app, app.stdout.readline().strip()
    finally:
        app.stdin.close()
        app.wait(scaled(10))
        app.stdout.close()


def _until(true) -> None:
    end = time.monotonic() + scaled(10)
    while not true() and time.monotonic() < end:
        time.sleep(scaled(0.02))
    assert true()


def _went(app: subprocess.Popen) -> str:
    app.stdin.write("\n")
    app.stdin.flush()
    return app.stdout.readline().strip()


@pytest.mark.parametrize(
    "answer",
    [{"ready": True, "version": 1}, {"nonce": "n" * 43, "proof": "0" * 64}, {}, None],
    ids=["ready", "a made-up proof", "nothing in it", "silence"],
)
def test_whoever_listens_on_hzs_port_hears_nothing_of_the_apps_token(probe: Path, answer: dict | None) -> None:
    heard: list[dict] = []
    squatter = FastAPI()

    @squatter.websocket(_browser_bridge.PATH)
    async def take(websocket: WebSocket) -> None:
        await websocket.accept()
        with contextlib.suppress(Exception):
            heard.append(json.loads(await websocket.receive_text()))
            if answer is not None:
                await websocket.send_text(json.dumps(answer))
            heard.append(json.loads(await websocket.receive_text()))

    with _listening(squatter) as port, _app(probe, port) as (app, token):
        assert _went(app) == "refused"
        _until(lambda: len(heard) > 1)  # also one that says nothing holds the app only for a moment
    assert {frozenset(frame) for frame in heard} == {frozenset({"hello", "version", "nonce"})}
    assert token not in json.dumps(heard)
    assert len({frame["nonce"] for frame in heard}) == len(heard), "a value that was used once is worth nothing"


def _free_port() -> int:
    with contextlib.closing(socket.socket()) as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


def test_an_hz_that_was_away_for_long_finds_the_app_again(probe: Path) -> None:
    slots, cookies, real, port = _browser_bridge.BridgeSlots("s" * 43, None), BrowserBridge(), FastAPI(), _free_port()
    _browser_bridge.add_route(real, token=slots, port=port, bridge=lambda: None, cookies=lambda: cookies)
    with _app(probe, port) as (app, token):
        assert slots.register(f"cookies:{token}") is True
        assert _went(app) == "refused", "nobody answers, and the quick tries are over by now"
        with _listening(real, port):
            _until(lambda: cookies.available)


def test_the_app_and_hz_prove_to_each_other_that_they_know_the_token(probe: Path) -> None:
    slots, cookies, real, port = _browser_bridge.BridgeSlots("s" * 43, None), BrowserBridge(), FastAPI(), _free_port()
    _browser_bridge.add_route(real, token=slots, port=port, bridge=lambda: None, cookies=lambda: cookies)
    with _listening(real, port), _app(probe, port) as (app, token):
        assert slots.register(f"cookies:{token}") is True
        assert _went(app) == "open"
        command = BrowserCommand(actor="cookie-import", kind="person", action="cookies_probe", arguments={})
        assert cookies.request(command) == {"imports": True, "lists": False}  # this build is not the released one
        assert _went(app) == "left"
        _until(lambda: not cookies.available and not slots.cookies.connected)  # so the next attach finds the place free
