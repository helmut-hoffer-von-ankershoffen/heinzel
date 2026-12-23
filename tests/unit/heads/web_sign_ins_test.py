"""A sign-in link's session ends with the device whose page holds it, and with no other (ADR 0046)."""

import json
import os
from datetime import UTC, datetime

import pytest

from heinzel.heads.web import _resume
from heinzel.heads.web._removed import TRUST_SECONDS
from heinzel.heads.web._sign_ins import MAX_LINKS, NOTE_SECONDS, SignIns, key_of
from heinzel.kernel import HeinzelError
from heinzel.modules.system.client._devices import Device
from heinzel.services.core._paired_devices import Standing

pytestmark = pytest.mark.unit

FIRST = "t" * 43


class Store:
    """The paired devices, and whether they can be read."""

    def __init__(self, *devices: str) -> None:
        self.devices = set(devices)
        self.unused: set[str] = set()
        self.damaged = False
        self.now = 0.0
        self.noted: list[str] = []

    def paired(self) -> list[Device]:
        now = datetime(2026, 12, 22, tzinfo=UTC)
        return [Device(id=d, name=d, created=now, last_used=now, sha256="0" * 64) for d in sorted(self.devices)]

    def used(self, device: str) -> None:
        self.noted.append(device)

    def standing(self, device: str) -> Standing:
        if self.damaged:
            msg = "The paired device store is damaged"
            raise HeinzelError(msg)
        return "unused" if device in self.unused else "paired" if device in self.devices else "gone"


@pytest.fixture
def store() -> Store:
    return Store("phone", "mac")


@pytest.fixture
def links(store) -> SignIns:
    return SignIns(FIRST, store, clock=lambda: store.now)


def test_a_session_stands_until_one_of_the_devices_that_hold_it_is_removed(links, store):
    handed_on = links.new()
    phone, mac = links.accept(handed_on), links.accept(FIRST)
    assert phone is not None
    assert mac is not None
    links.holds(phone, "phone")
    links.holds(mac, "mac")
    store.devices.remove("phone")
    assert links.accept(handed_on) is None
    assert not links.still(phone)
    assert links.accept(FIRST) == mac
    assert links.current() == FIRST


