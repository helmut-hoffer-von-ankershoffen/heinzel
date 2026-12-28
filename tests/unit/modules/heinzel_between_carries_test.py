"""What goes over between two workspaces: each record once, each note as it is, whatever is off meanwhile (ADR 0219)."""

import pathlib

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import NoteName
from heinzel.modules.heinzel._between_notes import Copies, digest, plain_path
from tests.unit.modules.heinzel_between_support import Two, record, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


# Records --------------------------------------------------------------------------------------------------------------


def test_a_record_goes_over_once(two: Two):  # noqa: F811
    two.connect()
    two.birch.crate.out.append(record(text="Nuts?"))
    two.birch.between.rounds.nudge()
    two.birch.round()
    assert [each.body for each in two.larch.crate.came.values()] == [{"text": "Nuts?"}]
    assert two.birch.crate.fates == [(record().id, "arrived", "")]
    two.rounds(3)
    assert two.larch.crate.takes == 1


def test_a_record_waits_says_so_and_arrives_once_when_the_other_is_back(two: Two):  # noqa: F811
    two.connect()
    two.off(two.larch)
    two.birch.crate.out.append(record())
    two.birch.between.rounds.nudge()
    two.birch.round()
    assert two.birch.crate.late == ["larch is not there now; it goes there when it is back"]
    assert two.birch.crate.fates == []
    for _ in range(20):
        two.clock.later(61)
        two.birch.round()
    assert two.birch.crate.fates == []
    two.on(two.larch)
    two.larch.start()  # hz begins again there and greets
    two.larch.round()
    two.birch.round()
    assert list(two.larch.crate.came) == [record().id]
    two.rounds(3)
    assert two.larch.crate.takes == 1


def test_the_pauses_grow_and_end_at_ten_minutes(two: Two):  # noqa: F811
    two.connect()
    two.off(two.larch)
    pauses = []
    for _ in range(7):
        two.clock.later(601)
        two.birch.round()
        pauses.append(round(two.birch.connection.next_try - two.clock.now))
    assert pauses == [10, 60, 120, 240, 480, 600, 600]


def test_a_lost_answer_sends_it_twice_and_it_is_there_once(two: Two):  # noqa: F811
    two.connect()
    two.birch.crate.out.append(record())
    two.clock.later(61)
    real, two.cable.loses_answers = two.cable.ask, 0

    def loses(address, door, headers, body):
        two.cable.loses_answers = int(door == "message" and not two.larch.crate.takes)
        return real(address, door, headers, body)

    two.cable.ask = loses
    two.birch.round()
    assert (two.larch.crate.takes, two.birch.crate.fates) == (1, [])
    two.rounds(3)
    assert (two.larch.crate.takes, len(two.larch.crate.came)) == (2, 1)
    assert [fate for _, fate, _ in two.birch.crate.fates] == ["arrived"]


def test_what_is_turned_away_is_not_tried_again_and_holds_up_nothing(two: Two):  # noqa: F811
    two.connect()
    two.larch.crate.says_no = True
    two.birch.crate.out.append(record(1))
    two.rounds()
    two.larch.crate.says_no = False
    two.birch.crate.out.append(record(2))
    two.birch.crate.fates.clear()  # even if its journal forgot
    two.rounds(3)
    assert two.larch.crate.takes == 2
    assert list(two.larch.crate.came) == [record(2).id]


def test_the_two_do_not_greet_each_other_for_ever(two: Two):  # noqa: F811
    two.connect()
    before = len(two.cable.sent)
    for _ in range(10):  # no time goes by
        two.larch.round()
        two.birch.round()
    assert len(two.cable.sent) - before <= 1


def test_something_broken_here_does_not_end_the_rounds(two: Two, monkeypatch):  # noqa: F811
    two.connect()
    monkeypatch.setattr(two.birch.crate, "waiting", lambda _: (_ for _ in ()).throw(HeinzelError("damaged")))
    two.rounds()
    monkeypatch.undo()
    monkeypatch.setenv("HZ_BETWEEN_KEYS", "folder")
    two.birch.crate.out.append(record())
    two.rounds(4)
    assert two.larch.crate.takes == 1


