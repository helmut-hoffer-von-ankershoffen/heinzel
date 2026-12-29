"""Exercise the Mac app's foreground service without opening a window."""

import os
import platform
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.heads import _compose
from heinzel.modules.system.lifecycle._web_support import BRIDGE_REFUSED
from heinzel.testing import process_hang, scaled

pytestmark = [
    pytest.mark.integration,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="The Swift service uses macOS AppKit"),
]
ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "apple" / "App"

CHILD = """\
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.environ["HEINZEL_PROBE_REPO"])
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

mode = os.environ["HEINZEL_PROBE_MODE"]
update = mode.startswith("bridge-update") or mode == "agents-kept"
updated = os.path.exists("updated")  # before the call is written down: the probe goes on then
with open("argv", "a") as calls:
    calls.write(" ".join(sys.argv[1:]) + "\\n")
if mode.startswith("bridge-") and sys.argv[1:] == ["attach", "--cookie-bridge-token-stdin"]:
    if mode == "bridge-old" or (mode == "bridge-update-hz" and not updated):
        # An hz from before the option: a usage error, nothing read, nothing registered.
        sys.stderr.write("Usage: hz ui attach [OPTIONS]\\nNo such option: --cookie-bridge-token-stdin\\n")
        exit(2)
    if mode == "bridge-refused" or (update and not updated):
        # hz attached, but the place is taken, as by the app's own connection that just came back, or not known yet.
        sys.stderr.write(os.environ["HEINZEL_PROBE_REFUSED"] + "\\n")
    with open("offered", "w") as offered:
        offered.write(sys.stdin.readline() + ("HZ_CALLER set" if "HZ_CALLER" in os.environ else "no HZ_CALLER"))
elif mode.startswith("agents-") and "--cookie-bridge-token-stdin" in sys.argv:
    if "--tabs-bridge-token-stdin" in sys.argv:
        if mode == "agents-old":  # an hz with the first option only
            sys.stderr.write("Usage: hz ui attach [OPTIONS]\\nNo such option: --tabs-bridge-token-stdin\\n")
            exit(2)
        if mode == "agents-kept" and not os.path.exists("quit"):
            sys.stderr.write(os.environ["HEINZEL_PROBE_KEPT"] + "\\n")
    with open("offered", "w") as offered:
        offered.write(sys.stdin.read())
elif sys.argv[1:] != ["attach"]:
    exit(2)  # anything but `hz ui attach`, such as `serve --port 0`, is refused
if mode == "eof":
    os.write(1, b"unfinished line")
    exit(0)
if mode == "oversized":
    os.write(1, b"x" * 4097)
    exit(0)

token = "x" * 43
if update and os.path.exists("listener.port"):
    if mode == "bridge-update-failing" and not updated:
        exit(1)
    with open("listener.port") as listener:
        port = listener.read().strip()
    print(f"http://127.0.0.1:{port}/#token=" + ("y" * 43 if updated else token))
    exit(0)
if mode in {"backoff", "renew", "follow"} and os.path.exists("listener.port"):
    # A later explicit attach supplies a new launch token for the existing listener.
    with open("listener.port") as listener:
        port = listener.read().strip()
    with open("rotation", "w"):
        pass
    print(f"http://127.0.0.1:{port}/#token=" + "y" * 43)
    exit(0)

answered = []
class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.do_GET()

    def do_GET(self):
        now = update and os.path.exists("updated")  # another process of the service, with a session of its own
        rotated = mode in {"backoff", "renew", "follow"} and os.path.exists("rotation")
        accepted = "y" * 43 if now or rotated else token
        if "/update-status" in self.path:
            with open("asked", "a") as record:
                record.write(f"{self.command} {self.path}\\n")
        if self.headers.get("Authorization") != "Bearer " + accepted:
            self.send_error(401)
            return
        answered.append(self.path)
        if mode == "prepare":
            with open("probes", "a") as record:
                record.write("checked\\n")
        if mode == "flaky" and self.path == "/api/lifecycle" and len(answered) in {2, 3}:
            self.send_error(503)  # two failed probes during a restart, then it answers again
            return
        if "/update-status" in self.path:
            with open("answer") as answer:
                status, _, body = answer.read().partition(" ")
            if status == "0":  # the connection ends without an answer
                self.close_connection = True
                return
            self.send_response(int(status))
            self.end_headers()
            self.wfile.write(body.encode())
            return
        if self.path == "/api/lifecycle":
            # The first response attaches. Then exercise the four failure cases and recover.
            if mode == "lifecycle-errors" and 2 <= len(answered) <= 5:
                status, body = [(401, b""), (403, b""), (503, b""), (200, b"{}")][len(answered) - 2]
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(200)
            self.end_headers()
            name = b"after" if now else b"fixture"
            self.wfile.write(b'{"instance":"' + name + b'","version":"1.0","restartable":true}')
        else:
            self.send_error(404)

# The owned service: not a child of the app. The attach command forks it off, prints its link and exits.
server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
if update or mode in {"backoff", "renew", "follow"}:
    with open("listener.port", "w") as listener:
        listener.write(str(server.server_port))
service = os.fork()
if service == 0:
    os.setsid()
    signal.alarm(20)
    server.serve_forever()
    os._exit(0)
with open("service.pid", "w") as record:
    record.write(str(service))
os.write(1, f"http://127.0.0.1:{server.server_port}/#token={token}\\n".encode())
exit(1 if mode == "fails" else 0)
"""


