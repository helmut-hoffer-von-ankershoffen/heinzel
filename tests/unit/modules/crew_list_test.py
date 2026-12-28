"""A list of all Heinzels costs what it says, not what it leaves out."""

import json
from collections import Counter

import pytest

from heinzel.modules.heinzel import _crew, _other_heinzels, _own_standing
from heinzel.modules.heinzel._crew import Crew as Everybody
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._message_names import Names
from heinzel.modules.heinzel._note_folder import NoteFolder
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_standing import StandingEntry, register_standing_entry, standing_entry
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._session_crud import SessionCrud
from tests.unit.modules.heinzel_message_test import Crew, crew  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def garden(crew: Crew):  # noqa: F811
    crew.services[SessionCrud] = crew.crud
    for each in range(8):
        crew.make(f"H{each}", role=f"Looks after bed {each}.")
    return crew


def listed(garden, about: str = "") -> dict:
    return json.loads(Everybody(garden.journal, garden.helmi, hears_all=False, kernel=garden.kernel).everybody(about))


def test_what_has_no_room_leaves_its_name_and_nothing_of_it_is_looked_up(garden, monkeypatch):
    whole = listed(garden)["heinzels"]
    size = len(json.dumps(whole[0], ensure_ascii=False).encode()) + len(json.dumps(whole[1], ensure_ascii=False))
    real, seen = Everybody._in_short, list[str]()
    monkeypatch.setattr(Everybody, "_in_short", lambda self, one: (seen.append(one.name), real(self, one))[1])
    monkeypatch.setattr(_crew, "_ROOM", size + 9)
    said = listed(garden)
    assert [each["name"] for each in said["heinzels"]] == [each["name"] for each in whole[:2]]
    assert said["and_these"] == [each["name"] for each in whole[2:]]
    assert len(seen) == 3, "the two there is room for, and the one that shows that it is full"


@pytest.mark.parametrize("about", ["", "bed"])
def test_what_was_written_after_a_read_is_looked_for_once_for_each(garden, monkeypatch, about):
    real, asked = _other_heinzels.withheld, Counter[str]()
    monkeypatch.setattr(
        _other_heinzels,
        "withheld",
        lambda crud, session, events: (asked.update([session]), real(crud, session, events))[1],
    )
    listed(garden, about)
    assert {*asked.values()} == {1}


def test_the_tags_in_the_list_open_no_page(garden, monkeypatch):
    pages = Profiles(garden.kernel)
    for name in ("H1", "H2"):
        pages.refresh(garden.ids[name])
        pages.own(garden.ids[name], tags=["garden"], by=NoteBy())
    opened = list[str]()
    real = NoteFolder.read
    monkeypatch.setattr(NoteFolder, "read", lambda self, path: (opened.append(path), real(self, path))[1])
    tags = {each["name"]: each.get("tags") for each in listed(garden)["heinzels"]}
    assert (tags["H1"], tags["H2"], tags["H3"]) == (["garden"], ["garden"], None)
    assert not opened


def test_the_times_without_those_of_every_heinzel_are_the_others(garden, monkeypatch):
    monkeypatch.setattr(_own_standing, "_REGISTERED", {})  # hz itself sets none in this release
    night = OwnWhen(times=["03:10"])
    register_standing_entry(StandingEntry("night", "thinks", lambda _crud, _session: night, lambda _wake: "done"))
    every = own_times(garden.crud, garden.ids["H1"]).entries
    assert any(each.standing for each in every)
    assert own_times(garden.crud, garden.ids["H1"], standing=False).entries == [e for e in every if not e.standing]
    assert all(each.standing == (standing_entry(each.entry_id) is not None) for each in every)


def test_two_of_one_name_are_told_apart(garden):
    garden.make("h1")
    names = Names(garden.crud, garden.helmi, garden.kernel)
    said = [names.of(Address(heinzel=each.session, name=each.name)) for each in names._here.living()]
    assert sorted(each[:4].casefold() for each in said if "[" in each) == ["h1 [", "h1 ["]
    assert "H2" in said