# Notes ----------------------------------------------------------------------------------------------------------------


def test_a_note_is_copied_changed_and_put_into_the_trash(two: Two):  # noqa: F811
    note = two.larch.note("Nele.md", "---\nx-heinzel-strangers: true\n---\nNuts\n")
    two.larch.note("Travel/Paris.md", "Train\n")
    two.connect()
    assert two.birch.copy_of(two.larch, "Nele.md") == note.read_text()  # its marks too, bit for bit
    assert two.birch.copy_of(two.larch, "Travel/Paris.md") == "Train\n"
    note.write_text("No nuts\n")
    two.cable.sent.clear()
    two.rounds()
    assert two.birch.copy_of(two.larch, "Nele.md") == "No nuts\n"
    assert not any(b"Train" in each.answer for each in two.cable.sent)  # only what changed
    note.unlink()
    two.rounds()
    assert two.birch.copy_of(two.larch, "Nele.md") is None
    [gone] = (two.birch.root / ".trash" / "larch").iterdir()
    assert gone.read_text() == "No nuts\n"
    two.cable.sent.clear()
    two.rounds(3)
    assert set(two.cable.doors) == {"who"}


def test_a_note_changed_with_an_editor_is_there_in_seconds(two: Two):  # noqa: F811
    two.connect()
    two.larch.note("Nele.md", "Nuts\n")
    two.clock.later(5)
    two.larch.round()  # it sees it by itself and says so
    two.birch.round()
    assert two.birch.copy_of(two.larch, "Nele.md") == "Nuts\n"
    before = len(two.cable.sent)
    for _ in range(8):
        two.clock.later(5)
        two.larch.round()
    assert len(two.cable.sent) == before  # and nothing goes over while nothing changes


def test_what_somebody_put_among_the_copies_goes_when_the_notes_change(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "Nuts\n")
    two.connect()
    (two.birch.root / "larch" / "Mine.md").write_text("Not of larch\n")
    two.larch.note("Garden.md", "Beans\n")
    two.rounds()
    assert {each.name for each in (two.birch.root / "larch").iterdir()} == {"Nele.md", "Garden.md"}
    [gone] = (two.birch.root / ".trash" / "larch").iterdir()
    assert gone.read_text() == "Not of larch\n"


def test_what_somebody_changed_in_a_copy_lasts_until_the_notes_change(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "Nuts\n")
    two.connect()
    (two.birch.root / "larch" / "Nele.md").write_text("Nuts and pears\n")
    two.larch.note("Garden.md", "Beans\n")
    two.rounds()
    assert two.birch.copy_of(two.larch, "Nele.md") == "Nuts\n"
    assert (two.larch.root / "larch" / "Nele.md").read_text() == "Nuts\n"


def test_a_first_fetch_that_was_cut_off_goes_on_where_it_was(two: Two, monkeypatch):  # noqa: F811
    for number in range(120):
        two.larch.note(f"Note {number}.md", f"Number {number}\n")
    put, count = Copies.put, []

    def stops(self, note, text):
        count.append(note.path)
        if len(count) == 60:
            msg = "The disk is full"
            raise HeinzelError(msg)
        put(self, note, text)

    monkeypatch.setattr(Copies, "put", stops)
    two.connect()
    assert len({*count}) == 120
    assert len(count) == 121  # only the one that failed came twice
    assert two.birch.between.of_the_crew("larch")


def test_a_note_is_here_while_the_other_is_off(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "Nuts\n")
    two.connect()
    two.off(two.larch)
    two.rounds(3)
    assert two.birch.copy_of(two.larch, "Nele.md") == "Nuts\n"


def test_a_folder_that_is_missing_is_not_an_empty_one(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "Nuts\n")
    two.connect()
    folder = two.larch.root / "larch"
    folder.rename(two.larch.root / "elsewhere")
    two.rounds(3)
    assert two.birch.copy_of(two.larch, "Nele.md") == "Nuts\n"
    assert not (two.birch.root / ".trash").exists()


