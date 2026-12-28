"""`hz ui` as a person runs it (ADR 0039): it opens the browser at the app, and the app shows the doctor's report.

Runs the real `hz ui` against made-up configuration in temporary directories, opens it in Chromium through Playwright
(web/e2e/ui.mjs), runs axe on every screen and fails on any console error, which is where a CSP violation shows.
Needs network the first time: Playwright downloads Chromium, and the app is built if it is missing or stale.
`HZ_SCREENSHOTS=dir` keeps the screenshots it takes.
"""

import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

import pytest

from heinzel.testing import scaled
from tests.e2e._mobile_server_output import MobileServerOutput, check_driver, redact, sanitize_timeout
from tests.e2e._reopen_server import receipt_tail

pytestmark = [pytest.mark.e2e, pytest.mark.real_system]

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("web_build", REPO / "scripts" / "web_build.py")
assert spec
assert spec.loader
web_build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web_build)

CONTRACT = """\
---
name: {name}
kind: responsibility
description: {description}
hz:
  schema: 1
  title: {title}
{body}---

### Goal

It is true.

### Requires

- `in0`: what it holds.

### Maintains

- `{output}`: it.

### Done when

- [ ] It is.
"""


def demo_workflows(directory: Path) -> None:
    """Two made-up contracts, one reading the other's output, so the graph has an edge between contracts."""
    directory.mkdir(parents=True)
    digest = textwrap.indent(
        "requires: [tracker:read]\n"
        "inputs:\n  in0: {read: tracker.issues_updated, args: {project: ACME}, window: 7d}\n"
        "outputs:\n  digest: {format: markdown}\n",
        "  ",
    )
    newsletter = textwrap.indent(
        'inputs:\n  in0: {read: "contract:me/weekly-digest#digest", stage: draft}\n'
        "outputs:\n  issue: {format: markdown}\n",
        "  ",
    )
    for name, title, description, body, output in (
        ("weekly-digest", "Weekly digest", "Keeps the team's week in one page.", digest, "digest"),
        ("newsletter", "Team newsletter", "Keeps stakeholders informed.", newsletter, "issue"),
    ):
        text = CONTRACT.format(name=name, title=title, description=description, body=body, output=output)
        (directory / f"{name}.prose.md").write_text(text, encoding="utf-8")


def verify_fixture_plugins(env: dict[str, str]) -> None:
    """Refuse real providers before a core browser test can import their code."""
    subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from importlib.metadata import entry_points; "
                "actual={(item.name,item.value) for item in entry_points(group='heinzel.modules')}; "
                "assert actual=={('sound-demo','heinzel_sound_demo')}, 'Browser tests require a core-only environment'"
            ),
        ],
        env={"HOME": env["HZ_CONFIG_HOME"], "PATH": os.defpath, "PYTHONPATH": env["PYTHONPATH"]},
        capture_output=True,
        check=True,
        timeout=scaled(30),
    )


def verify_stream_fixture(url: str) -> None:
    """Check the real isolated backend before the browser substitutes its sound-list fixture."""
    parsed = urlsplit(url)
    assert parsed.scheme == "http"
    assert parsed.hostname == "127.0.0.1"
    assert parsed.port is not None
    tokens = parse_qs(parsed.fragment).get("token", [])
    assert len(tokens) == 1
    assert tokens[0]
    origin = f"http://127.0.0.1:{parsed.port}"
    with urlopen(origin + "/", timeout=scaled(10)) as response:  # noqa: S310 - validated loopback origin
        directives = [part.split() for part in response.headers.get("Content-Security-Policy", "").split(";")]
        frames = next((part[1:] for part in directives if part and part[0] == "frame-src"), [])
        assert any(frame == "https://www.youtube-nocookie.com" for frame in frames)
    request = Request(origin + "/api/system/sound/list", headers={"Authorization": f"Bearer {tokens[0]}"})  # noqa: S310 - validated loopback origin
    with urlopen(request, timeout=scaled(10)) as response:  # noqa: S310 - validated loopback origin
        sound = json.load(response)
    assert sound["effective"] == "fixture-radio"
    assert any(item["name"] == "fixture-radio" and item["stream"] for item in sound["soundscapes"])


def verify_tracks_fixture(url: str) -> None:
    """Check the real backend admits the album's media origin and no frame but its own, before a tone plays."""
    parsed = urlsplit(url)
    assert parsed.scheme == "http"
    assert parsed.hostname == "127.0.0.1"
    with urlopen(f"http://127.0.0.1:{parsed.port}/", timeout=scaled(10)) as response:
        policy = response.headers.get("Content-Security-Policy", "")
    assert policy.endswith("; media-src 'self' https://media.heinzel.team")
    assert "; frame-src 'self'; " in policy


@pytest.fixture
def environment(tmp_path):
    """Made-up configuration in temporary directories; a BROWSER that records the URL instead of opening it."""
    recorded = tmp_path / "opened.txt"
    browser = tmp_path / "browser.py"
    browser.write_text(
        f"import sys, pathlib\npathlib.Path({str(recorded)!r}).write_text(sys.argv[1])\n", encoding="utf-8"
    )
    demo_workflows(tmp_path / "workflows")
    # Only a synthetic fixture provides stream content; no real plugin or bundled core catalog is installed.
    metadata = tmp_path / "plugins/heinzel_sound_demo-1.0.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel-sound-demo\nVersion: 1.0.0\n")
    (metadata / "entry_points.txt").write_text("[heinzel.modules]\nsound-demo = heinzel_sound_demo\n")
    env = {key: value for key, value in os.environ.items() if not key.startswith("HZ_")}
    env |= {
        "HZ_CONFIG_HOME": str(tmp_path / "config"),
        "HZ_DATA_DIR": str(tmp_path / "data"),
        "HZ_CACHE_DIR": str(tmp_path / "cache"),
        "HZ_STATE_DIR": str(tmp_path / "state"),
        "HZ_LOG_DIR": str(tmp_path / "log"),
        "HZ_SYSTEM_DAEMON__UNIT_DIR": str(tmp_path / "units"),
        # HOME stays the real one here, so the MCP server switches must not be read from or written to it (ADR 0146).
        "HZ_CLAUDE_SWITCH_DIR": str(tmp_path / "switch"),
        "HZ_SYSTEM_CREDENTIAL__BACKEND": "environment",
        "HZ_SYSTEM_PLUGIN__CATALOG_FEED": "",
        "HZ_PLUGINS_ENABLED": "true",
        "PYTHONPATH": os.pathsep.join(
            (str(metadata.parent), str(REPO / "tests/fixtures/sound"), str(REPO / "tests/fixtures/github_offline"))
        ),
        # Let the real server admit the stream origin before the offline iframe layer/playback probe runs.
        "HZ_SYSTEM_SOUND__NAME": "fixture-radio",
        "HZ_SYSTEM_SOUND__FOLLOW_THEME": "false",
        "HZ_HEINZEL__USER_DIR": str(tmp_path / "workflows"),
        "HZ_ORG__HANDLE": "mira",
        "HZ_ORG__ROLE": "engineering-manager",
        "HZ_ORG__TIMEZONE": "Europe/Berlin",
        "HZ_ORG__NAME": "Mira Example",
        "HZ_ORG__EMAIL": "mira@example.com",
        "BROWSER": f"{sys.executable} {browser} %s",
    }
    verify_fixture_plugins(env)
    return env, recorded


