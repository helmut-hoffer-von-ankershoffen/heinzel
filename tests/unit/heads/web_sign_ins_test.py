"""A sign-in link's session ends with the device whose page holds it, and with no other (ADR 0046)."""

import json
import os
from collections.abc import Iterable

import pytest

from heinzel.heads.web import _resume
from heinzel.heads.web._removed import TRUST_SECONDS
from heinzel.heads.web._sign_ins import MAX_LINKS, NOTE_SECONDS, UNHELD_SECONDS, Handed, SignIns, key_of
from heinzel.kernel import HeinzelError
from heinzel.services.core._paired_devices import DevicesUnavailableError, Standing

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
        self.ended = ""

    def used(self, device: str) -> None:
        self.noted.append(device)

    def standing(self, devices: Iterable[str]) -> dict[str, Standing]:
        self._readable()
        return {d: "unused" if d in self.unused else "paired" if d in self.devices else "gone" for d in devices}

    def links_ended(self) -> str:
        self._readable()
        return self.ended

    def _readable(self) -> None:
        if self.damaged:
            msg = "The paired device store is damaged"
            raise HeinzelError(msg)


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


def test_an_older_versions_link_is_never_taken_over(store):
    """It comes without who holds it: a phone that was removed before the update stayed signed in with it."""
    after = SignIns(FIRST, store, handed=None)
    assert after.accept(FIRST) is None
    assert after.token != FIRST
    assert after.current() == after.token
    assert after.accept(after.token) is not None  # what this Mac's app and `hz ui open` ask for


@pytest.mark.parametrize("readable", [True, False])
def test_an_older_versions_link_is_not_taken_over_when_the_store_cannot_be_read_at_the_start(store, readable):
    """The devices could not be tied to it then, so a removal later ended nothing."""
    store.damaged = not readable
    after = SignIns(FIRST, store, handed=None)
    store.damaged = False
    store.devices.remove("phone")
    assert after.accept(FIRST) is None


def test_while_the_store_cannot_be_read_only_links_that_name_a_holder_are_taken_over(links, store):
    held, unheld = links.new(), links.new()
    key = links.accept(held)
    assert key is not None
    links.holds(key, "mac")
    handed = [*links.handover(), (key_of(unheld), (), ())]
    store.damaged = True
    after = SignIns(FIRST, store, handed=handed)
    store.damaged = False
    assert after.accept(held) == key
    assert after.accept(unheld) is None
    assert after.accept(FIRST) is None  # this server's own: nobody was named, so it begins with a new one
    assert after.accept(after.token) is not None


def test_all_links_ended_before_the_first_good_read_end_the_servers_own_too(store):
    store.damaged = True
    after = SignIns(FIRST, store)
    store.damaged = False
    store.ended = "again"  # `hz ui serve --revoke all`
    assert after.accept(FIRST) is None
    assert after.accept(after.current()) is not None


def test_a_token_the_list_does_not_name_is_not_taken_over(store):
    after = SignIns(FIRST, store, handed=[(key_of("another"), ("mac",), ())])
    assert after.accept(FIRST) is None
    assert after.accept("another") is not None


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
    with pytest.raises(DevicesUnavailableError):  # never "unknown": the page would forget a session that is good
        links.accept(FIRST)
    assert links.accept("somebody else's") is None
    with pytest.raises(HeinzelError):
        links.still(key)  # what is open asks for itself, and gives it the same time
    assert links.current() == FIRST  # a fault makes no new link
    store.damaged = False
    assert links.accept(FIRST) is not None


def opened(links: SignIns, device: str) -> str:
    """A link `device` opened: its page says who it is."""
    token = links.new()
    key = links.accept(token)
    assert key is not None
    links.holds(key, device)
    return token


def test_a_paired_browser_opens_as_many_links_as_it_likes(links, store):
    """Each `hz ui open` in it adds one it holds; its own older ones make room."""
    phone = opened(links, "phone")
    made = [opened(links, "mac") for _ in range(MAX_LINKS + 10)]
    new = links.new()
    assert links.accept(new) is not None  # the one just made always works
    assert links.accept(made[-1]) is not None
    assert links.accept(made[0]) is None
    assert links.accept(phone) is not None  # nobody else's goes
    assert links.accept(FIRST) is not None


