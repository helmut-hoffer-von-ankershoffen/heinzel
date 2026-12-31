"""Fenced issuance is idempotent, pairing-bound and never stores raw widget tokens."""

import json
import os
import secrets
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from heinzel import HeinzelError
from heinzel.heads import web
from heinzel.heads.web._attention import FEATURE as ATTENTION
from heinzel.heads.web._widget_cards import FEATURE
from heinzel.modules.system.client._devices import Devices, digest
from heinzel.modules.system.client._widget_fence import FenceConflictError, Request
from heinzel.modules.system.client._widget_slots import MAX_INSTALLATIONS
from heinzel.testing import scaled

pytestmark = pytest.mark.integration
SESSION = "fixture-session-token"


def test_fenced_api_replay_and_legacy_rejection(make_kernel, tmp_path):
    devices = Devices(tmp_path / "devices")
    client = TestClient(
        web.build(make_kernel(builtins=True), port=8000, token=SESSION, devices=devices, static=None),
        base_url="http://127.0.0.1:8000",
    )
    session = {"Authorization": f"Bearer {SESSION}"}
    assert client.post("/api/_web/widget-fence", headers=session).status_code == 403
    paired = client.post("/api/_web/device", headers=session, json={}).json()
    headers = {"Authorization": f"Bearer {paired['token']}"}
    old = client.post("/api/_web/widget-credential", headers=headers).json()
    fence_response = client.post("/api/_web/widget-fence", headers=headers)
    assert fence_response.status_code == 200
    fence = fence_response.json()
    assert client.post("/api/_web/widget-credential", headers=headers).status_code == 403
    assert client.delete("/api/_web/widget-credential", headers=headers).status_code == 409
    old_headers = {"Authorization": f"Bearer {old['token']}", "X-Hz-Workspace-Id": old["workspace_id"]}
    assert client.get("/api/_web/widget-snapshot", headers=old_headers).status_code == 401
    secret = "hzw_" + "x" * 43
    payload = {
        "epoch": fence["epoch"],
        "revision": fence["revision"],
        "attempt": "a" * 32,
        "operation": "issue",
        "commitment": digest(secret),
    }
    issued = client.post("/api/_web/widget-fenced-credential", headers=headers, json=payload)
    assert issued.status_code == 200
    assert issued.headers["cache-control"] == "no-store"
    assert client.post("/api/_web/widget-fenced-credential", headers=headers, json=payload).json() == issued.json()
    assert (
        client.post(
            "/api/_web/widget-fenced-credential", headers=headers, json={**payload, "commitment": "b" * 64}
        ).status_code
        == 409
    )
    assert secret not in devices.path.read_text()
    widget = {"Authorization": f"Bearer {secret}", "X-Hz-Workspace-Id": fence["workspace_id"]}
    assert client.get("/api/_web/widget-snapshot", headers=widget).status_code == 200
    assert client.post("/api/_web/widget-fenced-credential", headers=widget, json=payload).status_code == 401
    assert client.post("/api/_web/widget-fenced-credential", headers=headers, content=b"x" * 4097).status_code == 413
    revoke = {
        "epoch": fence["epoch"],
        "revision": issued.json()["revision"],
        "attempt": "c" * 32,
        "operation": "revoke",
        "commitment": None,
    }
    revoked = client.post("/api/_web/widget-fenced-credential", headers=headers, json=revoke)
    assert revoked.status_code == 200
    assert client.post("/api/_web/widget-fenced-credential", headers=headers, json=revoke).json() == revoked.json()
    assert client.get("/api/_web/widget-snapshot", headers=widget).status_code == 401
    assert client.post("/api/_web/widget-fenced-credential", headers=headers, json=payload).status_code == 409


def test_competing_mutations_have_one_winner_and_corrupt_fence_fails_closed(tmp_path):
    devices = Devices(tmp_path / "devices")
    device, paired_token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert fence is not None
    operations = [Request(fence.epoch, fence.revision, value * 32, "issue", value * 64) for value in ("a", "b")]

    def run(request):
        try:
            return devices.widget_fence_mutate(device.id, paired_token, "owner", request)
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(run, operations))
    assert sum(result is not None for result in outcomes) == 1
    data = json.loads(devices.path.read_text())
    del data[0]["widget_fence"]
    devices.path.write_text(json.dumps(data))
    with pytest.raises(HeinzelError):
        devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert devices.widget_issue(device.id, "owner") is None


