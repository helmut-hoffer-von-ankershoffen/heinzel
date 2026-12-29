"""Skills on their way between two Macs of a person: over the wire, and never one lost (ADR 0246, point 14)."""

import json
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _between_skills
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_between import SkillsBetween
from tests.unit.modules.heinzel_between_doors_test import asks
from tests.unit.modules.heinzel_between_support import Side, Two, invoke, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELMI, YOU = NoteBy(heinzel="hz-1", name="Helmi"), NoteBy()
NAME, ABOUT = "water-the-plants", "Water the plants. Use it when they are dry."
SECOND = f"{NAME}-from-birch"


class Skills:
    """The skills of one side, as its person has them."""

    def __init__(self, side: Side) -> None:
        self.side, self.shelf = side, None

    def __enter__(self) -> SkillsBetween:
        self._user = self.side.user.local("cli")
        self._user.__enter__()
        return SkillsBetween(self.side.kernel)

    def __exit__(self, *of) -> None:
        self._user.__exit__(*of)


def write(side, body, name=NAME, by=YOU):
    with Skills(side) as shelf:
        there = [each for each in shelf.all() if each.name == name and each.state != "retired"]
        if there:
            shelf.change(by, there[0], body=body)
        else:
            shelf.make(by, name, ABOUT, body)


def bring_in(side, body):
    """Put a folder there by hand: hz lets it wait for a yes."""
    with Skills(side) as shelf:
        folder = shelf.folder.root / NAME
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {NAME}\ndescription: {ABOUT}\n---\n\n{body}\n")
    assert stands(side) == {NAME: ("waits", body)}


def yes(side, name=NAME):
    with Skills(side) as shelf:
        known = shelf.named(name)
        shelf.say_yes(known, known.print)


def delete(side, name=NAME):
    with Skills(side) as shelf:
        shelf.retire(YOU, shelf.named(name))


def stands(side) -> dict[str, tuple[str, str]]:
    """Each skill with its state and its last words."""
    with Skills(side) as shelf:
        found = {each.name: each.state for each in shelf.all() if each.state != "retired"}
        return {
            name: (state, shelf.folder.read(name).texts["SKILL.md"].strip().splitlines()[-1])
            for name, state in found.items()
        }


def share(two, on=True, also=True, ok=True):  # noqa: F811
    two.clock.now = time.time()  # the store of the skills has no other clock
    two.connect(skills=(on, also))
    two.rounds()
    said = [side.between._visits.skill_problems.get(side.connection.id, "") for side in (two.larch, two.birch)]
    assert ok is False or said == ["", ""]


@pytest.fixture
def both(two):  # noqa: F811
    """One skill on both Macs, with a yes on each."""
    write(two.larch, "1. Look.")
    share(two)
    yes(two.birch)
    two.rounds()
    assert stands(two.larch) == stands(two.birch) == {NAME: ("on", "1. Look.")}
    return two


# Who shares ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("on", "also"), [(False, False), (True, False), (False, True)])
def test_nothing_goes_until_both_switched_it_on(two, on, also):  # noqa: F811
    write(two.larch, "1. Look.")
    write(two.birch, "1. Sing.", "sing")
    share(two, on, also)
    assert (list(stands(two.larch)), list(stands(two.birch))) == ([NAME], ["sing"])
    assert not {"skills", "skill"} & {*two.cable.doors}
    if not on:
        assert asks(two, "skills")[0] == 403


def test_a_workspace_at_work_gets_none_and_can_t_be_switched_on(two):  # noqa: F811
    two.connect("handed-over")
    with pytest.raises(HeinzelError, match="shares everything"):
        two.larch.between.allow(two.larch.connection.id, "skills", on=True)


def test_it_is_on_and_only_a_press_in_the_app_switches_it(two):  # noqa: F811
    two.connect()
    assert two.larch.between.store.shares_skills(two.larch.connection)
    which = {"connection": two.larch.connection.id, "what": "skills", "on": False}
    for how in ({"way": "cli"}, {"way": "mcp"}, {"caller": "heinzel"}):
        with pytest.raises(HeinzelError):
            invoke(two.larch, "workspace-allow", **how, **which)
    assert two.larch.between.store.shares_skills(two.larch.connection)
    assert not invoke(two.larch, "workspace-allow", **which).shares_skills
    two.larch.start()
    assert not two.larch.between.store.shares_skills(two.larch.connection)
    assert invoke(two.larch, "workspace-allow", **which | {"on": True}).shares_skills


