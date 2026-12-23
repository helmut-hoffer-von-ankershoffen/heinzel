"""A push registration belongs to the paired device that made it: unpairing ends its pushes, everywhere (ADR 0176)."""

import errno
import json
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import x25519

from heinzel import HeinzelError, NoticeKind
from heinzel.modules.system.client import Devices
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._native import Native
from heinzel.modules.system.notify._push import FEATURE, Pusher, RelayAnswer, b64
from tests.unit.modules.notify_push_test import ORG, Clock, FakeRelay

pytestmark = pytest.mark.unit

PHONE = "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
TABLET = "1a2b3c4d-1d2b-4c3a-9e8f-7a6b5c4d3e2f"
ALERT_ROUTE = "/contracts/weekly"


class World:
    """One computer: its paired devices, the web head that registers their pushes, and the relay."""

    def __init__(self, settings) -> None:
        self.clock = Clock()
        self.relay = FakeRelay()
        self.settings = settings.model_copy(update={"features": frozenset({FEATURE})})
        self.paired = Devices(self.settings.state_dir / "web", clock=self.clock)
        self.service = self.process()
        self.sender: str | None = None
        self.service.actions.parent = lambda: self.sender
        self.service.trust_paired(self.paired.still_paired)
        self.count = 0

    def process(self) -> NotifyService:
        """The service as another process has it, the daemon: the web head never spoke to it."""
        service = NotifyService(
            self.settings,
            NotifySettings.model_validate({"push": True}),
            ORG,
            clock=self.clock,
            notifier=Native(None, None, detail="none"),
        )
        service.pusher.relay = lambda: self.relay
        service.push_in_background = False
        return service

    def register(self, device: str = PHONE, *, sender: str | None, name: str = "iPhone") -> None:
        self.sender = sender
        self.service.push_register(
            device=device,
            name=name,
            platform="ios",
            environment="production",
            topic="team.example.app",
            token="ab" * 32,
            public_key=b64(x25519.X25519PrivateKey.generate().public_key().public_bytes_raw()),
        )

    def push(self, service: NotifyService | None = None) -> int:
        """Record one more notice and send what is due; how many pushes reached the relay."""
        self.count += 1
        before = len(self.relay.pushes)
        service = service or self.service
        service.emit(
            NoticeKind.DRAFT, f"Draft {self.count}", "Read it.", route=ALERT_ROUTE, command="hz", key=f"d:{self.count}"
        )
        service.post_push()
        return len(self.relay.pushes) - before


@pytest.fixture
def world(settings) -> World:
    return World(settings)


def old_registration(world: World, device: str = PHONE) -> None:
    """What an older hz stored: a registration that names no parent."""
    world.register(device, sender=None)
    ledger = json.loads(world.service.pusher.ledger.path.read_text(encoding="utf-8"))
    record = json.loads(ledger["devices"][device])
    del record["parent"]
    ledger["devices"][device] = json.dumps(record)
    world.service.pusher.ledger.path.write_text(json.dumps(ledger), encoding="utf-8")


@pytest.mark.parametrize("where", ["web", "daemon"])
def test_an_unpaired_device_gets_nothing_more_from_any_process_and_its_route_goes(world, where):
    lost, _ = world.paired.pair("Lost phone")
    kept, _ = world.paired.pair("Tablet")
    world.register(PHONE, sender=lost.id)
    world.register(TABLET, sender=kept.id, name="iPad")
    assert world.push() == 2
    [route] = [d.route for d in world.service.pusher.devices() if d.device == PHONE]
    sent = len(world.relay.pushes)
    world.paired.revoke(lost.id)
    assert world.push(world.process() if where == "daemon" else world.service) >= 1
    assert route not in {push["route"] for push in world.relay.pushes[sent:]}
    assert [d.name for d in world.service.pusher.devices()] == ["iPad"]
    assert route in world.relay.deleted


def test_while_the_relay_is_away_nothing_is_sealed_and_the_route_is_asked_for_again(world, monkeypatch):
    lost, _ = world.paired.pair("Lost phone")
    world.register(sender=lost.id)
    [route] = [d.route for d in world.service.pusher.devices()]
    asked: list[str] = []

    def away(route: str) -> RelayAnswer:
        asked.append(route)
        return RelayAnswer.FAILED

    monkeypatch.setattr(world.relay, "delete_route", away)
    world.paired.revoke(lost.id)
    world.service.device_unpaired()
    assert asked == [route]
    assert world.push() == 0
    assert asked == [route, route]
    monkeypatch.undo()
    assert world.push() == 0
    assert world.relay.deleted == [route]
    assert world.push() == 0
    assert world.relay.deleted == [route]  # gone: not asked for again


def test_no_other_kind_of_push_reaches_an_unpaired_device(world, monkeypatch):
    lost, _ = world.paired.pair("Lost phone")
    world.register(sender=lost.id)
    world.paired.revoke(lost.id)
    pusher = world.service.pusher
    assert pusher.pushable() == []  # what every kind of push asks: notices, clears, the countdown, a silent wake
    assert pusher.wake_phones(world.clock()) == 0
    assert not world.service.countdown_push_ready()
    assert world.relay.pushes == []


def test_a_store_that_cant_be_read_sends_nothing_and_forgets_nothing(world):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    store = world.paired.path
    good = store.read_text(encoding="utf-8")
    store.write_text("damaged", encoding="utf-8")
    daemon = world.process()
    assert world.push(daemon) == 0
    assert [d.name for d in daemon.pusher.devices()] == ["iPhone"]
    assert world.relay.deleted == []
    store.write_text(good, encoding="utf-8")
    assert world.push(daemon) == 2  # the notice that waited, too


