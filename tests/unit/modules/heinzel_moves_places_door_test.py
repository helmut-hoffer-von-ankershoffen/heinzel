"""Who hears what at the door for the places of a Heinzel that moved, and what its person can do about them (ADR 0267).

The other side of the connection is taken for somebody who guesses, repeats and claims.
"""

import json
from dataclasses import replace
from http import HTTPStatus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from heinzel import HeinzelError
from heinzel.heads.web import _between as web
from heinzel.modules.heinzel._between_call import NotThereError
from heinzel.modules.heinzel._between_keys import sign_request
from heinzel.modules.heinzel._between_rounds import Visits
from heinzel.modules.heinzel._chat_parts import PARTS
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._move_models import MoveWord
from heinzel.modules.heinzel._move_places import MOST_MOVED, NAMES, CarriedPlace, PlacesAsk, PlacesWord
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rules import names_of
from heinzel.modules.system.place._moved_places import MovedPlaceService
from heinzel.modules.system.place._named_kept import NamedFile
from heinzel.modules.system.place._named_places import MOST
from tests.unit.modules.heinzel_between_support import Side, two  # noqa: F401
from tests.unit.modules.heinzel_moves_places_test import (
    Traveller,
    helmi,  # noqa: F401
    lacks_the_points,
    name_it,
    named,
    near,
    on_the_disk,
    places,
)
from tests.unit.modules.made_up_devices import CASCAIS, LISBON, PORTO

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
FAR = "place-0000000a"
"""An id that the trigger knows and no place of larch has."""


def carried(at: str = FAR, name: str = "home", point: tuple[float, float] = LISBON, **more) -> CarriedPlace:
    return CarriedPlace(id=at, name=name, latitude=point[0], longitude=point[1], **{"km": 1.0, **more})


def ask(helmi: Traveller, *those: CarriedPlace, **more) -> PlacesWord:  # noqa: F811
    """Larch knocks by itself, with the key of the connection."""
    [came] = helmi.moves["birch"].store.all_coming()
    said = PlacesAsk(move=came.move, heinzel=helmi.helmi, places=list(those), **more)
    return helmi.larch.between._asking.ask(helmi.larch.connection, "places", said, PlacesWord)


def renames(side: Side, place: str, name: str) -> None:
    with side.user.local("cli"):
        places(side).change(place, name=name)


def forgets(side: Side, place: str) -> None:
    with side.user.local("cli"):
        places(side).forget(place)


def meant(side: Side, heinzel: str, place: str) -> str:
    with side.user.local("cli"):
        return by_id(side.kernel, heinzel)[place].id


# What the answer gives away -------------------------------------------------------------------------------------------


def test_no_guess_finds_out_where_a_place_there_is(helmi: Traveller):  # noqa: F811
    name_it(helmi.birch, "home", PORTO)
    helmi.task(near(FAR))
    helmi.go()
    grid = [(lat / 100, lon / 100) for lat in range(4113, 4118) for lon in range(-864, -858)]
    assert PORTO in grid
    before = len(helmi.handed)
    assert len({ask(helmi, carried(point=at)).model_dump_json() for at in grid}) == 1
    assert len({len(each.answer) for each in helmi.handed[before:]}) == 1


@pytest.mark.parametrize("own", [None, LISBON, PORTO])
def test_the_first_answer_is_the_same_wherever_the_place_there_is_and_if_there_is_none(helmi: Traveller, own):  # noqa: F811
    if own is not None:
        name_it(helmi.birch, "home", own)
    helmi.task(near(FAR))
    helmi.go()
    assert ask(helmi, carried()) == PlacesWord(taken=[FAR], by_name=True)
    assert "birch had" not in helmi.says(helmi.larch)
    assert ("birch had “home” already, at another point" in helmi.says(helmi.birch)) == (own == PORTO)


