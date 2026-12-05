"""The web head: only a paired device registers an action key, and only its signature reaches a device action."""

import hashlib
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from heinzel.heads import web
from heinzel.heads.web import _device_action as routes
from heinzel.modules.system.client._devices import Devices
from heinzel.modules.system.notify import _push
from heinzel.modules.system.notify._device_action import signed_headers
from heinzel.modules.system.notify._push import FEATURE, RelayAnswer, b64

pytestmark = pytest.mark.integration
TOKEN = "device-action-test-session"
DEVICE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
PATH = "/api/_web/device-action/reply"


class Relay:
    def __init__(self, *_: object) -> None:
        pass

    def put_route(self, *_: object) -> RelayAnswer:
        return RelayAnswer.SENT

    def delete_route(self, *_: object) -> RelayAnswer:
        return RelayAnswer.SENT


def _registration(action_key: str) -> dict[str, object]:
    return {
        "device": DEVICE,
        "name": "Test iPhone",
        "platform": "ios",
        "environment": "production",
        "topic": "team.example.app",
        "token": "ab" * 32,
        "public_key": b64(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()),
        "action_key": action_key,
        "action_scopes": ["notice.reply"],
    }


def _signed(key: ed25519.Ed25519PrivateKey, body: bytes, nonce: str) -> dict[str, str]:
    return signed_headers(key, DEVICE, "POST", PATH, body, int(time.time()), nonce)


def test_a_paired_device_registers_a_key_whose_signature_alone_reaches_an_action(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setattr(_push, "HttpRelay", Relay)
    ran: list[str] = []

    def run(device: _push.PushDevice, body: bytes) -> Response:
        ran.append(device.device)
        return JSONResponse({"body": body.decode()})

    monkeypatch.setitem(routes.ACTIONS, "reply", routes.DeviceAction("notice.reply", run))  # type: ignore[index]
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token=TOKEN, devices=Devices(tmp_path / "d"), static=None),
        base_url="http://127.0.0.1:8000",
    )
    session = {"Authorization": f"Bearer {TOKEN}"}
    key = ed25519.Ed25519PrivateKey.generate()
    registration = _registration(b64(key.public_key().public_bytes_raw()))
    refused = client.post("/api/system/notify/push-register", headers=session, json=registration)
    assert refused.status_code >= 400
    assert "paired device" in refused.text
    paired = client.post("/api/_web/device", headers=session, json={"name": "phone"}).json()
    device = {"Authorization": f"Bearer {paired['token']}"}
    registered = client.post("/api/system/notify/push-register", headers=device, json=registration)
    assert registered.status_code == 200, registered.text
    assert registered.json()["devices"][0]["actions"] == ["notice.reply"]

    body = b'{"text":"Yes"}'
    nonce = b64(hashlib.sha256(b"one").digest()[:16])
    answer = client.post(PATH, content=body, headers=_signed(key, body, nonce))
    assert answer.status_code == 200, answer.text
    assert ran == [DEVICE]
    assert client.post(PATH, content=body, headers=_signed(key, body, nonce)).status_code == 401, "once"
    assert client.post(PATH, content=body, headers=device).status_code == 401, "a bearer is no signature"
    client.delete("/api/_web/device", headers=device)  # unpair: the key goes with its parent
    fresh = b64(hashlib.sha256(b"two").digest()[:16])
    assert client.post(PATH, content=body, headers=_signed(key, body, fresh)).status_code == 401
    assert ran == [DEVICE]


def test_without_the_feature_the_route_is_not_there(make_kernel, tmp_path, monkeypatch):
    monkeypatch.delenv("HZ_FEATURES", raising=False)
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token=TOKEN, devices=Devices(tmp_path / "d"), static=None),
        base_url="http://127.0.0.1:8000",
    )
    assert client.post(PATH, content=b"{}").status_code == 404
