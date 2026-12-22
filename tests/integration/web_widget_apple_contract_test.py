"""Opt-in cross-check of native fenced recovery against the actual Core routes."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heinzel.heads import web
from heinzel.modules.system.client._devices import Devices, digest
from heinzel.testing import process_hang, scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

pytestmark = pytest.mark.integration


def test_cancelled_issue_race_replans_and_replays_revoke(make_kernel, tmp_path):
    harness = os.environ.get("HZ_WIDGET_FENCED_HARNESS")
    if not harness:
        pytest.skip("Set HZ_WIDGET_FENCED_HARNESS to the separately built native test harness")
    root = tmp_path / "native-race"
    root.mkdir()
    devices = Devices(tmp_path / "devices-race")
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token="widget-race-session", devices=devices, static=None),
        base_url="http://127.0.0.1:8000",
    )
    paired = client.post("/api/_web/device", headers={"Authorization": "Bearer widget-race-session"}, json={}).json()
    headers = {"Authorization": f"Bearer {paired['token']}"}
    fingerprint = hashlib.sha256(f"heinzel-widget-pair-v1|https://example.test|{paired['token']}".encode()).hexdigest()

    def native(operation, *arguments):
        return subprocess.run(
            [harness, str(root), operation, *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=process_hang(),
        ).stdout.strip()

    assert native("prepare-paired", fingerprint) == "prepared"
    initial = client.post("/api/_web/widget-fence", headers=headers)
    assert initial.status_code == 200
    (root / "status.json").write_text(initial.text)
    issue = json.loads(base64.b64decode(native("bind")))
    secret = json.loads(next(root.glob("pending-*")).read_bytes())["secret"]
    assert native("cancel") == "cancelled"
    first_revoke = base64.b64decode(native("recovery-plan", fingerprint))
    # The previously admitted issue wins after cancellation; the first revoke loses.
    issued = client.post("/api/_web/widget-fenced-credential", headers=headers, json=issue)
    assert issued.status_code == 200
    assert client.post("/api/_web/widget-fenced-credential", headers=headers, content=first_revoke).status_code == 409
    (root / "recovery-request.json").write_bytes(first_revoke)
    (root / "status.json").write_text(client.post("/api/_web/widget-fence", headers=headers).text)
    next_revoke = base64.b64decode(native("recovery-conflict", fingerprint))
    assert next_revoke != first_revoke
    next_revoke_body = json.loads(next_revoke)
    assert next_revoke_body["operation"] == "revoke"
    assert next_revoke_body["commitment"] is None
    assert next_revoke_body["attempt"] != json.loads(first_revoke)["attempt"]
    assert next_revoke_body["revision"] == issued.json()["revision"]
    committed = client.post("/api/_web/widget-fenced-credential", headers=headers, content=next_revoke)
    assert committed.status_code == 200
    # Lose the committed response and restart the native process; replay must be exact.
    (root / "status.json").write_text(client.post("/api/_web/widget-fence", headers=headers).text)
    replay = base64.b64decode(native("recovery-plan", fingerprint))
    assert replay == next_revoke
    receipt = client.post("/api/_web/widget-fenced-credential", headers=headers, content=replay)
    assert receipt.status_code == 200
    assert receipt.json() == committed.json()
    (root / "recovery-request.json").write_bytes(replay)
    (root / "receipt.json").write_text(receipt.text)
    assert native("recovery-receipt", fingerprint) == "recorded"
    assert native("recovery-finish", fingerprint) == "recovered"
    assert not (root / "catalog.sqlite.enrollment-pending").exists()
    widget = {"Authorization": f"Bearer {secret}", "X-Hz-Workspace-Id": initial.json()["workspace_id"]}
    assert client.get("/api/_web/widget-snapshot", headers=widget).status_code == 401


def test_native_fenced_retry_after_lost_core_reply(make_kernel, tmp_path):
    harness = os.environ.get("HZ_WIDGET_FENCED_HARNESS")
    if not harness:
        pytest.skip("Set HZ_WIDGET_FENCED_HARNESS to the separately built native test harness")
    root = tmp_path / "native"
    root.mkdir()
    devices = Devices(tmp_path / "devices")
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token="widget-contract-session", devices=devices, static=None),
        base_url="http://127.0.0.1:8000",
    )
    session = {"Authorization": "Bearer widget-contract-session"}
    paired = client.post("/api/_web/device", headers=session, json={}).json()
    headers = {"Authorization": f"Bearer {paired['token']}"}

    def native(operation, *arguments):
        result = subprocess.run(
            [harness, str(root), operation, *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=process_hang(),
        )
        return result.stdout.strip()

    assert native("prepare") == "prepared"
    first_status = client.post("/api/_web/widget-fence", headers=headers)
    assert first_status.status_code == 200
    (root / "status.json").write_text(first_status.text)
    request = json.loads(base64.b64decode(native("bind")))
    committed = client.post("/api/_web/widget-fenced-credential", headers=headers, json=request)
    assert committed.status_code == 200
    # The first committed reply is lost; a fresh process must replay the exact request.
    (root / "status.json").write_text(client.post("/api/_web/widget-fence", headers=headers).text)
    replay_request = json.loads(base64.b64decode(native("bind")))
    assert replay_request == request
    replay = client.post("/api/_web/widget-fenced-credential", headers=headers, json=replay_request)
    assert replay.status_code == 200
    assert replay.json() == committed.json()
    (root / "receipt.json").write_text(replay.text)
    # Another restart completes locally from the persisted receipt: no new Core call.
    assert native("record") == "recorded"
    (root / "receipt.json").unlink()
    assert native("complete-saved") == "installed"
    assert native("verify", request["commitment"]) == "verified"
    fixture_credential = json.loads((root / "active").read_bytes())
    widget_token = fixture_credential["token"]
    assert digest(widget_token) == request["commitment"]
    assert widget_token not in devices.path.read_text()
    widget_headers = {
        "Authorization": f"Bearer {widget_token}",
        "X-Hz-Workspace-Id": first_status.json()["workspace_id"],
    }
    assert client.get("/api/_web/widget-snapshot", headers=widget_headers).status_code == 200


def assert_script_revoke(webkit, receipt, root, client):
    issued = json.loads(receipt)
    widget_token = json.loads((root / "active").read_bytes())["token"]
    widget = {"Authorization": f"Bearer {widget_token}", "X-Hz-Workspace-Id": issued["workspace_id"]}
    assert client.get("/api/_web/widget-snapshot", headers=widget).status_code == 200
    revoke = {
        "epoch": issued["epoch"],
        "revision": issued["revision"],
        "attempt": "f" * 32,
        "operation": "revoke",
        "commitment": None,
    }
    revoked = json.loads(webkit("mutate", json.dumps(revoke)))
    assert revoked["operation"] == "revoke"
    assert revoked["expires_at"] is None
    assert json.loads(webkit("mutate", json.dumps(revoke))) == revoked
    assert client.get("/api/_web/widget-snapshot", headers=widget).status_code == 401


def test_native_script_and_core_recover_lost_reply(make_kernel, tmp_path):
    harness = os.environ.get("HZ_WIDGET_FENCED_HARNESS")
    source = os.environ.get("HZ_WIDGET_ENROLLMENT_SOURCE")
    node = shutil.which("node")
    if not harness or not source or not node:
        pytest.skip("Native harness, enrollment source and Node are required for the cross-check")
    root = tmp_path / "native"
    root.mkdir()
    devices = Devices(tmp_path / "devices")
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token="widget-script-session", devices=devices, static=None),
        base_url="http://127.0.0.1:8000",
    )
    paired = client.post("/api/_web/device", headers={"Authorization": "Bearer widget-script-session"}, json={}).json()
    swift = Path(source).read_text(encoding="utf-8")
    script = swift.split('static let script = """', 1)[1].split('        """', 1)[0]

    class Bridge(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            response = client.post(
                self.path,
                content=self.rfile.read(length),
                headers={
                    "Authorization": self.headers.get("Authorization", ""),
                    "Content-Type": self.headers.get("Content-Type", "application/json"),
                },
            )
            self.send_response(response.status_code)
            self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
            self.end_headers()
            self.wfile.write(response.content)

        def log_message(self, *_args):
            return

    bridge = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Bridge)
    thread = threading.Thread(target=bridge.serve_forever, daemon=True)
    thread.start()
    runner = """
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
const {webcrypto, createHash} = require('node:crypto');
globalThis.crypto = webcrypto;
const script = Buffer.from(process.argv[1], 'base64').toString('utf8');
const [device, bridge, operation, payload] = process.argv.slice(2);
globalThis.location = {origin:'https://example.test'};
globalThis.localStorage = {getItem: key => key === 'hz.device' ? device : null};
const realFetch = globalThis.fetch;
globalThis.fetch = (path, options) => realFetch(bridge + path, options);
const fingerprint = createHash('sha256').update('heinzel-widget-pair-v1|https://example.test|' + device).digest('hex');
new AsyncFunction('origin','operation','payload','expectedFingerprint',script)('https://example.test',operation,payload,fingerprint)
  .then(value => process.stdout.write(JSON.stringify(value))).catch(() => process.exit(1));
