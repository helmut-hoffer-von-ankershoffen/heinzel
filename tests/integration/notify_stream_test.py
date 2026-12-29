"""The web app's notice stream (ADR 0041): server-sent events behind the session token, and the notify operations."""

import asyncio
import json
import re
import threading
import time
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from heinzel import CurrentUser, Delivery, HeinzelError, JobLet, Module, NoticeKind, Notifications, OperationLet
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.heads.web import _auto_update, _stream
from heinzel.heads.web._news_header import HEADER, StreamNews
from heinzel.heads.web._shutdown import Stopping
from heinzel.kernel._identity import LOCAL_PERMISSIONS, CallIdentity
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.core import _heinzel_news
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


def identity(kernel) -> CallIdentity:
    """Who a signed-in window is."""
    return CallIdentity(kernel.resolve(CurrentUser).owner(), "web-session", "session", "hz-web", LOCAL_PERMISSIONS)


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
        stream = _stream._events(Request(), Source(), popups=False, clock=lambda: 0, stopping=Stopping())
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


async def heard(kernel, facts, seconds: float) -> list[tuple[str, float]]:
    """The events of one stream and when they came, for `seconds`; "" for a ping."""

    async def connected() -> bool:
        return False

    stopping, loop, found = Stopping(), asyncio.get_running_loop(), []
    began = loop.time()
    stream = _stream._events(
        SimpleNamespace(is_disconnected=connected),  # type: ignore[arg-type] - all it asks of the request
        kernel.resolve(Notifications),
        popups=False,
        clock=loop.time,
        stopping=stopping,
        facts=facts,
    )
    loop.call_later(seconds, stopping.stop)
    async for text in stream:
        found += [(name, loop.time() - began) for name, _ in events(text) or [("", None)]]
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


# The news of the Heinzels ---------------------------------------------------------------------------------------------


def said(client, since: int, **headers: str) -> dict:
    """What a stream says of the Heinzels at its start."""
    answer = client.get(STREAM, params={"once": True, "since": since}, headers={**AUTH, **headers})
    assert answer.status_code == 200
    [found] = [data for name, data in events(answer.text) if name == "heinzels"]
    return found


def press(client, path: str, **body) -> tuple[dict, int]:
    """The answer of a press, and the number it came with."""
    answer = client.post(f"/api/heinzel/{path}", json=body, headers=AUTH)
    assert answer.status_code == 200, answer.text
    return answer.json(), int(answer.headers[HEADER])


def test_a_new_name_a_new_heinzel_and_a_retired_one_reach_every_window_whole(client):
    """What a phone, a terminal or another browser changed is there at once, and needs no second look at the list."""
    one, number = press(client, "new-chat", request_id="request-1", name="Pip")
    who = {"session_id": one["session_id"]}
    [row] = said(client, 0)["heinzels"]
    [listed] = client.get("/api/heinzel/sessions", headers=AUTH).json()["sessions"]
    assert row["now"] == listed
    assert row["profile_revision"] == one["profile_revision"]
    assert "self" in row["parts"]

    steps = [
        ("profile", {"expected_revision": 1, "name": "Emma"}, lambda now: now["now"]["name"] == "Emma"),
        ("set-level", {"expected_revision": 2, "level": "high"}, lambda now: now["intelligence"]["level"] == "high"),
        ("retire", {}, lambda now: now["now"]["state"] == "retired"),
        ("restore", {}, lambda now: now["now"]["state"] != "retired"),
    ]
    for at, (path, body, right) in enumerate(steps, 2):
        _, after = press(client, path, **who, request_id=f"request-{at}", **body)
        news = said(client, number)
        assert after > number, path
        assert news["number"] == after  # the press's own answer says up to where a page has to hear
        assert news["mark"] == str(after)  # for a page from before
        assert [right(each) for each in news["heinzels"]] == [True], path
        number = after
    assert said(client, number)["heinzels"] == []