def test_a_device_that_went_unused_leaves_its_links_to_the_others(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    links.holds(key, "phone")
    alone = links.accept(links.new())
    assert alone is not None
    links.holds(alone, "phone")
    store.unused.add("phone")
    assert links.still(key)  # nobody removed anything
    assert not links.still(alone)  # its own sign-in ends
    store.unused.clear()
    store.devices.remove("phone")  # its record goes a day later
    assert links.still(key)
    store.devices.remove("mac")  # this one a person removes
    assert not links.still(key)


def test_untying_comes_before_the_record_goes(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    links.holds(key, "phone")
    links.untie({"phone"})  # nobody asked for the link since the phone went unused
    store.devices.remove("phone")
    assert links.still(key)


def test_an_older_versions_link_is_not_tied_to_what_went_unused_before(store):
    store.unused.add("phone")
    after = SignIns(FIRST, store, handed=None)
    store.devices.remove("phone")
    assert after.accept(FIRST) is not None
    store.unused.add("mac")
    assert SignIns(FIRST, store, handed=None).accept(FIRST) is not None  # an app that never showed its device token


def test_the_next_link_is_new_once_the_shared_one_ended(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    links.holds(key, "phone")  # both opened the same link
    store.devices.remove("phone")
    after = links.current()
    assert after != FIRST
    assert links.accept(after) is not None
    assert links.accept(FIRST) is None
    assert links.current() == after


def test_a_link_ends_with_the_page_that_made_it(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    handed_on = links.new(by=key)
    store.devices.remove("mac")
    assert links.accept(handed_on) is None


def test_it_names_the_one_device_that_holds_a_session(links):
    key = links.accept(FIRST)
    assert key is not None
    assert links.device_of(key) is None
    links.holds(key, "mac")
    assert links.device_of(key) == "mac"
    links.holds(key, "phone")
    assert links.device_of(key) is None  # it may be either
    assert links.device_of("unknown") is None
    links.holds("unknown", "mac")  # nothing to hold


def test_using_the_session_counts_as_using_its_one_device(links, store):
    used = store.noted
    key = links.accept(FIRST)
    assert key is not None
    assert used == []  # nobody said who it is
    links.holds(key, "phone")
    assert [links.accept(FIRST) for _ in range(3)] == [key] * 3
    assert used == ["phone"]
    store.now += NOTE_SECONDS
    links.accept(FIRST)
    assert used == ["phone", "phone"]
    links.holds(key, "mac")  # either may be the one: their pages say so themselves
    store.now += NOTE_SECONDS
    links.accept(FIRST)
    assert used == ["phone", "phone"]


def test_an_unreadable_store_counts_as_before_for_half_a_minute(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    assert links.accept(FIRST) is not None
    store.damaged = True
    store.now = TRUST_SECONDS - 1
    assert links.accept(FIRST) is not None
    store.now = TRUST_SECONDS + 1
    assert links.accept(FIRST) is None
    with pytest.raises(HeinzelError):
        links.still(key)  # what is open asks for itself, and gives it the same time
    assert links.current() == FIRST  # a fault makes no new link
    store.damaged = False
    assert links.accept(FIRST) is not None


def test_the_list_is_bounded_and_keeps_who_signed_in(links):
    kept = links.new()
    key = links.accept(kept)
    assert key is not None
    links.holds(key, "phone")
    made = [links.new() for _ in range(MAX_LINKS + 5)]
    assert links.accept(kept) is not None
    assert links.accept(FIRST) is not None
    assert links.accept(made[-1]) is not None
    assert links.accept(made[0]) is None
    assert len(links.handover()) == MAX_LINKS


def test_a_restart_hands_on_who_holds_which_link(links, store):
    key = links.accept(links.new())
    assert key is not None
    links.holds(key, "phone")
    handed: list[tuple[str, tuple[str, ...]]] = []
    value, reader = _resume.offer(7, links.current(), None, links.handover())
    assert os.get_inheritable(reader)
    resume, _ = _resume.accept(value, None, handed)
    assert resume == f"7:{FIRST}"
    after = SignIns(FIRST, store, handed=handed)
    assert after.still(key)
    store.devices.remove("phone")
    assert not after.still(key)
    assert after.accept(FIRST) is not None


def test_a_full_handover_still_says_who_holds_the_servers_own_link(links, store):
    key = links.accept(FIRST)
    assert key is not None
    links.holds(key, "mac")
    for _ in range(MAX_LINKS - 1):
        made = links.accept(links.new())
        assert made is not None
        links.holds(made, "phone")
    handed: list[tuple[str, tuple[str, ...]]] = []
    value, _ = _resume.offer(7, links.current(), "b" * 64, links.handover())
    _resume.accept(value, None, handed)
    assert len(handed) < MAX_LINKS  # there was no room for all
    after = SignIns(FIRST, store, handed=handed)
    store.devices.remove("mac")
    assert after.accept(FIRST) is None


def test_an_older_version_hands_on_no_list_so_any_removal_ends_its_link(store):
    after = SignIns(FIRST, store, handed=None)
    assert after.accept(FIRST) is not None
    store.devices.remove("phone")
    assert after.accept(FIRST) is None


def test_a_handover_never_outgrows_the_pipe_and_leaves_the_oldest_links_behind():
    links = [(key_of(str(n)), (f"{n:08x}", f"{n + 1:08x}")) for n in range(MAX_LINKS)]
    value, reader = _resume.offer(7, FIRST, "b" * 64, links)
    handed: list[tuple[str, tuple[str, ...]]] = []
    assert _resume.accept(value, None, handed) == (f"7:{FIRST}", "b" * 64)
    assert 0 < len(handed) < MAX_LINKS
    assert handed == links[-len(handed) :]
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.close(reader)


@pytest.mark.parametrize("links", ["x", [["k", "d"]], [["k", [1]]], [[1, []]], [["k"]], {"k": []}, None])
def test_anything_else_in_the_place_of_the_links_is_none(links):
    reader, writer = os.pipe()
    os.write(writer, json.dumps({"token": FIRST, "bridge": None, "links": links}).encode())
    os.close(writer)
    handed: list[tuple[str, tuple[str, ...]]] = []
    assert _resume.accept(f"7:pipe-{reader}", None, handed) == (f"7:{FIRST}", None)
    assert handed == []