PROBES = {
    "lost",
    "flaky",
    "overlap",
    "backoff",
    "prepare",
    "lifecycle-errors",
    "continuity",
    "page-authorization",
    "renew",
    "follow",
    "bridge-old",
    "bridge-new",
    "bridge-refused",
    "bridge-update-service",
    "bridge-update-hz",
    "bridge-update-failing",
    "agents-new",
    "agents-old",
    "agents-kept",
}


@pytest.fixture(scope="module")
def local_service_probe(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if int(platform.mac_ver()[0].partition(".")[0]) < 15:
        pytest.skip("The Swift desktop app requires macOS 15 or later")
    probe = tmp_path_factory.mktemp("apple-local-service") / "probe"
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-swift-version",
            "6",
            "-D",
            "DEBUG",
            "-target",
            f"{platform.machine()}-apple-macosx15.0",
            *(
                str(APP / f"{name}.swift")
                for name in (
                    "Endpoint",
                    "BrowserNetwork",
                    "WorkspaceStarter",
                    "WhereIAm",
                    "NamedPlaces",
                    "LocalService",
                )
            ),
            str(ROOT / "tests" / "fixtures" / "apple-local-service.swift"),
            "-o",
            str(probe),
        ],
        check=True,
        timeout=scaled(55),
    )
    return probe


@pytest.mark.timeout(75)  # Includes a cold Swift compiler and SDK module cache.
@pytest.mark.parametrize(
    "mode",
    [
        "attach",
        "lost",
        "flaky",
        "overlap",
        "backoff",
        "prepare",
        "continuity",
        "fails",
        "eof",
        "oversized",
        "lifecycle-errors",
        "page-authorization",
        "renew",
        "follow",
        "bridge-old",
        "bridge-new",
        "bridge-refused",
        "bridge-update-service",
        "bridge-update-hz",
        "bridge-update-failing",
        "agents-new",
        "agents-old",
        "agents-kept",
    ],
)
def test_mac_app_attaches_to_the_owned_service_and_never_spawns_or_stops_one(
    local_service_probe: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    # LocalService passes "ui" as the first argument, so Python runs this fixture file.
    (tmp_path / "ui").write_text(CHILD, encoding="utf-8")
    monkeypatch.setenv("HZ_SPIKE_CLI", sys.executable)
    monkeypatch.setenv("HEINZEL_PROBE_MODE", mode)
    monkeypatch.setenv("HEINZEL_PROBE_REFUSED", BRIDGE_REFUSED)
    monkeypatch.setenv("HEINZEL_PROBE_KEPT", _compose._TABS_KEPT)
    monkeypatch.setenv("HEINZEL_PROBE_REPO", str(ROOT))
    if mode == "follow":
        monkeypatch.setenv("HZ_SPIKE_FOLLOW", "1")  # as in an app hz installed
    try:
        subprocess.run(
            [str(local_service_probe), {"attach": "open"}.get(mode, mode if mode in PROBES else "refuse")],
            cwd=tmp_path,
            check=True,
            timeout=process_hang(),
        )
        # Loss and explicit reattachment after rotation need a second attach. Concurrent starts share one.
        expected_attaches = {"lost": 2, "backoff": 2, "renew": 4, "follow": 2}.get(mode, 1)
        offering = "attach --cookie-bridge-token-stdin\n"
        both = "attach --cookie-bridge-token-stdin --tabs-bridge-token-stdin\n"
        expected = {
            # The bridge is offered with an option of its own; an hz that does not know it gets the plain attach.
            "bridge-old": offering + "attach\n",
            "bridge-new": offering,
            "bridge-refused": offering,
            # hz was updated under the app: once more to the old service, and once to the one after it.
            "bridge-update-service": offering * 3,
            "bridge-update-hz": (offering + "attach\n") * 2 + offering,
            "bridge-update-failing": offering * 5,
            # The second token has an option of its own; an hz with the first alone gets that one.
            "agents-new": both,
            "agents-old": both + offering,
            # Another app has the tabs: once more, and later once after that app was quit.
            "agents-kept": both * 3,
        }.get(mode, "attach\n" * expected_attaches)
        assert (tmp_path / "argv").read_text(encoding="utf-8") == expected
        if mode == "follow":
            asked = (tmp_path / "asked").read_text(encoding="utf-8").splitlines()
            restart = "POST /api/update-status/desktop?automatic=true&background=true"
            assert asked.count(restart) == 3, "one refused, one accepted, one whose answer was lost, and none twice"
            assert set(asked) == {"GET /api/update-status", "GET /api/update-status?app=away", restart}
        if mode in {
            "bridge-new",
            "bridge-refused",
        }:
            # The token on stdin, and no label in the environment that an install would refuse.
            assert (tmp_path / "offered").read_text(encoding="utf-8") == "t" * 43 + "\nno HZ_CALLER"
        if mode.startswith("agents-"):
            tokens = "t" * 43 + "\n" + ("" if mode == "agents-old" else "a" * 43 + "\n")
            assert (tmp_path / "offered").read_text(encoding="utf-8") == tokens
        if mode.startswith("bridge-update"):
            attaches = expected.count(offering)
            assert (tmp_path / "offered").read_text(encoding="utf-8").startswith(str(attaches) * 43), "a new token each"
    finally:
        record = tmp_path / "service.pid"
        if record.exists():
            os.kill(int(record.read_text(encoding="utf-8")), signal.SIGTERM)  # the fixture's own service only