def test_connected_macs_share_skills_unasked_and_the_person_hears_it_once(two):  # noqa: F811
    write(two.larch, "1. Look.")
    two.clock.now = time.time()
    two.connect()
    two.rounds(3)
    assert stands(two.birch) == {NAME: ("waits", "1. Look.")}
    assert [title for title, _, _ in two.larch.told] == ["Skills are the same on larch and birch"]
    assert [title for title, _, _ in two.birch.told] == ["Skills are the same on birch and larch"]
    two.larch.start()
    two.rounds(2)
    assert len(two.larch.told) == 1


def test_a_mac_behind_the_other_one_is_named_and_leaves_the_list_with_its_connection(two):  # noqa: F811
    two.clock.now = time.time()
    two.connect()
    two.rounds(2)
    visits, one = two.birch.between._visits, two.birch.connection
    aspen = replace(one, id="ws-" + "a" * 32, name="aspen")
    real = two.birch.between.store.connections
    two.birch.between.store.connections = lambda: [*real(), aspen]
    visits.skills_there[aspen.id], visits.behind[aspen.id] = "0" * 64, {"oak": 1, "larch": 1, "far": 6}
    two.rounds(2)
    assert two.larch.between.view().connections[0].skills_also == ["aspen", "oak"]
    assert two.larch.told[-1][0] == "Skills are the same on larch, aspen and oak"
    two.birch.between.store.connections = real
    two.rounds(2)
    assert two.larch.between.view().connections[0].skills_also == []


def test_what_two_macs_only_tell_each_other_of_a_third_ends(two):  # noqa: F811
    """A Mac that nobody is connected to any more counts farther at each telling, until it is gone."""
    two.clock.now = time.time()
    two.connect()
    two.rounds(2)
    visits = two.larch.between._visits
    others = [replace(two.larch.connection, id=f"ws-{letter * 32}", name=letter) for letter in "ab"]
    visits._store = SimpleNamespace(
        connections=lambda: others, shares_skills=lambda _: True, connection=lambda _: None, new_macs=lambda *_: []
    )
    visits.skills_there |= {each.id: "0" * 64 for each in others}
    visits.behind = {others[0].id: {"gone": 1}, others[1].id: {}}
    for times in range(8):
        here, there = others[times % 2], others[1 - times % 2]
        visits.behind[there.id] = {each.name: each.away for each in visits.told_behind(there)}
        visits.behind[here.id] = {}
    assert "gone" not in {**visits.behind[others[0].id], **visits.behind[others[1].id]}


# One changes ---------------------------------------------------------------------------------------------------------


def test_a_skill_arrives_and_is_off_until_the_yes_here_and_then_it_is_quiet(two):  # noqa: F811
    write(two.larch, "1. Look.")
    share(two)
    assert stands(two.birch) == {NAME: ("waits", "1. Look.")}
    yes(two.birch)
    two.rounds()
    two.cable.sent.clear()
    two.rounds(3)
    assert {*two.cable.doors} == {"who"}
    [view] = two.larch.between.view().connections
    assert (view.shares_skills, view.skills_there, view.problem) == (True, True, "")


def test_what_waits_here_is_named_to_nobody(two):  # noqa: F811
    bring_in(two.larch, "1. Look.")
    share(two)
    assert stands(two.birch) == {}
    yes(two.larch)
    two.rounds()
    assert stands(two.birch) == {NAME: ("waits", "1. Look.")}


def test_a_change_goes_either_way(both):
    write(both.larch, "1. Look twice.")
    both.rounds()
    assert stands(both.birch) == {NAME: ("on", "1. Look twice.")}
    write(both.birch, "1. Look thrice.")
    both.rounds()
    assert stands(both.larch) == {NAME: ("on", "1. Look thrice.")}