def test_nobody_writes_into_the_folder_of_the_other(two: Two):  # noqa: F811
    two.larch.note("Same.md", "of larch\n")
    two.birch.note("Same.md", "of birch\n")
    two.connect()
    assert (two.larch.root / "larch" / "Same.md").read_text() == "of larch\n"
    assert (two.birch.root / "birch" / "Same.md").read_text() == "of birch\n"
    assert two.birch.copy_of(two.larch, "Same.md") == "of larch\n"
    assert two.larch.copy_of(two.birch, "Same.md") == "of birch\n"
    two.birch.root.joinpath("larch", "Same.md").write_text("changed in the copy\n")
    two.rounds(3)
    assert (two.larch.root / "larch" / "Same.md").read_text() == "of larch\n"


def test_a_new_name_in_other_letters_keeps_the_note(two: Two):  # noqa: F811
    note = two.larch.note("garden.md", "Beans\n")
    two.connect()
    note.rename(note.with_name("Garden.md"))
    two.rounds()
    assert two.birch.copy_of(two.larch, "Garden.md") == "Beans\n"


def test_many_notes_go_over_in_parts(two: Two):  # noqa: F811
    for number in range(120):
        two.larch.note(f"Note {number}.md", f"Number {number}\n")
    two.connect()
    assert len(list((two.birch.root / "larch").glob("*.md"))) == 120
    assert two.cable.doors.count("note") == 3


ODD = [
    "../x.md", "/x.md", "a/../x.md", "a//x.md", ".x.md", ".trash/x.md", "x.txt", ".md", "a\\x.md", "x\n.md", " x.md",
    "x .md", "a:b.md", "x\u202e.md", "/".join("abcdefghi") + ".md", "CON\x00.md", "a/.b/x.md",
]  # fmt: skip


@pytest.mark.parametrize("path", ODD)
def test_a_path_that_leads_out_never_becomes_a_file(tmp_path, path):
    copies = Copies(tmp_path / "notes", "larch")
    note = NoteName.model_construct(path=path, sha256=digest([]), size=0)
    assert not plain_path(path)
    with pytest.raises(HeinzelError):
        copies.put(note, "")
    copies.drop(path)
    assert not [each for each in tmp_path.rglob("*") if each.is_file()]


def test_a_link_in_the_copies_leads_nowhere(tmp_path):
    outside, copies = tmp_path / "outside", Copies(tmp_path / "notes", "larch")
    outside.mkdir()
    copies.folder.mkdir(parents=True)
    pathlib.Path(copies.folder / "Travel").symlink_to(outside)
    note = NoteName(path="Travel/Paris.md", sha256=digest([]), size=0)
    with pytest.raises(HeinzelError):
        copies.put(note, "")
    assert list(outside.iterdir()) == []


def test_a_note_that_came_differently_is_not_written(tmp_path):
    copies = Copies(tmp_path / "notes", "larch")
    with pytest.raises(HeinzelError, match="differently"):
        copies.put(NoteName(path="Nele.md", sha256="0" * 64, size=3), "abc")
    assert not (copies.folder / "Nele.md").exists()


@pytest.mark.parametrize("fault", ["there", "here"])
def test_a_fault_after_the_greeting_does_not_make_the_other_side_absent(two: Two, monkeypatch, fault: str):  # noqa: F811
    two.connect()
    two.larch.note("Soup.md", "Hot\n")

    def broken(*_: object, **__: object):
        raise HeinzelError("The notes can't be read now") if fault == "there" else OSError(28, "No space left")

    with monkeypatch.context() as now:
        if fault == "there":
            now.setattr(two.larch.between, "all_notes", lambda _: "0" * 64)
            now.setattr(two.larch.between, "notes", broken)
        else:
            now.setattr(Copies, "put", broken)
        two.rounds()
        assert two.birch.connection.there  # it answers; only the notes don't come
        assert two.birch.copy_of(two.larch, "Soup.md") is None
    two.rounds()
    assert two.birch.copy_of(two.larch, "Soup.md") == "Hot\n"


def test_one_answer_that_did_not_come_is_asked_for_again_soon(two: Two):  # noqa: F811
    two.connect()
    two.off(two.larch)
    two.clock.later(61)
    two.birch.round()
    assert not two.birch.connection.there
    two.on(two.larch)
    two.clock.later(11)
    two.birch.round()
    assert two.birch.connection.there