"""

    def native(operation, *arguments):
        return subprocess.run(
            [harness, str(root), operation, *arguments],
            check=True,
            capture_output=True,
            text=True,
            timeout=process_hang(),
        ).stdout.strip()

    def webkit(operation, payload=""):
        address = f"http://127.0.0.1:{bridge.server_port}"
        result = subprocess.run(
            [
                node,
                "-e",
                runner,
                base64.b64encode(script.encode()).decode(),
                paired["token"],
                address,
                operation,
                payload,
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=process_hang(),
        )
        value = json.loads(result.stdout)
        assert value["state"] == "ok"
        assert paired["token"] not in result.stdout
        return value["body"]

    try:
        assert native("prepare") == "prepared"
        (root / "status.json").write_text(webkit("negotiate"))
        first = base64.b64decode(native("bind")).decode()
        committed = webkit("mutate", first)  # Deliberately lose the first reply.
        (root / "status.json").write_text(webkit("negotiate"))
        replay = base64.b64decode(native("bind")).decode()
        assert replay == first
        receipt = webkit("mutate", replay)
        assert json.loads(receipt) == json.loads(committed)
        (root / "receipt.json").write_text(receipt)
        assert native("complete") == "installed"
        assert native("verify", json.loads(first)["commitment"]) == "verified"
        assert_script_revoke(webkit, receipt, root, client)
    finally:
        bridge.shutdown()
        thread.join(timeout=scaled(5))
        bridge.server_close()
