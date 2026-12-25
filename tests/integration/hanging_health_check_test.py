"""A plugin whose health check hangs for ever, in a real hz: commands end, and the web server answers and stops."""

import json
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx
import pytest

from heinzel.heads.web._shutdown import OVERDUE, STOP_SECONDS
from heinzel.testing import process_hang, scaled
from tests._installed_plugins import Site

pytestmark = [
    pytest.mark.real_system,
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform == "win32", reason="SIGINT as Ctrl-C sends it"),
]

ITSELF = "threading.Event().wait()"
IN_A_POOL = "ThreadPoolExecutor(1).submit(threading.Event().wait).result()"
"""Python waits at its end for the threads of every pool, also for one that a daemon thread made."""
CHECK = """
import threading
from concurrent.futures import ThreadPoolExecutor
from heinzel import Check

@module.health
def look() -> list[Check]:
    with (Path({marks!r}) / "started").open("a") as started:
        started.write("x")
    {hangs}
    return []
"""
HZ = """
import sys
from pathlib import Path
from heinzel.services.core import _health_runs
_health_runs.LIMIT = 1.0
from heinzel.heads import web
from heinzel.heads.cli import main
import functools
web.serve = functools.partial(web.serve, static=Path(sys.argv.pop(1)))
sys.argv[0] = "hz"
main()
"""
"""`hz` itself, with a short limit and a made-up build of the app."""
ASKED = 60
"""More looks than the web server has worker threads (40)."""


@pytest.fixture
def site(tmp_path):
    made = Site(tmp_path)
    made.static = tmp_path / "static"
    made.static.mkdir()
    (made.static / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    made.started = made.marks / "started"
    return made


def install(site, hangs):
    site.install("stuck", jobs=CHECK.format(marks=str(site.marks), hangs=hangs))


@pytest.mark.parametrize("hangs", [ITSELF, IN_A_POOL], ids=["itself", "in a pool"])
def test_doctor_names_the_check_and_the_command_ends(site, hangs):
    install(site, hangs)
    ran = site.python(
        "-c", HZ, str(site.static), "system", "doctor", "--json", HZ_SYSTEM_CREDENTIAL__BACKEND="environment"
    )
    report = json.loads(ran.stdout)
    [check] = report["checks"]["stuck"]
    assert check["status"] == "degraded"
    assert check["detail"].startswith("The health check of stuck has not answered since ")
    assert check["fix"].endswith("remove the plugin heinzel-stuck")
    assert len(report["checks"]) > 10  # all others answered
    assert ran.returncode == (1 if report["status"] == "down" else 0), ran.stderr
    assert site.started.read_text() == "x"


@pytest.fixture
def server(site):
    install(site, ITSELF)
    process = subprocess.Popen(
        [sys.executable, "-c", HZ, str(site.static), "ui", "serve", "--no-browser", "--port", "0"],
        env={**site.environment, "HZ_SYSTEM_CREDENTIAL__BACKEND": "environment"},
        cwd=site.home,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout
        url = urlsplit(process.stdout.readline().strip())
        assert url.port, process.stderr.read() if process.stderr else ""
        token = url.fragment.removeprefix("token=")
        with httpx.Client(
            base_url=f"http://127.0.0.1:{url.port}/api",
            headers={"Authorization": f"Bearer {token}"},
            timeout=process_hang(),
            limits=httpx.Limits(max_connections=ASKED),
        ) as client:
            yield process, client
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=process_hang())


@pytest.mark.timeout(120)
def test_the_web_server_answers_however_often_a_page_looks_and_stops_at_once(server, site):
    process, client = server
    with ThreadPoolExecutor(ASKED) as pool:
        answers = list(pool.map(lambda _: client.get("/system/doctor"), range(ASKED)))
        answers += list(pool.map(lambda _: client.get("/system/connector/list"), range(ASKED)))
    for answer in answers[:ASKED]:
        [check] = answer.json()["checks"]["stuck"]
        assert "has not answered since" in check["detail"]
    assert {answer.status_code for answer in answers} <= {200, 503}
    assert client.get("/system/info").status_code == 200
    assert site.started.read_text() == "x"  # one start, so one thread
    process.send_signal(signal.SIGINT)
    _, err = process.communicate(timeout=STOP_SECONDS + scaled(10))
    assert process.returncode == 0
    assert OVERDUE not in err  # no deadline had to end it
