"""`hz org agenda` through the web head (ADR 0039), the footer's source, with and without a calendar bound."""

import json
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from heinzel import CalendarSource, Config, Event, FreeBusy, HeinzelError, Module, Window
from heinzel.heads import api, web
from heinzel.heads._exposure import exposed
from heinzel.modules.org import _agenda
from heinzel.testing.heads import OperationNotExposedError, operate

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
BASE = "http://127.0.0.1:8000"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

# A Wednesday noon: both diary meetings lie inside its calendar week in every zone (ss1hn: a run at the Sunday to
# Monday turn put the Review into the next week).
MIDWEEK = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Freeze the clock the agenda and the week read and the test diaries build from; returns the list a test sets."""
    now = [MIDWEEK]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0].astimezone(tz) if tz is not None else now[0].astimezone().replace(tzinfo=None)

    monkeypatch.setattr(_agenda, "datetime", Clock)
    return now


def frozen_now() -> datetime:
    """Now on the frozen clock, in UTC."""
    return _agenda.datetime.now(UTC)


class Diary:
    """A test-only calendar adapter: a meeting that started ten minutes ago and one in an hour, or an error."""

    fail = False

    def events(self, window: Window) -> list[Event]:
        if Diary.fail:
            msg = "Your diary sign-in expired; run `diary login`."
            raise HeinzelError(msg)
        now = frozen_now()
        return [
            Event(id="1", title="Standup", start=now - timedelta(minutes=10), end=now + timedelta(minutes=5)),
            Event(id="2", title="Review", start=now + timedelta(hours=1), end=now + timedelta(hours=2)),
        ]

    def free_busy(self, people: str, window: Window) -> list[FreeBusy]:
        return []


def diary() -> Module:
    module = Module("diary", "Provides a calendar for tests.")
    module.provides("calendar", modes={"read"})(Diary)
    return module


def client(make_kernel, **bindings: str) -> TestClient:
    kernel = make_kernel(builtins=True, diary=diary(), config=Config(files=(), data={"capabilities": bindings}))
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)


def test_the_web_head_exposes_the_agenda_and_the_rest_head_does_not(make_kernel):
    kernel = make_kernel(builtins=True)
    assert "org_agenda" in {item.name for item in exposed(kernel, web.HEAD)}
    assert "org_agenda" not in {item.name for item in exposed(kernel, api.HEAD)}
    with pytest.raises(OperationNotExposedError):
        operate("api", kernel, "org.agenda")


def test_the_agenda_needs_the_session_token(make_kernel):
    assert client(make_kernel).get("/api/org/agenda").status_code == 401


def test_without_a_calendar_the_agenda_says_what_to_run(make_kernel):
    # `none`: the sole calendar adapter would serve it automatically (ADR 0055).
    agenda = client(make_kernel, calendar="none").get("/api/org/agenda", headers=AUTH)
    assert agenda.status_code == 200
    assert agenda.json() | {"now": None} == {
        "now": None,
        "timezone": agenda.json()["timezone"],
        "current": None,
        "next": None,
        "asked": None,
        "unanswered": 0,
        "current_where": None,
        "next_where": None,
        "calendar": None,
        "writable": None,  # unknown without a usable calendar (rx0d)
        "web_label": None,
        "web_today": None,
        "problem": "No calendar connected (calendar:read: no adapter bound).",
        "fix": "hz system config set capabilities.calendar diary",
        "warnings": [],
    }


def test_with_a_calendar_the_agenda_has_the_meeting_now_and_the_next(make_kernel):
    agenda = client(make_kernel, calendar="diary").get("/api/org/agenda", headers=AUTH).json()
    assert agenda["calendar"] == "diary"
    assert agenda["problem"] is None
    assert agenda["current"]["title"] == "Standup"
    assert agenda["next"]["title"] == "Review"


def test_a_failing_calendar_degrades_to_its_message(make_kernel, monkeypatch):
    monkeypatch.setattr(Diary, "fail", True)
    agenda = client(make_kernel, calendar="diary").get("/api/org/agenda", headers=AUTH)
    assert agenda.status_code == 200
    assert agenda.json()["problem"] == "Your diary sign-in expired; run `diary login`."


def test_calendar_week_is_private_and_limited(make_kernel):
    kernel = make_kernel(builtins=True)
    assert "org_calendar" in {item.name for item in exposed(kernel, web.HEAD)}
    assert "org_calendar" not in {item.name for item in exposed(kernel, api.HEAD)}
    web_client = client(make_kernel, calendar="diary")
    assert web_client.get("/api/org/calendar").status_code == 401
    week = web_client.get("/api/org/calendar?offset=0", headers=AUTH)
    assert week.status_code == 200
    assert [event["title"] for event in week.json()["events"]] == ["Standup", "Review"]
    assert web_client.get("/api/org/calendar?offset=53", headers=AUTH).status_code == 400


@pytest.mark.parametrize(
    ("zone", "instant", "weeks"),
    [
        ("Europe/Berlin", "2026-12-13T23:30:00+01:00", (["Standup"], ["Review"])),
        ("Europe/Berlin", "2026-12-14T00:30:00+01:00", (["Standup", "Review"], [])),
        ("UTC", "2026-12-13T23:30:00+00:00", (["Standup"], ["Review"])),
        ("UTC", "2026-12-14T00:30:00+00:00", (["Standup", "Review"], [])),
        # The moment of main run 49176130832: Monday in Berlin, still Sunday in UTC.
        ("Europe/Berlin", "2026-12-13T23:05:00+00:00", (["Standup", "Review"], [])),
        ("UTC", "2026-12-13T23:05:00+00:00", (["Standup"], ["Review"])),
    ],
)
def test_the_week_turns_at_monday_midnight_in_your_zone(make_kernel, clock, zone, instant, weeks):
    clock[0] = datetime.fromisoformat(instant)
    kernel = make_kernel(
        builtins=True,
        diary=diary(),
        config=Config(files=(), data={"capabilities": {"calendar": "diary"}, "org": {"timezone": zone}}),
    )
    web_client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    read = [web_client.get(f"/api/org/calendar?offset={offset}", headers=AUTH).json() for offset in (0, 1)]
    assert read[0]["timezone"] == zone
    assert tuple([event["title"] for event in week["events"]] for week in read) == weeks


def test_week_reads_selected_calendars_through_read_only_capability(make_kernel):
    class Multiple(Diary):
        calls: ClassVar[list[str]] = []
        fail_family = False

        def calendars(self) -> list[CalendarSource]:
            return [
                CalendarSource(id="personal", title="Personal", primary=True),
                CalendarSource(id="family", title="Family"),
            ]

        def events_for(self, calendar: str, window: Window) -> list[Event]:
            self.calls.append(calendar)
            if calendar == "family" and self.fail_family:
                msg = "Access expired"
                raise HeinzelError(msg)
            # The same id at another start stays two entries (a copy shares id and start; _calendar_merge).
            start = frozen_now() + timedelta(minutes=["personal", "family"].index(calendar))
            return [Event(id="shared-id", title=calendar, start=start, end=start + timedelta(minutes=10))]

    module = Module("diary", "Provides calendars for tests.")
    module.provides("calendar", modes={"read"})(Multiple)
    kernel = make_kernel(
        builtins=True, diary=module, config=Config(files=(), data={"capabilities": {"calendar": "diary"}})
    )
    web_client = TestClient(web.build(kernel, port=8000, token=TOKEN, static=None), base_url=BASE)
    both = web_client.get("/api/org/calendar", headers=AUTH).json()
    assert [item["title"] for item in both["events"]] == ["personal", "family"]
    assert [item["calendar_id"] for item in both["events"]] == ["personal", "family"]
    assert both["adapter"] == "diary"
    Multiple.calls.clear()
    selection = json.dumps({"adapter": "diary", "excluded": ["family"]})
    chosen = web_client.get("/api/org/calendar", params={"selection": selection}, headers=AUTH).json()
    assert [item["title"] for item in chosen["events"]] == ["personal"]
    assert Multiple.calls == ["personal"]
    mismatch = json.dumps({"adapter": "other", "excluded": ["family"]})
    assert len(web_client.get("/api/org/calendar", params={"selection": mismatch}, headers=AUTH).json()["events"]) == 2
    none = json.dumps({"adapter": "diary", "excluded": ["personal", "family"]})
    assert web_client.get("/api/org/calendar", params={"selection": none}, headers=AUTH).json()["events"] == []
    Multiple.fail_family = True
    partial = web_client.get("/api/org/calendar", headers=AUTH).json()
    assert [event["title"] for event in partial["events"]] == ["personal"]
    assert partial["warnings"] == ["Family: Access expired"]
    assert [source["id"] for source in partial["calendars"]] == ["personal", "family"]
    assert partial["problem"] is None


@pytest.mark.parametrize("streamed", [False, True], ids=["json", "stream"])
def test_calendar_selection_accepts_all_maximum_length_ids_in_the_authenticated_body(make_kernel, streamed):
    ids = [f'{index:03}"\\' + "😀" * 1019 for index in range(100)]

    class Multiple(Diary):
        calls: ClassVar[list[str]] = []

        def calendars(self) -> list[CalendarSource]:
            return [CalendarSource(id=identifier, title=f"Calendar {index}") for index, identifier in enumerate(ids)]

        def events_for(self, calendar: str, window: Window) -> list[Event]:
            self.calls.append(calendar)
            return []

    module = Module("diary", "Provides calendars for tests.")
    module.provides("calendar", modes={"read"})(Multiple)
    kernel = make_kernel(
        builtins=True, diary=module, config=Config(files=(), data={"capabilities": {"calendar": "diary"}})
    )
    app = web.build(kernel, port=8000, token=TOKEN, static=None)
    web_client = TestClient(app, base_url=BASE)
    path = f"/api{'/stream' if streamed else ''}/org/calendar-selection"
    selection = {"adapter": "diary", "excluded": ids, "offset": 0}
    assert all(len(identifier) == 1024 for identifier in ids)
    wire = json.dumps({"selection": selection}, ensure_ascii=True).encode()
    assert len(wire) > 1_200_000
    assert web_client.post(path, json={"selection": selection}).status_code == 401
    assert web_client.get(path, headers=AUTH).status_code == 405
    headers = AUTH | {"Content-Type": "application/json"}
    response = web_client.post(path, content=wire, headers=headers)
    assert response.status_code == 200
    if streamed:
        (result,) = [
            json.loads(block.removeprefix("event: result\ndata: "))["data"]
            for block in response.text.split("\n\n")
            if block.startswith("event: result\ndata: ")
        ]
    else:
        result = response.json()
    assert [source["id"] for source in result["calendars"]] == ids
    assert result["problem"] is None
    assert result["events"] == []
    assert Multiple.calls == []
    for invalid in ([*ids, "extra"], [ids[0] + "x"]):
        refused = web_client.post(path, json={"selection": selection | {"excluded": invalid}}, headers=AUTH)
        assert refused.status_code == 422
        assert Multiple.calls == []
    for adapter in ("Invalid Name", "a" * 32_769):
        refused = web_client.post(path, json={"selection": selection | {"adapter": adapter}}, headers=AUTH)
        assert refused.status_code == 422
        assert Multiple.calls == []

    async def chunks():
        yield wire
        yield b" " * (512 * 1024)
        yield b" " * (512 * 1024)

    async def reject_padded_body():
        # Each ASGI request chunk fits. Valid JSON plus padding exceeds the cumulative limit.
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as client:
            padded = await client.post(path, content=chunks(), headers=headers)
            assert "content-length" not in padded.request.headers
            assert padded.status_code == 413

    anyio.run(reject_padded_body)
    assert Multiple.calls == []