def test_a_change_by_a_heinzel_is_off_here_and_goes_no_further(both):
    write(both.larch, "1. Look twice.", by=HELMI)
    both.rounds()
    assert stands(both.birch) == {NAME: ("waits", "1. Look twice.")}
    both.rounds()
    assert stands(both.larch) == {NAME: ("on", "1. Look twice.")}


def test_a_long_one_goes_in_parts(two, monkeypatch):  # noqa: F811
    monkeypatch.setattr(_between_skills, "PART", 100)
    write(two.larch, "1. „Schau“ “twice”.\n" * 40)
    share(two)
    assert two.cable.doors.count("skill") > 5
    assert stands(two.birch)[NAME][1] == "1. „Schau“ “twice”."


# Two change it -------------------------------------------------------------------------------------------------------


def test_changed_on_both_both_stay_and_on_both_macs(both):
    write(both.larch, "1. Larch.")
    write(both.birch, "1. Birch.")
    both.rounds(3)
    for side in (both.larch, both.birch):
        words = {name: said for name, (_, said) in stands(side).items()}
        assert words == {NAME: "1. Larch.", SECOND: "1. Birch."}
    yes(both.larch, SECOND)
    for name in (NAME, SECOND):
        if stands(both.birch)[name][0] == "waits":
            yes(both.birch, name)
    both.rounds(3)
    assert stands(both.larch) == stands(both.birch)
    assert {*stands(both.larch)} == {NAME, SECOND}


def test_two_of_one_name_that_never_met_both_stay(two):  # noqa: F811
    write(two.larch, "1. Larch.")
    write(two.birch, "1. Birch.")
    share(two)
    two.rounds()
    for side in (two.larch, two.birch):
        assert {said for _, said in stands(side).values()} == {"1. Larch.", "1. Birch."}


def test_the_same_text_on_both_is_one_and_needs_no_yes(two):  # noqa: F811
    write(two.larch, "1. Look.")
    write(two.birch, "1. Look.")
    share(two)
    assert stands(two.larch) == stands(two.birch) == {NAME: ("on", "1. Look.")}


def test_one_that_waits_here_is_not_written_over(two):  # noqa: F811
    write(two.larch, "1. Larch.")
    bring_in(two.birch, "1. Birch.")
    share(two)
    two.rounds()
    assert stands(two.birch) == {NAME: ("waits", "1. Birch."), f"{NAME}-from-larch": ("waits", "1. Larch.")}
    yes(two.birch)
    two.rounds(3)
    for side in (two.larch, two.birch):
        assert {said for _, said in stands(side).values()} == {"1. Larch.", "1. Birch."}


def test_a_list_from_a_backup_loses_neither(both):
    kept = (both.larch.between.store.folder / "skills.json").read_bytes()
    write(both.larch, "1. After the backup.")
    both.rounds()
    (both.larch.between.store.folder / "skills.json").write_bytes(kept)
    write(both.larch, "1. After it came back.")
    both.rounds(3)
    for side in (both.larch, both.birch):
        assert {"1. After the backup.", "1. After it came back."} <= {said for _, said in stands(side).values()}


def test_a_damaged_list_loses_nothing_and_asks_for_nothing(both):
    (both.larch.between.store.folder / "skills.json").write_text("[")
    both.rounds()
    assert stands(both.larch) == stands(both.birch) == {NAME: ("on", "1. Look.")}


# Deleting ------------------------------------------------------------------------------------------------------------


def test_deleted_on_one_it_goes_on_the_other_and_does_not_come_back(both):
    delete(both.birch)
    both.rounds(3)
    assert stands(both.larch) == stands(both.birch) == {}


def test_a_change_wins_over_a_deletion(both):
    delete(both.birch)
    write(both.larch, "1. Look twice.")
    both.rounds(3)
    assert stands(both.larch) == {NAME: ("on", "1. Look twice.")}
    assert stands(both.birch) == {NAME: ("waits", "1. Look twice.")}


def test_one_that_was_never_shared_is_deleted_nowhere_else(two):  # noqa: F811
    write(two.larch, "1. Look.")
    delete(two.larch)
    write(two.birch, "1. Look.")
    share(two)
    assert stands(two.birch) == {NAME: ("on", "1. Look.")}


