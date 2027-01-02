"""A notice held back, or one the relay did not take, still reaches the phone, and once (ADR 0176)."""

import subprocess
from datetime import datetime, timedelta

import pytest

from heinzel import Delivery, NoticeKind
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._push import FEATURE, RelayAnswer
from tests.unit.modules.notify_push_test import BERLIN, Clock, Device, FakeRelay, _emit, _register

pytestmark = pytest.mark.unit

EVENING, MORNING = datetime(2026, 10, 21, 22, 0, tzinfo=BERLIN), datetime(2026, 10, 22, 9, 0, tzinfo=BERLIN)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def relay() -> FakeRelay:
    return FakeRelay()


@pytest.fixture
def popped() -> list[str]:
    return []


@pytest.fixture
def service(settings, clock, relay, popped) -> NotifyService:
    """hz on a computer that can pop up notifications itself."""

    def runner(arguments, **_):
        popped.append(" ".join(map(str, arguments)))
        return subprocess.CompletedProcess(arguments, 0, "", "")

    made = NotifyService(
        settings.model_copy(update={"features": frozenset({FEATURE})}),
        NotifySettings.model_validate({"push": True, "release": False, "doctor": False}),
        {"working_hours": "09-18", "timezone": "Europe/Berlin"},
        clock=clock,
        notifier=Native("notify-send", "/usr/bin/notify-send", detail="", runner=runner),
    )
    made.watcher = lambda: 0
    made.problems = set
    made.pusher.relay = lambda: relay
    made.push_in_background = False
    made.at_once = lambda kind=None: None  # a test says itself when the service's job runs
    return made


def job(service: NotifyService) -> None:
    """One run of the service's job for notices, with its push."""
    service.post_native()
    service.post_push()


def alerts(relay: FakeRelay) -> int:
    return len([push for push in relay.pushes if push["kind"] == "alert"])


def test_a_notice_held_overnight_reaches_the_phone_also_when_the_computer_shows_it(service, clock, relay, popped):
    _register(service, Device())
    clock.now = EVENING
    _emit(service)
    job(service)
    assert (popped, relay.pushes) == ([], [])
    clock.now = MORNING
    job(service)
    assert len(popped) == 1
    assert alerts(relay) == 1
    clock.now += timedelta(minutes=1)
    job(service)
    assert (len(popped), alerts(relay)) == (1, 1), "each of them once"


def test_a_computer_that_slept_past_the_time_tells_the_phone_when_it_wakes(service, clock, relay, popped):
    _register(service, Device())
    clock.now = EVENING
    _emit(service)
    clock.now = MORNING + timedelta(hours=3)
    job(service)
    assert (len(popped), alerts(relay)) == (1, 1)


def test_a_phone_added_later_hears_nothing_of_what_the_computer_showed_before(service, clock, relay, popped):
    _emit(service)
    job(service)
    assert len(popped) == 1
    clock.now += timedelta(minutes=10)
    _register(service, Device())
    job(service)
    assert relay.pushes == []


def test_the_mac_app_does_not_show_again_what_the_computer_popped_up(service, relay, popped):
    _register(service, Device(platform="macos"))
    _emit(service)
    job(service)
    assert len(popped) == 1
    assert relay.pushes == []


@pytest.mark.parametrize("answer", [RelayAnswer.FAILED, RelayAnswer.LIMITED])
def test_what_the_relay_did_not_take_is_tried_again_and_arrives_once(service, clock, relay, answer):
    phone, pad = Device(), Device(device="2f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f")
    _register(service, phone)
    relay.answer = answer
    _emit(service)
    job(service)
    assert alerts(relay) == 1
    job(service)
    assert alerts(relay) == 1, "not at every call"
    again = service.pusher.again_at(clock.now)
    assert again is not None
    relay.answer = RelayAnswer.SENT
    _register(service, pad, token="cd" * 32)
    clock.now = again
    job(service)
    assert alerts(relay) == 2, "only the phone that did not get it"
    assert phone.open(str(relay.pushes[-1]["ciphertext"]))["type"] == "notice"
    clock.now += timedelta(minutes=30)
    job(service)
    assert alerts(relay) == 2
    assert service.pusher.again_at(clock.now) is None


def test_what_was_read_in_hz_meanwhile_is_not_tried_again(service, clock, relay, popped):
    service.settings = service.settings.model_copy(update={"native": False})
    _register(service, Device())
    relay.answer = RelayAnswer.FAILED
    notice = _emit(service)
    job(service)
    assert popped == []
    service.deliver([notice.id], Delivery.WEB)
    relay.pushes.clear()
    clock.now += timedelta(minutes=10)
    job(service)
    assert alerts(relay) == 0


def test_the_job_wakes_for_a_push_that_did_not_go(service, clock, relay):
    _register(service, Device())
    relay.answer = RelayAnswer.FAILED
    _emit(service)
    service.push_in_background = True
    service.show_waiting()  # it pops up; the next run sees what is left
    rest = service.show_waiting()
    assert rest.until == service.pusher.again_at(clock.now)
    assert rest.until - clock.now <= timedelta(minutes=5)


def test_an_hour_later_it_is_given_up_and_still_stands_in_hz(service, clock, relay):
    _register(service, Device())
    relay.answer = RelayAnswer.FAILED
    notice = _emit(service)
    job(service)
    clock.now += timedelta(hours=1, minutes=1)
    relay.pushes.clear()
    job(service)
    assert relay.pushes == []
    assert [each.id for each in service.recent()] == [notice.id]


