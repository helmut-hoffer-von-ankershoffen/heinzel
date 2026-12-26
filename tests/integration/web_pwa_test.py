"""The installable app (ADR 0046): manifest, service worker and icons served with the right types, headers and CSP."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from heinzel.heads import web
from heinzel.kernel import DEFAULT_THEME
from heinzel.modules.system.client._devices import Devices

pytestmark = pytest.mark.integration

BASE = "http://127.0.0.1:8000"
PUBLIC = Path(__file__).resolve().parents[2] / "web" / "public"


@pytest.fixture
def client(make_kernel, tmp_path):
    static = tmp_path / "static"
    (static / "icons").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    (static / "sw.js").write_text((PUBLIC / "sw.js").read_text(encoding="utf-8"), encoding="utf-8")
    (static / "manifest.webmanifest").write_text(
        (PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (static / "icons" / "icon-192.png").write_bytes((PUBLIC / "icons" / "icon-192.png").read_bytes())
    for shell in ("offline.html", "again.html", "boot-retry.js"):
        (static / shell).write_bytes((PUBLIC / shell).read_bytes())
    app = web.build(make_kernel(builtins=True), port=8000, token="t", static=static, devices=Devices(tmp_path / "d"))
    return TestClient(app, base_url=BASE)


def test_the_manifest_and_the_worker_are_served_fresh_under_the_csp(client):
    manifest = client.get("/manifest.webmanifest")
    assert manifest.headers["content-type"].startswith("application/manifest+json")
    assert manifest.headers["cache-control"] == "no-cache"
    worker = client.get("/sw.js")
    assert worker.headers["content-type"].startswith(("text/javascript", "application/javascript"))
    assert worker.headers["cache-control"] == "no-cache"
    csp = worker.headers["content-security-policy"]
    assert "worker-src 'self'" in csp
    assert "manifest-src 'self'" in csp
    # The shell the worker keeps: never an HTTP-cached copy of an older build when a new worker installs.
    for shell in ("/offline.html", "/again.html", "/boot-retry.js"):
        assert client.get(shell).headers["cache-control"] == "no-cache", shell
    assert client.get("/icons/icon-192.png").headers["content-type"] == "image/png"
    revisioned_icon = manifest.json()["icons"][0]["src"]
    assert urlsplit(revisioned_icon).query.startswith("v=")
    assert client.get(revisioned_icon).headers["content-type"] == "image/png"


def test_a_page_opens_for_the_browser_and_is_asked_for_again_by_anything_else(client):
    browser = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    for headers in ({}, browser, browser | {"Sec-Fetch-Site": "none"}, {"Sec-Fetch-Mode": "cors"}):
        assert "id=root" in client.get("/heinzel", headers=headers).text, headers
    for mode in ("same-origin", " Same-Origin "):
        again = client.get("/heinzel", headers=browser | {"Sec-Fetch-Mode": mode})
        assert again.text == (PUBLIC / "again.html").read_text(encoding="utf-8")
        assert again.headers["cache-control"] == "no-store"
        assert "id=root" not in again.text
    assert client.get("/sw.js", headers={"Sec-Fetch-Mode": "same-origin"}).status_code == 200
    assert client.get("/", headers=browser | {"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_without_that_page_such_a_request_is_refused(make_kernel, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    app = web.build(make_kernel(builtins=True), port=8000, token="t", static=tmp_path, devices=Devices(tmp_path / "d"))
    answer = TestClient(app, base_url=BASE).get("/", headers={"Sec-Fetch-Mode": "same-origin"})
    assert (answer.status_code, "id=root" in answer.text) == (403, False)


def test_the_manifest_makes_an_installable_standalone_app():
    manifest = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert (manifest["name"], manifest["short_name"], manifest["display"]) == ("Heinzelmännchen", "hz", "standalone")
    assert manifest["start_url"] == "/"
    assert manifest["theme_color"] == manifest["background_color"] == DEFAULT_THEME.light.background
    sizes = {(icon["sizes"], icon["purpose"]) for icon in manifest["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    for icon in manifest["icons"]:
        assert (PUBLIC / urlsplit(icon["src"]).path.lstrip("/")).is_file()
    assert (PUBLIC / "icons" / "apple-touch-icon.png").is_file()
    assert (PUBLIC / "favicon.ico").is_file()


def test_the_os_launch_is_paper_and_the_page_splash_follows_the_theme():
    # The installed app opens on the default light background; the page splash follows the chosen mode.
    manifest = json.loads((PUBLIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["background_color"] == manifest["theme_color"] == DEFAULT_THEME.light.background
    page = (PUBLIC.parent / "index.html").read_text(encoding="utf-8")
    metas = dict(
        re.findall(r'<meta name="theme-color" content="(#[0-9a-f]+)" media="\(prefers-color-scheme: (\w+)\)"', page)
    )
    assert metas == {DEFAULT_THEME.light.background: "light", DEFAULT_THEME.dark.background: "dark"}
    light, dark = re.findall(r"--splash-background: (#[0-9a-f]+);", page)
    assert (light, dark) == (DEFAULT_THEME.light.background, DEFAULT_THEME.dark.background)
    for mode in (DEFAULT_THEME.light, DEFAULT_THEME.dark):
        assert f"--splash-primary: {mode.primary};" in page
        assert f"--splash-muted-foreground: {mode.muted_foreground};" in page


def test_the_worker_never_caches_api_data_or_leaves_this_origin():
    source = (PUBLIC / "sw.js").read_text(encoding="utf-8")
    assert 'url.pathname.startsWith("/api/")' in source
    assert "url.origin !== self.location.origin" in source
    assert "http" not in source.replace("https://", "").replace("http://", "")  # no other host named