def test_an_answer_says_how_new_it_is_only_to_who_is_signed_in(client):
    _, number = press(client, "new-chat", request_id="request-1", name="Pip")
    read = client.get("/api/heinzel/sessions", headers=AUTH)
    assert int(read.headers[HEADER]) == number
    assert HEADER not in client.get("/api/heinzel/sessions").headers
    assert HEADER not in client.get("/api/heinzel/sessions", headers={"Authorization": "Bearer wrong"}).headers


def test_a_read_has_the_number_from_before_it_began(client, kernel, monkeypatch):
    """What is told while it reads may be missing in it, so it must not say that it has it."""
    _, before = press(client, "new-chat", request_id="request-1", name="Pip")
    root = kernel.resolve(CurrentUser).directory.parent
    listing = SessionCrud.listing

    def slowly(self):
        found = listing(self)
        _heinzel_news.tell(root, "hz-other", "self")
        return found

    monkeypatch.setattr(SessionCrud, "listing", slowly)
    assert int(client.get("/api/heinzel/sessions", headers=AUTH).headers[HEADER]) == before


def test_a_stream_begins_with_what_was_just_before_and_then_says_each_change_at_once(client, kernel, monkeypatch):
    monkeypatch.setattr(_heinzel_news, "LOOK_SECONDS", 60.0)  # it has to be told, for it does not look
    made, number = press(client, "new-chat", request_id="request-1", name="Pip")

    async def run() -> list[dict]:
        async def connected() -> bool:
            return False

        stopping, found, at = Stopping(), list[dict](), list[float]()
        loop = asyncio.get_running_loop()
        with kernel.resolve(CurrentUser).using(identity(kernel)):
            news = StreamNews(kernel)
        body = {"session_id": made["session_id"], "request_id": "request-2", "expected_revision": 1, "name": "Emma"}

        def rename() -> None:
            press(client, "profile", **body)
            at.append(loop.time())

        async for text in _stream._events(
            SimpleNamespace(is_disconnected=connected),  # type: ignore[arg-type] - all it asks of the request
            kernel.resolve(Notifications),
            popups=False,
            clock=loop.time,
            stopping=stopping,
            news=news,
        ):
            for name, data in events(text):
                if name != "heinzels":
                    continue
                found.append(data)
                if len(found) == 1:
                    threading.Thread(target=rename).start()
                else:
                    assert not at or loop.time() - at[0] < scaled(1)
                    stopping.stop()
        return found

    first, second = asyncio.run(asyncio.wait_for(run(), scaled(20)))
    assert (first["mark"], first["number"]) == (str(number), number)
    assert [each["now"]["name"] for each in first["heinzels"]] == ["Pip"]  # made in the last minute
    assert [each["now"]["name"] for each in second["heinzels"]] == ["Emma"]


def test_the_second_event_of_a_stream_has_only_what_came_after_the_first(client, kernel, monkeypatch):
    monkeypatch.setattr(_stream, "GATHER_SECONDS", 0.0)
    both = [
        press(client, "new-chat", request_id=f"request-{at}", name=name)[0] for at, name in enumerate(["Pip", "Emma"])
    ]

    async def run() -> list[list[str]]:
        with kernel.resolve(CurrentUser).using(identity(kernel)):
            said_ = _stream._heinzels(StreamNews(kernel), None)
        names = list[list[str]]()
        for at in range(3):
            [(_, data)] = events(await anext(said_))
            names.append([each["now"]["name"] for each in data["heinzels"]])
            if at < 2:
                body = {"session_id": both[at]["session_id"], "expected_revision": 1, "name": ["Nele", "Odo"][at]}
                await asyncio.to_thread(press, client, "profile", request_id=f"request-1{at}", **body)
        await said_.aclose()
        return names

    names = asyncio.run(asyncio.wait_for(run(), scaled(20)))
    assert names == [["Pip", "Emma"], ["Nele"], ["Odo"]]


