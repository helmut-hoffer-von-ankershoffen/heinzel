"""`hz system notify` through the CLI head, and which heads expose it (ADR 0043).

Every directory is a temporary one (heinzel.testing); the native notifier is never reached: `test` only records.
"""

import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.cli import build
from heinzel.testing.heads import OperationNotExposedError, operate

pytestmark = pytest.mark.integration

runner = CliRunner()
TOKEN = "s3ssion-token-for-tests"
BASE = "http://127.0.0.1:8000"


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


def hz(kernel, *args: str) -> str:
    result = runner.invoke(build(kernel), list(args))
    assert result.exit_code == 0, result.output
    return result.output


def test_a_test_nothing_can_pop_up_says_so_per_channel_and_fails(kernel):
    result = runner.invoke(build(kernel), ["system", "notify", "test"])
    assert result.exit_code == 1, result.output
    assert "Web app: closed" in result.output
    assert "Daemon: missing" in result.output
    assert "hz system daemon install" in result.output
    assert "Nothing will pop it up" in result.output


def test_a_test_notice_is_listed_until_someone_shows_it(kernel):
    runner.invoke(build(kernel), ["system", "notify", "test"])
    listed = json.loads(hz(kernel, "system", "notify", "list", "--json"))
    notice = listed["notices"][0]
    assert (notice["kind"], notice["popup"], notice["delivered_by"]) == ("test", True, None)
    assert listed["waiting"] == 1
    acked = json.loads(hz(kernel, "system", "notify", "ack", notice["id"], "--json"))
    assert acked == {"delivered": [notice["id"]]}
    assert "shown (web)" in hz(kernel, "system", "notify", "list")


def test_turned_off_it_says_how_to_turn_it_on(kernel, monkeypatch):
    monkeypatch.setenv("HZ_SYSTEM_NOTIFY__ENABLED", "false")
    result = runner.invoke(build(kernel), ["system", "notify", "test"])
    assert result.exit_code != 0
    assert "hz system config set system.notify.enabled true" in result.output


def test_notices_are_for_the_web_head_behind_its_token_not_the_unauthenticated_rest_head(kernel):
    assert not any(item.path[:2] == ("system", "notify") for item in exposed(kernel, api.HEAD))
    with pytest.raises(OperationNotExposedError):
        operate("api", kernel, "system.notify.list")
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    assert client.get("/api/system/notify/list").status_code == 401
    listed = client.get("/api/system/notify/list", headers={"Authorization": f"Bearer {TOKEN}"})
    assert listed.status_code == 200
    assert listed.json()["notices"] == []


def test_the_native_test_is_for_people_not_agents_over_mcp(kernel):
    assert not any(item.path == ("system", "notify", "test") for item in exposed(kernel, "mcp"))
    assert any(item.path == ("system", "notify", "test") for item in exposed(kernel, "web"))
    # Opening System Settings is for the person who clicked, in the CLI or the web app.
    assert not any(item.path == ("system", "notify", "settings") for item in exposed(kernel, "mcp"))
    assert not any(item.path == ("system", "notify", "settings") for item in exposed(kernel, api.HEAD))
    assert any(item.path == ("system", "notify", "settings") for item in exposed(kernel, "web"))


def test_push_is_dark_and_says_how_to_switch_it_on(kernel):
    status = json.loads(hz(kernel, "system", "notify", "push", "--json"))
    assert status["feature"] is False
    assert status["devices"] == []
    assert "push_notices" in status["detail"]


def test_a_device_registers_only_through_the_web_head_behind_its_token(kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", "push_notices")
    assert not any(item.path == ("system", "notify", "push-register") for item in exposed(kernel, "cli"))
    assert not any(item.path == ("system", "notify", "push-register") for item in exposed(kernel, "mcp"))
    assert not any(item.path == ("system", "notify", "push-unregister") for item in exposed(kernel, "mcp"))
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    query = {
        "device": "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f",
        "name": "iPhone",
        "platform": "ios",
        "environment": "production",
        "topic": "team.example.app",
        "token": "ab" * 32,
        "public_key": "A" * 43,
    }
    assert client.post("/api/system/notify/push-register", json=query).status_code == 401
    # Through the token, the JSON body reaches the operation: a sandbox build is refused there, before any relay call.
    sent = client.post(
        "/api/system/notify/push-register",
        json=query | {"environment": "sandbox"},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert sent.status_code != 422, sent.text
    assert "TestFlight" in sent.text
