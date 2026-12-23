"""A calendar that can't be read, through the kernel: the reminders' own operation, the check before a pop-up, the
countdown and the cards go by the same last good read."""

import time
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import Delivery, Event, Notifications
from heinzel.heads.web import _meeting_hold
from heinzel.kernel._calendar_reminders import cycle
from heinzel.modules import org
from heinzel.modules.org import _meetings_cache, _reminder_reads
from heinzel.modules.org._attention_service import FEATURE
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._service import _calendar_keys
from heinzel.testing import scaled
from tests.integration.meeting_sequences_test import World, _rings, at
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


@pytest.mark.parametrize(("hours", "held"), [(3, True), (11, True), (13, False)])
def test_a_restart_waits_for_a_meeting_that_only_an_old_read_knows(
    make_kernel, monkeypatch, hours: int, held: bool
) -> None:
    """The updater asks the countdown itself, so it goes by the same twelve hours as the reminders."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setattr(_reminder_reads, "online", lambda: True)
    world = World(make_kernel, monkeypatch, calendars=("work", "team"))
    clock = SimpleNamespace(now=lambda: world.now, monotonic=time.monotonic)
    monkeypatch.setattr(_meeting_hold, "SYSTEM_CLOCK", clock)
    world.events, world.held = [_meeting("next", 0, 60)], {"next": "team"}
    world.register()
    world.now = at(-60 * hours)
    world.read()
    world.failing = {"team"}
    world.now = at(-30)
    assert not _meeting_hold.meeting_hold(world.kernel)(scaled(10))
    world.now = at(-5)
    assert _meeting_hold.meeting_hold(world.kernel)(scaled(10)) is held


@pytest.fixture
def old(make_kernel, monkeypatch) -> Callable[..., tuple[dict, list[str], str]]:
    """The countdown at minute -5, and what an iPhone is told until +1, once the calendar of the `old-` ones fails."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setattr(_reminder_reads, "online", lambda: False)  # also without any network
    for name in ("FRESH", "STALE_LIMIT"):
        monkeypatch.setattr(_meetings_cache, name, 0.0)

    def shown(*events: Event) -> tuple[dict, list[str], str]:
        shown.world = world = World(make_kernel, monkeypatch, writes=True, calendars=("work", "team"))
        for module in (org, _reminder_reads):
            monkeypatch.setattr(module, "local_now", lambda _: world.now)
        world.register()
        world.events, world.held = list(events), {e.id: "team" for e in events if e.id.startswith("old")}
        world.now = at(-180)
        world.read()
        world.failing = {"team"}
        world.now = at(-5)
        item = world.read()
        zone = world.kernel.call(org.attention_events).home
        return item, _rings(world, -5, 1), f"{at(-180).astimezone(ZoneInfo(zone) if zone else None):%H:%M}"

    return shown


@pytest.mark.parametrize("private", [False, True])
def test_the_running_meeting_says_how_old_it_is_when_another_follows(old, private: bool) -> None:
    running = _meeting("old now", -30, 0).model_copy(update={"private": private})
    item, rung, read = old(running, _meeting("fresh", 0, 30))
    assert (item["current"]["title"], item["next"]["where"]) == (f"old now \u00b7 as of {read}", "Video call")
    assert rung, "the time counted to is the old meeting's"
    assert all(line.count("as of") == 1 and line.endswith(f" (as of {read})") for line in rung)
    assert any("old now" in line for line in rung) is not private, "its title is a secret, its age is none"


def test_the_second_meeting_at_the_same_time_says_how_old_it_is(old) -> None:
    item, rung, read = old(_meeting("fresh", 0, 30), _meeting("old too", 0, 45))
    assert (item["next"]["title"], item["next"]["where"]) == ("fresh", "Video call")
    assert item["also"]["title"] == f"old too \u00b7 as of {read}"
    assert all(line.endswith(f" (as of {read})") for line in rung if "old too" in line)


@pytest.mark.parametrize(("later", "kind"), [(60, "later"), (24 * 60 - 200, "last"), (None, "last")])
def test_what_comes_later_says_how_old_it_is(old, later: int | None, kind: str) -> None:
    after = [] if later is None else [_meeting("old later", later, later + 30)]
    item, _, read = old(_meeting("fresh now", -30, 0), *after)
    assert (item["after"]["kind"], item["after"]["as_of"]) == (kind, read)
    assert item["current"]["title"] == "fresh now"


@pytest.mark.parametrize("name", ["old now", "old numbers \u00b7 as of March"])
def test_the_card_of_the_running_meeting_keeps_its_acts_while_the_calendar_fails(old, name: str) -> None:
    """Nothing follows and its end is near: End meeting and staying longer stand on the web card too."""
    old(_meeting(name, -30, 0))
    old.world.now = at(-5)
    first = cards(old.world)["first"]
    assert (first["kind"], first["event"]["title"]) == ("now", name)
    assert [choice["act"] for choice in first["choices"]] == ["ended", "extend"]


def test_a_meeting_that_just_ended_keeps_its_card_while_its_calendar_fails(old) -> None:
    """The week holds nothing of that calendar then; the countdown does, and still offers both acts."""
    old(_meeting("old now", -30, 0), _meeting("fresh next", 60, 90))
    for minute, kind in ((-5, "now"), (3, "ended")):
        old.world.now = at(minute)
        first = cards(old.world)["first"]
        assert (first["kind"], first["event"]["id"]) == (kind, "old now")
        assert [choice["act"] for choice in first["choices"]] == ["ended", "extend"]


def test_of_two_later_ones_at_the_same_time_the_fresh_one_is_not_called_old(old) -> None:
    item, _, _ = old(_meeting("fresh now", -30, 0), _meeting("a fresh later", 60, 90), _meeting("old later", 60, 90))
    assert (item["after"]["title"], item["after"]["as_of"]) == ("a fresh later", None)


def test_a_title_that_speaks_of_an_age_itself_is_no_old_read(old) -> None:
    item, rung, _ = old(_meeting("Numbers \u00b7 as of March", -30, 0), _meeting("fresh", 0, 30))
    assert item["current"]["title"] == "Numbers \u00b7 as of March"
    assert not any("(as of" in line for line in rung)


def test_a_fresh_meeting_never_looks_old(old) -> None:
    item, rung, _ = old(_meeting("fresh now", -30, 0), _meeting("fresh", 0, 30), _meeting("old later", 60, 90))
    assert "as of" not in str(item) + "".join(rung)
