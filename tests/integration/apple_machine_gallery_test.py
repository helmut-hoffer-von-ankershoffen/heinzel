"""The machine gallery of the native apps: which workspaces a page may read, and what each answers."""

import contextlib
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread

import pytest

from heinzel.testing import scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "darwin", reason="Requires WebKit")
def test_the_machine_gallery_reads_only_for_the_owners_pages(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    probe = tmp_path / "machine-gallery"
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
            "apple/App/WorkspaceDirectory.swift",
            "apple/App/WorkspaceDirectoryRow.swift",
            "apple/tests/MachineGalleryTests.swift",
            "-o",
            str(probe),
        ],
        cwd=root,
        check=True,
        timeout=scaled(90),
    )

    class Workspace(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # A hostile workspace: more than the app takes, with and without saying how much.
            for letter, declared in (("c", True), ("d", False)):
                if self.headers.get("Authorization") == "Bearer " + letter * 40:
                    body = b" " * 200_000
                    self.send_response(200)
                    if declared:
                        self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    with contextlib.suppress(ConnectionError):
                        self.wfile.write(body)
                    return
            if self.headers.get("Authorization") != "Bearer " + "a" * 40:
                self.send_response(401)
                self.end_headers()
                return
            # An older workspace knows no such widget; this one has the status item only.
            found = self.path.startswith("/api/system/ui/status?item=resource")
            self.send_response(200 if found else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            line = {"text": "CPU: 7%", "tone": "neutral", "effect": {"kind": "open", "url": "https://x.example.test"}}
            entry = {"id": "resource:machine", "item": {"text": "Computer resources", "detail": [line]}}
            self.wfile.write(json.dumps([entry] if found else {}).encode())

        def log_message(self, _format: str, *args: object) -> None:
            pass

    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), Workspace) as server:
        Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            result = subprocess.run(
                [str(probe), f"http://127.0.0.1:{server.server_port}"],
                capture_output=True,
                text=True,
                check=False,
                timeout=scaled(60),
            )
            assert result.returncode == 0, result.stdout + result.stderr
            assert "PASS: an added workspace signs in with what its page stored" in result.stdout
        finally:
            server.shutdown()