def four(two):  # noqa: F811
    names = [f"skill-{each}" for each in ("one", "two", "three", "four")]
    for name in names:
        write(two.larch, "1. Look.", name)
    share(two)
    for name in names:
        yes(two.birch, name)
    two.rounds(1)
    for name in names:
        delete(two.larch, name)
    two.rounds(1)
    assert {*stands(two.birch)} == {*names}, "four at once wait for a press"
    return names


@pytest.mark.parametrize("keep", [True, False])
def test_four_deleted_at_once_wait_for_the_press_here(two, keep):  # noqa: F811
    names = four(two)
    two.rounds(1)
    assert {*stands(two.birch)} == {*names}
    with Skills(two.birch) as shelf:
        shelf.decide(names, keep=keep)
    two.rounds(2)
    assert {*stands(two.birch)} == ({*names} if keep else set())
    assert {name: state for name, (state, _) in stands(two.larch).items()} == (
        dict.fromkeys(names, "waits") if keep else {}
    )


# What the other one says ---------------------------------------------------------------------------------------------


def test_what_can_t_be_a_skill_here_is_named_and_holds_up_no_other(two, monkeypatch):  # noqa: F811
    write(two.larch, "1. Look.")
    write(two.larch, "1. Sing.", "sing")
    whole = SkillsBetween.packed
    monkeypatch.setattr(
        SkillsBetween,
        "packed",
        lambda self, name: json.dumps({"SKILL.md": "nothing"}).encode() if name == "sing" else whole(self, name),
    )
    monkeypatch.setattr(_between_skills.SharedSkills, "part", _any_part)
    share(two, ok=False)
    assert list(stands(two.birch)) == [NAME]
    [view] = two.birch.between.view().connections
    assert "“sing” can't be brought here" in view.problem
    assert view.there


def _any_part(self, wanted):
    shelf = self._shelf()
    return _between_skills.SkillPart(
        facts=shelf.facts(wanted.name).model_dump_json(), text=shelf.packed(wanted.name).decode()
    )


def test_only_the_state_that_was_asked_for_is_given(both):
    connection = both.larch.connection
    [line] = both.larch.between.skills.states(connection).skills
    stamp = line.stamp
    good = {"name": NAME, "stamp": stamp}
    assert asks(both, "skill", json.dumps(good).encode())[0] == 200
    assert asks(both, "skill", json.dumps(good | {"stamp": "0" * 16}).encode())[0] == 503
    write(both.larch, "1. Look twice.")
    assert asks(both, "skill", json.dumps(good).encode())[0] == 503


def test_switched_off_nothing_more_goes_and_what_is_there_stays(both):
    both.birch.between.allow(both.birch.connection.id, "skills", on=False)
    write(both.larch, "1. Look twice.")
    both.rounds(3)
    assert stands(both.birch) == {NAME: ("on", "1. Look.")}


def test_hz_ends_between_writing_and_noting_and_goes_on(both, monkeypatch):
    write(both.larch, "1. Look twice.")
    whole = _between_skills.write_lines

    def ends(path, lines):
        if path.parent == both.birch.between.store.folder:
            message = "the power is off"
            raise OSError(message)
        whole(path, lines)

    monkeypatch.setattr(_between_skills, "write_lines", ends)
    both.rounds(1)
    monkeypatch.setattr(_between_skills, "write_lines", whole)
    both.rounds(3)
    assert stands(both.larch) == stands(both.birch) == {NAME: ("on", "1. Look twice.")}
    assert [each.problem for each in both.birch.between.view().connections] == [""]


@pytest.mark.parametrize("first", ["larch", "birch"])
def test_the_first_change_keeps_the_name_whoever_hears_first(both, first):
    write(both.birch, "1. Birch.")
    write(both.larch, "1. Larch.")
    one, other = (both.larch, both.birch) if first == "larch" else (both.birch, both.larch)
    for side in (one, other, one, other):
        both.clock.later(61)
        side.round()
    for side in (both.larch, both.birch):
        words = {name: said for name, (_, said) in stands(side).items()}
        assert words == {NAME: "1. Birch.", f"{NAME}-from-larch": "1. Larch."}
