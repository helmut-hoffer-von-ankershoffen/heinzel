"""Mounted Settings > Browser > Sign-ins from Chrome (ADR 0173): the person's import as they use it, in Chromium.

The web head serves a test kernel on its own free port. Chrome is a synthetic folder, the Keychain a made-up password
and the desktop the app's own bridge client and cookie code with an in-memory store (web/e2e/chrome-cookies.mjs).
Afterwards no cookie value is in the page, an API answer, a log or the ledger.
"""

import functools
import json
import os
import secrets
import sys
from pathlib import Path

import pytest

from heinzel import Config
from heinzel.heads import web
from heinzel.modules.ui.browser.cookie._service import AGENTS_ACT, CookieImport
from tests._fake_chrome import EXPIRES, PASSWORD, SECRETS, fixture_cipher, make_chrome
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e.connector_bindings_test import isolated
from tests.e2e.docs_test import GuardedCommand

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.timeout(600)
def test_the_person_imports_ticked_chrome_sites_and_removes_one_in_settings(make_kernel, tmp_path, monkeypatch):
    settings = isolated(tmp_path, monkeypatch)
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(tmp_path / "home"))
    chrome = make_chrome(tmp_path)
    kernel.bind(
        CookieImport,
        CookieImport(
            kernel, chrome=chrome, system="darwin", password=lambda: bytearray(PASSWORD), cipher=fixture_cipher
        ),
    )
    token = secrets.token_urlsafe(32)
    monkeypatch.setenv(web.BROWSER_BRIDGE, token)  # read and removed by the web head at start, as the desktop sets it
    monkeypatch.setattr(web, "serve", functools.partial(web.serve, restartable=False))
    with MountedServer(kernel, monkeypatch) as server:
        command = [
            sys.executable,
            str(ROOT / "scripts/web_build.py"),
            "exec",
            "node",
            "e2e/chrome-cookies.mjs",
            server.url,
            os.environ.get("HZ_E2E_SHOTS", str(tmp_path / "shots")),
        ]
        guarded = GuardedCommand(
            command, cwd=ROOT, env=os.environ | {"BRIDGE_TOKEN": token, "SECRETS": ",".join(SECRETS)}
        )
        try:
            returncode = require_browser(wait_browser(guarded, 420))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(
            returncode, (stderr + "\n" + stdout).replace(server.token, "<session>").replace(token, "<bridge>")
        )
    result = json.loads(stdout.strip().splitlines()[-1])
    assert result["tickedAtStart"] == 0
    assert len(result["sites"]) == 4
    assert result["leaked"] == []
    assert result["afterRemove"] == ["cart"]
    # Each step was decided in the desktop's own native dialog: one for the import, one for the removal.
    assert [dialog["buttons"] for dialog in result["dialogs"]] == [["Cancel", "Import"], ["Cancel", "Remove"]]
    assert AGENTS_ACT in result["dialogs"][0]["detail"]
    stored = {cookie["name"]: cookie for cookie in result["stored"]}
    assert set(stored) == {"sid", "pref", "__Host-token", "cart"}
    assert all(cookie["value"] for cookie in stored.values())  # each arrived with its own decrypted value
    assert stored["pref"]["domain"] == ".example.org"
    assert "domain" not in stored["__Host-token"]
    assert "expirationDate" not in stored["cart"]
    assert stored["sid"]["expirationDate"] == pytest.approx(EXPIRES)
    written = "\n".join(
        path.read_text(errors="replace")
        for folder in (settings.log_dir, settings.state_dir)
        for path in folder.rglob("*")
        if path.is_file() and path.suffix != ".sqlite"
    )
    assert not [secret for secret in SECRETS if secret in written]
    assert PASSWORD.decode() not in written
    assert sorted(json.loads((settings.state_dir / "ui/browser-cookies.json").read_text())["sites"]) == [
        "example.co.uk"
    ]