@pytest.mark.parametrize("winner", ["issue", "revoke"])
def test_recovery_revoke_fences_delayed_issue_and_replays_exactly(tmp_path, winner):
    devices = Devices(tmp_path / "devices")
    device, token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, token, "owner")
    assert fence is not None
    secret = "hzw_" + "x" * 43
    issue = Request(fence.epoch, fence.revision, "a" * 32, "issue", digest(secret))
    revoke = Request(fence.epoch, fence.revision, "c" * 32, "revoke", None)
    first, delayed = (issue, revoke) if winner == "issue" else (revoke, issue)
    result = devices.widget_fence_mutate(device.id, token, "owner", first)
    assert result is not None
    with pytest.raises(FenceConflictError):
        devices.widget_fence_mutate(device.id, token, "owner", delayed)
    restarted = Devices(devices.directory)
    assert restarted.widget_fence_mutate(device.id, token, "owner", first) == result
    status = restarted.widget_fence_negotiate(device.id, token, "owner")
    assert status is not None
    assert status.revision != fence.revision
    assert (restarted.widget_check(secret, "owner", fence.workspace) is not None) == (winner == "issue")
    if winner == "issue":
        cleanup = Request(fence.epoch, status.revision, "d" * 32, "revoke", None)
        cleanup_receipt = restarted.widget_fence_mutate(device.id, token, "owner", cleanup)
        assert Devices(devices.directory).widget_fence_mutate(device.id, token, "owner", cleanup) == cleanup_receipt
        assert restarted.widget_check(secret, "owner", fence.workspace) is None


def test_lost_reply_and_failed_write_preserve_fenced_outcome(tmp_path, monkeypatch):
    devices = Devices(tmp_path / "devices")
    device, paired_token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert fence is not None
    request = Request(fence.epoch, fence.revision, "a" * 32, "issue", "b" * 64)
    original_write = devices._write

    def fail_write(*_args):
        msg = "fictional storage failure"
        raise OSError(msg)

    monkeypatch.setattr(devices, "_write", fail_write)
    with pytest.raises(OSError, match="fictional storage failure"):
        devices.widget_fence_mutate(device.id, paired_token, "owner", request)
    monkeypatch.setattr(devices, "_write", original_write)
    assert devices.widget_fence_negotiate(device.id, paired_token, "owner") == fence
    committed = devices.widget_fence_mutate(device.id, paired_token, "owner", request)
    restarted = Devices(devices.directory)
    assert restarted.widget_fence_mutate(device.id, paired_token, "owner", request) == committed


def test_pairing_replacement_with_same_short_id_cannot_use_old_parent(tmp_path):
    devices = Devices(tmp_path / "devices")
    old, old_token = devices.pair("old")
    assert devices.widget_fence_negotiate(old.id, old_token, "owner") is not None
    devices.revoke(old.id)
    replacement, replacement_token = devices.pair("replacement")
    with devices._locked() as folder:
        devices._write(folder, [replacement.model_copy(update={"id": old.id})])
    assert devices.widget_fence_negotiate(old.id, old_token, "owner") is None
    assert devices.widget_issue(old.id, "owner", old_token) is None
    assert not devices.widget_revoke(old.id, old_token)
    assert devices.widget_fence_negotiate(old.id, replacement_token, "owner") is not None


def test_missing_fence_marker_cannot_authorize_a_snapshot(tmp_path):
    devices = Devices(tmp_path / "devices")
    device, paired_token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert fence is not None
    secret = "hzw_" + "x" * 43
    request = Request(fence.epoch, fence.revision, "a" * 32, "issue", digest(secret))
    assert devices.widget_fence_mutate(device.id, paired_token, "owner", request) is not None
    (devices.directory / ("widget-fenced-" + device.sha256)).unlink()
    with pytest.raises(HeinzelError):
        devices.widget_check(secret, "owner", fence.workspace)
    assert devices.widget_issue(device.id, "owner") is None


def test_retry_does_not_acknowledge_until_directory_sync_succeeds(tmp_path, monkeypatch):
    devices = Devices(tmp_path / "devices")
    device, token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, token, "owner")
    assert fence is not None
    request = Request(fence.epoch, fence.revision, "a" * 32, "issue", "b" * 64)
    real_fsync = os.fsync

    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            msg = "directory sync failed"
            raise OSError(msg)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_directory)
    with pytest.raises(OSError, match="directory sync failed"):
        devices.widget_fence_mutate(device.id, token, "owner", request)
    with pytest.raises(OSError, match="directory sync failed"):
        devices.widget_fence_mutate(device.id, token, "owner", request)
    with pytest.raises(OSError, match="directory sync failed"):
        devices.widget_fence_negotiate(device.id, token, "owner")
    monkeypatch.setattr(os, "fsync", real_fsync)
    committed = devices.widget_fence_mutate(device.id, token, "owner", request)
    assert committed is not None
    assert Devices(devices.directory).widget_fence_mutate(device.id, token, "owner", request) == committed