def test_a_new_page_hears_how_those_stand_that_changed_in_the_last_minute(client, kernel, monkeypatch):
    """Its first reads can begin before a change and end after it; by the number alone it would read all once more."""
    clock, real = [0], _heinzel_news._now
    monkeypatch.setattr(_heinzel_news, "_now", lambda: real() + clock[0])
    clock[0] = -120_000
    press(client, "new-chat", request_id="request-1", name="Pip")
    clock[0] = 0
    _, number = press(client, "new-chat", request_id="request-2", name="Emma")
    with kernel.resolve(CurrentUser).using(identity(kernel)):
        news = StreamNews(kernel)
    now, text = news.since(None) or (0, "{}")
    first = json.loads(text)
    assert now == first["number"] == number
    assert 0 < first["since"] < number
    assert [each["now"]["name"] for each in first["heinzels"]] == ["Emma"]
    monkeypatch.setattr(kernel, "invoke", lambda *_, **__: (_ for _ in ()).throw(HeinzelError("No")))
    assert news.since(None) == (number, f'{{"mark":"{number}","number":{number}}}')


def test_the_news_name_the_presses_they_have_counted(client):
    """A page keeps its press on top until hz has it, and hears that also while the answer is on its way."""
    one, _ = press(client, "new-chat", request_id="request-1", name="Pip")
    for at, name in enumerate(["Emma", "Nele"], 2):
        body = {"request_id": f"request-{at}", "expected_revision": at - 1, "name": name}
        press(client, "profile", session_id=one["session_id"], **body)
    [row] = said(client, 0)["heinzels"]
    assert row["presses"][-2:] == ["request-2", "request-3"]


def test_a_stream_reads_as_the_one_who_opened_it(kernel):
    """The operation asks who it is for each time; a stream goes on when its request is long over."""
    current = kernel.resolve(CurrentUser)
    root = current.directory.parent
    _heinzel_news.tell(root, "", "notes")
    with current.using(identity(kernel)):
        person = StreamNews(kernel)
    with current.using(None):
        nobody = StreamNews(kernel)
        assert person.since(0) is not None
    assert nobody.since(0) is None  # hears nothing, as `sessions` would tell it nothing


def test_the_stream_refuses_a_picture_and_another_site_with_the_news_too(client, kernel):
    _heinzel_news.tell(kernel.resolve(CurrentUser).directory.parent, "", "notes")
    asked = {"once": True, "since": 0}
    assert client.get(STREAM, params=asked).status_code == 401
    assert client.get(STREAM, params=asked, headers={**AUTH, "Origin": "http://evil.example.test"}).status_code == 403
    assert client.get(STREAM, params=asked, headers={**AUTH, "Host": "evil.example.test"}).status_code == 403
    picture = client.app.state.pictures.open()
    refused = client.get(STREAM, params=asked, headers={"Authorization": f"Bearer {picture}"})
    assert refused.status_code == 403
    assert HEADER not in refused.headers


def test_a_countdown_reaches_a_window_within_two_seconds():
    assert _stream.FACTS_SECONDS + 1.0 <= 2.0  # the updater's own step is a second


def test_a_window_never_takes_a_stream_that_works_for_a_silent_one(kernel, monkeypatch):
    """hz says something every two seconds, also while a computer busy to its limit takes long to read the notices."""
    monkeypatch.setattr(_stream, "PING_SECONDS", scaled(0.1))
    notifications = kernel.resolve(Notifications)
    monkeypatch.setattr(type(notifications), "recent", lambda _self, _limit=50: time.sleep(scaled(0.8)) or [])
    signs = [at for _, at in asyncio.run(heard(kernel, lambda: "nothing new", scaled(0.6)))]
    assert max(after - before for before, after in pairwise([0.0, *signs])) < scaled(0.35)
    monkeypatch.undo()

    page = ROOT / "web/src"
    [update] = re.findall(
        r"^const SILENT_MS = ([0-9_]+);$",
        (page / "features/runtime/updates/updateLine.ts").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    [silent] = re.findall(
        r"^export const SILENT_MS = ([0-9_]+);$",
        (page / "notifications/stream.ts").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    assert _stream.PING_SECONDS * 3 <= int(silent) / 1000 <= int(update) / 1000 / 2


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
