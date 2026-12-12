"""A restart of `hz ui` replaces the server although a request is still running.

The event loop waits up to five minutes for the work in its default executor (streamed operations, terminals) before
it closes. Until then the old server stayed, and every new request waited in the socket's backlog (the header's refresh
button spinning).
"""

import contextlib
import os
import subprocess
import sys
import threading
from urllib.parse import urlsplit

import httpx
import pytest

from heinzel.heads.web import _shutdown

pytestmark = [
    pytest.mark.real_system,
    pytest.mark.integration,
    pytest.mark.skipif(os.name != "posix", reason="the restart hands its socket to the new process"),
]

REPLACED_WITHIN = 30.0
UI_SCRIPT = """
import asyncio, functools, os, sys, time
from pathlib import Path
from heinzel.heads import web
from heinzel.heads.cli import main
from heinzel.heads.web import _shutdown
_shutdown.RESTART_SECONDS = 1
real = web.build
async def busy():
    await asyncio.to_thread(time.sleep, 120)  # as streamed operations and terminals run their work
def build(*args, **kwargs):
    app = real(*args, **kwargs)
    app.add_api_route("/busy", busy)
    app.router.routes.insert(0, app.router.routes.pop())
    return app
web.build = build
static = sys.argv[1]
def again(executable, command, env):  # a restart runs this script again, with the made-up app
    os.execve(executable, [executable, __file__, static], env)
web.serve = functools.partial(web.serve, static=Path(static), execute=again)
sys.argv = ["hz", "ui", "serve", "--no-browser", "--port", "0"]
main()
"""
"""`hz ui` with one endpoint that hangs, and a short restart deadline."""


def test_the_restart_deadline_is_short_enough_for_a_person():
    assert _shutdown.RESTART_SECONDS <= 30


def test_a_hung_request_cannot_keep_the_old_server_after_a_restart(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    monkeypatch.setenv("HZ_UPDATE_CHECK", "false")
    script = tmp_path / "ui.py"
    script.write_text(UI_SCRIPT, encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, str(script), str(tmp_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        assert process.stdout
        url = urlsplit(process.stdout.readline().strip())
        assert url.port, process.stderr.read() if process.stderr else ""
        base = f"http://127.0.0.1:{url.port}"
        headers = {"Authorization": f"Bearer {url.fragment.removeprefix('token=')}"}

        def hang() -> None:
            with contextlib.suppress(httpx.HTTPError):  # the replaced process drops it
                httpx.get(f"{base}/busy", timeout=60)

        threading.Thread(target=hang, daemon=True).start()
        before = httpx.get(f"{base}/api/lifecycle", headers=headers, timeout=10).json()["instance"]
        assert httpx.post(f"{base}/api/restart", headers=headers, timeout=10).status_code == 202
        assert process.stdout.readline().strip()  # the successor announces itself
        after = httpx.get(f"{base}/api/lifecycle", headers=headers, timeout=REPLACED_WITHIN).json()["instance"]
        assert after != before
        assert process.poll() is None  # replaced in place: the same process id
    finally:
        process.kill()
        process.communicate()