def test_pairing_ids_are_unique_and_duplicate_storage_is_rejected(tmp_path, monkeypatch):
    devices = Devices(tmp_path / "devices")
    first, _ = devices.pair("first")
    real_token_hex = __import__("secrets").token_hex
    unique = "01234567" if first.id != "01234567" else "89abcdef"
    candidates = iter([first.id, unique])

    def collision_then_unique(size):
        return next(candidates) if size == 4 else real_token_hex(size)

    monkeypatch.setattr("heinzel.modules.system.client._devices.secrets.token_hex", collision_then_unique)
    second, _ = devices.pair("second")
    assert second.id == unique
    assert second.id != first.id
    with devices._locked() as folder:
        devices._write(folder, [first, second.model_copy(update={"id": first.id})])
    with pytest.raises(HeinzelError, match="ambiguous"):
        devices.widget_issue(first.id, "owner")


@pytest.mark.parametrize("partial_first", [True, False])
def test_partial_fence_does_not_block_another_device(tmp_path, partial_first):
    devices = Devices(tmp_path / "devices")
    first, _ = devices.pair("first")
    second, _ = devices.pair("second")
    partial, healthy = (first, second) if partial_first else (second, first)
    a, workspace, _ = devices.widget_issue(partial.id, "owner")
    b, _, _ = devices.widget_issue(healthy.id, "owner")
    with devices._locked() as folder:
        assert devices._fence_marker(folder, partial, create=True)
    with pytest.raises(HeinzelError, match="fence is damaged"):
        devices.widget_check(a, "owner", workspace)
    assert devices.widget_check(b, "owner", workspace) == healthy.id


@pytest.mark.parametrize("damage", ["numeric_expiry", "wrong_revision", "missing_receipt"])
def test_damaged_persisted_fence_does_not_become_a_fresh_pairing(tmp_path, damage):
    devices = Devices(tmp_path / "devices")
    device, paired_token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert fence is not None
    request = Request(fence.epoch, fence.revision, "a" * 32, "issue", "b" * 64)
    assert devices.widget_fence_mutate(device.id, paired_token, "owner", request) is not None
    data = json.loads(devices.path.read_text())
    persisted = data[0]["widget_fence"]
    if damage == "numeric_expiry":
        persisted["receipt"]["expires"] = 1800000000
        data[0]["widget"]["expires"] = 1800000000
    elif damage == "wrong_revision":
        persisted["revision"] = "f" * 32
    else:
        persisted["receipt"] = None
    devices.path.write_text(json.dumps(data))
    with pytest.raises(HeinzelError, match="damaged"):
        devices.widget_fence_negotiate(device.id, paired_token, "owner")


def test_separate_processes_cannot_both_rotate_same_revision(tmp_path):
    devices = Devices(tmp_path / "devices")
    device, paired_token = devices.pair("phone")
    fence = devices.widget_fence_negotiate(device.id, paired_token, "owner")
    assert fence is not None
    script = (
        "import sys,time; from pathlib import Path; from heinzel.modules.system.client._devices import Devices; "
        "from heinzel.modules.system.client._widget_fence import Request, FenceConflictError; "
        "d=Devices(Path(sys.argv[1])); r=Request(sys.argv[4],sys.argv[5],sys.argv[6]*32,'issue',sys.argv[6]*64); "
        "Path(sys.argv[7],sys.argv[6]).touch(); "
        "exec(\"while not Path(sys.argv[7],'release').exists():\\n time.sleep(0.01)\"); "
        "exec(\"try:\\n d.widget_fence_mutate(sys.argv[2],sys.argv[3],'owner',r); print('won')\\n"
        "except FenceConflictError:\\n print('lost')\")"
    )
    args = [sys.executable, "-c", script, str(devices.directory), device.id, paired_token, fence.epoch, fence.revision]
    processes = [
        subprocess.Popen([*args, value, str(tmp_path)], stdout=subprocess.PIPE, text=True) for value in ("a", "b")
    ]
    deadline = time.monotonic() + 60  # only until both have started: a busy Mac runner needed over 5 s to import hz
    while not all((tmp_path / value).exists() for value in ("a", "b")) and time.monotonic() < deadline:
        time.sleep(scaled(0.01))
    ready = all((tmp_path / value).exists() for value in ("a", "b"))
    (tmp_path / "release").touch()
    outcomes = [process.communicate(timeout=scaled(10))[0].strip() for process in processes]
    assert ready
    assert all(process.returncode == 0 for process in processes)
    assert sorted(outcomes) == ["lost", "won"]