def test_browser_fixture_refuses_unrelated_providers_before_import(environment, tmp_path):
    env, _ = environment
    metadata = tmp_path / "plugins/heinzel_unrelated-1.0.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel-unrelated\nVersion: 1.0.0\n")
    (metadata / "entry_points.txt").write_text("[heinzel.modules]\nunrelated = never_import_this_provider\n")
    with pytest.raises(subprocess.CalledProcessError) as refused:
        verify_fixture_plugins(env)
    assert b"Browser tests require a core-only environment" in refused.value.stderr


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_hz_ui_opens_the_app_and_it_shows_the_doctor_report(environment, tmp_path, engine):
    """In Safari's engine too, which is also the Mac app's: there a click focuses no button by itself."""
    env, recorded = environment
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    install = [*run, "exec", "playwright-core", "install", engine]
    subprocess.run(install, cwd=REPO, check=True, timeout=scaled(600), capture_output=True)
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    shots = shots if engine == "chromium" else shots / engine

    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0"],
        cwd=REPO,
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert ui.stderr is not None
        line = ""
        for line in ui.stderr:  # the URL is the first thing it prints
            if "runs at" in line:
                break
        url = line.strip().rsplit(" ", 1)[-1]
        assert url.startswith("http://127.0.0.1:")
        assert "#token=" in url
        driven = subprocess.run(
            [*run, "exec", "node", "e2e/ui.mjs", url, str(shots), engine],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(300),
        )
        assert driven.returncode == 0, driven.stderr
        result = json.loads(driven.stdout.strip().splitlines()[-1])
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        if ui.stderr is not None:
            ui.stderr.close()

    assert recorded.read_text(encoding="utf-8") == url  # the browser was opened at the session URL
    assert "Heinzelmännchen is" in result["doctor"]
    assert "python" in result["doctor"]
    assert result["errors"] == []  # no CSP violation, no failed request, no exception
    assert {screen: found for screen, found in result["violations"].items() if found} == {}
    assert set(result["screens"]) >= {"doctor", "home", "settings", "contracts", "team", "doctor-dark"}
    # The splash: in the mode the system asks for from the first paint, gone by itself, and the fix when hz is gone.
    splash = result["splash"]
    assert splash["light"] == {"line": "Connecting to hz…", "background": "rgb(250, 248, 243)", "gone": True}
    assert splash["dark"] == {"line": "Connecting to hz…", "background": "rgb(24, 35, 30)", "gone": True}
    # A browser that was here before opens on one light answer: it kept the theme, and the rest arrives in the page.
    assert splash["again"] == {"first": "/api/lifecycle", "open": True, "waited": True}
    assert "Connection unavailable" in splash["error"]
    assert "hz ui" in splash["error"]
    assert result["navigation"] == {
        "providerSettings": True,
        "compactSettings": True,
        "privateJsonParity": True,
        "removedProviderAbsent": True,
    }
    # The footer's own checks: edges, overlaps, what stays and what is under More.
    assert [sample["width"] for sample in result["footer"]] == [1600, 1440, 1280, 900, 820, 640, 390, 360, 240]


def _free_port() -> int:
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _start_ui(env: dict[str, str], port: int) -> tuple[subprocess.Popen[str], str]:
    command = [sys.executable, "-m", "heinzel"]
    if env.get("HZ_REOPEN_RECEIPTS"):
        command = [sys.executable, str(REPO / "tests/e2e/_reopen_server.py")]
    ui = subprocess.Popen(
        [*command, "ui", "serve", "--port", str(port), "--no-browser"],
        cwd=REPO,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert ui.stdout is not None
    url = ui.stdout.readline().strip()
    if not url:  # it exited before printing a link: keep why in the failure
        ui.wait(scaled(30))
        assert ui.stderr is not None
        pytest.fail(f"hz ui exited {ui.returncode} without a link: {ui.stderr.read()}")
    assert url.startswith(f"http://127.0.0.1:{port}/#token="), url
    return ui, url


def _browser_ready(engine: str) -> list[str]:
    """Build the web app, install the engine, and return the command that runs a web tool."""
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", engine],
        cwd=REPO,
        check=True,
        timeout=scaled(900),
        capture_output=True,
    )
    return run


def _node(run: list[str], script: str, *args: str) -> subprocess.CompletedProcess[str]:
    """Run one browser driver of web/e2e and capture what it printed."""
    return subprocess.run(
        [*run, "exec", "node", f"e2e/{script}.mjs", *args],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(200),
    )


def _stop_ui(ui: subprocess.Popen[str]) -> None:
    ui.send_signal(signal.SIGINT)  # Ctrl-C, as in a terminal
    try:
        ui.wait(scaled(30))
    except subprocess.TimeoutExpired:
        ui.kill()
        ui.wait(scaled(30))
    for stream in (ui.stdout, ui.stderr):
        if stream is not None:
            stream.close()


