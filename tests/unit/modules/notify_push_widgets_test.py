"""Asking a device's widgets to look again: whom, how often, and that nothing but that is said (ADR 0249)."""

import json
from datetime import datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.notify._push import RelayAnswer
from heinzel.modules.system.notify._push_relay import HttpRelay
from heinzel.modules.system.notify._push_widgets import AFTER_FAILURE, AFTER_LIMIT, UNOPENED, CardsNow
from tests.unit.modules.notify_push_parent_test import PHONE, TABLET, World
from tests.unit.modules.notify_push_test import BERLIN, FakeRelay

pytestmark = pytest.mark.unit

TOPIC = "team.example.app.push-type.widgets"
TOKEN = "cd" * 32
MINUTE = timedelta(minutes=1)


class WidgetRelay(FakeRelay):
    def __init__(self) -> None:
        super().__init__()
        self.looks: list[str] = []
        self.look_answer = RelayAnswer.SENT

    def look_again(self, route: str) -> RelayAnswer:
        self.looks.append(route)
        return self.look_answer


class Widgets(World):
    """A paired phone that gets pushes and named its widgets' token, and cards a test can change."""

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self.relay = WidgetRelay()
        self.feature = self.push_on = True
        self.clock.now = datetime(2026, 10, 21, 12, 1, tzinfo=BERLIN)
        self.widgets = self.service.widgets
        self.service.widget_feature = lambda: self.feature
        self.service.pusher.on = lambda: self.push_on
        self.phone, self.phone_token = self.pair("phone")
        self.register(sender=self.phone)
        self.widgets.register(self.phone, TOKEN, "production", TOPIC)
        self.cards = CardsNow("a", "p")
        assert self.look() == 0, "it has just read them"

    def pair(self, name: str) -> tuple[str, str]:
        device, token = self.paired.pair(name)
        return device.id, token

    def look(self, after: timedelta = timedelta()) -> int:
        self.clock.now += after
        return self.widgets.look(lambda: self.cards)

    def kept(self, part: str) -> dict[str, str]:
        with self.widgets.ledger.locked() as state:
            return dict(state[part])


@pytest.fixture
def world(settings) -> Widgets:
    return Widgets(settings)


def test_a_changed_card_asks_the_device_once(world):
    assert world.look(MINUTE) == 0
    world.cards = CardsNow("b", "p")
    assert [world.look(MINUTE), world.look(MINUTE)] == [1, 0]
    [route] = world.relay.looks
    assert world.relay.routes[route] == {"token": TOKEN, "environment": "production", "topic": TOPIC}
    assert world.relay.pushes == [], "nothing goes the notices' way"


def test_the_relay_gets_the_route_and_a_nonce_and_nothing_else(world, monkeypatch):
    sent = []
    relay = HttpRelay("https://push.example.test", world.service.pusher.install_key(), lambda: True, lambda: None)
    monkeypatch.setattr(relay, "_send", lambda method, path, value: sent.append((method, path, value)) or (200, ""))
    assert relay.look_again("route-0123456789abcdef") is RelayAnswer.SENT
    assert sent == [("POST", "/v1/widget-pushes", {"route": "route-0123456789abcdef"})]


def test_changes_within_a_minute_go_together(world):
    world.cards = CardsNow("b", "p")
    assert world.look(MINUTE) == 1
    world.cards = CardsNow("c", "p")
    assert world.look(timedelta(seconds=20)) == 0
    world.cards = CardsNow("d", "p")
    assert world.look(timedelta(seconds=20)) == 0
    assert world.look(timedelta(seconds=20)) == 1
    assert world.look(MINUTE) == 0


def test_private_changes_alone_wait_for_the_quarter_of_the_hour(world):
    world.cards = CardsNow("a", "q")
    asked = [world.clock.now.strftime("%H:%M") for _ in range(16) if world.look(MINUTE)]
    assert asked == ["12:15"]
    world.cards = CardsNow("a", "r")
    assert [world.look(MINUTE) for _ in range(10)] == [0] * 10


def test_a_private_change_goes_with_an_open_one_and_one_taken_back_says_nothing(world):
    world.cards = CardsNow("a", "q")
    assert world.look(MINUTE) == 0
    world.cards = CardsNow("b", "q")
    assert world.look(MINUTE) == 1
    assert world.look(timedelta(minutes=20)) == 0
    world.cards = CardsNow("b", "r")
    assert world.look(MINUTE) == 0
    world.cards = CardsNow("b", "q")
    assert world.look(timedelta(minutes=20)) == 0
    world.cards = CardsNow("b", "r")
    assert world.look(timedelta(minutes=20)) == 0, "it is noticed only now, so it waits for the next quarter"
    assert world.look(timedelta(minutes=15)) == 1


@pytest.mark.parametrize("end", ["unpaired", "signed out", "removed", "relay lost it", "not opened"])
def test_it_ends_with_what_the_device_gets_otherwise(world, end):
    world.cards = CardsNow("b", "p")
    [device] = world.service.pusher.devices()
    if end == "unpaired":
        assert world.paired.revoke(world.phone)
    elif end in {"signed out", "removed"}:
        world.service.pusher.unregister(PHONE, own=end == "signed out")
    elif end == "relay lost it":
        world.service.pusher._drop(device)
    else:
        world.clock.now += UNOPENED
    assert world.look(MINUTE) == 0
    assert world.relay.looks == []
    assert (world.kept("tokens"), world.kept("told"), world.kept("routes")) == ({}, {}, {})
    assert world.relay.deleted


