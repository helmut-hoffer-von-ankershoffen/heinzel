"""What came during a pause of the background service pops up as one notice at its end."""

import subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import Delivery, NoticeKind
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._gathered import HELD
from heinzel.modules.system.notify._native import Native

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
PAUSED = datetime(2026, 10, 21, 12, 0, tzinfo=BERLIN)  # a Wednesday, working


class Clock:
    now = PAUSED

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def shown() -> list[list[str]]:
    return []


@pytest.fixture
def service(settings, shown):
    def runner(command, timeout=None):
        shown.append(command[-2:])
        return subprocess.CompletedProcess(command, 0, "", "")

    return NotifyService(
        settings,
        NotifySettings(calendar=True, doctor=False, release=False),
        {"working_hours": "09-18", "timezone": "Europe/Berlin"},
        clock=Clock(),
        notifier=Native("notify-send", "/usr/bin/notify-send", detail="", runner=runner),
    )


def tell(service, title, body="", **values):
    return service.emit(NoticeKind.PLUGIN, title, body, route="/", command="hz org agenda", key=title, **values)


def test_only_the_newest_pops_up_and_says_how_many_more_there_are(service, shown):
    for title in ("One", "Two", "Three"):
        tell(service, title, f"{title} is there.")
    assert service.gather(PAUSED) == 2
    assert service.post_native() == 1
    [[title, body]] = shown
    assert title == "Three"
    assert body.startswith("Three is there. 2 more came during the pause.")
    assert [(n.title, n.popup, n.held) for n in service.recent()] == [
        ("Three", True, None),
        ("Two", False, HELD),
        ("One", False, HELD),
    ]


def test_one_alone_stays_as_it_is(service):
    told = tell(service, "One", "It is there.")
    assert service.gather(PAUSED) == 0
    assert service.recent() == [told]


def test_what_waited_before_the_pause_or_was_seen_already_is_not_gathered(service):
    before = tell(service, "Before")
    since = service._clock()
    seen = tell(service, "Seen")
    service.deliver([seen.id], Delivery.WEB)
    tell(service, "One")
    assert service.gather(since) == 0
    assert tell(service, "Two") is not None
    assert service.gather(since) == 1
    assert next(n for n in service.recent() if n.id == before.id) == before


def test_an_urgent_notice_and_a_meeting_reminder_pop_up_by_themselves(service):
    tell(service, "One")
    tell(service, "Two", urgent=True)
    soon = service._clock() + timedelta(minutes=30)
    service.emit_once(
        NoticeKind.CALENDAR,
        "Meeting starts soon",
        "",
        route="/",
        command="hz org agenda",
        key="calendar:x",
        expires=soon,
    )
    tell(service, "Three")
    assert service.gather(PAUSED) == 1
    assert [n.title for n in service.recent() if n.popup] == ["Three", "Meeting starts soon", "Two"]


def test_a_store_that_cannot_be_written_gathers_nothing(service, monkeypatch):
    def full(*_args):
        raise OSError

    monkeypatch.setattr(service.store, "change", full)
    assert service.gather(PAUSED) == 0