@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("mode", ["tab", "stale"])
def test_a_paired_browser_reopens_signed_in_without_a_link_after_hz_ui_restarts(environment, tmp_path, engine, mode):
    """Pair once with the printed link; Ctrl-C and a new `hz ui` with a new session token keep it signed in."""
    env, _ = environment
    receipts = tmp_path / "navigation-receipts.jsonl"
    env |= {"HZ_REOPEN_RECEIPTS": str(receipts)}
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", engine],
        cwd=REPO,
        check=True,
        timeout=scaled(900),
        capture_output=True,
    )
    profile = tmp_path / "browser-profile"
    port = _free_port()

    def drive(step: str, url: str) -> dict[str, object]:
        receipt_offset = receipts.stat().st_size if receipts.exists() else 0
        driven = subprocess.run(
            [*run, "exec", "node", "e2e/device-reopen.mjs", engine, str(profile), step, url, mode],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(120),
        )
        progress = ""
        if driven.returncode and receipts.exists():
            progress = "\nServer GET / progress:\n" + receipt_tail(receipts, receipt_offset)
        assert driven.returncode == 0, driven.stderr + driven.stdout + progress
        return json.loads(driven.stdout.strip().splitlines()[-1])

    ui, link = _start_ui(env, port)
    origin = f"http://127.0.0.1:{port}/"
    try:
        first = drive("pair", link)
        assert first["signedIn"] is True, first
        assert first["device"] is True, first
        # The app window is closed and reopened from the same profile while `hz ui` still runs: no token in the URL.
        again = drive("open", origin)
        assert again["signedIn"] is True, again
    finally:
        _stop_ui(ui)
    ui, new_link = _start_ui(env, port)  # a new session token, the same fixed port and so the same origin
    try:
        assert new_link != link
        reopened = drive("open", origin)
        assert reopened["signedIn"] is True, reopened
        # An unpaired device is refused, and says so.
        revoked = subprocess.run(
            [sys.executable, "-m", "heinzel", "ui", "serve", "--revoke", "all"],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(60),
        )
        assert revoked.returncode == 0, revoked.stderr
        refused = drive("open", origin)
        assert refused["signedIn"] is False, refused
    finally:
        _stop_ui(ui)


