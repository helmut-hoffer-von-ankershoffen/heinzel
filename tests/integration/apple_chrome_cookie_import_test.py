"""Compile and run the signed app's Chrome import (bead ei58y) on a synthetic Chrome folder with a made-up password.

The Swift code decrypts what Python's fixture encrypted the way Chrome does, writes it, and answers Core names only;
Core's own check (`app_import`) takes that answer. No real Chrome profile and no real Keychain item is read.

The probe also runs the app's refusals (the grant bound to purpose, profile and sites and used once; the bridge taker
with a fake dialog, Keychain and browser) and compares its site rules with Core's on the whole Public Suffix List.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.modules.ui.browser.cookie import _sites
from heinzel.modules.ui.browser.cookie._app_import import app_import
from heinzel.testing import process_hang, scaled
from tests._fake_chrome import EXPIRES, FUTURE, NOW, PASSWORD, make_chrome

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(120),
]


SOURCES = ("ChromeCookieImport.swift", "ChromeCookieSites.swift", "ChromeCookieTaker.swift")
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