def test_a_link_nobody_holds_makes_room_first(links, store):
    store.devices |= {f"d{n}" for n in range(MAX_LINKS)}
    held = [opened(links, f"d{n}") for n in range(MAX_LINKS - 2)]
    idle = links.new()
    new = links.new()
    assert links.accept(idle) is None
    assert all(links.accept(token) for token in (*held, new))


def test_no_room_is_said_and_nobodys_link_goes(links, store):
    store.devices |= {f"d{n}" for n in range(MAX_LINKS)}
    held = [opened(links, f"d{n}") for n in range(MAX_LINKS - 1)]
    with pytest.raises(HeinzelError, match="hz ui serve --devices"):
        links.new()
    assert all(links.accept(token) for token in (*held, FIRST))


def test_a_link_nobody_paired_with_ends_after_an_hour(links, store):
    idle, phone = links.new(), opened(links, "phone")
    store.now = UNHELD_SECONDS - 1
    assert links.accept(idle) is not None
    store.now = UNHELD_SECONDS
    assert links.accept(idle) is None
    store.now = 400 * 86400.0
    assert links.accept(phone) is not None  # as long as its device
    assert links.accept(FIRST) is not None  # what this computer's own app and commands ask for
    assert links.current() == FIRST


def test_making_a_link_is_not_holding_it(links, store):
    key = links.accept(FIRST)
    assert key is not None
    copied = links.new(by=key)  # while the page that makes it still pairs
    links.holds(key, "mac")
    from_a_paired_page = links.new(by=key)
    store.now = UNHELD_SECONDS
    assert links.accept(copied) is None
    assert links.accept(from_a_paired_page) is None


def test_removing_all_devices_ends_the_links_nobody_paired_with(links, store):
    idle, phone = links.new(), opened(links, "phone")
    shell = links.accept(idle)
    assert shell is not None
    store.ended, store.devices = "once", set()
    assert not links.still(shell)
    assert [links.accept(token) for token in (phone, FIRST)] == [None, None]
    after = links.current()  # `hz ui open` and this computer's app go on at once
    assert after != FIRST
    assert links.accept(after) is not None
    assert links.accept(links.new()) is not None


def test_a_restart_does_not_hand_on_what_nobody_holds(links, store):
    idle, phone = links.new(), opened(links, "phone")
    after = SignIns(FIRST, store, handed=links.handover())
    assert after.accept(idle) is None
    assert after.accept(phone) is not None
    assert after.accept(FIRST) is not None


def test_a_restart_hands_on_who_holds_which_link(links, store):
    key = links.accept(links.new())
    assert key is not None
    links.holds(key, "phone")
    handed: list[Handed] = []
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
    store.devices |= {f"{n:08x}" for n in range(MAX_LINKS)}
    for n in range(MAX_LINKS - 1):
        opened(links, f"{n:08x}")
    handed: list[Handed] = []
    value, _ = _resume.offer(7, links.current(), "b" * 64, links.handover())
    _resume.accept(value, None, handed)
    assert len(handed) < MAX_LINKS  # there was no room for all
    after = SignIns(FIRST, store, handed=handed)
    store.devices.remove("mac")
    assert after.accept(FIRST) is None


def test_a_handover_never_outgrows_the_pipe_and_leaves_the_oldest_links_behind():
    links = [(key_of(str(n)), (f"{n:08x}", f"{n + 1:08x}"), ()) for n in range(MAX_LINKS)]
    value, reader = _resume.offer(7, FIRST, "b" * 64, links)
    handed: list[Handed] = []
    assert _resume.accept(value, None, handed) == (f"7:{FIRST}", "b" * 64)
    assert 0 < len(handed) < MAX_LINKS
    assert handed == links[-len(handed) :]
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.close(reader)


@pytest.mark.parametrize(
    "links",
    ["x", [["k", "d", []]], [["k", [1], []]], [["k", [], [1]]], [[1, [], []]], [["k", []]], {"k": []}, None],
)
def test_anything_else_in_the_place_of_the_links_is_none(links):
    reader, writer = os.pipe()
    os.write(writer, json.dumps({"token": FIRST, "bridge": None, "links": links}).encode())
    os.close(writer)
    handed: list[Handed] = []
    assert _resume.accept(f"7:pipe-{reader}", None, handed) == (f"7:{FIRST}", None)
    assert handed == []