class _WindowDriver:
    """A Node browser driver that talks to this test on stdout/stdin, one line each (see device-live-restart.mjs)."""

    def __init__(self, run: list[str], script: str, *args: str) -> None:
        self.process = subprocess.Popen(
            [*run, "exec", "node", script, *args],
            cwd=REPO,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert self.process.stdin is not None
        assert self.process.stdout is not None
        assert self.process.stderr is not None
        # Read the driver's stderr as it comes, so a full pipe never stalls it and a driver that dies says why.
        self.said: list[str] = []
        self.reader = threading.Thread(target=lambda: self.said.extend(self.process.stderr), daemon=True)
        self.reader.start()

    def answer(self) -> str:
        assert self.process.stdout is not None
        got = self.process.stdout.readline()
        if not got:  # the driver ended before answering
            self.process.wait(scaled(30))
            self.reader.join(scaled(30))
            pytest.fail(f"the browser driver exited {self.process.returncode} without answering: {''.join(self.said)}")
        return got.strip()

    def expect(self, line: str) -> None:
        got = self.answer()
        assert got == line, got + "".join(self.said)

    def tell(self, line: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(f"{line}\n")
        self.process.stdin.flush()

    def close(self) -> None:
        self.process.kill()
        self.process.wait(scaled(30))
        self.reader.join(
            scaled(30)
        )  # stderr is at its end once the driver is gone; close it only after the reader let go
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            if stream is not None:
                stream.close()


@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_an_open_app_window_reconnects_when_the_daemon_restarts_on_the_same_port(environment, tmp_path, engine):
    """Stop `hz ui` under an open, paired window and start it again: the window recovers and never asks to sign in."""
    env, _ = environment
    port = _free_port()
    ui, link = _start_ui(env, port)
    driver = _WindowDriver(
        _browser_ready(engine),
        "e2e/device-live-restart.mjs",
        engine,
        str(tmp_path / "profile"),
        link,
        f"http://127.0.0.1:{port}/",
    )
    try:
        driver.expect("READY")
        _stop_ui(ui)
        driver.tell("stopped")
        driver.expect("DOWN")
        ui, new_link = _start_ui(env, port)  # a new session token on the same port, so the same origin
        assert new_link != link
        driver.tell("started")
        result = json.loads(driver.answer())
        if result != {"restarted": True, "stayedSignedIn": True, "askedToSignIn": False, "reopened": True}:
            driver.process.wait(scaled(60))
            driver.reader.join(scaled(30))
            pytest.fail(f"{result}\nwhat the window went through:\n{''.join(driver.said)}")
        assert driver.process.wait(scaled(60)) == 0
    finally:
        driver.close()
        _stop_ui(ui)


@pytest.mark.timeout(600)
def test_the_reconnect_observers_see_a_real_failing_probe_and_a_cleared_splash():
    """The waits the reconnect drivers share, proven in a real browser against fixed pages, with no server."""
    driven = _node(_browser_ready("chromium"), "reconnect-observation-proof")
    assert driven.returncode == 0, driven.stdout + driven.stderr


@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_an_installed_window_opened_while_hz_is_down_opens_the_app_by_itself_when_hz_returns(
    environment, tmp_path, engine
):
    """A paired phone window reopened while `hz ui serve` is down shows this build's offline page, then the app.

    An older build's shell cache and remembered version are planted first: the worker named after this build must drop
    them, so the offline page is never an older build's (an iPhone kept v0.7.27's).
    """
    env, _ = environment
    port = _free_port()
    ui, link = _start_ui(env, port)
    driver = _WindowDriver(
        _browser_ready(engine),
        "e2e/pwa-reconnect.mjs",
        engine,
        str(tmp_path / "profile"),
        link,
        f"http://127.0.0.1:{port}/",
    )
    try:
        driver.expect("READY")
        _stop_ui(ui)
        driver.tell("stopped")
        driver.expect("DOWN")
        ui, _ = _start_ui(env, port)  # a new session token on the same port: the paired device token signs in
        driver.tell("started")
        result = json.loads(driver.answer())
        assert result == {
            "offlineShowed": True,
            "noVersionShown": True,
            "noStaleOfflinePage": True,
            "workerIsStamped": True,
            "onlyThisBuildsCache": True,
            "cachedOfflineIsCurrent": True,
            "oldBuildCacheDropped": True,
            "iconLoaded": True,
            "openedByItself": True,
            "askedToSignIn": False,
        }, f"{result}\n{''.join(driver.said)}"
        assert driver.process.wait(scaled(60)) == 0
    finally:
        driver.close()
        _stop_ui(ui)


@pytest.mark.timeout(600)
def test_plugin_install_asks_once_in_the_operation_dialog_in_view(environment, tmp_path):
    """Install on a row low in Discover asks once in the operation dialog, in view and focused, on desktop and phone."""
    env, _ = environment
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0", "--no-browser"],
        cwd=REPO,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert ui.stdout is not None
        url = ui.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        driven = subprocess.run(
            [*run, "exec", "node", "e2e/plugin-install-confirm.mjs", url, str(shots)],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(200),
        )
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        for stream in (ui.stdout, ui.stderr):
            if stream is not None:
                stream.close()
    assert driven.returncode == 0, driven.stderr + driven.stdout
    result = json.loads(driven.stdout.strip().splitlines()[-1])
    assert [item["name"] for item in result["confirmations"]] == ["desktop", "phone"]


@pytest.mark.timeout(900)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_the_apps_own_restart_keeps_a_paired_browser_signed_in(environment, tmp_path, engine):
    """`POST /api/restart` re-executes hz in place: the app reopens signed in, with no link, from the same profile."""
    env, _ = environment
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", engine],
        cwd=REPO,
        check=True,
        timeout=scaled(900),
        capture_output=True,
    )
    profile = tmp_path / "browser-profile"
    port = _free_port()

    def drive(step: str, url: str) -> dict[str, object]:
        driven = subprocess.run(
            [*run, "exec", "node", "e2e/device-reopen.mjs", engine, str(profile), step, url],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(180),
        )
        assert driven.returncode == 0, driven.stderr + driven.stdout
        return json.loads(driven.stdout.strip().splitlines()[-1])

    ui, link = _start_ui(env, port)
    try:
        assert drive("pair", link)["device"] is True
        restarted = drive("restart", f"http://127.0.0.1:{port}/")
        assert restarted["signedIn"] is True, restarted
        assert restarted["afterRestart"] is True, restarted
    finally:
        _stop_ui(ui)


@pytest.mark.timeout(900)
def test_a_plugin_installed_outside_the_running_app_offers_restart_and_apply_in_the_footer(environment, tmp_path):
    """After a terminal install while `hz ui` runs, the app itself says which plugin and offers the restart."""
    env, _ = environment
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    # A throwaway installation of the built wheel: `hz system plugin develop` changes only this environment.
    wheels = tmp_path / "wheels"
    subprocess.run(
        [sys.executable, str(REPO / "scripts/build.py"), "--quiet", "--wheel", "--out-dir", str(wheels)],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
    )
    venv = tmp_path / "venv"
    subprocess.run(["uv", "venv", "--quiet", str(venv)], check=True, timeout=scaled(120))
    wheel = next(wheels.glob("*.whl"))
    subprocess.run(
        ["uv", "pip", "install", "--quiet", "--python", str(venv / "bin" / "python"), str(wheel)],
        check=True,
        timeout=scaled(600),
    )
    plugin = tmp_path / "heinzel-sidecar"
    (plugin / "src" / "heinzel_sidecar").mkdir(parents=True)
    (plugin / "pyproject.toml").write_text(
        '[project]\nname = "heinzel-sidecar"\nversion = "1.0.0"\ndescription = "A plugin installed outside the app."\n'
        'requires-python = ">=3.15"\ndependencies = []\n'
        '[project.entry-points."heinzel.modules"]\nsidecar = "heinzel_sidecar"\n'
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/heinzel_sidecar"]\n',
        encoding="utf-8",
    )
    (plugin / "src" / "heinzel_sidecar" / "__init__.py").write_text(
        'from heinzel import Module\n\nmodule = Module("sidecar", "A plugin installed outside the app.")\n\n\n'
        '@module.operation\ndef ping() -> int:\n    """Answer with one."""\n    return 1\n',
        encoding="utf-8",
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    hz = venv / "bin" / "hz"
    ui = subprocess.Popen(
        [str(hz), "ui", "serve", "--port", "0", "--no-browser"],
        cwd=tmp_path,
        env=env,
        stderr=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert ui.stdout is not None
        url = ui.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:")
        driven = subprocess.run(
            [*run, "exec", "node", "e2e/plugins-pending.mjs", url, str(hz), str(plugin), str(shots)],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(400),
        )
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        for stream in (ui.stdout, ui.stderr):
            if stream is not None:
                stream.close()
    assert driven.returncode == 0, driven.stderr + driven.stdout
    assert json.loads(driven.stdout.strip().splitlines()[-1]) == {"pending": True}


@pytest.mark.timeout(600)
def test_a_refused_sign_in_offers_a_paste_field_that_signs_in_with_the_printed_link(environment, tmp_path):
    """An installed app has no address bar: the sign-in page takes the printed link and rejects another address."""
    env, _ = environment
    run = _browser_ready("chromium")
    ui, url = _start_ui(env, _free_port())
    try:
        driven = _node(run, "signin-paste", url, str(tmp_path))
    finally:
        _stop_ui(ui)
    assert driven.returncode == 0, driven.stderr
    assert json.loads(driven.stdout.strip().splitlines()[-1]) == {"pasted": True}


@pytest.mark.timeout(600)
def test_footer_measurement_waits_for_the_navigation_width_transition():
    """A nearly finished sidebar animation still changes the available footer width."""
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    driven = subprocess.run(
        [*run, "exec", "node", "e2e/footer-readiness.mjs"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(110),
    )
    assert driven.returncode == 0, driven.stderr
    result = json.loads(driven.stdout.strip().splitlines()[-1])
    assert 56 < result["nearFinalWidth"] <= 57
    assert result["waitedForFinishedAnimation"] is True


@pytest.mark.timeout(600)
def test_theme_image_viewports_preserve_the_cap_hinge_in_actual_chromium(tmp_path):
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    driven = subprocess.run(
        [*run, "exec", "node", "e2e/avatar-tilt.mjs", str(shots)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(110),
    )
    assert driven.returncode == 0, driven.stderr
    result = json.loads(driven.stdout.strip().splitlines()[-1])
    assert result == {"comparisons": 27, "reduced": True, "errors": []}


@pytest.mark.timeout(600)
def test_sidebar_heinzels_hop_on_the_album_beat_in_chromium_and_webkit(tmp_path):
    """Each figure hops at its own rate on the track's measured grid, phased by the host's position; still when
    paused, in step after a seek, a gentle bob without a grid, and no hop under reduced motion."""
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    driven = subprocess.run(
        [*run, "exec", "node", "e2e/beat-hops.mjs", str(shots)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(110),
    )
    assert driven.returncode == 0, driven.stderr
    result = json.loads(driven.stdout.strip().splitlines()[-1])
    assert result == {
        "engines": ["chromium", "webkit"],
        "synced": [True, True],
        "paused": [True, True],
        "seek": [True, True],
        "bob": [True, True],
        "reduced": [True, True],
        "errors": [],
    }


# The sections of web/e2e/mobile-responsive.mjs: viewports, phone flows, and share on both browser engines.
# Each runs in its own driver child against its own `hz ui` and isolated directories, so the cases are independent.
MOBILE_VIEWPORTS = (
    "narrow-portrait",
    "wide-portrait",
    "short-portrait",
    "narrow-landscape",
    "wide-landscape",
    "short-landscape",
)
NATIVE_AUDIO_SECTIONS = ("native-audio-chromium", "native-audio-webkit")
MOBILE_SECTIONS = (
    *MOBILE_VIEWPORTS,
    "phone",
    "share-chromium",
    "share-webkit",
    "updates-actions",
    "native-layout",
    *NATIVE_AUDIO_SECTIONS,
)
# The driver child's deadline per section. One section is a seventh or less of what the single 300 s child covered
# (all of it took 205 s on Ubuntu and 294 s on macOS; a section ran in 15-45 s locally), so this leaves a section 2.5x
# its expected time, and a hung one fails in two minutes instead of five.
MOBILE_CHILD_SECONDS = 120


def test_mobile_sections_cover_every_viewport_of_the_driver():
    """A viewport added to the driver must also be a test case, or it would silently stop running."""
    driver = (REPO / "web" / "e2e" / "mobile-responsive.mjs").read_text(encoding="utf-8")
    declared = re.findall(r'^  \{ name: "([a-z-]+)", width: \d+, height: \d+ \},$', driver, flags=re.MULTILINE)
    assert tuple(declared) == MOBILE_VIEWPORTS


def check_mobile_result(section, result):
    """Each section reports its own viewport or phone-flow evidence."""
    assert result["evidence"] == "mobile/touch emulation; not physical iPhone Safari"
    if section in ("share-chromium", "share-webkit"):
        assert result["engine"].startswith("Chromium " if section == "share-chromium" else "WebKit ")
        assert result["cases"] == []
        assert result["share"] == {
            "cancellation": True,
            "failure": True,
            "copy": True,
            "unsupported": True,
            "wraps": True,
        }
    elif section in NATIVE_AUDIO_SECTIONS:
        assert result["engine"].startswith("WebKit " if section.endswith("webkit") else "Chromium ")
        assert result["cases"] == []
        assert result["nativeAudio"] == {
            "viewports": len(MOBILE_VIEWPORTS),
            "nothingBeforePlay": True,
            "advanced": True,
            "policy": True,
        }
    elif section == "phone":
        assert result["cases"] == []
        assert result["dockedPlayer"]["popOutUsable"] is True
        assert result["iphoneControls"] == {"deviceVolume": True, "notificationTest": True, "serverActionsHidden": True}
        assert result["topbar"] == {"titleWhole": True, "countClearOfMascot": True, "audioReachable": True}
    elif section == "native-layout":
        assert result["nativeLayout"] == {"compact": True, "widePad": True, "navigation": True, "calendar": True}
    elif section == "updates-actions":
        assert result["cases"] == []
        assert [profile["name"] for profile in result["updateActions"]] == [
            "desktop-fine",
            "portrait-fine",
            "landscape-fine",
            "desktop-coarse",
        ]
    else:
        assert [case["name"] for case in result["cases"]] == [section]
        assert "dockedPlayer" not in result


def report_mobile_time(capfd, section, begun):
    """Say how much of its deadline a section used; visible from xdist workers too, for tuning the deadline."""
    with capfd.disabled():
        sys.stderr.write(f"Mobile section {section}: {time.monotonic() - begun:.1f} s of {MOBILE_CHILD_SECONDS} s\n")


def prepare_mobile_section(env, section):
    """Set the section's server up; return its fixture check and whether it runs in WebKit."""
    if section in NATIVE_AUDIO_SECTIONS:
        env |= {"HZ_SYSTEM_SOUND__NAME": "fixture-album"}
        return verify_tracks_fixture, section.endswith("webkit")
    engine = os.environ.get("PLAYWRIGHT_BROWSER")
    return verify_stream_fixture, section == "share-webkit" or (section != "share-chromium" and engine == "webkit")


@pytest.mark.timeout(600)
@pytest.mark.e2e_early
@pytest.mark.parametrize("section", MOBILE_SECTIONS)
def test_mobile_touch_viewports_keep_navigation_settings_and_chat_reachable(environment, tmp_path, capfd, section):
    """Mobile emulation checks responsive reachability; it is not a physical iPhone Safari test."""
    env, _recorded = environment
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    verify_fixture, use_webkit = prepare_mobile_section(env, section)
    subprocess.run(
        [*run, "exec", "playwright-core", "install", "webkit" if use_webkit else "chromium"],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    # One directory per section: workers running other sections in parallel must not overwrite each other's files.
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots")) / section
    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0"], cwd=REPO, env=env, stderr=subprocess.PIPE
    )
    capture = MobileServerOutput(ui)
    token = ""
    try:
        url = capture.wait_url()
        assert url.startswith("http://127.0.0.1:")
        assert "#token=" in url
        token = parse_qs(urlsplit(url).fragment).get("token", [""])[0]
        verify_fixture(url)
        begun = time.monotonic()
        try:
            driven = subprocess.run(
                [*run, "exec", "node", "e2e/mobile-responsive.mjs", url, str(shots), section],
                cwd=REPO,
                capture_output=True,
                text=True,
                check=False,
                timeout=MOBILE_CHILD_SECONDS,
            )
        except subprocess.TimeoutExpired as error:
            sanitize_timeout(error)
            raise error.with_traceback(None) from None
        check_driver(driven.returncode, redact(driven.stderr, token))
        result = json.loads(driven.stdout.strip().splitlines()[-1])
        report_mobile_time(capfd, section, begun)
    except BaseException:
        sys.stderr.write(f"Mobile server pre-cleanup exit: {ui.poll()}\n")
        sys.stderr.write(f"Mobile server stderr tail:\n{capture.diagnostic(token)}\n")
        raise
    finally:
        original = sys.exception()
        try:
            if ui.poll() is None:
                ui.terminate()
            try:
                ui.wait(scaled(30))
            except subprocess.TimeoutExpired:
                ui.kill()
                ui.wait(scaled(5))
                msg = "Mobile test server required forced cleanup"
                raise RuntimeError(msg) from None
            capture.close()
            if ui.stderr is not None:
                ui.stderr.close()
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            if original is None:
                raise
            original.add_note("Mobile test server cleanup was uncertain; inspect the owned process state.")

    check_mobile_result(section, result)


def drive_ui_script(env, tmp_path, script, *, engine="chromium", args=()):
    """Run one Playwright script of web/e2e against a real `hz ui` and return its last line of JSON."""
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run(
        [*run, "exec", "playwright-core", "install", engine],
        cwd=REPO,
        check=True,
        timeout=scaled(600),
        capture_output=True,
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots"))
    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0"],
        cwd=REPO,
        env=env,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert ui.stderr is not None
        line = ""
        for line in ui.stderr:
            if "runs at" in line:
                break
        url = line.strip().rsplit(" ", 1)[-1]
        assert url.startswith("http://127.0.0.1:")
        assert "#token=" in url
        verify_stream_fixture(url)
        driven = subprocess.run(
            [*run, "exec", "node", f"e2e/{script}", url, str(shots), *args],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(180),
        )
        assert driven.returncode == 0, driven.stderr
        return json.loads(driven.stdout.strip().splitlines()[-1])
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        if ui.stderr is not None:
            ui.stderr.close()


@pytest.mark.timeout(600)
def test_docked_media_stays_below_every_overlay_in_mounted_chromium(environment, tmp_path):
    """A focused real-browser hit test of media against menus, status popovers and Settings."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "media-layers.mjs")

    assert len(result["panes"]) == 12
    assert {
        "docked-settings",
        "docked-audio",
        "docked-account",
        "docked-daemon",
        "docked-version",
    } <= set(result["panes"])
    assert result["sameFrame"] is True
    assert result["playbackAdvanced"] is True
    assert result["compactLayouts"][-3:] == [
        {"width": 768, "bounded": True},
        {"width": 480, "bounded": True},
        {"width": 390, "rail": False},
    ]


@pytest.mark.timeout(600)
def test_soundscape_player_visible_on_iphone_webkit(environment, tmp_path):
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "phone-mounted.mjs", engine="webkit")
    assert [case["viewport"]["width"] for case in result["evidence"] if case["passed"]] == [390, 667]


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["webkit", "chromium"])
def test_phone_drawer_scrolls_its_list_pins_the_account_row_and_keeps_the_page_still(environment, tmp_path, engine):
    """The phone drawer is the viewport high; its list scrolls to the last item, the page behind never moves.

    The account menu opens above the account row, inside the viewport, and scrolls when taller than the room. Pulled to
    the left, the drawer follows the finger and closes; an upward pull still scrolls its list.
    """
    env, _recorded = environment
    result = drive_ui_script(env | {"HZ_EXPERT": "true"}, tmp_path, "drawer-layout.mjs", engine=engine, args=(engine,))

    case = {"listScrolls": True, "pinned": True, "menuInside": True, "pulled": True, "pageStill": True}
    assert [{key: entry[key] for key in case} for entry in result["cases"]] == [case] * 3
    assert [entry["viewport"] for entry in result["cases"]] == [
        {"width": 375, "height": 812},
        {"width": 390, "height": 844},
        {"width": 375, "height": 420},
    ]
    assert result["cases"][-1]["menuScrolls"] is True


@pytest.mark.timeout(600)
def test_sound_picker_closes_and_plays_the_pick_in_mounted_chromium(environment, tmp_path):
    """Selecting a soundscape closes the picker and starts the selected stream in the mounted player."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "sound-picker.mjs")

    assert result == {"closedAfterPick": True, "played": True, "switched": True, "closes": ["Escape", "outside"]}


def gallery_profile_preflight(backend_env, tmp_path, denied):
    """Check typed fixture settings, offline Doctor, and neutral UI startup."""
    # Resolve every declared settings model through the normal SDK, and retain
    # the unmodified offline Doctor output (including warnings) for review.
    sdk = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import json; from heinzel.kernel import boot; "
                "print(json.dumps([name for name, _ in boot().settings_of()]))"
            ),
        ],
        env=backend_env,
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    assert json.loads(sdk.stdout.strip())
    (tmp_path / "typed-settings.json").write_text(sdk.stdout, encoding="utf-8")
    doctor = subprocess.run(
        [sys.executable, "-m", "heinzel", "system", "doctor", "--json"],
        env=backend_env,
        cwd=REPO,
        check=False,
        capture_output=True,
        text=True,
        timeout=scaled(120),
    )
    (tmp_path / "offline-doctor.json").write_text(doctor.stdout, encoding="utf-8")
    (tmp_path / "offline-doctor.stderr.txt").write_text(doctor.stderr, encoding="utf-8")
    (tmp_path / "offline-doctor.exit.txt").write_text(f"{doctor.returncode}\n", encoding="utf-8")
    json.loads(doctor.stdout)
    assert not denied.exists(), "SDK or offline Doctor attempted an outbound request"

    # A separate neutral profile starts the normal UI without the scenario's
    # workflow directory or copied authority, under the same network policy.
    neutral = tmp_path / "neutral"
    neutral.mkdir()
    neutral_env = dict(backend_env)
    for key in (
        "HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "TMPDIR",
        "HZ_CONFIG_HOME",
        "HZ_DATA_DIR",
        "HZ_CACHE_DIR",
        "HZ_STATE_DIR",
        "HZ_LOG_DIR",
        "HZ_SYSTEM_DAEMON__UNIT_DIR",
        "HZ_HEINZEL__USER_DIR",
    ):
        neutral_env[key] = str(neutral / key.lower())
    Path(neutral_env["HOME"]).mkdir()
    Path(neutral_env["TMPDIR"]).mkdir()
    Path(neutral_env["HZ_HEINZEL__USER_DIR"]).mkdir()
    neutral_env["HZ_GALLERY_INITIALIZED"] = str(neutral / "initialized")
    neutral_env["HZ_GALLERY_DENIAL_LOG"] = str(neutral / "denied")
    neutral_sdk = subprocess.run(
        sdk.args, env=neutral_env, cwd=REPO, check=True, capture_output=True, text=True, timeout=scaled(60)
    )
    assert json.loads(neutral_sdk.stdout.strip())
    (neutral / "typed-settings.json").write_text(neutral_sdk.stdout, encoding="utf-8")
    neutral_doctor = subprocess.run(
        doctor.args, env=neutral_env, cwd=REPO, check=False, capture_output=True, text=True, timeout=scaled(120)
    )
    (neutral / "offline-doctor.json").write_text(neutral_doctor.stdout, encoding="utf-8")
    (neutral / "offline-doctor.stderr.txt").write_text(neutral_doctor.stderr, encoding="utf-8")
    (neutral / "offline-doctor.exit.txt").write_text(f"{neutral_doctor.returncode}\n", encoding="utf-8")
    json.loads(neutral_doctor.stdout)
    Path(neutral_env["HZ_GALLERY_INITIALIZED"]).unlink()
    neutral_ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0", "--no-browser"],
        cwd=REPO,
        env=neutral_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    # --no-browser prints the owned URL to stdout; merge diagnostics into the
    # same pipe so the bounded reader drains the exact startup channel.
    neutral_output = MobileServerOutput(SimpleNamespace(stderr=neutral_ui.stdout, poll=neutral_ui.poll), bare_url=True)
    try:
        neutral_address = urlsplit(neutral_output.wait_url(timeout=scaled(30)))
        assert neutral_address.scheme == "http"
        assert neutral_address.hostname == "127.0.0.1"
        assert Path(neutral_env["HZ_GALLERY_INITIALIZED"]).read_text(encoding="utf-8")
        from urllib.request import ProxyHandler, build_opener

        with build_opener(ProxyHandler({})).open(
            f"http://127.0.0.1:{neutral_address.port}/", timeout=scaled(10)
        ) as response:
            assert response.status == 200
    finally:
        neutral_ui.terminate()
        neutral_ui.wait(scaled(30))
        neutral_output.close()
        if neutral_ui.stdout is not None:
            neutral_ui.stdout.close()
    assert not Path(neutral_env["HZ_GALLERY_DENIAL_LOG"]).exists(), "Neutral UI attempted an outbound request"


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.timeout(600)
def test_plugin_gallery_is_lazy_accessible_and_responsive_in_both_engines(environment, tmp_path, engine):
    """The built Plugins screen previews actual declared media at desktop and all six phone sizes."""
    fixture_env, _recorded = environment
    home = tmp_path / "home"
    home.mkdir()
    # The gallery process receives no ambient provider, proxy, credential or HOME settings.
    env = {key: value for key, value in fixture_env.items() if key.startswith("HZ_")}
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_CACHE_HOME": str(home / "cache"),
            "XDG_STATE_HOME": str(home / "state"),
            "TMPDIR": str(tmp_path),
            "PATH": os.defpath,
            "PYTHONPATH": fixture_env["PYTHONPATH"],
            "BROWSER": fixture_env["BROWSER"],
            "PLAYWRIGHT_BROWSER": engine,
            "PLAYWRIGHT_BROWSERS_PATH": str(
                Path.home() / ("Library/Caches/ms-playwright" if sys.platform == "darwin" else ".cache/ms-playwright")
            ),
        }
    )
    assert web_build.current(), "Prepare the locked web build before this offline test"
    assert web_build.installed(), "Prepare the locked web dependencies before this offline test"
    shots = tmp_path / "screenshots"
    denied = tmp_path / "backend-network-denied.txt"
    initialized = tmp_path / "backend-network-initialized.txt"
    backend_env = env | {
        "HZ_AUTO_UPDATE": "false",
        "HZ_UPDATE_CHECK": "false",
        "HZ_GALLERY_DENIAL_LOG": str(denied),
        "HZ_GALLERY_INITIALIZED": str(initialized),
        "PYTHONPATH": os.pathsep.join((str(REPO / "tests/fixtures/gallery_offline"), env["PYTHONPATH"])),
    }
    canary = (
        "import socket\n"
        "try: socket.socket().connect(('1.1.1.1', 443))\n"
        "except PermissionError: pass\n"
        "else: raise AssertionError('network denial was not installed')\n"
    )
    subprocess.run([sys.executable, "-c", canary], env=backend_env, cwd=REPO, check=True, timeout=scaled(30))
    assert initialized.read_text(encoding="utf-8") == "gallery network denial active\n"
    assert denied.read_text(encoding="utf-8") == "blocked outbound request\n"
    initialized.unlink()
    denied.unlink()

    gallery_profile_preflight(backend_env, tmp_path, denied)
    if os.environ.get("HZ_GALLERY_PREFLIGHT_ONLY") == "1":
        pytest.skip("Non-capture fixture preflight only; gallery assertions were not run")
    initialized.unlink()
    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0"],
        cwd=REPO,
        env=backend_env,
        stderr=subprocess.PIPE,
    )
    output = MobileServerOutput(ui)
    token = ""
    try:
        address = output.wait_url()
        assert initialized.read_text(encoding="utf-8") == "gallery network denial active\n"
        token = parse_qs(urlsplit(address).fragment).get("token", [""])[0]
        driven = subprocess.run(
            [str(web_build.node_bin() / "node"), "e2e/plugin-gallery-proof.mjs", address, str(shots)],
            cwd=REPO / "web",
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(180),
        )
        check_driver(driven.returncode, redact(driven.stderr, token))
        assert json.loads(driven.stdout.strip().splitlines()[-1]) == {
            "engine": engine,
            "viewports": 7,
            "gallery": True,
            "axe": True,
        }
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        output.close()
        if ui.stderr is not None:
            ui.stderr.close()
    assert not denied.exists(), "The synthetic backend attempted an unexpected outbound request"


def run_calendar_journey(env, tmp_path, script: str, shots: str, engines: tuple[str, ...]) -> None:
    """Serve the app against the fixture configuration and drive one calendar journey script in the named engines."""
    web_build.ensure_built()
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    for engine in engines:
        subprocess.run([*run, "exec", "playwright-core", "install", engine], cwd=REPO, check=True, timeout=scaled(600))
    ui = subprocess.Popen(
        [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0"], cwd=REPO, env=env, stderr=subprocess.PIPE
    )
    capture = MobileServerOutput(ui)
    try:
        url = capture.wait_url()
        result = subprocess.run(
            [*run, "exec", "node", script, url, str(Path(os.environ.get("HZ_SCREENSHOTS", tmp_path)) / shots)],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(300),
        )
        assert result.returncode == 0, redact(result.stderr, parse_qs(urlsplit(url).fragment).get("token", [""])[0])
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        capture.close()
        if ui.stderr is not None:
            ui.stderr.close()


@pytest.mark.timeout(600)
def test_calendar_panel_on_phone_and_desktop_in_both_browsers(environment, tmp_path):
    """Exercise the private calendar panel using fixture events on both browser engines."""
    env, _recorded = environment
    run_calendar_journey(env, tmp_path, "e2e/calendar.mjs", "calendar", ("chromium", "webkit"))


@pytest.mark.timeout(600)
def test_calendar_expired_sign_in_pane_never_covers_the_panel_buttons(environment, tmp_path):
    """An expired sign-in is said once, and the footer calendar pane never overlaps the panel's buttons."""
    env, _recorded = environment
    run_calendar_journey(env, tmp_path, "e2e/calendar-signin.mjs", "calendar-signin", ("chromium",))


@pytest.mark.timeout(600)
def test_one_press_signs_a_calendar_in_again_from_any_device(environment, tmp_path):
    """The button stands on Today's card at 390, 820 and 1280 px; what opens where is said, and the day comes back."""
    env, _recorded = environment
    run_calendar_journey(env, tmp_path, "e2e/sign-in.mjs", "sign-in", ("chromium",))


@pytest.mark.timeout(600)
def test_desktop_title_bar_row_in_mounted_chromium_and_unchanged_browser(environment, tmp_path):
    """The macOS desktop bridge makes one draggable 44 px row with clickable controls, its icons level with the traffic
    lights open, collapsed and in full screen; a browser keeps 48 px. On a phone's width a plugin page's title is the
    page's own name, whole, without a piece of the plugin's."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "titlebar.mjs")
    assert result["browser"] == {"topbar": 48}
    both = ["Heinzel Unforeseen:", "Latent Specimens"]
    assert result["names"] == {"1440": both, "430": both[1:], "390": both[1:]}
    assert result["desktop"]["order"][1:] == ["Collapse navigation", "Today", "Notifications", "Search"]
    assert result["collapsed"]["expandX"] >= 80
    # The traffic lights (from Electron's trafficLightPosition) and the sidebar toolbar icons share one centre line.
    assert result["level"]["lights"] == 22
    assert result["level"]["open"] >= 4
    assert result["level"]["collapsed"] >= 1


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_sidebar_bookmark_rows_match_the_navigation_rows_on_desktop_and_phones(
    environment, tmp_path, monkeypatch, engine
):
    """Bookmark rows have the navigation rows' height, gap and touch target (44 px on phones), reorder by Alt+arrows and
    by a grip drag that hz keeps, and pass axe."""
    env, _recorded = environment
    monkeypatch.setenv("PLAYWRIGHT_BROWSER", engine)
    result = drive_ui_script(env, tmp_path, "sidebar-rows.mjs", engine=engine)
    assert result["engine"] == engine
    assert set(result["viewports"]) == {"desktop", "phone-portrait", "phone-landscape"}
    assert result["viewports"]["phone-portrait"]["row"] >= 44
    assert result["viewports"]["phone-landscape"]["row"] >= 44
    # Alt+arrows and the grip drag reorder the rows, hz keeps the order over a reload, and axe stays clean.
    assert all(view["reordered"] for view in result["viewports"].values())


@pytest.mark.timeout(600)
def test_bookmarks_are_managed_listed_as_a_tree_and_opened_on_desktop_and_phone(environment, tmp_path):
    """Folder, add, move, drag, remove and Undo in the manager; the navigation tree by mouse, keys and touch."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "bookmarks.mjs")
    assert result == {
        "created": True,
        "moved": True,
        "undone": True,
        "remembered": True,
        "keyboard": True,
        "pwaTab": True,
        "desktopTab": True,
        "phone": True,
    }


@pytest.mark.timeout(600)
def test_both_side_columns_resize_by_drag_and_keys_and_keep_their_width(environment, tmp_path):
    """The dividers drag and answer keys, the widths survive a reload, the left column comes back when wide."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "sidebar-resize.mjs")
    assert result == {"refit": True, "column": "pulled, folded and back", "phone": "no handle"}


@pytest.mark.timeout(600)
def test_settings_search_font_floor_precedes_focus_for_phone_input_modes(environment, tmp_path):
    """The real search field retains its minimum and enlarged theme size before any autofocus."""
    env, _recorded = environment
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run([*run, "exec", "playwright-core", "install", "webkit"], cwd=REPO, check=True, timeout=scaled(600))
    result = drive_ui_script(env, tmp_path, "search-field-font.mjs")
    assert len(result["cases"]) == 8
    assert all(case["fontSize"] >= max(16, case["themeSize"]) for case in result["cases"])


@pytest.mark.timeout(600)
def test_local_chatgpt_sign_in_fits_phone_viewports(environment, tmp_path):
    """Exercise the real Settings UI in both browsers with a fictional sign-in response."""
    env, _recorded = environment
    run = [sys.executable, str(REPO / "scripts" / "web_build.py")]
    subprocess.run([*run, "exec", "playwright-core", "install", "webkit"], cwd=REPO, check=True, timeout=scaled(600))
    assert drive_ui_script(env, tmp_path, "chatgpt-sign-in.mjs") == {"engines": ["chromium", "webkit"]}


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_phone_bar_keeps_the_countdown_and_more_at_every_text_size(environment, tmp_path, engine):
    """At 320, 390 and 430 px, up to 200 % and with 24 px text, both stay in the window and nothing is out of reach."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "phone-bar.mjs", engine=engine, args=(engine,))
    # Three widths at five zooms and two text sizes, and twice in a wide font, each with and without a chosen sound;
    # then once on a slow machine, and with More open at nineteen widths.
    assert result == {"engine": engine, "cases": 54, "slow": True, "steady": 19}


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_mute_in_the_calendar_is_in_reach_with_the_keyboard_open_at_320_px(environment, tmp_path, engine):
    """Every Mute of the calendar panel can be scrolled to and pressed on a 320 px phone while the keyboard is open."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "calendar-keyboard.mjs", engine=engine, args=(engine,))
    assert result["engine"] == engine
    assert result["cases"] >= 2


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_writing_in_the_chat_in_landscape_shows_the_field_and_the_last_lines(environment, tmp_path, engine):
    """With the keyboard open on a phone in landscape the bars go; in Safari and in the iPhone app, at two sizes.

    What comes above the field only then, as a sentence about the AI, a picture, a running command or the checklist,
    never pushes it under the keyboard, also with a connector picked for the message.
    """
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "low-writing.mjs", engine=engine, args=(engine,))
    assert result == {
        "engine": engine,
        "cases": [
            {"width": width, "height": height, "kind": kind}
            for width, height in ((844, 390), (667, 375))
            for kind in ("safari", "app")
        ]
        + [
            {"width": width, "height": height, "kind": f"{kind} {what}"}
            for what in ("late", "connector", "full")
            for width, height in ((844, 390), (667, 375))
            for kind in ("safari", "app")
        ],
    }


@pytest.mark.timeout(300)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_after_typing_the_page_stands_where_it_stood_before(environment, tmp_path, engine):
    """The keyboard gone, nothing has moved: phone and tablet, upright, in landscape and turned in between."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "keyboard-place.mjs", engine=engine, args=(engine,))
    assert result == {"engine": engine, "typed": 8, "turned": 4}


@pytest.mark.timeout(600)
def test_phone_pages_never_pan_sideways(environment, tmp_path):
    """On 375 and 390 px touch viewports no main page, panel or dialog scrolls or pans horizontally."""
    env, _recorded = environment
    result = drive_ui_script(env, tmp_path, "no-horizontal-pan.mjs")
    pages = ("today", "forecast", "notifications", "calendar", "heinzels", "workflow", "settings", "terminal")
    assert result["cases"] == [
        {"viewport": viewport, "page": page} for viewport in ("iphone-375", "iphone-390") for page in pages
    ]