def test_an_older_registration_keeps_working_and_learns_its_parent_when_it_registers_again(world):
    phone, _ = world.paired.pair("Phone")
    old_registration(world)
    assert world.push(world.process()) == 1
    assert [d.linked for d in world.service.push_status().devices] == [False]
    world.register(sender=phone.id)
    assert [d.linked for d in world.service.push_status().devices] == [True]
    assert world.push() == 1
    world.paired.revoke(phone.id)
    assert world.push() == 0


def test_unpairing_names_what_it_cant_link_and_the_last_unpairing_ends_that_too(world):
    phone, _ = world.paired.pair("Phone")
    other, _ = world.paired.pair("Tablet")
    old_registration(world)
    world.paired.revoke(phone.id)
    assert world.service.device_unpaired(last=world.paired.nobody()) == ["iPhone"]
    assert world.push() == 1  # it may be a phone still in use: said, not ended
    world.paired.revoke(other.id)
    assert world.service.device_unpaired(last=world.paired.nobody()) == []
    assert world.push() == 0


def test_an_unreadable_store_is_not_an_empty_one(world):
    world.paired.pair("Phone")
    world.paired.path.write_text("damaged", encoding="utf-8")
    assert not world.paired.nobody()


def test_a_registration_from_a_page_without_a_paired_device_keeps_the_parent_that_stands(world):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    world.register(sender=None)
    assert [d.parent for d in world.service.pusher.devices()] == [phone.id]


def test_a_device_paired_again_registers_again_and_gets_its_pushes_back(world):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    world.paired.revoke(phone.id)
    assert world.push() == 0
    again, _ = world.paired.pair("Phone")
    world.register(sender=again.id)
    assert world.push() >= 1


def test_pushes_that_end_without_the_person_are_said(world):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    world.paired.path.write_text("[]", encoding="utf-8")  # an older hz let the pairing go without a word
    assert world.push() == 0
    [said] = [n for n in world.service.recent(20) if n.key == f"push-ended:{PHONE}"]
    assert "iPhone gets no more push notices" in said.title
    assert "pair it again" in said.body


def test_a_pairing_that_went_unused_gets_nothing_and_is_not_said_twice(world):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    world.clock.now += timedelta(days=31)
    daemon = world.process()
    assert world.push(daemon) == 0
    assert [d.name for d in daemon.pusher.devices()] == ["iPhone"]  # nobody removed it: a clock put right goes on
    world.paired.unused()
    world.clock.now += timedelta(days=1)
    world.paired.forget({device.id for device in world.paired.unused()})
    world.service.device_unpaired()  # the web head, which says it with everything else
    assert world.service.pusher.devices() == []
    assert world.push(daemon) == 0
    assert not [n for n in world.service.recent(20) if n.key.startswith("push-ended:")]


def test_a_phone_paired_while_the_clock_was_ahead_gets_its_pushes_once_it_is_right(world):
    world.clock.now += timedelta(hours=3)
    phone, _ = world.paired.pair("Phone")
    world.clock.now -= timedelta(hours=3)
    world.register(sender=phone.id)
    assert world.push() == 1
    assert [d.name for d in world.service.pusher.devices()] == ["iPhone"]


@pytest.mark.parametrize("own", [False, True])
def test_a_push_device_that_cant_be_removed_now_is_not_passed_over(world, monkeypatch, own):
    phone, _ = world.paired.pair("Phone")
    world.register(sender=phone.id)
    path, real = world.service.pusher.ledger.path, Path.read_bytes

    def busy(self: Path) -> bytes:
        if self == path:
            raise OSError(errno.EMFILE, "Too many open files")
        return real(self)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "read_bytes", busy)
        with pytest.raises(HeinzelError, match=r"can't be read now .*nothing was changed"):
            world.service.push_unregister(PHONE, own=own)
        with pytest.raises(HeinzelError, match="can't be read now"):
            world.service.pusher.allow(PHONE)
    assert world.push() == 1  # nothing was removed, and the person was told
    world.service.push_unregister(PHONE, own=own)
    assert world.push() == 0


def test_a_pusher_finds_the_paired_devices_beside_it(tmp_path):
    """Every process asks the store of its own state folder; no head has to hand it over."""
    phone, _ = Devices(tmp_path / "web").pair("Phone")
    pusher = Pusher(tmp_path / "notify" / "push")
    assert pusher.paired(phone.id, phone.created)
    Devices(tmp_path / "web").revoke(phone.id)
    assert not pusher.paired(phone.id, phone.created)


@pytest.mark.parametrize("where", ["web", "daemon"])
def test_a_renewed_sign_in_keeps_its_pushes_also_for_a_phone_that_was_away_for_a_week(world, where):
    shared, old = world.paired.pair_shared()
    world.register(sender=shared.id)
    assert world.push() == 1
    world.clock.now += timedelta(days=14)  # the phone is offline from here
    world.paired.pair_shared()
    assert world.paired.let_go(old)
    service = world.process() if where == "daemon" else world.service
    assert world.push(service) == 1
    world.clock.now += timedelta(days=7)
    assert world.push(service) == 1
    assert [d.name for d in service.pusher.devices()] == ["iPhone"]
    assert world.relay.deleted == []


def test_a_removal_during_the_renewal_ends_the_pushes_and_a_later_sign_in_brings_none_back(world):
    shared, old = world.paired.pair_shared()
    world.register(sender=shared.id)
    world.paired.pair_shared()
    world.paired.revoke(shared.id)
    assert not world.paired.let_go(old)
    world.paired.pair_shared()
    assert world.push() == 0
    assert world.service.pusher.devices() == []
