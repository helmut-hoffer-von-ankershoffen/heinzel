"""The sign-in the Mac app shares through iCloud gets a new key every two weeks: that removes nobody (ADR 0046)."""

import threading
from datetime import UTC, datetime, timedelta

import pytest
from starlette.testclient import TestClient

from heinzel.modules.system.client import DeviceAccess, Devices, McpTokens
from heinzel.testing import scaled
from tests.integration.web_removed_device_test import (
    AT_ONCE,
    ORIGIN,
    TOKEN,
    answers,
    bearer,
    closing,
    released,  # noqa: F401 - a fixture `world` asks for
    shell,
    world,  # noqa: F401 - a fixture
)

pytestmark = pytest.mark.integration

INFO = "/api/system/info"


def mint(client: TestClient) -> dict[str, str]:
    """What the installed Mac app sends, when it starts sharing and every two weeks after."""
    answer = client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "iCloud sign-in"})
    assert answer.status_code == 200, answer.text
    return answer.json()


def delete(client: TestClient, key: str, **params: str) -> int:
    return client.delete("/api/_web/device", headers=bearer(key), params=params).status_code


def works(client: TestClient, key: str) -> bool:
    return client.get(INFO, headers=bearer(key)).status_code == 200


def test_an_open_shell_and_stream_go_on_and_so_does_what_was_made_there(world):  # noqa: F811
    app, _, elsewhere, finish = world
    ended = threading.Event()
    with TestClient(app) as client:
        old = mint(client)
        made = client.post(
            "/api/_web/mcp/tokens", headers=bearer(old["token"]), json={"actor": "codex", "scope": "read"}
        ).json()

        def read() -> None:
            client.get("/api/system/notify/stream", headers=bearer(old["token"]))
            ended.set()

        with shell(app, old["token"]) as pad:
            assert answers(pad, 1)
            threading.Thread(target=read, daemon=True).start()
            try:
                new = mint(client)
                assert (new["id"], new["token"] == old["token"]) == (old["id"], False)
                assert works(client, old["token"])  # until the Mac lets it go
                assert works(client, new["token"])
                assert delete(client, old["token"]) == 200
                assert not works(client, old["token"])
                assert works(client, new["token"])
                assert not ended.wait(scaled(2.5))
                assert answers(pad, 2)
                listed = client.get("/api/_web/device", headers=bearer(new["token"])).json()
                assert [token["id"] for token in listed["tokens"]] == [made["id"]]
                assert len(elsewhere.paired()) == 1
                elsewhere.revoke(new["id"])  # and a removal still ends all of it
                assert closing(pad).get("code") == 1008
                assert ended.wait(AT_ONCE)
            finally:
                finish()


@pytest.mark.parametrize("by", ["command", "app"])
def test_a_removal_in_the_middle_of_a_renewal_wins(world, by):  # noqa: F811
    app, _, elsewhere, _ = world
    client = TestClient(app)
    old = mint(client)
    with shell(app, old["token"]) as pad:
        assert answers(pad, 1)
        new = mint(client)
        if by == "command":
            elsewhere.revoke(old["id"])
        else:
            assert delete(client, old["token"], whole="true") == 200
        assert closing(pad).get("code") == 1008
    assert delete(client, old["token"]) == 401  # the Mac goes on with its renewal
    assert not works(client, old["token"])
    assert not works(client, new["token"])
    assert elsewhere.paired() == []
    assert mint(client)["id"] != old["id"]


def test_whoever_removes_it_learns_that_the_mac_app_makes_a_new_one(world):  # noqa: F811
    app, devices, _, _ = world
    client = TestClient(app)
    shared = mint(client)
    own = client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "Safari on iPhone"}).json()
    asked = [client.get("/api/_web/device", headers=bearer(key["token"])).json() for key in (shared, own)]
    assert [answer["shared"] for answer in asked] == [True, False]
    access = DeviceAccess(devices, McpTokens(devices.directory))
    assert "remove it from your Apple account" in " ".join(access.plan(shared["id"]).words())
    assert access.plan(own["id"]).words() == []


def test_switching_the_sharing_off_removes_the_device(world):  # noqa: F811
    app, _, elsewhere, _ = world
    client = TestClient(app)
    delete(client, mint(client)["token"])  # the installed app says no more than this
    assert elsewhere.paired() == []


def test_only_the_shared_sign_in_is_one_device(world):  # noqa: F811
    app, _, elsewhere, _ = world
    client = TestClient(app)
    for _ in range(2):
        client.post("/api/_web/device", headers=bearer(TOKEN), json={"name": "Safari on iPhone"})
    far = {"origin": ORIGIN, "authorization": f"Bearer {TOKEN}", "x-forwarded-for": "100.64.0.7"}
    mint(client)
    for name in ("iCloud sign-in", " icloud  Sign-In "):  # nobody elsewhere takes it over, or its name
        client.post("/api/_web/device", headers=far, json={"name": name})
    assert [device.name for device in elsewhere.paired()].count("iCloud sign-in") == 1
    assert len({device.id for device in elsewhere.paired()}) == 5


def test_a_widgets_fence_goes_on_with_the_new_key(tmp_path):

    devices = Devices(tmp_path / "web")
    first, old = devices.pair_shared()
    fence = devices.widget_fence_negotiate(first.id, old, "me")
    _, new = devices.pair_shared()
    assert fence is not None
    assert devices.widget_fence_negotiate(first.id, new, "me") == fence
    assert devices.let_go(old)
    assert not devices.let_go(new)
    assert devices.widget_fence_negotiate(first.id, old, "me") is None
    assert devices.widget_fence_negotiate(first.id, new, "me") == fence


def test_the_renewal_takes_the_sign_in_that_is_used_not_one_that_was_never_handed_out(tmp_path):
    """An older hz made a second record, and the Mac app was stopped before it could share it."""
    now = [datetime(2026, 12, 1, tzinfo=UTC)]
    devices = Devices(tmp_path / "web", clock=lambda: now[0])
    used, key = devices.pair_shared()
    now[0] += timedelta(days=1)
    with devices._locked() as folder:
        lost = used.model_copy(update={"id": "0" * 8, "sha256": "0" * 64, "created": now[0], "last_used": now[0]})
        devices._write(folder, [*devices.listed(), lost])
    now[0] += timedelta(days=13)
    assert devices.check(key) is not None  # the phones and the Mac use it every day
    renewed, _ = devices.pair_shared()
    assert renewed.id == used.id
    assert devices.let_go(key)


def test_the_keys_before_the_last_two_renewals_are_gone(tmp_path):

    devices = Devices(tmp_path / "web")
    keys = [devices.pair_shared()[1] for _ in range(4)]  # the Mac never came to let one go
    assert [devices.check(key) is not None for key in keys] == [False, True, True, True]
