"""Compile and run the signed app's Chrome import (bead ei58y) on a synthetic Chrome folder with a made-up password.

The Swift code decrypts what Python's fixture encrypted the way Chrome does, writes it, and answers Core names only;
Core's own check (`app_import`) takes that answer. No real Chrome profile and no real Keychain item is read.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.modules.ui.browser.cookie._app_import import app_import
from heinzel.testing import process_hang, scaled
from tests._fake_chrome import EXPIRES, NOW, PASSWORD, make_chrome

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The probe is compiled with the macOS Swift toolchain"),
    pytest.mark.timeout(120),
]


def test_the_app_decrypts_chrome_cookies_and_answers_core_names_only(tmp_path: Path) -> None:
    probe = tmp_path / "chrome-cookie-import"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-parse-as-library",
            "-swift-version",
            "6",
            str(ROOT / "apple/App/ChromeCookieImport.swift"),
            str(ROOT / "apple/tests/ChromeCookieImportTests.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(90),
    )
    chrome = make_chrome(tmp_path)
    done = subprocess.run(
        [str(probe), str(chrome), PASSWORD.decode(), str(NOW)],
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    )
    result = json.loads(done.stdout)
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
