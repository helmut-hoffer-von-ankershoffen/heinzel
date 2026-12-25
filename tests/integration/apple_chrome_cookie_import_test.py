"""Compile and run the signed app's Chrome import (bead ei58y) on a synthetic Chrome folder with a made-up password.

The Swift code decrypts what Python's fixture encrypted the way Chrome does, writes it, and answers Core names only;
Core's own check (`app_import`) takes that answer. No real Chrome profile and no real Keychain item is read.

The probe also runs the app's refusals (the grant bound to purpose, profile and sites and used once; the bridge taker
with a fake dialog, Keychain and browser) and compares its site rules with Core's on the whole Public Suffix List.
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
from heinzel.modules.ui.browser.cookie import _chrome, _sites
from heinzel.modules.ui.browser.cookie._app_import import app_import
from heinzel.modules.ui.browser.cookie._app_list import WHY_NOT, NoChromeError, app_profiles, app_sites
from heinzel.testing import process_hang, scaled
from tests._fake_chrome import EXPIRES, FUTURE, NOW, PASSWORD, ROWS, make_chrome

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(120),
]


SOURCES = ("ChromeCookieImport.swift", "ChromeCookieList.swift", "ChromeCookieSites.swift", "ChromeCookieTaker.swift")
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


def test_the_app_lists_what_core_takes_and_what_core_would_read_itself(probe: Path, tmp_path: Path) -> None:
    more = [
        ("a_b.example", "own", "secret-own-10", "/", FUTURE, 1, 1, 1, False),  # no site name: hz could not take it
        (".co.uk", "suffix", "secret-suffix-11", "/", FUTURE, 1, 1, 1, False),
        ("10.0.0.1", "box", "secret-box-12", "/", FUTURE, 1, 1, 1, False),
    ]
    chrome = make_chrome(tmp_path, rows=[*ROWS, *more])
    state = json.loads((chrome / "Local State").read_text())
    named = {"Profile 1": "  Two\nlines  ", "Default": "", "Profile 9": "x" * 200}
    state["profile"]["info_cache"] = {folder: {"name": name} for folder, name in named.items()}
    (chrome / "Local State").write_text(json.dumps(state))
    answer = _list(probe, chrome)
    assert app_profiles(lambda *_: answer["profiles"]) == [
        ("Default", "Default"), ("Profile 1", "Twolines"), ("Profile 9", "x" * 80),
    ]  # fmt: skip
    counts, skipped = app_sites(lambda *_: answer["sites"], "Default")
    assert counts == {"example.org": 3, "example.co.uk": 1, "google.com": 1, "mybank.de": 1, "10.0.0.1": 1}
    own, own_skipped = _chrome.sites(chrome / "Default", NOW)
    assert (counts, skipped) == ({site: count for site, count in own.items() if "_" not in site}, own_skipped + 1)
    said = json.dumps(answer)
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
    assert _list(probe, chrome, "Profile 1")["sites"] == {"state": "missing"}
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
    with pytest.raises(HeinzelError, match="no cookies to import"):
        _chrome.read(chrome / "Default")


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
