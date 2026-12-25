"""Mounted Settings > Browser > Sign-ins from Chrome (ADR 0173): the person's import as they use it, in Chromium.

The web head serves a test kernel on its own free port. The Mac app, which alone lists and imports, is a stand-in on
the real bridge that answers a made-up profile's sites and names (web/e2e/chrome-cookies.mjs). Afterwards no cookie
value is in the page, an API answer, a frame of the bridge, a log or the ledger.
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
from heinzel.kernel._browser import BrowserCommand
from heinzel.modules.ui.browser.cookie._app_list import NOT_SHOWN, WHY_NOT
from heinzel.modules.ui.browser.cookie._service import CookieImport
from tests._fake_chrome import SECRETS
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e.connector_bindings_test import isolated
from tests.e2e.docs_test import GuardedCommand
from tests.unit.modules.ui_browser_cookie_test import App

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
SITES = ["example.org", "example.co.uk"]


@pytest.mark.timeout(600)
def test_the_person_imports_ticked_chrome_sites_and_removes_one_in_settings(make_kernel, tmp_path, monkeypatch):
    settings = isolated(tmp_path, monkeypatch)
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(tmp_path / "home"))
    kernel.bind(CookieImport, CookieImport(kernel, system="darwin"))
    ledger = App().imports(SITES)["ledger"]
    sites = BrowserCommand(actor="cookie-import", kind="person", action="cookies_sites", arguments={})
    listed = json.dumps(App().listed(sites))
    named = {site: [entry for entry in ledger if entry["domain"].endswith(site)] for site in SITES}
    token = secrets.token_urlsafe(32)
    slots = []

    class Slots(web._browser_bridge.BridgeSlots):
        def __init__(self, *given, **how):
            super().__init__(*given, **how)
            slots.append(self)

    monkeypatch.setattr(web._browser_bridge, "BridgeSlots", Slots)
    monkeypatch.setattr(web, "serve", functools.partial(web.serve, restartable=False))
    with MountedServer(kernel, monkeypatch) as server:
        assert slots[0].register(f"cookies:{token}")  # as `hz ui attach` does for the Mac app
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
            command,
            cwd=ROOT,
            env=os.environ
            | {"BRIDGE_TOKEN": token, "SECRETS": ",".join(SECRETS), "LEDGER": json.dumps(named), "LISTED": listed},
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
    assert result["onLoad"] == ["cookies_probe"]  # a page that opens looks at nothing of Chrome's
    assert result["refused"] == NOT_SHOWN  # the person's Cancel
    assert result["blocked"] == WHY_NOT["blocked"]
    assert result["pressed"] == 2  # one Cancel, one Show: from there on its grant goes along, also to the import
    assert result["addressed"] == []
    assert result["tickedAtStart"] == 0
    assert len(result["sites"]) == 4
    assert result["leaked"] == []
    assert result["afterRemove"] == ["cart"]
    # Each step was decided in the app's own dialog: one for the import, one for the removal.
    assert [(asked["purpose"], [item["site"] for item in asked["sites"]]) for asked in result["asked"]] == [
        ("import", ["example.co.uk", "example.org"]),
        ("remove", ["example.org"]),
    ]
    assert result["stored"] == ["__Host-token", "cart", "pref", "sid"]
    written = "\n".join(
        path.read_text(errors="replace")
        for folder in (settings.log_dir, settings.state_dir)
        for path in folder.rglob("*")
        if path.is_file() and path.suffix != ".sqlite"
    )
    assert not [secret for secret in [*SECRETS, "s" * 43] if secret in written]
    assert sorted(json.loads((settings.state_dir / "ui/browser-cookies-app.json").read_text())["sites"]) == [
        "example.co.uk"
    ]
