"""Exercise the real SwiftUI page stack and WebKit sign-in check with ephemeral loopback workspaces."""

import subprocess
import sys
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Event, Thread

import pytest

from heinzel.testing import process_hang, scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="Requires native SwiftUI and WebKit"),
]


def _handler(
    status: int, *, lifecycle_statuses: list[int] | None = None, requests: list[str] | None = None
) -> type[BaseHTTPRequestHandler]:
    class Fixture(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            if requests is not None:
                requests.append(self.command)
            self.send_error(405)

        def do_GET(self) -> None:
            if requests is not None:
                requests.append(self.command)
            if status == 0:
                self.close_connection = True
                return
            if self.path == "/manifest.webmanifest":
                code = status if status in {403, 503} else 200
                mime, body = "application/manifest+json", rb'{"name":"Heinzelm\u00e4nnchen","short_name":"hz"}'
            elif self.path == "/":
                shell = b"" if status == 299 else b"<main data-testid='app-shell'><textarea></textarea></main>"
                code, mime, body = 200, "text/html", b"<div id='root'>" + shell + b"</div>"
            elif self.path == "/api/lifecycle" and self.headers.get("Authorization") == "Bearer fixture-value":
                code, mime, body = (
                    lifecycle_statuses.pop(0) if lifecycle_statuses else (200 if status == 299 else status),
                    "application/json",
                    b'{"instance":"fixture","version":"1"}',
                )
            else:
                code, mime, body = 401, "application/json", b"{}"
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.end_headers()
            self.wfile.write(body)

    return Fixture


def _slow_page(asked: Event, done: Event, *, dies: bool) -> type[BaseHTTPRequestHandler]:
    """`/slow` as on a slow line: its root arrives once `asked` is set, its picture not before the test is `done`.

    A line that `dies` answers the app's first question only.
    """

    class Slow(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/api/lifecycle":
                if dies and asked.is_set():
                    return
                asked.set()
                signed_in = self.headers.get("Authorization") == "Bearer fixture-value"
                body = b'{"instance":"fixture","version":"1"}' if signed_in else b"{}"
                self._start(200 if signed_in else 401, "application/json")
                self.wfile.write(body)
            elif self.path == "/":
                self._start(200, "text/html")
            elif self.path == "/rest":
                asked.set()
                self._start(200, "text/plain")
            elif self.path == "/slow":
                self._start(200, "text/html")
                self.wfile.write(b"<!doctype html><title>hz</title><!--" + b" " * 4096 + b"-->")
                self.wfile.flush()
                asked.wait(process_hang())
                self.wfile.write(b"<div id='root'></div><img src='/late.png'>")
                self.wfile.write(b"<script>localStorage.setItem('hz.device', 'fixture-value');")
                self.wfile.write(b"root.innerHTML = '<main data-testid=app-shell></main>'</script>")
            else:
                done.wait(process_hang())
                self._start(404, "text/plain")

        def _start(self, status: int, mime: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.end_headers()

    return Slow


@pytest.fixture(scope="module")
def switch_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("workspace-switch") / "probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-whole-module-optimization",  # one compiler process: less CPU time than one for each file
            "-swift-version",
            "6",
            "-parse-as-library",
            "apple/App/Endpoint.swift",
            "apple/App/BrowserNetwork.swift",
            "apple/App/WorkspaceSwitchPages.swift",
            "apple/tests/WorkspaceSwitchPagesTests.swift",
            "-o",
            str(binary),
        ],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=scaled(90),
    )
    return binary


@pytest.mark.parametrize("scenario", ["first-bytes", "signs-in-late"])
def test_a_page_on_its_way_is_asked_at_once_and_refused_only_when_it_has_arrived(
    switch_probe: Path, scenario: str
) -> None:
    asked, done = Event(), Event()
    late = scenario == "signs-in-late"
    if late:  # nothing to ask with at first: the probe lets the rest of the page come once it asks
        done.set()
    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), _slow_page(asked, done, dies=not late)) as server:
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            result = subprocess.run(
                [str(switch_probe), scenario, f"http://127.0.0.1:{server.server_port}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=process_hang(),
            )
        finally:
            done.set()
            server.shutdown()
    assert result.returncode == 0, result.stderr


def test_the_app_asks_once_for_each_page_as_soon_as_its_first_bytes_are_here() -> None:
    navigation = (Path(__file__).resolve().parents[2] / "apple/App/Navigation.swift").read_text()
    committed = navigation.split("didCommit navigation:", 1)[1].split("func webView(", 1)[0]
    assert "if requiresVerification() { verify(webView, navigation) }" in committed
    finished = navigation.split("didFinish navigation:", 1)[1].split("private func verify(", 1)[0]
    assert finished.index("if verifying === navigation {") < finished.index("verify(webView, navigation)")
    failed = navigation.split("didFail navigation:", 1)[1].split("func webView", 1)[0]
    assert failed.index("verifying = nil") < failed.index("pageFailed(")


def test_late_lifecycle_results_follow_the_current_document_authority(switch_probe: Path) -> None:
    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), _handler(200)) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            subprocess.run(
                [str(switch_probe), "rotated-lifecycle", f"http://127.0.0.1:{server.server_port}"],
                check=True,
                timeout=process_hang(),
            )
        finally:
            server.shutdown()
            worker.join()