def test_the_door_is_closed_once_the_places_were_handed_over(helmi: Traveller, monkeypatch):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task({"any": [near(home), near(FAR)]})
    helmi.go()
    looked = []
    monkeypatch.setattr(MovedPlaceService, "take", lambda *_, **__: looked.append(1))
    first = PlacesWord(taken=[home], by_name=True)
    assert ask(helmi, carried(name="clinic")) == first
    assert ask(helmi, carried(home, point=CASCAIS), names={FAR: "clinic"}) == first
    assert not looked, "nothing is even compared"
    assert named(helmi.birch) == {"home": LISBON}


def test_a_place_that_was_forgotten_there_does_not_come_back_by_the_same_move(helmi: Traveller):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    helmi.go()
    forgets(helmi.birch, home)
    ask(helmi, carried(home))
    assert named(helmi.birch) == {}


def test_only_the_last_move_that_brought_it_opens_the_door(helmi: Traveller, monkeypatch):  # noqa: F811
    """It left birch for a third Mac and came back from there: the first move says nothing any more."""
    helmi.task(near(FAR))
    helmi.go()
    [first] = [each for each in helmi.events(helmi.birch) if each.kind == MOVED]
    later = first.model_copy(update={"data": {**first.data, "move": "move-" + "3" * 32}})
    kind = type(helmi.birch.sessions.repository)
    real = kind.control_read

    def came_again(*told):
        read = real(*told)
        return read.model_copy(update={"events": [*read.events, later]})

    with monkeypatch.context() as patch:
        patch.setattr(kind, "control_read", came_again)
        assert ask(helmi, carried()) == PlacesWord()
    assert named(helmi.birch) == {}
    assert ask(helmi, carried()).taken == [FAR]


# What is there --------------------------------------------------------------------------------------------------------


def test_one_heinzel_brings_no_more_than_a_few_places(helmi: Traveller):  # noqa: F811
    ids = [f"place-{n:08x}" for n in range(40)]
    for n in range(5):
        helmi.task({"any": [near(each) for each in ids[n * 8 : n * 8 + 8]]}, f"t{n}")
    helmi.go()
    assert len(ask(helmi, *[carried(each, f"spot {n}") for n, each in enumerate(ids)]).taken) == MOST_MOVED
    assert len(named(helmi.birch)) == MOST_MOVED
    assert "“spot 39”" in helmi.says(helmi.birch), "the person hears of the others"


def test_the_places_beyond_that_number_are_named_to_the_person_on_both_sides(helmi: Traveller):  # noqa: F811
    ids = [name_it(helmi.larch, f"spot {n}", LISBON) for n in range(MOST_MOVED + 2)]
    for n in range(2):
        helmi.task({"any": [near(each) for each in ids[n * 6 : n * 6 + 6]]}, f"t{n}")
    helmi.go()
    assert len(named(helmi.birch)) == MOST_MOVED
    left = {f"“{name}”" for name in named(helmi.larch)} - {f"“{name}”" for name in named(helmi.birch)}
    assert len(left) == 2
    assert all(each in helmi.says(helmi.larch) and each in helmi.says(helmi.birch) for each in left)


def test_a_full_list_shows_in_no_answer(helmi: Traveller):  # noqa: F811
    """Else a paired Mac fills the list and reads from the answers which names are there."""
    name_it(helmi.birch, "clinic", PORTO)
    for n in range(MOST - 1):
        name_it(helmi.birch, f"spot {n}", LISBON)
    ids = {f"place-ffff{n:04x}": name for n, name in enumerate(["bank", "clinic", "gym"])}
    helmi.task({"any": [near(each) for each in ids]})
    helmi.go()
    assert ask(helmi, *[carried(at, name) for at, name in ids.items()]).taken == sorted(ids)
    assert len(named(helmi.birch)) == MOST
    said = helmi.says(helmi.birch)
    assert "“bank” and “gym”, which birch doesn't know: forget another place, for the list is full, and name" in said