def test_legacy_rotation_racing_fence_negotiation_cannot_survive_it(tmp_path):
    devices = Devices(tmp_path / "devices")
    device, token = devices.pair("phone")
    with ThreadPoolExecutor(max_workers=2) as pool:
        issue = pool.submit(devices.widget_issue, device.id, "owner", token)
        negotiate = pool.submit(devices.widget_fence_negotiate, device.id, token, "owner")
        legacy = issue.result()
        fence = negotiate.result()
    assert fence is not None
    if legacy:
        assert devices.widget_check(legacy[0], "owner", legacy[1]) is None
    assert devices.widget_issue(device.id, "owner", token) is None


@pytest.mark.parametrize("legacy_first", [True, False])
def test_legacy_rotation_and_negotiation_in_both_orders(tmp_path, legacy_first):
    devices = Devices(tmp_path / "devices")
    device, token = devices.pair("phone")
    before = devices.widget_issue(device.id, "owner", token) if legacy_first else None
    assert devices.widget_fence_negotiate(device.id, token, "owner") is not None
    if before:
        assert devices.widget_check(before[0], "owner", before[1]) is None
    assert devices.widget_issue(device.id, "owner", token) is None


# One shared iCloud sign-in, a separate fence per installation.
FENCE = "/api/_web/widget-cloud-fence"
CHANGE = "/api/_web/widget-cloud-fenced-credential"
SNAPSHOT = "/api/_web/widget-snapshot"
RENEW = "/api/_web/widget-renew"
INSTALLATION = "X-Hz-Widget-Installation"
PHONE = "a" * 32
TABLET = "b" * 32


@pytest.fixture
def cloud_pairing(make_kernel, tmp_path, monkeypatch):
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


@pytest.mark.parametrize("damage", ["parent", "fence"])
def test_a_damaged_cloud_installation_cannot_be_used_or_silently_reset(cloud_pairing, damage):
    client, devices, _, key = cloud_pairing
    widget = enroll(client, installation(key, PHONE))
    stored = json.loads(devices.path.read_text())
    if damage == "parent":
        stored[0]["name"] = "ordinary phone"
    else:
        [slot] = stored[0]["cloud_widgets"].values()
        del slot["widget_fence"]
    damaged = json.dumps(stored)
    devices.path.write_text(damaged)
    with pytest.raises(HeinzelError, match="paired device store is damaged"):
        devices.listed()
    response = client.get(SNAPSHOT, headers=widget)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"error": "Widget snapshot unavailable."}
    assert devices.path.read_text() == damaged


def test_each_installation_can_renew_and_revoke_its_own_widget(cloud_pairing):
    client, devices, shared, key = cloud_pairing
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


def test_rotating_then_ending_the_shared_sign_in_leaves_direct_pairings_alone(cloud_pairing):
    client, devices, shared, key = cloud_pairing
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


def test_replaying_a_completed_attempt_is_safe_but_stale_or_changed_requests_conflict(cloud_pairing):
    client, _, _, key = cloud_pairing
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


def test_both_cloud_routes_require_the_shared_sign_in_and_a_valid_installation(cloud_pairing):
    client, devices, _, key = cloud_pairing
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
        duplicate = [*phone.items(), (INSTALLATION, TABLET)]
        assert client.post(route, headers=duplicate, json=body).status_code == 403
    assert client.get(SNAPSHOT, headers=widget).status_code == 200


def test_a_second_installation_cannot_extend_the_first_widgets_renewal_window(cloud_pairing, monkeypatch):
    client, devices, _, key = cloud_pairing
    now = datetime.now(UTC)
    monkeypatch.setattr(devices, "_clock", lambda: now)
    phone, tablet = installation(key, PHONE), installation(key, TABLET)
    first = enroll(client, phone)
    before = accepted(client.post(RENEW, headers=first, json={"operation": "status"}))
    now += timedelta(hours=5)
    second = enroll(client, tablet)
    after = accepted(client.post(RENEW, headers=first, json={"operation": "status"}))
    other = accepted(client.post(RENEW, headers=second, json={"operation": "status"}))
    assert before["open_by"] == after["open_by"] < other["open_by"]
    assert PHONE not in devices.path.read_text()


def test_a_full_shared_pairing_only_reclaims_lapsed_installations(cloud_pairing, monkeypatch):
    client, devices, _, key = cloud_pairing
    now = datetime.now(UTC)
    monkeypatch.setattr(devices, "_clock", lambda: now)
    for index in range(MAX_INSTALLATIONS - 1):
        accepted(client.post(FENCE, headers=installation(key, f"{index:032x}")))
    now += timedelta(days=20)
    live = installation(key, PHONE)
    fence = accepted(client.post(FENCE, headers=live))
    new = installation(key, TABLET)
    assert client.post(FENCE, headers=new).status_code == 503
    now += timedelta(days=11)
    accepted(client.post(FENCE, headers=new))
    assert accepted(client.post(FENCE, headers=live)) == fence
    assert len(devices.paired()[0].cloud_widgets) == 2
