"""A calendar that can't be read, through the kernel: the reminders' own operation, the check before a pop-up, the
countdown and the cards go by the same last good read."""

from datetime import timedelta

import pytest

from heinzel import Delivery, Notifications
from heinzel.kernel._calendar_reminders import cycle
from heinzel.modules import org
from heinzel.modules.org import _meetings_cache, _reminder_reads
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._service import _calendar_keys
from tests.integration.meeting_sequences_test import World, at
from tests.integration.web_attention_test import TOKEN, _meeting

pytestmark = pytest.mark.integration


@pytest.fixture(params=["countdown", "reminders"])
def outage(request, make_kernel, monkeypatch, settings) -> tuple[World, NotifyService]:
    """The next meeting's calendar fails since minute -40; asked with the countdown on, or the reminders alone."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    world = World(make_kernel, monkeypatch, calendars=("work", "team"))
    chosen = NotifySettings(calendar=True, native=False, working_hours=False)
    service = NotifyService(settings, chosen, {}, clock=lambda: world.now)
    service.calendar_valid = lambda now: _calendar_keys(world.kernel, now)
    world.kernel.bind(Notifications, service)
    if request.param == "reminders":
        monkeypatch.setenv("HZ_FEATURES", "")
    for name in ("FRESH", "STALE_LIMIT"):
        monkeypatch.setattr(_meetings_cache, name, 0.0)
    for module in (org, _reminder_reads):
        monkeypatch.setattr(module, "local_now", lambda _: world.now)
    monkeypatch.setattr(_reminder_reads, "online", lambda: True)
    world.events, world.held = [_meeting("next", 0, 60)], {"next": "team"}
    world.now = at(-40)
    cards(world)
    world.failing = {"team"}
    return world, service


def cards(world: World) -> dict:
    return world.client.get("/api/org/meetings", headers={"Authorization": f"Bearer {TOKEN}"}).json()


def shown(service: NotifyService) -> list[str]:
    notices = service.deliver([notice.id for notice in service.due()], Delivery.WEB)
    return [f"{notice.title} {notice.body}" for notice in notices]


def test_the_card_goes_on_with_the_meeting_and_says_since_when(outage: tuple[World, NotifyService]) -> None:
    world, _ = outage
    world.now = at(-10)
    said = cards(world)
    assert (said["problem"], said["first"]["event"]["title"]) == (None, "next")
    assert said["unread"] == {"since": int(at(-40).timestamp()), "every": False}


def test_the_outage_is_said_once_and_the_reminder_comes(outage: tuple[World, NotifyService], request) -> None:
    world, service = outage
    counting = "countdown" in request.node.name
    found: list[str] = []
    for second in range(-39 * 60, -4 * 60, 30):
        world.now = at(0) + timedelta(seconds=second)
        if counting:
            world.kernel.call(org.attention)
        cycle(lambda: world.kernel.call(org.reminder_agenda), service, world.now, enabled=not counting)
        found += shown(service)
    since = f"{at(-40).astimezone():%H:%M}"
    outside = f"One of your calendars can't be read since {since}. I go on with what I know."
    assert found == [outside, *([] if counting else [f"Meeting starts soon next (as of {since})"])]
