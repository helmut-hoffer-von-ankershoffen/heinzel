"""A skill on its way between two Macs of a person: what goes, what arrives, and whose yes counts (ADR 0237)."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CurrentUser, HeinzelError, Notifications
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_between import (
    Facts,
    SkillsBetween,
    WaitsForPressError,
    pack,
    renamed,
    unpack,
)
from heinzel.modules.heinzel._skill_folder import SkillFolder
from heinzel.modules.heinzel._skill_records import ChangedMeanwhileError, ThereAlreadyError
from heinzel.modules.heinzel._skill_shelf import SkillShelf

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELMI, YOU = NoteBy(heinzel="hz-1", name="Helmi", turn="t-1"), NoteBy()
NAME, ABOUT = "water-the-plants", "Water the plants. Use it when they are dry."
STEPS = "1. Look.\n2. Water what is dry."
READ_IT = "It is off until you have read it and say yes."
READ_IT_AGAIN = f"{READ_IT} A job that uses it can't run until then."


@pytest.fixture
def macs(make_kernel, tmp_path):
    """The Mini, where skills are written, and the Air, where they arrive."""
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        mini, air = SkillsBetween(kernel), SkillsBetween(kernel)
        mini.own, mini.folder = tmp_path / "mini", SkillFolder(tmp_path / "mini-skills")
        yield mini, air


@pytest.fixture
def told(monkeypatch, macs):
    """Every line the person gets."""
    found = []
    kind = type(macs[1]._kernel.resolve(Notifications))
    monkeypatch.setattr(kind, "emit", lambda _self, _kind, title, body="", **_: found.append((title, body)))
    return found


def _line(shelf, name=NAME):
    return next((each for each in shelf.going() if each.name == name), None)


def _go(mini, air, name=NAME, **more):
    here = _line(air, name)
    was = here.print or None if here else None
    return air.arrived(
        name, mini.packed(name), mini.facts(name), **({"mac": "the Mini", "was": was, "together": 0} | more)
    )


def _say_yes(air, name=NAME):
    known = air.named(name)
    air.say_yes(known, known.print)


def _on_both(mini, air, by=YOU, **more):
    mini.make(by, NAME, ABOUT, STEPS, **more)
    mini.both_have(NAME, _go(mini, air), mac="the Air")
    _say_yes(air)


def test_a_skill_arrives_whole_and_waits_and_only_this_mac_s_yes_counts(macs, told):
    mini, air = macs
    mini.make(HELMI, NAME, ABOUT, STEPS, files={"references/list.md": "Basil"})
    assert _go(mini, air) == _line(mini).print == _line(air).print
    known = air.named(NAME)
    assert (known.state, known.came, known.by.name, known.by.turn) == ("waits", "the Mini", "Helmi", "")
    assert air.for_("hz-2") == []
    assert air.lay_out() == {}
    assert (air.folder.root / NAME / "references/list.md").read_text() == "Basil"
    assert told == [("The skill “Water the plants” came from the Mini", READ_IT)]
    _say_yes(air)
    assert [each.name for each in air.for_("hz-2")] == [NAME]


def test_a_change_by_the_person_alone_keeps_the_yes(macs, told):
    mini, air = macs
    _on_both(mini, air)
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")
    mini.change(YOU, mini.named(NAME), description="Water. Use it on dry days.")
    told.clear()
    assert _go(mini, air) == _line(mini).print
    known = air.named(NAME)
    assert (known.state, known.description, told) == ("on", "Water. Use it on dry days.", [])


def _by_a_heinzel(mini):
    mini.change(HELMI, mini.named(NAME), body="1. Look twice.")


def _by_a_heinzel_and_then_the_person(mini):
    _by_a_heinzel(mini)
    mini.change(YOU, mini.named(NAME), body="1. Look twice.\n2. Water.")


def _after_reading(mini):
    mini.change(YOU, mini.named(NAME), body="1. Look twice.", after_reading=True)


def _another_file(mini):
    mini.change(YOU, mini.named(NAME), files={"scripts/a.py": "print('hello')"})


def _asks_for_more(mini):
    mini.change(YOU, mini.named(NAME), needs=["web"])


def _by_hand(mini):
    path = mini.folder.root / NAME / "SKILL.md"
    path.write_text(path.read_text().replace("1. Look.", "1. Look twice."))


def _too_long_ago(mini):
    for count in range(21):
        mini.change(YOU, mini.named(NAME), body=f"1. Look {count} times.")


@pytest.mark.parametrize(
    "change",
    [
        _by_a_heinzel,
        _by_a_heinzel_and_then_the_person,
        _after_reading,
        _another_file,
        _asks_for_more,
        _by_hand,
        _too_long_ago,
    ],
)
def test_any_other_change_asks_again_and_is_off_until_then(macs, told, change):
    mini, air = macs
    _on_both(mini, air)
    told.clear()
    change(mini)
    assert _go(mini, air) == _line(mini).print
    assert air.named(NAME).state == "waits"
    assert air.for_("hz-2") == []
    assert told == [("The skill “Water the plants” was changed on the Mini", READ_IT_AGAIN)]


def test_the_text_that_had_the_yes_has_it_again(macs):
    mini, air = macs
    _on_both(mini, air)
    mini.change(HELMI, mini.named(NAME), body="1. Forget it.")
    _go(mini, air)
    mini.undo(YOU, mini.named(NAME))
    _go(mini, air)
    assert air.named(NAME).state == "on"


def test_a_going_back_to_words_nobody_read_here_asks(macs):
    mini, air = macs
    mini.make(HELMI, NAME, ABOUT, STEPS)
    mini.change(YOU, mini.named(NAME), body="1. Look.")
    _go(mini, air)
    _say_yes(air)
    mini.back_to(YOU, mini.named(NAME), 1)
    _go(mini, air)
    assert air.named(NAME).state == "waits"


def test_a_mark_stays_when_the_person_s_next_text_comes_without_it(macs):
    mini, air = macs
    mini.make(YOU, NAME, ABOUT, STEPS, after_reading=True)
    _go(mini, air)
    _say_yes(air)
    text = unpack(mini.packed(NAME))
    text["SKILL.md"] = text["SKILL.md"].replace("1. Look.", "1. Look twice.")
    clean = Facts(at=datetime.now(UTC))
    air.arrived(NAME, pack(text), clean, mac="the Mini", was=_line(air).print, together=0)
    _say_yes(air)
    assert "Look twice" in air.open(air.named(NAME)).text.body
    assert air.named(NAME).after_reading


def test_the_same_text_with_a_mark_brings_the_mark_and_asks(macs):
    mini, air = macs
    _on_both(mini, air)
    marked = mini.facts(NAME).model_copy(update={"after_reading": True})
    air.arrived(NAME, mini.packed(NAME), marked, mac="the Mini", was=_line(air).print, together=0)
    assert (air.named(NAME).state, air.named(NAME).after_reading) == ("waits", True)
    _say_yes(air)
    assert air.named(NAME).after_reading
    assert air.versions(air.named(NAME))[0].after_reading


def test_a_mark_and_a_source_stay_also_after_the_yes_and_when_the_text_comes_back_without_it(macs):
    mini, air = macs
    mini.make(YOU, NAME, ABOUT, STEPS, after_reading=True)
    _go(mini, air)
    _say_yes(air)
    assert air.named(NAME).after_reading
    clean = Facts(at=datetime.now(UTC), steps=mini.facts(NAME).steps)
    air.arrived(NAME, mini.packed(NAME), clean, mac="the Mini", was=_line(air).print, together=0)
    assert air.named(NAME).after_reading
    sourced = clean.model_copy(update={"source": "a web page"})
    air.arrived("greet", renamed(mini.packed(NAME), "greet"), sourced, mac="the Mini", was=None, together=0)
    _say_yes(air, "greet")
    assert air.named("greet").source == "a web page"


@pytest.mark.parametrize("first", [True, False])
def test_an_end_halfway_leaves_no_skill_on_without_a_yes(macs, monkeypatch, first):
    mini, air = macs
    if first:
        mini.make(YOU, NAME, ABOUT, STEPS)
    else:
        _on_both(mini, air)
        mini.change(HELMI, mini.named(NAME), body="1. Look twice.")
    write = SkillFolder.write

    def and_then_nothing(self, *args):
        write(self, *args)
        raise KeyboardInterrupt

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", and_then_nothing)
        with pytest.raises(KeyboardInterrupt):
            _go(mini, air)
    assert air.named(NAME).state == "waits"
    assert _go(mini, air) == _line(mini).print
    assert air.named(NAME).state == "waits"


@pytest.mark.parametrize("first", [True, False])
def test_what_can_not_be_written_changes_nothing(macs, monkeypatch, first):
    mini, air = macs
    if first:
        mini.make(YOU, NAME, ABOUT, STEPS)
    else:
        _on_both(mini, air)
        mini.change(HELMI, mini.named(NAME), body="1. Look twice.")
    before = air.going()

    def full(*_):
        msg = "The disk is full"
        raise HeinzelError(msg)

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", full)
        with pytest.raises(HeinzelError, match="full"):
            _go(mini, air)
    assert air.going() == before
    assert [each.state for each in air.all()] == ([] if first else ["on"])


def test_nothing_is_written_over_what_changed_here_meanwhile_or_never_travelled(macs):
    mini, air = macs
    _on_both(mini, air)
    was = _line(air).print
    air.change(YOU, air.named(NAME), body="1. My own way.")
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")
    with pytest.raises(ChangedMeanwhileError):
        _go(mini, air, was=was)
    with pytest.raises(ChangedMeanwhileError):
        air.arrived(NAME, None, Facts(at=datetime.now(UTC)), mac="the Mini", was=was, together=1)
    assert "My own way" in air.open(air.named(NAME)).text.body
    mini.make(YOU, "greet", "Greet a guest.", "1. Say hello.")
    (air.folder.root / "greet").mkdir()
    (air.folder.root / "greet/SKILL.md").write_text("---\nname: greet\ndescription: Another one.\n---\n1. Nod.\n")
    with pytest.raises(ThereAlreadyError):
        _go(mini, air, "greet")
    assert "Nod" in air.open(air.named("greet")).text.body


def test_the_second_one_gets_another_name_that_stands_in_its_text_too(macs):
    mini, air = macs
    mini.make(YOU, NAME, ABOUT, STEPS)
    packed = renamed(mini.packed(NAME), "water-the-plants-from-the-mini")
    air.arrived("water-the-plants-from-the-mini", packed, mini.facts(NAME), mac="the Mini", was=None, together=0)
    assert "name: water-the-plants-from-the-mini" in unpack(packed)["SKILL.md"]
    assert air.named("water-the-plants-from-the-mini").state == "waits"


GOOD = {"SKILL.md": "---\nname: a\ndescription: Water.\n---\n\n1. Look.\n"}


@pytest.mark.parametrize(
    "files",
    [
        {},
        {"references/a.md": "no steps"},
        GOOD | {"../a.md": "out"},
        GOOD | {"/etc/a.md": "out"},
        GOOD | {".hidden": "x"},
        GOOD | {"a/.b/c.md": "x"},
        GOOD | {"List.md": "one", "list.md": "two"},
        GOOD | {"a.md": "seen\u200bunseen"},
        GOOD | {"a.md": "x" * 5_000_000},
        GOOD | {f"{each}.md": "x" for each in range(500)},
        {"SKILL.md": "no head"},
    ],
    ids=["none", "no-steps", "up", "absolute", "hidden", "hidden-folder", "one-name", "unseen", "long", "many", "head"],
)
def test_what_is_no_skill_is_refused_before_anything_is_written(macs, files):
    air = macs[1]
    with pytest.raises(HeinzelError):
        air.arrived("a", pack(files), Facts(at=datetime.now(UTC)), mac="the Mini", was=None, together=0)
    assert (air.all(), air.folder.names()) == ([], [])


@pytest.mark.parametrize("packed", [b"", b"[]", b'{"SKILL.md": 1}', json.dumps(GOOD, indent=1).encode()])
def test_bytes_in_another_form_are_refused(macs, packed):
    with pytest.raises(HeinzelError):
        macs[1].arrived("a", packed, Facts(at=datetime.now(UTC)), mac="the Mini", was=None, together=0)


@pytest.mark.parametrize("name", ["../a", "A", "", "a b", ".trash"])
def test_a_name_that_is_none_is_refused(macs, name):
    with pytest.raises(HeinzelError):
        macs[1].arrived(name, pack(GOOD), Facts(at=datetime.now(UTC)), mac="the Mini", was=None, together=0)


def test_a_time_to_come_counts_as_now(macs):
    air = macs[1]
    late = datetime.now(UTC) + timedelta(days=900)
    air.arrived("a", pack(GOOD), Facts(at=late), mac="the Mini", was=None, together=0)
    assert air.named("a").at <= datetime.now(UTC)


def test_only_what_hz_put_into_the_trash_after_a_yes_is_gone(macs):
    mini, air = macs
    for name in ("one", "two", "three"):
        mini.make(YOU, name, ABOUT, STEPS)
    mini.retire(YOU, mini.named("one"))
    (mini.folder.root / "two").rename(mini.folder.root.parent / "moved")
    (mini.folder.root / "three/SKILL.md").write_bytes(b"\xff\xfe")
    lines = {each.name: (each.gone, each.held) for each in mini.going()}
    assert lines == {"one": (True, False), "two": (False, True), "three": (False, True)}
    mini.make(YOU, NAME, ABOUT, STEPS)
    _go(mini, air)
    air.retire(YOU, air.named(NAME))
    assert (_line(air).gone, _line(air).held) == (False, True)


def test_one_deleted_there_goes_into_the_trash_here_and_comes_back(macs, told):
    mini, air = macs
    _on_both(mini, air)
    mini.retire(YOU, mini.named(NAME))
    told.clear()
    assert air.arrived(NAME, None, mini.facts(NAME), mac="the Mini", was=_line(air).print, together=1) == ""
    assert told == [("The skill “Water the plants” was deleted on the Mini", "Here it is in the trash for 30 days.")]
    assert air.undo(YOU, air.named(NAME, "retired")).state == "on"


@pytest.mark.parametrize("keep", [True, False])
def test_more_than_three_at_once_wait_for_a_press(macs, told, keep):
    mini, air = macs
    names = ["one", "two", "three", "four"]
    for name in names:
        mini.make(YOU, name, ABOUT, STEPS)
        _go(mini, air, name)
        _say_yes(air, name)
        mini.retire(YOU, mini.named(name))
    told.clear()
    for name in names:
        with pytest.raises(WaitsForPressError):
            air.arrived(name, None, mini.facts(name), mac="the Mini", was=_line(air, name).print, together=4)
    assert {each[0] for each in told} == {"Several skills were deleted on the Mini"}
    assert [each.state for each in air.all()] == ["on"] * 4
    assert set(air.leaving().values()) == {"the Mini"}
    air.decide(names, keep=keep)
    assert air.leaving() == {}
    assert {(each.gone, each.kept) for each in air.going()} == {(not keep, int(keep))}


def test_those_that_wait_for_a_press_go_on_waiting_when_fewer_are_left(macs):
    mini, air = macs
    names = ["one", "two", "three", "four"]
    for name in names:
        mini.make(YOU, name, ABOUT, STEPS)
        _go(mini, air, name)
        _say_yes(air, name)
        mini.retire(YOU, mini.named(name))
        with pytest.raises(WaitsForPressError):
            air.arrived(name, None, mini.facts(name), mac="the Mini", was=_line(air, name).print, together=4)
    air.retire(YOU, air.named("one"))
    with pytest.raises(WaitsForPressError):
        air.arrived("two", None, mini.facts("two"), mac="the Mini", was=_line(air, "two").print, together=3)
    assert air.named("two").state == "on"


def test_one_that_was_kept_comes_back_to_where_it_was_deleted_and_waits(macs):
    mini, air = macs
    _on_both(mini, air)
    mini.retire(YOU, mini.named(NAME))
    with pytest.raises(WaitsForPressError):
        air.arrived(NAME, None, mini.facts(NAME), mac="the Mini", was=_line(air).print, together=4)
    air.decide([NAME], keep=True)
    mini.arrived(NAME, air.packed(NAME), air.facts(NAME), mac="the Air", was=None, together=0)
    assert (mini.named(NAME).state, _line(mini).print) == ("waits", _line(air).print)


def test_undo_keeps_how_often_it_was_kept(macs):
    mini, air = macs
    _on_both(mini, air)
    with pytest.raises(WaitsForPressError):
        air.arrived(NAME, None, mini.facts(NAME), mac="the Mini", was=_line(air).print, together=4)
    air.decide([NAME], keep=True)
    air.retire(YOU, air.named(NAME))
    air.undo(YOU, air.named(NAME, "retired"))
    assert _line(air).kept == 1


def _taken(mini, air, name, together):
    return air.arrived(name, None, mini.facts(name), mac="the Mini", was=_line(air, name).print, together=together)


def test_three_and_three_in_two_visits_are_more_than_three(macs):
    mini, air = macs
    names = ["one", "two", "three", "four", "five", "six"]
    for name in names:
        mini.make(YOU, name, ABOUT, STEPS)
        _go(mini, air, name)
        _say_yes(air, name)
        mini.retire(YOU, mini.named(name))
    for name in names[:3]:
        _taken(mini, air, name, 3)
    air.drop(air.named("one", "retired"))
    for name in names[3:]:
        with pytest.raises(WaitsForPressError):
            _taken(mini, air, name, 3)
    assert {each.name for each in air.all() if each.state == "on"} == set(names[3:])


@pytest.mark.parametrize("deleted", [True, False])
def test_one_of_this_mac_that_never_travelled_is_another_skill(macs, deleted):
    mini, air = macs
    air.make(YOU, NAME, ABOUT, "1. My own way.")
    mini.make(YOU, NAME, ABOUT, STEPS)
    if deleted:
        mini.retire(YOU, mini.named(NAME))
    with pytest.raises(ThereAlreadyError):
        _taken(mini, air, NAME, 1) if deleted else _go(mini, air)
    known = air.named(NAME)
    assert (known.state, air.open(known).text.body.strip()) == ("on", "1. My own way.")


@pytest.mark.parametrize("deleted", [True, False])
def test_a_change_made_here_that_the_other_mac_never_had_stays(macs, deleted):
    mini, air = macs
    _on_both(mini, air)
    air.change(YOU, air.named(NAME), body="1. My own way.")
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")
    if deleted:
        mini.retire(YOU, mini.named(NAME))
    with pytest.raises(ThereAlreadyError):
        _taken(mini, air, NAME, 1) if deleted else _go(mini, air)
    assert air.open(air.named(NAME)).text.body.strip() == "1. My own way."


def test_what_the_other_mac_took_from_here_is_on_both(macs):
    mini, air = macs
    _on_both(mini, air)
    air.change(YOU, air.named(NAME), body="1. My own way.")
    sent = _line(air).print
    mini.arrived(NAME, air.packed(NAME), air.facts(NAME), mac="the Air", was=_line(mini).print, together=0)
    air.both_have(NAME, sent, mac="the Mini")
    air.both_have(NAME, "a print of nothing here", mac="the Mini")
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")
    _go(mini, air)
    assert "Look twice" in air.open(air.named(NAME)).text.body


def test_the_same_text_on_both_macs_from_the_start_is_one_skill(macs):
    mini, air = macs
    for each in macs:
        each.make(YOU, NAME, ABOUT, STEPS)
    _go(mini, air)
    assert air.named(NAME).state == "on"
    mini.retire(YOU, mini.named(NAME))
    assert _taken(mini, air, NAME, 1) == ""


def test_an_end_halfway_loses_no_mark_no_source_and_no_writer(macs, monkeypatch):
    mini, air = macs
    _on_both(mini, air)
    mini.change(HELMI, mini.named(NAME), body="1. Look twice.", after_reading=True)
    facts = mini.facts(NAME).model_copy(update={"source": "a web page"})
    write = SkillFolder.write

    def and_then_nothing(self, *args):
        write(self, *args)
        raise KeyboardInterrupt

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", and_then_nothing)
        with pytest.raises(KeyboardInterrupt):
            air.arrived(NAME, mini.packed(NAME), facts, mac="the Mini", was=_line(air).print, together=0)
    assert _line(air).print == _line(mini).print
    known = air.named(NAME)
    assert (known.state, known.after_reading, known.source, known.by.name) == ("waits", True, "a web page", "Helmi")
    assert air.versions(known)[0].after_reading
    _say_yes(air)
    assert air.named(NAME).after_reading


def test_an_end_between_two_files_keeps_the_mark_too(macs, monkeypatch):
    mini, air = macs
    _on_both(mini, air)
    mini.change(HELMI, mini.named(NAME), body="1. Look twice.", files={"a.md": "Basil"}, after_reading=True)

    def only_one(self, name, texts):
        (self.root / name / "a.md").write_text(texts["a.md"])
        raise KeyboardInterrupt

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", only_one)
        with pytest.raises(KeyboardInterrupt):
            _go(mini, air)
    known = air.named(NAME)
    assert (known.state, known.after_reading, air.versions(known)[0].after_reading) == ("waits", True, True)


def test_a_change_made_here_that_ends_halfway_keeps_its_writer_and_its_mark(macs, monkeypatch):
    air = macs[1]
    air.make(YOU, NAME, ABOUT, STEPS)
    write = SkillFolder.write

    def and_then_nothing(self, *args):
        write(self, *args)
        raise KeyboardInterrupt

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", and_then_nothing)
        with pytest.raises(KeyboardInterrupt):
            air.change(HELMI, air.named(NAME), body="1. Look twice.", after_reading=True)
    known = air.named(NAME)
    assert (known.by.name, known.after_reading, air.versions(known)[0].what) == ("Helmi", True, "changed")


def _both_changed(mini, air):
    _on_both(mini, air)
    air.switch(air.named(NAME), "hz-3", on=False)
    air.change(YOU, air.named(NAME), body="1. My own way.", after_reading=True)
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")


def test_when_both_changed_it_this_mac_s_text_goes_on_under_a_second_name(macs, told):
    mini, air = macs
    _both_changed(mini, air)
    told.clear()
    assert _go(mini, air, beside="water-from-birch") == _line(mini).print
    came, own = air.named(NAME), air.named("water-from-birch")
    assert (came.state, air.open(came).text.body.strip()) == ("waits", "1. Look twice.")
    assert (own.state, air.open(own).text.body.strip()) == ("on", "1. My own way.")
    assert (own.after_reading, own.came, own.by) == (True, "the Mini", YOU)
    assert ([each.name for each in air.for_("hz-2")], air.for_("hz-3")) == (["water-from-birch"], [])
    assert told == [
        (
            "The skill “Water the plants” was changed on the Mini",
            f"Your text of this Mac goes on as “Water from birch”. {READ_IT_AGAIN}",
        )
    ]
    stands = _line(air, own.name).print
    with pytest.raises(ThereAlreadyError):  # the other Mac never had the second one
        air.arrived(own.name, None, mini.facts(NAME), mac="the Mini", was=stands, together=1)


def test_an_end_between_the_two_makes_no_third(macs, monkeypatch):
    mini, air = macs
    _both_changed(mini, air)
    write = SkillFolder.write

    def only_the_second(self, name, texts):
        if name == NAME:
            raise KeyboardInterrupt
        write(self, name, texts)

    with monkeypatch.context() as now:
        now.setattr(SkillFolder, "write", only_the_second)
        with pytest.raises(KeyboardInterrupt):
            _go(mini, air, beside="water-from-birch")
    assert air.for_("hz-3") == []
    _go(mini, air, beside="water-from-birch")
    assert sorted((each.name, each.state) for each in air.all()) == [("water-from-birch", "on"), (NAME, "waits")]


def test_a_second_name_that_is_taken_changes_nothing(macs):
    mini, air = macs
    _both_changed(mini, air)
    air.make(YOU, "water-from-birch", ABOUT, "1. Something else.")
    before = air.going()
    with pytest.raises(HeinzelError):
        _go(mini, air, beside="water-from-birch")
    assert air.going() == before


def test_a_second_name_is_not_used_when_nothing_is_in_the_way(macs):
    mini, air = macs
    _on_both(mini, air)
    mini.change(YOU, mini.named(NAME), body="1. Look twice.")
    _go(mini, air, beside="water-from-birch")
    assert [each.name for each in air.all()] == [NAME]


@pytest.fixture
def nudged(monkeypatch, macs):
    """How often the way between the Macs was asked to go now."""
    found = []
    rounds = type(macs[1]._kernel.resolve(Between).rounds)
    monkeypatch.setattr(rounds, "nudge", lambda _self: found.append(1))
    return found


def _says(nudged):
    said, nudged[:] = len(nudged), []
    return said


def test_every_change_made_here_goes_now_and_a_look_or_a_use_does_not(macs, nudged):
    shelf = SkillShelf(macs[1]._kernel)
    shelf.make(YOU, NAME, ABOUT, STEPS)
    assert _says(nudged) == 1
    shelf.change(YOU, shelf.named(NAME), body="1. Look twice.")
    assert _says(nudged) == 1
    shelf.undo(YOU, shelf.named(NAME))
    assert _says(nudged) == 1
    path = shelf.folder.root / NAME / "SKILL.md"
    path.write_text(path.read_text().replace("1. Look.", "1. Look by hand."))
    shelf.all()
    assert _says(nudged) == 1
    shelf.all()
    shelf.for_("hz-2")
    shelf.lay_out()
    shelf.switch(shelf.named(NAME), "hz-2", on=False)
    assert _says(nudged) == 0
    shelf.retire(YOU, shelf.named(NAME))
    assert _says(nudged) == 1


def test_an_arrival_nudges_nobody_and_the_yes_and_the_press_do(macs, nudged):
    mini, air = macs
    here = SkillShelf(air._kernel)
    mini.make(YOU, NAME, ABOUT, STEPS)
    _go(mini, air)
    assert _says(nudged) == 0
    here.say_yes(here.named(NAME), here.named(NAME).print)
    assert _says(nudged) == 1
    with pytest.raises(WaitsForPressError):
        _taken_all(mini, air)
    assert _says(nudged) == 0
    air.decide([NAME], keep=True)
    assert _says(nudged) == 1


def _taken_all(mini, air):
    mini.retire(YOU, mini.named(NAME))
    return _taken(mini, air, NAME, 4)


def test_a_nudge_that_fails_takes_no_change_back(macs, monkeypatch):
    shelf = SkillShelf(macs[1]._kernel)

    def broken(_self):
        msg = "The connections can't be read"
        raise HeinzelError(msg)

    monkeypatch.setattr(type(macs[1]._kernel.resolve(Between).rounds), "nudge", broken)
    shelf.make(YOU, NAME, ABOUT, STEPS)
    assert shelf.named(NAME).state == "on"


@pytest.mark.parametrize("keep", [True, False])
def test_one_that_a_heinzel_deleted_there_waits_for_a_press(macs, told, keep):
    mini, air = macs
    _on_both(mini, air)
    mini.retire(HELMI, mini.named(NAME))
    told.clear()
    for _ in range(2):
        with pytest.raises(WaitsForPressError):
            _taken(mini, air, NAME, 1)
    assert (air.named(NAME).state, list(air.leaving().values())) == ("on", ["the Mini"])
    assert told[0] == (
        "A Heinzel deleted the skill “Water the plants” on the Mini",
        "It stays here until you say so on the page Skills.",
    )
    assert "Helmi" not in str(told)
    air.decide([NAME], keep=keep)
    assert (_line(air).gone, _line(air).kept) == (not keep, int(keep))
