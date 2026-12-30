"""The day in which the places of a Heinzel that moved are offered: whatever let them go has to hold when they do."""

import json
from collections.abc import Callable

import pytest

from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_call import NotThereError
from heinzel.modules.heinzel._between_models import MOST_PEOPLE
from heinzel.modules.heinzel._between_rounds import Visits
from heinzel.modules.heinzel._chat_parts import PARTS
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_offers import Offers
from heinzel.modules.heinzel._move_places import CarriedPlace, PlacesWord
from heinzel.modules.system.place._moved_places import MovedPlaceService
from tests.unit.modules.heinzel_between_support import Side, two  # noqa: F401
from tests.unit.modules.heinzel_moves_places_door_test import ask, busy, carried, forgets, meant, renames
from tests.unit.modules.heinzel_moves_places_test import Traveller, helmi, name_it, named, near  # noqa: F401
from tests.unit.modules.heinzel_moves_things_test import deletion_at
from tests.unit.modules.made_up_devices import LISBON, PORTO

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
HOME: str = "It lives on birch now"
STAYED: str = f"{HOME}. “home” did not go along. Set its tasks that need this anew on birch"


class Waits:
    """Helmi lives on birch, which could not take its places yet."""

    def __init__(self, helmi: Traveller, free: Callable[[], None]) -> None:  # noqa: F811
        self.helmi, self.larch, self.birch, self.two = helmi, helmi.larch, helmi.birch, helmi.two
        self.home = name_it(helmi.larch, "home", LISBON)
        helmi.task(near(self.home))
        helmi.go()
        assert helmi.places() == ["birch"]
        assert named(helmi.birch) == {}
        free()
        helmi.two.cable.sent.clear()

    def points(self) -> list[CarriedPlace]:
        return [CarriedPlace(**each) for one in self.helmi.handed for each in json.loads(one.body)["places"]]


@pytest.fixture
def waits(helmi: Traveller, monkeypatch) -> Waits:  # noqa: F811
    door = helmi.moves["birch"]
    real = door.take_places
    monkeypatch.setattr(door, "take_places", busy(10_000, None))
    return Waits(helmi, lambda: monkeypatch.setattr(door, "take_places", real))


def test_they_go_later_when_nothing_has_changed(waits: Waits):
    waits.two.rounds()
    assert named(waits.birch) == {"home": LISBON}
    assert waits.helmi.says(waits.larch) == HOME


# What the person changed here -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("side", ["larch", "birch"])
def test_not_once_heinzels_may_not_move_between_the_two(waits: Waits, side):
    its = getattr(waits, side)
    its.between.store.allow(its.connection.id, "heinzels", on=False)
    waits.two.rounds()
    assert waits.helmi.handed == []
    assert waits.helmi.says(waits.larch) == STAYED
    its.between.store.allow(its.connection.id, "heinzels", on=True)
    waits.two.rounds()
    assert waits.helmi.handed == [], "that was settled"


def test_the_door_looks_at_its_own_switch(waits: Waits):
    waits.birch.between.store.allow(waits.birch.connection.id, "heinzels", on=False)
    assert ask(waits.helmi, carried(waits.home)) == PlacesWord()
    assert named(waits.birch) == {}


def test_not_once_places_are_switched_off_here(waits: Waits, monkeypatch):
    monkeypatch.setattr(MovedPlaceService, "can", lambda self: "birch" in str(self._state))
    waits.two.rounds()
    assert waits.helmi.handed == []


def test_not_once_the_place_is_forgotten_here(waits: Waits):
    forgets(waits.larch, waits.home)
    waits.two.rounds()
    assert waits.points() == []
    assert named(waits.birch) == {}


def test_only_the_point_of_now_goes(waits: Waits):
    assert name_it(waits.larch, "home", PORTO) == waits.home
    waits.two.rounds()
    assert [(each.latitude, each.longitude) for each in waits.points()] == [PORTO]


def test_not_once_it_is_deleted_here(waits: Waits):
    class It:
        crud, kernel = waits.larch.sessions, waits.larch.kernel

    [part] = [each for each in PARTS if each.what == "what its moves left"]
    with waits.larch.user.local("web-session"):
        part.forget(It(), waits.helmi.helmi)
    waits.two.rounds()
    assert waits.helmi.handed == []


def test_not_once_the_link_shares_less(waits: Waits):
    assert waits.larch.between.store.change(waits.larch.connection.id, "joined", shares="handed-over")
    waits.two.rounds()
    assert waits.helmi.handed == []


def test_not_over_a_new_link_after_a_cut(waits: Waits):
    for side in (waits.larch, waits.birch):
        with side.user.local("web-session"):
            for each in side.between.store.connections():
                side.between.cut(each.id)
    waits.two.connect()
    waits.two.rounds(3)
    assert waits.helmi.handed == []
    assert waits.helmi.says(waits.larch) == STAYED


# What changed there ---------------------------------------------------------------------------------------------------


def test_not_once_it_is_deleted_for_good_there(waits: Waits):
    with waits.birch.user.local("web-session"):
        assert deletion_at(waits.birch).delete(waits.helmi.helmi).deleted_at
    waits.two.rounds()
    assert waits.helmi.handed == []
    assert waits.helmi.says(waits.larch) == HOME
    waits.two.clock.later(86_400)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == HOME, "it is gone, so nothing is missing there"


def test_one_whose_name_is_not_told_lives_there_all_the_same(waits: Waits, monkeypatch):
    monkeypatch.setattr(Between, "people", lambda *_: [])
    monkeypatch.setattr(waits.birch.between, "nameless", lambda _: [waits.helmi.helmi])
    waits.two.rounds()
    assert named(waits.birch) == {"home": LISBON}