@pytest.mark.parametrize("switch", ["feature", "push_on"])
def test_switched_off_it_takes_the_route_back_and_asks_nobody(world, switch):
    setattr(world, switch, False)
    world.cards = CardsNow("b", "p")
    asked = []
    assert world.widgets.look(lambda: asked.append(1) or world.cards) == 0
    assert (world.relay.looks, asked, world.kept("routes")) == ([], [], {})
    with pytest.raises(HeinzelError, match="off"):
        world.widgets.register(world.phone, TOKEN, "production", TOPIC)
    setattr(world, switch, True)
    assert world.look(MINUTE) == 1, "switched on again, the token still stands"


def test_a_token_apple_gave_anew_replaces_the_one_before(world):
    world.widgets.register(world.phone, "ef" * 32, "production", TOPIC)
    world.cards = CardsNow("b", "p")
    assert world.look(MINUTE) == 1
    assert [each["token"] for each in world.relay.routes.values() if each["topic"] == TOPIC] == ["ef" * 32]
    assert len(world.kept("tokens")) == 1


def test_a_device_without_pushes_of_its_own_may_name_no_token(world):
    tablet, _ = world.pair("tablet")
    for parent in (tablet, "nobody"):
        with pytest.raises(HeinzelError, match="gets no pushes"):
            world.widgets.register(parent, TOKEN, "production", TOPIC)
    world.register(TABLET, sender=tablet, name="iPad")
    world.widgets.register(tablet, "12" * 32, "production", TOPIC)
    assert len(world.kept("tokens")) == 2


@pytest.mark.parametrize(
    ("token", "environment", "topic"),
    [
        ("xyz", "production", TOPIC),
        (TOKEN, "elsewhere", TOPIC),
        (TOKEN, "production", "team.example.app"),
        (TOKEN, "production", TOPIC + ".more"),
        (TOKEN, "production", "a b.push-type.widgets"),
    ],
)
def test_a_malformed_token_is_refused_and_the_one_before_stays(world, token, environment, topic):
    before = world.kept("tokens")
    with pytest.raises(HeinzelError, match="invalid"):
        world.widgets.register(world.phone, token, environment, topic)
    assert world.kept("tokens") == before


@pytest.mark.parametrize(("answer", "wait"), [(RelayAnswer.LIMITED, AFTER_LIMIT), (RelayAnswer.FAILED, AFTER_FAILURE)])
def test_a_push_that_failed_goes_again_later_and_not_each_minute(world, answer, wait):
    world.relay.look_answer = answer
    world.cards = CardsNow("b", "p")
    assert world.look(MINUTE) == 0
    world.relay.look_answer = RelayAnswer.SENT
    assert world.look(wait - MINUTE) == 0
    assert len(world.relay.looks) == 1
    assert world.look(MINUTE) == 1


def test_a_token_apple_no_longer_knows_is_dropped_and_the_notices_stay(world):
    world.relay.look_answer = RelayAnswer.GONE
    world.cards = CardsNow("b", "p")
    assert world.look(MINUTE) == 0
    assert (world.kept("tokens"), world.kept("routes")) == ({}, {})
    assert world.push() == 1


def test_when_nobody_can_tell_who_is_paired_nothing_is_sent_and_nothing_forgotten(world):
    world.paired.path.write_text("{")
    world.cards = CardsNow("b", "p")
    assert world.look(MINUTE) == 0
    assert world.relay.looks == []
    assert len(world.kept("tokens")) == 1


def test_a_clock_that_was_ahead_silences_nobody_for_long(world):
    world.clock.now += timedelta(days=2)
    world.cards = CardsNow("b", "p")
    assert world.look() == 1
    world.clock.now -= timedelta(days=2)
    world.cards = CardsNow("c", "p")
    assert world.look() == 1


def test_two_processes_ask_once(world):
    other = world.process()
    other.widget_feature = lambda: True
    world.cards = CardsNow("b", "p")
    world.clock.now += MINUTE
    assert [world.look(), other.widgets.look(lambda: world.cards)] == [1, 0]


def test_the_file_names_no_card(world):
    world.cards = CardsNow("b", "p")
    world.look(MINUTE)
    said = json.loads(world.widgets.ledger.path.read_text())
    assert set(said) == {"tokens", "routes", "told"}
    assert set(json.loads(said["told"][world.phone])) == {"open", "private", "after", "private_since"}
    assert world.widgets.ledger.path.stat().st_mode & 0o077 == 0


def test_without_a_token_the_cards_are_never_read(world):
    assert world.widgets.forget(world.phone)
    assert not world.widgets.forget(world.phone)
    asked = []
    assert world.widgets.look(lambda: asked.append(1) or world.cards) == 0
    assert asked == []
    assert not world.widgets.waiting(), "the route went back too"
