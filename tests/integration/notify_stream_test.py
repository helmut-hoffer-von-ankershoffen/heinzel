"""The web app's notice stream (ADR 0041): server-sent events behind the session token, and the notify operations."""

import asyncio
import json
import re
from datetime import UTC, datetime
from functools import partial
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from heinzel import Delivery, JobLet, Module, NoticeKind, Notifications, OperationLet
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.web import _auto_update, _stream
from heinzel.heads.web._shutdown import Stopping
from heinzel.services.core import _jobs_changed
from heinzel.testing import scaled

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "s3ssion-token-for-tests"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
STREAM = "/api/system/notify/stream"


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def client(kernel):
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)


def events(text: str) -> list[tuple[str, dict]]:
    found = []
    for block in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            found.append((lines["event"], json.loads(lines["data"])))
    return found


def emit(kernel, key: str = "draft:me:weekly"):
    return kernel.resolve(Notifications).emit(
        NoticeKind.DRAFT, "Draft ready", "Read it.", route="/contracts/me%3Aweekly", command="hz", key=key, urgent=True
    )


def test_the_stream_needs_the_token_and_refuses_other_sites(client):
    for headers in ({}, {"Authorization": "Bearer wrong"}):
        assert client.get(STREAM, params={"once": True}, headers=headers).status_code == 401
    assert client.get(f"{STREAM}?once=true&token={TOKEN}").status_code == 401  # never a token in the URL
    assert (
        client.get(STREAM, params={"once": True}, headers={**AUTH, "Origin": "http://evil.example.test"}).status_code
        == 403
    )
    assert (
        client.get(STREAM, params={"once": True}, headers={**AUTH, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    )


def test_a_tab_that_pops_up_gets_the_due_notices_and_holds_the_daemon_back(client, kernel):
    notice = emit(kernel)
    response = client.get(STREAM, params={"once": True, "popups": True}, headers=AUTH)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-store"
    assert "connect-src 'self'" in response.headers["content-security-policy"]
    found = events(response.text)
    assert ("notice", json.loads(notice.model_dump_json())) in found
    assert ("changed", {"latest": notice.id}) in found
    assert kernel.resolve(Notifications).post_native() == 0  # the open tab shows it


def test_a_tab_that_cant_pop_up_only_hears_that_the_list_changed(client, kernel):
    notice = emit(kernel)
    found = events(client.get(STREAM, params={"once": True}, headers=AUTH).text)
    assert found == [("changed", {"latest": notice.id})]
    assert kernel.resolve(Notifications).store.watched_at() is None


def test_plugin_sdk_replaces_only_its_own_notices(make_kernel, monkeypatch, tmp_path):
    def producer(name):
        module = Module(name, "Reports a forecast.")

        @module.operation
        def report(notifications: Notifications, hour: str, group: str = "rain:Berlin"):
            """Report a forecast."""
            return notifications.emit(
                NoticeKind.PLUGIN,
                f"Rain at {hour}",
                route="/",
                command="hz weather show",
                key=f"rain:{hour}",
                urgent=True,
                replaces=group,
            )

        @module.job(schedule="*/5 * * * *")
        def watch(notifications: Notifications):
            """Report the next forecast."""
            return report(notifications, "02")

        return module

    modules = {"forecasts": producer("forecasts"), "reports": producer("reports")}
    kernel = make_kernel(builtins=True, **modules)
    client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)

    def record(target, name, hour, **kwargs):
        operation = next(let for record, let in target.lets(OperationLet) if record.qualname == name)
        return target.invoke(operation, hour=hour, **kwargs)

    with monkeypatch.context() as scope:
        scope.setenv("HZ_STATE_DIR", str(tmp_path / "other"))
        other_profile = make_kernel(builtins=True, **modules)
        another_user = record(other_profile, "forecasts", "00")
    notifications = kernel.resolve(Notifications)
    old = record(kernel, "forecasts", "00")
    another_place = record(kernel, "forecasts", "00", group="rain:Paris")
    another_producer = record(kernel, "reports", "00")
    watch = next(let for owner, let in kernel.lets(JobLet) if owner.qualname == "forecasts")
    new = kernel.call(watch.func)
    assert new.producer.endswith(":forecasts")
    assert another_producer.producer.endswith(":reports")
    assert record(kernel, "forecasts", "00").id == old.id
    assert record(kernel, "reports", "00").id == another_producer.id
    assert other_profile.resolve(Notifications).recent() == [another_user]

    def legacy(**replacement):
        return notifications.emit(
            NoticeKind.PLUGIN, "Legacy forecast", route="/", command="hz weather show", key="rain:02", **replacement
        )

    unowned = legacy()
    assert legacy().id == unowned.id
    assert legacy(replaces="rain:Berlin").id == unowned.id
    assert unowned.producer is None
    assert unowned.replaces is None
    listed = client.get("/api/system/notify/list", headers=AUTH).json()["notices"]
    assert {notice["id"] for notice in listed} == {new.id, another_place.id, another_producer.id, unowned.id}
    assert next(notice for notice in listed if notice["id"] == new.id)["replaces"] == "rain:Berlin"
    history = notifications.store.read()
    assert {notice.id for notice in history if notice.resolved_at} == {old.id}
    assert next(notice for notice in history if notice.id == old.id).resolved == "Replaced by a newer notice."

    response = client.get(STREAM, params={"once": True, "popups": True}, headers=AUTH)
    popups = {payload["id"] for event, payload in events(response.text) if event == "notice"}
    assert new.id in popups
    assert old.id not in popups


def test_empty_stream_sends_initial_snapshot(client):
    assert events(client.get(STREAM, params={"once": True}, headers=AUTH).text) == [("changed", {"latest": None})]


def test_stream_detects_removal_beyond_the_first_fifty(monkeypatch):
    monkeypatch.setattr(_stream, "POLL_SECONDS", 0.001)
    notices = [SimpleNamespace(id=str(i)) for i in range(200)]

    class Source:
        def recent(self, limit):
            return notices[:limit]

    class Request:
        async def is_disconnected(self):
            return False

    async def observe():
        stream = _stream._events(Request(), Source(), popups=False, once=False, clock=lambda: 0, stopping=Stopping())
        assert await anext(stream) == "retry: 3000\n\n"
        assert events(await anext(stream)) == [("changed", {"latest": "0"})]
        notices.pop(150)
        assert events(await asyncio.wait_for(anext(stream), timeout=scaled(2))) == [("changed", {"latest": "0"})]
        await stream.aclose()

    asyncio.run(observe())


def test_the_app_acknowledges_what_it_showed_and_lists_notices(client, kernel):
    notice = emit(kernel)
    listed = client.get("/api/system/notify/list", headers=AUTH).json()
    assert [n["id"] for n in listed["notices"]] == [notice.id]
    acked = client.post("/api/system/notify/ack", params={"ids": notice.id}, headers=AUTH).json()
    assert acked == {"delivered": [notice.id]}
    assert kernel.resolve(Notifications).recent()[0].delivered_by is Delivery.WEB
    assert client.post("/api/system/notify/ack", params={"ids": "a b"}, headers=AUTH).status_code == 400


def test_notices_are_not_for_the_unauthenticated_rest_head(kernel):
    paths = {item.path for item in exposed(kernel, api.HEAD)}
    assert not any(path[:2] == ("system", "notify") for path in paths)
    rest = TestClient(api.build(kernel, port=8000), base_url=BASE)
    assert rest.get("/system/notify/list").status_code == 404
    assert rest.get("/system/notify/stream").status_code == 404


# The update facts -----------------------------------------------------------------------------------------------------


async def heard(kernel, facts, seconds: float, heinzels=None) -> list[tuple[str, float]]:
    """The events of one stream and when they came, for `seconds`."""

    async def connected() -> bool:
        return False

    stopping, loop, found = Stopping(), asyncio.get_running_loop(), []
    began = loop.time()
    stream = _stream._events(
        SimpleNamespace(is_disconnected=connected),  # type: ignore[arg-type] - all it asks of the request
        kernel.resolve(Notifications),
        popups=False,
        once=False,
        clock=loop.time,
        stopping=stopping,
        facts=facts,
        heinzels=heinzels,
    )
    loop.call_later(seconds, stopping.stop)
    async for text in stream:
        found += [(name, loop.time() - began) for name, _ in events(text)]
    return found


def test_a_stream_says_at_its_start_and_within_a_second_that_the_update_facts_changed(kernel, monkeypatch):
    monkeypatch.setattr(_stream, "FACTS_SECONDS", 0.05)
    monkeypatch.setattr(_stream, "POLL_SECONDS", 0.1)
    now = {"phase": "idle"}

    async def run():
        asyncio.get_running_loop().call_later(scaled(0.5), now.update, {"phase": "countdown"})
        return await heard(kernel, lambda: dict(now), scaled(1.0))

    updates = [at for name, at in asyncio.run(run()) if name == "update"]
    assert len(updates) == 2  # once at the start, so a page asks for what it missed; and once for the change
    assert updates[0] < scaled(0.3)
    assert scaled(0.5) <= updates[1] < scaled(0.9)
    assert _stream.LIFETIME_SECONDS >= 300


def test_a_stream_says_within_a_second_that_a_heinzel_changed_and_which_word_that_was(kernel, monkeypatch, tmp_path):
    monkeypatch.setattr(_stream, "FACTS_SECONDS", 0.05)
    monkeypatch.setattr(_stream, "POLL_SECONDS", 0.1)

    async def run():
        asyncio.get_running_loop().call_later(scaled(0.5), _jobs_changed.tell, tmp_path)
        return await heard(kernel, None, scaled(1.0), partial(_jobs_changed.told, tmp_path / "daemon"))

    said = [at for name, at in asyncio.run(run()) if name == "heinzels"]
    assert len(said) == 2  # once at the start, so a window knows whether it missed one; and once for the change
    assert said[0] < scaled(0.3)
    assert scaled(0.5) <= said[1] < scaled(0.9)


def test_the_word_of_a_change_is_text_for_a_page_holds_no_number_that_long():
    told: dict[str, object] = {}
    [first] = _stream._signs(None, lambda: 1798472662295503001, told)
    assert first == 'event: heinzels\ndata: {"mark": "1798472662295503001"}\n\n'
    assert _stream._signs(None, lambda: 1798472662295503001, told) == []


def test_a_new_name_a_new_heinzel_and_a_retired_one_reach_every_window(kernel):
    """What a phone, a terminal or another browser changed is seen at once, and not with the next look at the list."""
    service = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    marks = [_jobs_changed.told(kernel.settings.state_dir / "daemon")]

    def press(path: str, **body) -> dict:
        answer = service.post(f"/api/heinzel/{path}", json=body, headers=AUTH)
        assert answer.status_code == 200, answer.text
        marks.append(_jobs_changed.told(kernel.settings.state_dir / "daemon"))
        assert marks[-1] != marks[-2], path
        return answer.json()

    one = press("new-chat", request_id="request-1", name="Pip")
    who = {"session_id": one["session_id"]}
    now = press("profile", **who, request_id="request-2", expected_revision=one["profile_revision"], name="Emma")
    press("set-level", **who, request_id="request-3", expected_revision=now["profile_revision"], level="high")
    press("retire", **who, request_id="request-4")
    press("restore", **who, request_id="request-5")


def test_a_countdown_reaches_a_window_within_two_seconds():
    assert _stream.FACTS_SECONDS + 1.0 <= 2.0  # the updater's own step is a second


def test_a_window_never_takes_a_stream_that_works_for_a_silent_one(kernel, monkeypatch):
    """A window waits twelve seconds longer than hz is ever silent: a very busy computer needs nine of them."""
    now, stopping = [0.0], Stopping()
    monkeypatch.setattr(_stream, "FACTS_SECONDS", 0.001)
    monkeypatch.setattr(_stream, "POLL_SECONDS", 0.002)

    def facts() -> str:
        now[0] += 1.0  # asked once a second
        if now[0] > 100:
            stopping.stop()
        return "nothing new"

    async def connected() -> bool:
        return False

    async def run() -> list[float]:
        stream = _stream._events(
            SimpleNamespace(is_disconnected=connected),  # type: ignore[arg-type] - all it asks of the request
            kernel.resolve(Notifications),
            popups=False,
            once=False,
            clock=lambda: now[0],
            stopping=stopping,
            facts=facts,
        )
        return [now[0] async for _text in stream]

    signs = asyncio.run(run())
    page = (ROOT / "web/src/features/runtime/updates/updateLine.ts").read_text(encoding="utf-8")
    [limit] = re.findall(r"^const SILENT_MS = ([0-9_]+);$", page, re.MULTILINE)
    assert signs[-1] > 80
    assert max(after - before for before, after in pairwise(signs)) <= int(limit) / 1000 - 12


def test_the_facts_change_with_all_that_a_window_shows_of_updates_and_with_nothing_else(kernel, monkeypatch, tmp_path):
    updater = web.build(kernel, port=8000, token=TOKEN, static=None).state.auto_update
    monkeypatch.setattr(_auto_update.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(_auto_update, "SYSTEM_APPLICATIONS", tmp_path / "Applications")
    monkeypatch.setattr(_auto_update.sys, "prefix", str(tmp_path / "tool"))
    monkeypatch.setenv("HZ_CACHE_DIR", str(tmp_path / "cache"))
    seen = [updater.facts()]

    def changed() -> bool:
        seen.append(updater.facts())
        return seen[-1] != seen[-2]

    def written(path) -> None:
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("x")

    assert not changed()
    updater._looked = (datetime(2026, 12, 23, tzinfo=UTC), True, True)
    assert changed()
    updater._looked = (datetime(2026, 12, 24, tzinfo=UTC), True, True)
    assert not changed()  # one more look with the same outcome is no news
    with updater._editing() as plan:
        plan.message = "hz was updated."
    assert changed()
    updater.plan.applying = True
    assert changed()
    updater._app_overdue = "0.9.99rc35"
    assert changed()
    for path in (
        "tool/uv-receipt.toml",  # an update by hand
        "Applications/Heinzelmaennchen.app/Contents/Info.plist",
        "cache/desktop-release/verified.json",  # the app's release is here: its restart may count down
        ".config/heinzel/desktop-update-failed.json",
    ):
        written(path)
        assert changed(), path
        assert not changed(), path