def test_authenticated_recovery_keeps_the_same_draft_route_and_does_not_repeat_writes(switch_probe: Path) -> None:
    outcomes = [200, 503, 503, 200]
    requests: list[str] = []
    with LoopbackThreadingHTTPServer(
        ("127.0.0.1", 0), _handler(200, lifecycle_statuses=outcomes, requests=requests)
    ) as server:
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            subprocess.run(
                [str(switch_probe), "recover-draft", f"http://127.0.0.1:{server.server_port}"],
                check=True,
                timeout=process_hang(),
            )
        finally:
            server.shutdown()
    assert not outcomes
    assert set(requests) == {"GET"}


@pytest.mark.timeout(75)  # The page has to fall asleep first.
@pytest.mark.parametrize("scenario", ["renew-session", "renew-asleep"])
def test_a_new_session_reaches_the_open_page_without_a_reload(switch_probe: Path, scenario: str) -> None:
    """Also a page WebKit suspended because nobody sees it, as behind the locked screen of 22 December."""
    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), _handler(200)) as server:
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            result = subprocess.run(
                [str(switch_probe), scenario, f"http://127.0.0.1:{server.server_port}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=process_hang(),
            )
        finally:
            server.shutdown()
    assert result.returncode == 0, result.stderr
    slept = int(result.stdout.split("SLEPT ", 1)[1].split(" ", 1)[0])
    if scenario == "renew-asleep" and slept < 5_000:
        pytest.skip(f"WebKit did not suspend the hidden page here (longest pause {slept} ms)")


@pytest.mark.parametrize(
    "scenario",
    [
        "second-key",  # 24 December (9iq5n): the check was content with the second key while the page used the first
        "app-use",  # asked before the app restarts itself while another computer is in its window
    ],
)
def test_the_app_asks_the_open_page_itself(switch_probe: Path, scenario: str) -> None:
    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), _handler(200)) as server:
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            result = subprocess.run(
                [str(switch_probe), scenario, f"http://127.0.0.1:{server.server_port}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=process_hang(),
            )
        finally:
            server.shutdown()
    assert result.returncode == 0, result.stderr


def test_remote_monitor_confirms_loss_suspends_and_discards_late_results(switch_probe: Path) -> None:
    subprocess.run([str(switch_probe), "remote-monitor"], check=True, timeout=process_hang())


@pytest.mark.parametrize("scenario", ["switch", "empty-shell", "first-open"])
def test_failed_switch_preserves_live_draft_and_success_reuses_verified_tab(switch_probe: Path, scenario: str) -> None:
    with ExitStack() as stack:
        origins = []
        for status in (200, 200, 401, 503, 0, 299, 200, 403, 404):
            server = stack.enter_context(LoopbackThreadingHTTPServer(("127.0.0.1", 0), _handler(status)))
            Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
            stack.callback(server.shutdown)
            origins.append(f"http://127.0.0.1:{server.server_port}")
        result = subprocess.run(
            [str(switch_probe), scenario, *origins], capture_output=True, text=True, check=False, timeout=scaled(60)
        )
    assert result.returncode == 0, result.stderr
    if scenario == "switch":
        retryable = "PASS: an unreachable host stays retryable; only a host that answered 404 is a wrong address"
        assert retryable in result.stdout


def test_promoted_mac_tab_resends_unchanged_titlebar_geometry() -> None:
    root = Path(__file__).resolve().parents[2] / "apple/App"
    source = (root / "WorkspaceView.swift").read_text()
    drag = source.split('private static let windowDragScript = """', 1)[1].split('"""', 1)[0]
    promoted = (root / "Navigation.swift").read_text().split("await WorkspaceWebSession.verify", 1)[1]
    assert "windowChanged()" in promoted.split("} else if endpoint.", 1)[0]
    harness = """
        const assert = require("node:assert/strict");
        const events = {};
        let frames = [], deliveries = 0, selected = false;
        globalThis.window = globalThis;
        globalThis.webkit = {messageHandlers: {heinzelDrag: {postMessage: () => {
            deliveries++;
            return selected ? Promise.resolve() : Promise.reject(Error("Staged"));
        }}}};
        globalThis.document = {querySelectorAll: () => [],
            documentElement: {clientWidth: 800, hasAttribute: () => false},
            fonts: {ready: Promise.resolve()}};
        globalThis.ResizeObserver = globalThis.MutationObserver = class { observe() {} disconnect() {} };
        globalThis.addEventListener = (name, action) => { events[name] = action; };
        globalThis.requestAnimationFrame = action => frames.push(action);
        const draw = () => { const next = frames; frames = []; next.forEach(action => action()); };
    """
    probe = """
        draw();
        assert.equal(deliveries, 1);
        events.resize();
        draw();
        assert.equal(deliveries, 1);
        selected = true;
        events["heinzel-window-change"]();
        draw();
        assert.equal(deliveries, 2);
    """
    subprocess.run(["node", "-e", harness + drag + probe], check=True, timeout=process_hang())


def test_a_staged_page_keeps_its_background_for_when_it_becomes_current() -> None:
    # WebKit reports a page's colour while it is still staged and does not repeat it on promotion.
    source = (Path(__file__).resolve().parents[2] / "apple/App/HeinzelApp.swift").read_text()
    report = source.split("appearance: { color in", 1)[1].split("})", 1)[0]
    assert "workspaceBackgrounds[revision] = color" in report
    assert "guard" not in report
    assert "workspaceBackgrounds[loadRevision]" in source