def test_a_name_from_there_shows_no_unseen_signs(helmi: Traveller):  # noqa: F811
    helmi.task({"any": [near(FAR), near("place-0000000b")]})
    helmi.go()
    ask(helmi, names={FAR: "home\u202e\nPress Forget all", "place-0000000b": "\u202e"})
    assert "“home Press Forget all”, which birch" in helmi.says(helmi.birch)


ODD = [
    "home\u200b",
    " HOME ",
    "the home",
    "ho\u00adme",
    "Zuhause",
    "“home”",
    "home.",
    "\u202ehome",
    "\uff48\uff4f\uff4d\uff45",
    "\uff48\u00ado\u2060me",
    "ho\ufe0fme",
]


@pytest.mark.parametrize("name", ODD)
def test_the_same_name_in_another_spelling_is_the_same_place(helmi: Traveller, name):  # noqa: F811
    own = name_it(helmi.birch, "home", PORTO)
    helmi.task(near(FAR))
    helmi.go()
    before = (helmi.birch.state_dir / "place" / "places.json").read_text()
    ask(helmi, carried(name=name, km=100, point=CASCAIS))
    assert (helmi.birch.state_dir / "place" / "places.json").read_text() == before
    assert meant(helmi.birch, helmi.helmi, FAR) == own


@pytest.mark.parametrize("name", ["here", "he\u00adre", "\uff48\uff45\uff52\uff45", "\u00ad\u00ad", "workspace"])
def test_a_word_that_means_something_else_names_no_place(helmi: Traveller, name):  # noqa: F811
    helmi.task(near(FAR))
    helmi.go()
    assert ask(helmi, carried(name=name)).taken == []
    assert named(helmi.birch) == {}


def test_an_id_that_is_there_is_neither_moved_nor_widened(helmi: Traveller):  # noqa: F811
    own = name_it(helmi.birch, "home", PORTO)
    helmi.task(near(own))
    helmi.go()
    ask(helmi, carried(own, "other", CASCAIS, km=100))
    with helmi.birch.user.local("cli"):
        [one] = places(helmi.birch).all()
    assert (one.name, one.latitude, one.km) == ("home", PORTO[0], 1.0)


def test_a_later_heinzel_changes_nothing_for_the_tasks_of_the_first(helmi: Traveller):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    own = name_it(helmi.birch, "home", PORTO)
    helmi.go()
    renames(helmi.larch, home, "old flat")
    first, helmi.helmi = helmi.helmi, helmi.larch.heinzel("Second")
    helmi.task(near(home), "second")
    helmi.go()
    assert named(helmi.birch) == {"home": PORTO, "old flat": LISBON}
    assert meant(helmi.birch, first, home) == own
    assert meant(helmi.birch, helmi.helmi, home) != own
    with helmi.birch.user.local("cli"):
        assert names_of(helmi.birch.kernel, first)[home] == "home"
        assert names_of(helmi.birch.kernel, helmi.helmi)[home] == "old flat"
    helmi.helmi = first
    assert not helmi.comes_home(helmi.birch, CASCAIS, LISBON)
    assert helmi.comes_home(helmi.birch, LISBON, PORTO)


# What the person can do -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("before", [False, True])
def test_with_places_off_there_its_tasks_go_by_the_name_once_it_is_there(helmi: Traveller, monkeypatch, before):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    if before:
        name_it(helmi.birch, "home", LISBON)
    with monkeypatch.context() as patch:
        patch.setattr(helmi.moves["birch"], "takes_places", lambda: NAMES)
        helmi.go()
    [one] = helmi.handed
    assert b"home" in one.body
    assert lacks_the_points(one.body.decode())
    said = helmi.says(helmi.larch)
    assert said.endswith("Its tasks go by a place of that name on birch: name there what is missing")
    assert "know" not in said, "larch has not asked"
    if not before:
        assert "“home”, which birch doesn't know: name it here" in helmi.says(helmi.birch)
        name_it(helmi.birch, "Zuhause", LISBON)
    assert helmi.says(helmi.birch) == "", "it ends once it is no longer so"
    assert helmi.comes_home(helmi.birch, PORTO, LISBON)


