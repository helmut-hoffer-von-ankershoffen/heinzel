"""One shared sign-in can keep several installations' read-only widgets current independently."""

import secrets

import pytest
from fastapi.testclient import TestClient

from heinzel.heads import web
from heinzel.heads.web._attention import FEATURE as ATTENTION
from heinzel.heads.web._widget_cards import FEATURE
from heinzel.modules.system.client._devices import Devices, digest

pytestmark = pytest.mark.integration
SESSION = "fixture-session-token"
FENCE = "/api/_web/widget-cloud-fence"
CHANGE = "/api/_web/widget-cloud-fenced-credential"
SNAPSHOT = "/api/_web/widget-snapshot"
RENEW = "/api/_web/widget-renew"
INSTALLATION = "X-Hz-Widget-Installation"
PHONE = "a" * 32
TABLET = "b" * 32


@pytest.fixture
def world(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", f"{FEATURE},{ATTENTION}")
    devices = Devices(tmp_path / "devices")
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token=SESSION, devices=devices, static=None),
        base_url="http://127.0.0.1:8000",
    )
    shared, key = devices.pair_shared()
    return client, devices, shared.id, key


def installation(key, name):
    return {"Authorization": f"Bearer {key}", INSTALLATION: name}


def credential():
    return "hzw_" + secrets.token_urlsafe(32)


def mutation(fence, token=None):
    return {
        "epoch": fence["epoch"],
        "revision": fence["revision"],
        "attempt": secrets.token_hex(16),
        "operation": "issue" if token else "revoke",
        "commitment": digest(token) if token else None,
    }


def accepted(response):
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert "token" not in response.json()
    return response.json()


def enroll(client, headers):
    fence = accepted(client.post(FENCE, headers=headers))
    token = credential()
    body = mutation(fence, token)
    issued = accepted(client.post(CHANGE, headers=headers, json=body))
    assert issued["workspace_id"] == fence["workspace_id"]
    assert issued["attempt"] == body["attempt"]
    assert issued["revision"] != fence["revision"]
    return {"Authorization": f"Bearer {token}", "X-Hz-Workspace-Id": issued["workspace_id"]}


def renew(client, widget):
    fence = accepted(client.post(RENEW, headers=widget, json={"operation": "status"}))
    token = credential()
    issued = accepted(client.post(RENEW, headers=widget, json=mutation(fence, token)))
    assert issued["expires_at"]
    assert issued["open_by"]
    new = {**widget, "Authorization": f"Bearer {token}"}
    assert client.get(SNAPSHOT, headers=new).status_code == 200
    assert client.get(SNAPSHOT, headers=widget).status_code == 401
    return new


def test_each_installation_can_renew_and_revoke_its_own_widget(world):
    client, devices, shared, key = world
    phone, tablet = installation(key, PHONE), installation(key, TABLET)
    first, second = enroll(client, phone), enroll(client, tablet)
    assert [device.id for device in devices.paired()] == [shared]
    for widget in (first, second):
        assert client.get(SNAPSHOT, headers=widget).status_code == 200
        assert client.get(SNAPSHOT, headers={**widget, "X-Hz-Workspace-Id": "wrong"}).status_code == 401
        assert client.get("/api/system/notify/list", headers=widget).status_code == 401
        assert widget["Authorization"].split()[1] not in devices.path.read_text()
    renewed = renew(client, first)
    current = accepted(client.post(FENCE, headers=phone))
    revoke = mutation(current)
    assert client.post(CHANGE, headers=tablet, json=revoke).status_code == 409
    revoked = accepted(client.post(CHANGE, headers=phone, json=revoke))
    assert accepted(client.post(CHANGE, headers=phone, json=revoke)) == revoked
    assert client.get(SNAPSHOT, headers=renewed).status_code == 401
    assert client.post(RENEW, headers=renewed, json={"operation": "status"}).status_code == 401
    assert client.get(SNAPSHOT, headers=second).status_code == 200
    renew(client, second)


def test_rotating_then_ending_the_shared_sign_in_leaves_direct_pairings_alone(world):
    client, devices, shared, key = world
    _, separate = devices.pair("paired phone")
    paired = {"Authorization": f"Bearer {separate}"}
    old = accepted(client.post("/api/_web/widget-fence", headers=paired))
    direct = credential()
    accepted(client.post("/api/_web/widget-fenced-credential", headers=paired, json=mutation(old, direct)))
    reader = {"Authorization": f"Bearer {direct}", "X-Hz-Workspace-Id": old["workspace_id"]}
    phone, tablet = installation(key, PHONE), installation(key, TABLET)
    first, second = enroll(client, phone), enroll(client, tablet)
    previous = accepted(client.post(FENCE, headers=phone))
    device, replacement = devices.pair_shared()
    assert device.id == shared
    assert devices.let_go(key)
    assert client.post(FENCE, headers=phone).status_code == 401
    new = installation(replacement, PHONE)
    assert accepted(client.post(FENCE, headers=new)) == previous
    assert client.get(SNAPSHOT, headers=first).status_code == 200
    assert client.get(SNAPSHOT, headers=second).status_code == 200
    devices.revoke(shared)
    assert client.post(FENCE, headers=new).status_code == 401
    assert client.post(CHANGE, headers=new, json=mutation(previous, credential())).status_code == 401
    for widget in (first, second):
        assert client.get(SNAPSHOT, headers=widget).status_code == 401
        assert client.post(RENEW, headers=widget, json={"operation": "status"}).status_code == 401
    assert client.get(SNAPSHOT, headers=reader).status_code == 200
    renew(client, reader)


def test_replaying_a_completed_attempt_is_safe_but_stale_or_changed_requests_conflict(world):
    client, _, _, key = world
    phone = installation(key, PHONE)
    fence = accepted(client.post(FENCE, headers=phone))
    token = credential()
    body = mutation(fence, token)
    issued = accepted(client.post(CHANGE, headers=phone, json=body))
    assert accepted(client.post(CHANGE, headers=phone, json=body)) == issued
    for conflict in ({**body, "commitment": digest(credential())}, mutation(fence)):
        assert client.post(CHANGE, headers=phone, json=conflict).status_code == 409
    widget = {"Authorization": f"Bearer {token}", "X-Hz-Workspace-Id": issued["workspace_id"]}
    assert client.get(SNAPSHOT, headers=widget).status_code == 200


def test_both_cloud_routes_require_the_shared_sign_in_and_a_valid_installation(world):
    client, devices, _, key = world
    _, direct = devices.pair("other")
    phone = installation(key, PHONE)
    widget = enroll(client, phone)
    fence = accepted(client.post(FENCE, headers=phone))
    for route, body in ((FENCE, None), (CHANGE, mutation(fence))):
        for headers in ({INSTALLATION: PHONE}, {**widget, INSTALLATION: PHONE}):
            assert client.post(route, headers=headers, json=body).status_code == 401
        for other in (SESSION, direct):
            assert client.post(route, headers=installation(other, PHONE), json=body).status_code == 403
        for bad in (None, "", "a" * 31, "a" * 33, "g" * 32, PHONE.upper()):
            headers = {"Authorization": phone["Authorization"]}
            if bad is not None:
                headers[INSTALLATION] = bad
            assert client.post(route, headers=headers, json=body).status_code == 403
    assert client.get(SNAPSHOT, headers=widget).status_code == 200
