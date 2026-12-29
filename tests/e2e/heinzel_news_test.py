"""Whatever changes a Heinzel is told once and seen everywhere: a real hz, eight windows and a phone (ADR 0255)."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from heinzel import Notifications
from heinzel.testing import scaled
from tests.e2e._person import known_person
from tests.e2e.chat_profile_color_test import served
from tests.e2e.template_scheduled_test import MountedNotices
from tests.integration.chat_test import AUTH, web_client

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
GREEN = {"age": "old", "beard": "long", "hat": "green", "shirt": "rose", "build": "round", "accessories": []}


@pytest.mark.skipif(sys.platform == "darwin" and "CI" in os.environ, reason="runs in the Linux browser lanes")
@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_every_window_and_the_phone_show_a_change_at_once(make_kernel, tmp_path, monkeypatch, engine):
    known_person(monkeypatch)
    kernel = make_kernel(builtins=True)
    kernel.bind(Notifications, MountedNotices())
    made = web_client(kernel, tmp_path).post(
        "/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new", "name": "Helmi", "appearance": GREEN}
    )
    run = [sys.executable, str(ROOT / "scripts/web_build.py"), "exec"]
    subprocess.run(
        [*run, "playwright-core", "install", engine], cwd=ROOT, capture_output=True, check=True, timeout=scaled(600)
    )
    with served(kernel, monkeypatch) as url:
        walk = subprocess.run(
            [*run, "node", "e2e/heinzel-news.mjs", url, made.json()["session_id"], engine],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=scaled(600),
            check=False,
        )
    token = parse_qs(urlsplit(url).fragment)["token"][0]
    assert walk.returncode == 0, (walk.stderr + "\n" + walk.stdout).replace(token, "<redacted-session>")
    took = json.loads(walk.stdout.strip().splitlines()[-1])
    assert {"elsewhere", "press", "quick", "reader closed", "silent", "away", "reload"} <= took.keys()