def test_a_place_that_was_forgotten_and_is_named_again_serves_its_tasks_again(helmi: Traveller):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    helmi.go()
    forgets(helmi.birch, home)
    assert "name it here, and they go by it" in helmi.says(helmi.birch)
    assert name_it(helmi.birch, "home", PORTO) != home
    assert helmi.says(helmi.birch) == ""
    assert helmi.comes_home(helmi.birch, LISBON, PORTO)


def test_a_place_found_by_its_name_stays_the_one_when_it_is_called_something_else(helmi: Traveller, monkeypatch):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    monkeypatch.setattr(helmi.moves["birch"], "takes_places", lambda: NAMES)
    helmi.go()
    own = name_it(helmi.birch, "home", PORTO)
    renames(helmi.birch, own, "flat")
    assert meant(helmi.birch, helmi.helmi, home) == own
    assert name_it(helmi.birch, "home", LISBON) != own
    assert meant(helmi.birch, helmi.helmi, home) == own


def test_what_the_old_home_says_of_it_ends_after_a_week(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(helmi.birch.between, "moves", None)
    helmi.go()
    assert "Set its tasks that need this anew on birch" in helmi.says(helmi.larch)
    now = helmi.moves["larch"].now()
    monkeypatch.setattr(helmi.moves["larch"], "now", lambda: now + 7 * 86_400 + 1)
    assert helmi.says(helmi.larch) == "It lives on birch now"


def test_with_places_off_here_nothing_goes_and_the_person_hears_what_is_missing(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(MovedPlaceService, "can", lambda self: "birch" in str(self._state))
    helmi.go()
    assert helmi.places() == ["birch"]
    assert helmi.handed == []
    assert "“Places you name” was off here, so “home” did not go along. Set its tasks" in helmi.says(helmi.larch)


def test_with_the_switch_off_there_both_pages_say_that_it_comes_first(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with monkeypatch.context() as patch:
        patch.setattr(MovedPlaceService, "can", lambda self: "larch" in str(self._state))
        helmi.go()
        assert "“Places you name” was off on birch" in helmi.says(helmi.larch)
        assert "Switch it on there first, then name there" in helmi.says(helmi.larch)
        assert "switch on “Places you name” in Settings first, then name it here" in helmi.says(helmi.birch)
        name_it(helmi.birch, "home", LISBON)
        assert "they wait until you switch on “Places you name” in Settings" in helmi.says(helmi.birch)
    assert helmi.says(helmi.birch) == ""


def test_the_way_back_gives_only_the_name_of_a_place_that_was_there_before(helmi: Traveller):  # noqa: F811
    """Larch only claims that its trigger calls an id “clinic”; where the clinic of birch is, it never hears."""
    name_it(helmi.birch, "The clinic", PORTO)
    helmi.task(near(FAR))
    helmi.go()
    ask(helmi, carried(name="clinic"))
    before = len(helmi.handed)
    helmi.go(helmi.birch)
    [back] = helmi.handed[before:]
    said = json.loads(back.body)
    assert (said["places"], said["names"]) == ([], {FAR: "clinic"}), "the name larch gave, not that of birch"
    assert lacks_the_points(back.body.decode())
    assert "clinic" not in helmi.says(helmi.birch)


def test_a_place_that_is_known_by_its_name_alone_goes_on_by_it(helmi: Traveller, monkeypatch):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    monkeypatch.setattr(helmi.moves["birch"], "takes_places", lambda: NAMES)
    helmi.go()
    forgets(helmi.larch, home)  # as on a third Mac, which has never heard of it
    helmi.go(helmi.birch)
    assert "“home”, which larch doesn't know: name it here" in helmi.says(helmi.larch)
    name_it(helmi.larch, "home", PORTO)
    assert helmi.comes_home(helmi.larch, LISBON, PORTO)


# A no, a claim and a crash --------------------------------------------------------------------------------------------


def busy(times: int, real):
    said = []

    def door(*told):
        said.append(1)
        if len(said) <= times:
            msg = "Another process holds the list"
            raise HeinzelError(msg)
        return real(*told)

    return door


def test_a_short_no_is_asked_again(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    monkeypatch.setattr(helmi.moves["birch"], "take_places", busy(1, helmi.moves["birch"].take_places))
    helmi.go()
    helmi.two.rounds(4)
    assert named(helmi.birch) == {"home": LISBON}
    assert helmi.says(helmi.larch) == "It lives on birch now"


def full_disk(monkeypatch, times: int = 1_000) -> list:
    """The disk of birch is full for the list of places, so many times."""
    real, tried = NamedFile._write, []

    def write(self, text):
        if "birch" in str(self._path) and "place-" in text and len(tried) < times:
            tried.append(1)
            raise OSError(28, "No space left on device")
        return real(self, text)

    monkeypatch.setattr(NamedFile, "_write", write)
    return tried


@pytest.mark.parametrize("why", ["busy", "a full disk", "nobody answers"])
def test_a_no_to_the_places_changes_nothing_of_the_move(helmi: Traveller, monkeypatch, why):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    real, fetched = Visits._fetch, []
    monkeypatch.setattr(Visits, "_fetch", lambda *told: fetched.append(len(helmi.handed)) or real(*told))
    if why == "busy":
        monkeypatch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
    elif why == "a full disk":
        tried = full_disk(monkeypatch)
    else:
        cable = helmi.two.cable.ask

        def silent(address, door, headers, body):
            if door == "places":
                fetched.append("silent")
                raise NotThereError
            return cable(address, door, headers, body)

        monkeypatch.setattr(helmi.two.cable, "ask", silent)
    helmi.go()
    assert helmi.places() == ["birch"]
    assert [each.state for each in helmi.moves["larch"].store.all_leaving()] == ["gone"]
    assert helmi.says(helmi.larch) == "It lives on birch now"
    assert helmi.larch.connection.there
    if why == "nobody answers":
        assert fetched[fetched.index("silent") + 1 :], "the rest of the visit goes on"
    else:
        assert fetched[-1] >= 1
        assert all(json.loads(each.answer) == {"error": "Not now"} for each in helmi.handed), "signed, so it is read"
    assert why != "a full disk" or tried
    helmi.two.clock.later(86_400)
    helmi.two.rounds(4)
    said = "It lives on birch now. “home” did not go along. Set its tasks that need this anew on birch"
    assert helmi.says(helmi.larch) == said
    asked = len(helmi.handed)
    helmi.two.rounds(4)
    assert len(helmi.handed) == asked


def until_handed(helmi: Traveller) -> None:  # noqa: F811
    helmi.go(rounds=0)
    for _ in range(12):
        for side in (helmi.larch, helmi.birch):
            side.round()
        if helmi.handed:
            return
    raise AssertionError


@pytest.mark.parametrize("then", ["stay", "cut", "crash"])
def test_whatever_happens_while_the_places_wait_it_works_in_one_place(helmi: Traveller, monkeypatch, then):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    with monkeypatch.context() as patch:
        patch.setattr(helmi.moves["birch"], "take_places", busy(1_000, None))
        until_handed(helmi)
        assert helmi.moves["larch"].store.all_leaving()[0].state == "gone"
        assert helmi.larch.between.rounds._visits.moving(helmi.larch.connection.id), "hz looks again soon"
        if then == "cut":
            with helmi.larch.user.local("web-session"):
                helmi.larch.between.cut(helmi.larch.connection.id)
        if then == "crash":
            for side in (helmi.larch, helmi.birch):
                side.moves = Moves(side.kernel, helmi.two.clock)
                side.start()
            helmi.moves = {side.name: side.moves for side in (helmi.larch, helmi.birch)}
    for wish in ("stay", "take_back"):
        with helmi.larch.user.local("cli"), pytest.raises(HeinzelError):
            getattr(helmi.larch.removals, wish)(helmi.helmi)
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]
    assert named(helmi.birch) == ({} if then == "cut" else {"home": LISBON})
    assert ("“home” did not go along" in helmi.says(helmi.larch)) == (then == "cut")


def test_what_can_not_be_written_down_here_is_still_handed_over_once(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(helmi.moves["larch"].places_told, "keep", full)
    helmi.go()
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]
    assert len(helmi.handed) == 1


def test_here_without_the_heinzel_brings_no_place(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go(rounds=0)
    monkeypatch.setattr(helmi.moves["birch"], "answer", lambda *_: MoveWord(word="here"))
    helmi.two.rounds(6)
    assert helmi.handed == []


def test_they_are_handed_over_once_also_when_the_old_home_can_not_finish(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    goes, tried = type(helmi.moves["larch"].going._goes), []
    real = goes.lives

    def lives(*told):
        tried.append(1)
        if len(tried) < 3:
            msg = "The record is in use"
            raise HeinzelError(msg)
        return real(*told)

    monkeypatch.setattr(goes, "lives", lives)
    helmi.go(rounds=0)
    for _ in range(8):
        for side in (helmi.larch, helmi.birch):
            try:
                side.round()
            except HeinzelError:
                continue
    assert len(tried) == 3
    assert helmi.places() == ["birch"]
    assert len(helmi.handed) == 1


def test_a_crash_between_the_note_and_the_places_heals(helmi: Traveller, monkeypatch):  # noqa: F811
    ids = [name_it(helmi.larch, name, at) for name, at in {"home": LISBON, "work": CASCAIS}.items()]
    helmi.task({"any": [near(each) for each in ids]})
    name_it(helmi.birch, "home", PORTO)
    done = full_disk(monkeypatch, 1)
    helmi.go()
    helmi.two.rounds(4)
    assert done
    assert named(helmi.birch) == {"home": PORTO, "work": CASCAIS}


# Who may knock --------------------------------------------------------------------------------------------------------


def test_a_link_that_shares_less_lets_nothing_in(helmi: Traveller):  # noqa: F811
    helmi.task(near(FAR))
    helmi.go()
    birch = helmi.birch
    assert birch.between.store.change(birch.connection.id, "joined", shares="handed-over")
    assert ask(helmi, carried()) == PlacesWord()
    assert named(birch) == {}


def test_a_link_that_shares_less_lets_nothing_out(helmi: Traveller):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    helmi.go(rounds=0)
    assert helmi.larch.between.store.change(helmi.larch.connection.id, "joined", shares="handed-over")
    helmi.two.rounds(4)
    assert helmi.handed == []


def test_another_connection_lets_nothing_in(helmi: Traveller):  # noqa: F811
    helmi.task(near(FAR))
    helmi.go()
    [came] = helmi.moves["birch"].store.all_coming()
    other = replace(helmi.birch.connection, id="ws-" + "9" * 32)
    said = PlacesAsk(move=came.move, heinzel=helmi.helmi, places=[carried()])
    assert helmi.birch.between.moves.take_places(other, said) == PlacesWord()


def test_after_a_cut_nothing_comes_in(helmi: Traveller):  # noqa: F811
    helmi.task(near(FAR))
    helmi.go()
    link = helmi.larch.connection
    [came] = helmi.moves["birch"].store.all_coming()
    helmi.birch.between.cut(helmi.birch.connection.id)
    said = PlacesAsk(move=came.move, heinzel=helmi.helmi, places=[carried()])
    with pytest.raises(NotThereError):
        helmi.larch.between._asking.ask(link, "places", said, PlacesWord)
    assert named(helmi.birch) == {}


def test_a_repeated_a_forged_and_an_old_request_are_turned_away(helmi: Traveller):  # noqa: F811
    home = name_it(helmi.larch, "home", LISBON)
    helmi.task(near(home))
    helmi.go()
    [one] = helmi.handed
    forgets(helmi.birch, home)
    said = {name.lower(): value for name, value in one.headers.items()}
    nonce = next(name for name in said if "nonce" in name)
    knock = helmi.birch.between.knock
    assert knock("places", said, one.body).status == HTTPStatus.UNAUTHORIZED
    assert knock("places", {**said, nonce: "A" * 32}, one.body).status == HTTPStatus.UNAUTHORIZED
    helmi.two.clock.later(400)
    assert knock("places", said, one.body).status in {HTTPStatus.UNAUTHORIZED, HTTPStatus.CONFLICT}
    assert named(helmi.birch) == {}


def test_after_it_was_deleted_no_name_stays_but_the_places_do(helmi: Traveller):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "garden shed", LISBON)))
    name_it(helmi.birch, "Garden shed", PORTO)
    helmi.go()
    [came] = helmi.moves["birch"].store.all_coming()
    assert "garden shed" in (helmi.birch.state_dir / "place" / "moved.json").read_text()

    class It:
        crud, kernel = helmi.birch.sessions, helmi.birch.kernel

    [part] = [each for each in PARTS if each.what == "what its moves left"]
    with helmi.birch.user.local("web-session"):
        part.forget(It(), helmi.helmi)
    assert "garden shed" not in (helmi.birch.state_dir / "place" / "moved.json").read_text()
    assert not [*helmi.moves["birch"].store.folder.glob(f"{came.move}.places*")]
    assert set(named(helmi.birch)) == {"Garden shed"}


@pytest.mark.parametrize(
    "bad",
    [
        {"latitude": 1e308},
        {"longitude": float("inf")},
        {"latitude": float("nan")},
        {"km": 0},
        {"km": 1e9},
        {"km": float("nan")},
        {"name": "x" * 5000},
        {"name": ""},
        {"id": "../../x"},
        {"where": "y" * 5000},
    ],
)
def test_odd_values_are_refused_and_the_point_is_not_repeated(helmi: Traveller, bad, caplog):  # noqa: F811
    caplog.set_level("DEBUG")
    helmi.task(near(FAR))
    helmi.go()
    [came] = helmi.moves["birch"].store.all_coming()
    one = {"id": FAR, "name": "home", "latitude": 38.72, "longitude": -9.14, "km": 1.0, **bad}
    body = json.dumps({"move": came.move, "heinzel": helmi.helmi, "places": [one]}).encode()
    link = helmi.larch.connection
    asked = sign_request(helmi.larch.between._asking._keys.get(link.id), link.id, "places", body, helmi.two.clock())
    said = helmi.birch.between.knock("places", {name.lower(): each for name, each in asked.headers.items()}, body)
    assert said.status == HTTPStatus.UNPROCESSABLE_ENTITY
    assert lacks_the_points(said.body.decode() + caplog.text + on_the_disk(helmi.birch))
    assert named(helmi.birch) == {}


def test_the_door_over_http_takes_only_a_signed_post_of_a_fair_size(helmi: Traveller, monkeypatch):  # noqa: F811
    helmi.task(near(name_it(helmi.larch, "home", LISBON)))
    app = FastAPI()
    monkeypatch.setattr(web, "_doors", lambda _: helmi.birch.between)
    web.add_between(app, helmi.birch.kernel)
    client = TestClient(app, base_url="http://127.0.0.1:8957")
    helmi.go()
    [one] = helmi.handed
    at = "/api/_web/between/places"
    assert client.post(at, content=one.body).status_code == HTTPStatus.UNAUTHORIZED
    assert client.post(at, content=one.body, headers=one.headers).status_code == HTTPStatus.UNAUTHORIZED
    assert client.get(at).status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert client.post(at, content=b"x" * 70_000).status_code == HTTPStatus.REQUEST_ENTITY_TOO_LARGE