def test_a_list_that_ends_somewhere_says_nothing_of_who_is_missing(waits: Waits, monkeypatch):
    others = [f"hz-{n:026d}" for n in range(MOST_PEOPLE)]
    monkeypatch.setattr(waits.birch.between, "people", lambda _: [])
    monkeypatch.setattr(waits.birch.between, "nameless", lambda _: others)
    waits.two.rounds()
    assert named(waits.birch) == {"home": LISBON}


def test_the_door_says_that_it_does_not_live_there_any_more(waits: Waits, monkeypatch):
    """It went between the greeting and this."""
    monkeypatch.setattr(waits.helmi.moves["birch"]._arriving, "works", lambda *_: False)
    waits.two.rounds()
    assert named(waits.birch) == {}
    assert waits.helmi.says(waits.larch) == HOME


def test_a_task_that_was_set_anew_there_needs_no_word(waits: Waits):
    waits.helmi.task(near(name_it(waits.birch, "flat", PORTO)), "home", waits.birch)
    waits.two.rounds()
    assert waits.helmi.handed
    assert named(waits.birch) == {"flat": PORTO}
    assert waits.helmi.says(waits.larch) == HOME


def test_not_once_it_is_back(waits: Waits):
    with waits.birch.user.local("cli"):
        waits.helmi.moves["birch"].going.begin(waits.helmi.helmi, waits.birch.connection.id, "Helmi", "larch")
    for _ in range(4):
        waits.birch.round()
        waits.two.clock.later(3)
    waits.two.rounds(4)
    assert waits.helmi.places() == ["larch"]
    assert named(waits.larch) == {"home": LISBON}
    assert waits.helmi.says(waits.larch) == ""


# When -----------------------------------------------------------------------------------------------------------------


def test_an_hz_that_is_updated_within_the_day_gets_them_then(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with monkeypatch.context() as patch:
        patch.setattr(helmi.birch.between, "moves", None)
        helmi.go()
        assert "did not go along yet, for birch needs a newer hz" in helmi.says(helmi.larch)
        assert helmi.handed == []
    helmi.two.rounds()
    assert named(helmi.birch) == {"home": LISBON}
    assert helmi.says(helmi.larch) == HOME


def test_a_move_from_before_the_update_of_both_is_made_up_for(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with monkeypatch.context() as patch:
        patch.setattr(Moves, "offer_places", lambda *_: None)
        helmi.go()
    for side in (helmi.larch, helmi.birch):
        side.moves = Moves(side.kernel, helmi.two.clock)
        side.start()
    helmi.two.rounds(3)
    assert named(helmi.birch) == {"home": LISBON}


def test_one_that_does_not_answer_is_asked_once_in_a_visit(helmi: Traveller, monkeypatch):  # noqa: F811
    home, real, tried = name_it(helmi.larch, "home", LISBON), helmi.two.cable.ask, []

    def silent(address, door, headers, body):
        if door == "places":
            tried.append(1)
            raise NotThereError
        return real(address, door, headers, body)

    monkeypatch.setattr(helmi.two.cable, "ask", silent)
    for n in range(3):
        helmi.helmi = helmi.larch.heinzel(f"H{n}")
        helmi.task(near(home), f"t{n}")
        helmi.go()
    tried.clear()
    assert helmi.larch.between.rounds._visits.visit(helmi.larch.connection.id), "it is there all the same"
    assert len(tried) == 1


def soon(side: Side) -> bool:
    return side.between.rounds._visits.moving(side.connection.id)


def test_the_quick_look_ends_also_when_the_clock_is_set_back(waits: Waits, monkeypatch):
    offers, steady, now = waits.helmi.moves["larch"]._offers, [100.0], waits.two.clock()
    monkeypatch.setattr(offers, "_steady", lambda: steady[0])
    offers._seen.clear()
    [one] = offers.waiting(waits.larch.connection.id)
    monkeypatch.setattr(offers, "_now", lambda: one.changed - 40)
    assert soon(waits.larch)
    steady[0] += 61
    assert not soon(waits.larch)
    monkeypatch.setattr(offers, "_now", lambda: one.changed - 30 * 86_400)
    waits.two.rounds()
    assert waits.helmi.handed == [], "that day would last a month"
    assert now


def test_a_hello_from_there_brings_no_hello_back(waits: Waits, monkeypatch):
    """Else two that both wait would greet each other for ever."""
    greeted, real = [], Visits._greet
    monkeypatch.setattr(Visits, "_greet", lambda *told: greeted.append(1) or real(*told))
    waits.larch.between.rounds._visits.visit(waits.larch.connection.id, hello=False)
    assert (greeted, waits.helmi.handed) == ([], [])


def test_one_without_a_name_gets_its_places_too(helmi: Traveller):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with helmi.larch.user.local("cli"):
        helmi.moves["larch"].going.begin(helmi.helmi, helmi.larch.connection.id, "", "birch")
    helmi.two.rounds(5)
    assert named(helmi.birch) == {"home": LISBON}


def test_a_place_that_is_renamed_there_is_the_same_one_after_the_way_back(helmi: Traveller):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    helmi.go()
    renames(helmi.birch, home, "flat")
    helmi.go(helmi.birch)
    assert named(helmi.larch) == {"home": LISBON}
    assert meant(helmi.larch, helmi.helmi, home) == home


def test_every_offer_passes_the_one_gate(waits: Waits, monkeypatch):
    monkeypatch.setattr(Offers, "_may", lambda *_: "later")
    waits.two.rounds()
    assert waits.helmi.handed == []