def _order(service: NotifyService, where: str | None) -> None:
    more = {"where": where} if where else {}
    assert service.emit_once(
        NoticeKind.HEINZEL, "Tax papers", "Tomorrow at four.", route="/", command="hz", key="own:1", order="own", **more
    )


@pytest.mark.parametrize(("where", "comes"), [("phone", (0, 1)), ("here", (1, 0)), ("both", (1, 1)), (None, (1, 1))])
def test_a_notice_comes_where_its_person_wants_it(service, relay, popped, where, comes):
    _register(service, Device())
    _order(service, where)
    job(service)
    job(service)
    assert (len(popped), alerts(relay)) == comes


@pytest.mark.parametrize(("where", "there", "shown"), [("phone", 1, 0), ("both", 1, 1), ("here", 0, 1), (None, 0, 1)])
def test_an_open_page_does_not_keep_from_the_phone_what_was_meant_for_it(service, relay, where, there, shown):
    _register(service, Device())
    service.watched()
    _order(service, where)
    job(service)
    assert alerts(relay) == there
    assert len(service.due()) == shown


def test_without_a_phone_it_comes_here(service, popped):
    _order(service, "phone")
    job(service)
    assert len(popped) == 1


def test_what_the_phone_did_not_get_comes_here_too(service, clock, relay, popped):
    _register(service, Device())
    relay.answer = RelayAnswer.FAILED
    _order(service, "phone")
    job(service)
    clock.now += timedelta(minutes=5)
    relay.answer = RelayAnswer.SENT
    job(service)
    assert len(popped) == 1
    assert alerts(relay) == 2, "the first try and the second"


def test_the_mac_app_shows_nothing_that_was_meant_for_the_phone(service, relay):
    _register(service, Device())
    _register(service, Device("1a2b3c4d-1d2b-4c3a-9e8f-7a6b5c4d3e2f", platform="macos"), token="cd" * 32)
    _order(service, "phone")
    job(service)
    assert [push["kind"] for push in relay.pushes] == ["alert"]


def test_whether_a_phone_is_reached_is_known_before_anything_is_promised(service):
    assert service.reaches_a_phone() is False
    _register(service, Device("1a2b3c4d-1d2b-4c3a-9e8f-7a6b5c4d3e2f", platform="macos"), token="cd" * 32)
    assert service.reaches_a_phone() is False, "a Mac is no phone"
    _register(service, Device())
    assert service.reaches_a_phone() is True
    service.push_feature = lambda: False
    assert service.reaches_a_phone() is False


@pytest.mark.parametrize("switch", ["quiet", "heinzel"])
def test_a_paired_phone_only_counts_when_heinzel_notices_can_reach_it(service, switch):
    _register(service, Device())
    service.settings = service.settings.model_copy(update={switch: switch == "quiet"})
    assert service.reaches_a_phone() is False


@pytest.mark.parametrize(("where", "here"), [("phone", 0), ("both", 1)])
@pytest.mark.parametrize("hours", [1.2, 2, 8, 11])
def test_what_was_ordered_for_the_phone_goes_there_when_the_computer_wakes(service, relay, popped, where, here, hours):  # noqa: PLR0913, PLR0917 - the case
    _register(service, Device())
    _order(service, where)
    service._clock.now += timedelta(hours=hours)
    job(service)
    service._clock.now += timedelta(minutes=1)
    job(service)
    assert (len(popped), alerts(relay)) == (here, 1)


def test_when_a_heinzels_notices_are_not_pushed_it_comes_here(service, relay, popped):
    service.settings = service.settings.model_copy(update={"push_heinzel": False})
    service._refresh_settings = lambda: service.settings
    service._refresh_chat_settings = None
    _register(service, Device())
    assert service.reaches_a_phone() is False
    _order(service, "phone")
    job(service)
    assert (len(popped), alerts(relay)) == (1, 0)


def test_open_page_claimed_the_fallback_just_as_the_phone_registered(service, relay):
    service.watched()
    _order(service, "phone")
    [notice] = service.due()
    _register(service, Device())
    service.deliver([notice.id], Delivery.WEB)
    job(service)
    job(service)
    assert [push["kind"] for push in relay.pushes] == ["alert"]


@pytest.mark.parametrize("page_first", [True, False])
def test_an_open_page_neither_stops_nor_clears_what_was_meant_for_both(service, clock, relay, page_first):
    _register(service, Device())
    service.watched()
    _order(service, "both")
    if not page_first:
        job(service)
    [notice] = service.due()
    service.deliver([notice.id], Delivery.WEB)
    job(service)
    clock.now += timedelta(minutes=10)
    job(service)
    assert [push["kind"] for push in relay.pushes] == ["alert"]


@pytest.mark.parametrize(("where", "phone"), [("phone", 2), ("both", 2), (None, 1)])
def test_a_push_hz_ended_in_the_middle_of_is_not_lost_when_it_was_ordered(service, relay, popped, where, phone):
    clock = service._clock
    _register(service, Device())
    _order(service, where)
    push = relay.push

    def ends(*arguments, **more):
        push(*arguments, **more)
        raise KeyboardInterrupt

    relay.push = ends
    with pytest.raises(KeyboardInterrupt):
        service.post_push()
    relay.push = push
    job(service)
    assert alerts(relay) == 1, "the relay may still answer"
    assert service.pusher.again_at(clock.now) is not None
    clock.now += timedelta(minutes=6)
    job(service)
    clock.now += timedelta(minutes=1)
    job(service)
    assert (len(popped), alerts(relay)) == (1, phone)
