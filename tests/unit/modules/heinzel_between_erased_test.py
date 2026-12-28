"""A note deleted for good is gone in the person's other workspaces too, also when they were off (ADR 0218, 0219)."""

import fcntl
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_erased import AT_ONCE, ERASED, Gone, NotesErasing
from heinzel.modules.heinzel._between_models import Record, Taken
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_erase import drop, erase
from heinzel.modules.heinzel._note_index import NoteIndex
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from tests.unit.modules.heinzel_between_support import Side, Two, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


def write(side: Side, title: str) -> str:
    with side.user.local("cli"):
        return NoteBook(side.kernel).make(Whose(NoteBy()), title, "In May.").note


def delete_for_good(side: Side, *notes: str) -> None:
    with side.user.local("cli"):
        assert erase(side.kernel, notes)


def waits(side: Side, since: datetime) -> list[str]:
    """Where hz tells the person that a copy still is."""
    with side.user.local("cli"):
        return side.between.erase_waits(since)


def copies(side: Side, other: Side) -> list[str]:
    """What there is of the other's notes here, in the folder and in the trash."""
    places = (side.root / other.name, side.root / ".trash" / other.name)
    return sorted(file.name for place in places for file in place.rglob("*.md"))


def test_it_goes_there_too_and_nothing_else_does(two: Two):  # noqa: F811
    beans, _ = write(two.larch, "Beans"), write(two.larch, "Peas")
    own = write(two.birch, "Beans")
    two.connect()
    assert copies(two.birch, two.larch) == ["Beans.md", "Peas.md"]
    delete_for_good(two.larch, beans)
    assert waits(two.larch, LONG_AGO) == ["birch"]
    two.rounds()
    assert copies(two.birch, two.larch) == ["Peas.md"]
    with two.birch.user.local("cli"), NoteBook(two.birch.kernel).looking() as look:
        assert look.by_id(own) is not None
    assert waits(two.larch, LONG_AGO) == []
    sent = two.cable.doors.count("message")
    two.rounds(3)
    assert two.cable.doors.count("message") == sent  # once and only once


def test_a_press_that_met_an_index_in_use_still_reaches_the_other_side(two: Two, monkeypatch):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()

    def in_use(_):
        msg = "The index of the notes is in use; try again"
        raise HeinzelError(msg)

    with two.larch.user.local("cli"):
        NoteBook(two.larch.kernel).delete(Whose(NoteBy()), beans)
        with monkeypatch.context() as patched:
            patched.setattr(NoteIndex, "wipe", in_use)
            with pytest.raises(HeinzelError, match="in use"):
                drop(two.larch.kernel, beans)
    two.rounds()
    assert len(copies(two.birch, two.larch)) == 1  # in the trash there
    with two.larch.user.local("cli"):
        drop(two.larch.kernel, beans)
    two.rounds()
    assert copies(two.birch, two.larch) == []


def test_it_waits_for_a_workspace_that_is_off_as_long_as_it_takes(two: Two):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    two.off(two.birch)
    before = datetime.now(UTC) - timedelta(seconds=5)
    delete_for_good(two.larch, beans)
    two.rounds()
    two.clock.later(60 * 86_400)
    two.larch.round()
    assert waits(two.larch, before) == ["birch"]
    assert waits(two.larch, datetime.now(UTC) + timedelta(seconds=5)) == []
    assert two.larch.between.view().connections[0].waiting == 0  # no message waits
    two.on(two.birch)
    two.rounds()
    two.clock.later(700)
    two.rounds()
    assert copies(two.birch, two.larch) == []
    assert waits(two.larch, before) == []


def test_a_copy_in_the_trash_goes_too(two: Two):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    with two.larch.user.local("cli"):
        file = two.larch.root / "larch" / "Beans.md"
        kept = file.read_text()
        file.unlink()
    two.rounds()
    assert len(copies(two.birch, two.larch)) == 1  # in the trash
    file.write_text(kept)
    delete_for_good(two.larch, beans)
    two.rounds()
    assert copies(two.birch, two.larch) == []


def test_not_yet_is_asked_again_and_the_messages_go_on(two: Two, monkeypatch):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()

    def refuses(*_):
        msg = "A copy can't be deleted now"
        raise HeinzelError(msg)

    with monkeypatch.context() as patched:
        patched.setattr("heinzel.modules.heinzel._between_erased.erase_copies", refuses)
        delete_for_good(two.larch, beans)
        letter = Record(id="letter-1", kind="message", made=1.0, body={})
        two.larch.crate.out.append(letter)
        two.rounds()
        assert "letter-1" in two.birch.crate.came
        assert waits(two.larch, LONG_AGO) == ["birch"]
    two.rounds()
    assert waits(two.larch, LONG_AGO) == []


def test_an_older_hz_there_is_named_and_asked_again(two: Two, monkeypatch):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    two.birch.crate.says_no = True  # it passes the record on to its messages, as any it does not know
    with monkeypatch.context() as patched:
        patched.setattr(two.birch.between, "_cargo", two.birch.crate)
        delete_for_good(two.larch, beans)
        two.rounds()
        [seen] = two.larch.between.view().connections
        assert seen.problem == "Notes you deleted for good are still there. Update hz on birch"
        assert waits(two.larch, LONG_AGO) == ["birch"]
    two.rounds()
    assert two.larch.between.view().connections[0].problem == ""
    assert copies(two.birch, two.larch) == []


def test_while_copies_are_being_fetched_it_is_not_yet(two: Two):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    record = Record(id="erased-1", kind=ERASED, made=1.0, body=Gone(notes=[beans]).model_dump(mode="json"))
    there = two.birch.connection
    with two.birch.between.store.lock(there.id).open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert two.birch.between.take(there, record).fate == "refused"
    assert copies(two.birch, two.larch) == ["Beans.md"]
    assert two.birch.between.take(there, record) == Taken(id="erased-1", fate="arrived")
    assert two.birch.between.take(there, record) == Taken(id="erased-1", fate="arrived")
    assert copies(two.birch, two.larch) == []


@pytest.mark.parametrize("notes", [[], ["../birch/Beans"], ["n-0000000000", "x"], ["n-0000000000"] * (AT_ONCE + 1)])
def test_what_names_no_note_deletes_nothing(two: Two, notes):  # noqa: F811
    write(two.larch, "Beans")
    two.connect()
    record = Record(id="erased-1", kind=ERASED, made=1.0, body={"notes": notes})
    assert two.birch.between.take(two.birch.connection, record).fate == "refused"
    assert copies(two.birch, two.larch) == ["Beans.md"]


def test_a_workspace_deletes_only_copies_of_its_own(two: Two):  # noqa: F811
    own = write(two.birch, "Beans")
    two.connect()
    record = Record(id="erased-1", kind=ERASED, made=1.0, body={"notes": [own]})
    assert two.birch.between.take(two.birch.connection, record).fate == "arrived"
    with two.birch.user.local("cli"), NoteBook(two.birch.kernel).looking() as look:
        assert look.by_id(own) is not None


def test_many_go_in_parts(two: Two, monkeypatch):  # noqa: F811
    monkeypatch.setattr("heinzel.modules.heinzel._between_erased.AT_ONCE", 2)
    notes = [write(two.larch, title) for title in ("Beans", "Peas", "Leek", "Kale", "Dill")]
    two.connect()
    delete_for_good(two.larch, *notes)
    records = two.larch.between._cargo.waiting(two.larch.connection)
    assert [len(each.body["notes"]) for each in records] == [2, 2, 1]
    two.rounds()
    assert copies(two.birch, two.larch) == []


@pytest.mark.parametrize("who", ["here", "there"])
def test_a_workspace_that_was_cut_is_named_until_it_is_connected_again(two: Two, who):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    assert two.larch.between.cut_with_copies() == []
    side = two.larch if who == "here" else two.birch
    with side.user.local("web-session"):
        side.between.cut(side.connection.id)
    assert two.larch.between.cut_with_copies() == ["birch"]
    delete_for_good(two.larch, beans)
    assert waits(two.larch, LONG_AGO) == []  # it is not connected: that is said by the other list
    for each in (two.larch, two.birch):
        for old in each.between.store.connections():
            each.between.cut(old.id)
    two.connect()
    two.rounds()
    assert two.larch.between.cut_with_copies() == []
    assert copies(two.birch, two.larch) == []  # also what an earlier connection had left


def test_one_that_never_got_a_note_hears_nothing_and_is_not_named(two: Two):  # noqa: F811
    beans, peas = write(two.larch, "Beans"), write(two.larch, "Peas")
    two.connect("handed-over", "handed-over")
    delete_for_good(two.larch, beans)
    two.rounds()
    assert waits(two.larch, LONG_AGO) == []
    assert "message" not in two.cable.doors
    there = two.larch.connection.id
    for on in (True, False):  # it had one, and may still have it in its trash
        two.larch.between.hand_over(there, "note", "Peas.md", on=on)
        two.rounds()
    delete_for_good(two.larch, peas)
    assert waits(two.larch, LONG_AGO) == ["birch"]
    two.rounds()
    assert waits(two.larch, LONG_AGO) == copies(two.birch, two.larch) == []


@pytest.mark.parametrize("handed", [False, True])
def test_one_that_was_cut_is_named_only_if_it_got_a_note(two: Two, handed):  # noqa: F811
    write(two.larch, "Beans")
    two.connect("handed-over", "handed-over")
    if handed:
        two.larch.between.hand_over(two.larch.connection.id, "note", "Beans.md", on=True)
        two.rounds()
    two.larch.between.cut(two.larch.connection.id)
    assert two.larch.between.cut_with_copies() == (["birch"] if handed else [])


@pytest.mark.parametrize("spelling", ["birch", "Birch", "BIRCH"])
def test_the_own_notes_stay_when_a_connection_has_their_folder_in_any_spelling(two: Two, spelling):  # noqa: F811
    """A Mac takes both names for one folder. Connecting refuses such a name, so it is put there by hand."""
    beans = write(two.larch, "Beans")
    two.connect()
    copy = (two.birch.root / "larch" / "Beans.md").read_text()
    own = two.birch.root / "birch" / "Beans.md"
    own.parent.mkdir(exist_ok=True)
    own.write_text(copy)  # the person's own note, even with the same id
    store, there = two.birch.between.store, two.birch.connection
    assert store.change(there.id, "joined", folder=spelling)
    record = Record(id="erased-1", kind=ERASED, made=1.0, body=Gone(notes=[beans]).model_dump(mode="json"))
    assert two.birch.between.take(two.birch.connection, record).fate == "arrived"  # not asked for ever
    assert own.read_text() == copy


def test_the_persons_own_press_in_the_trash_reaches_the_copies(two: Two):  # noqa: F811
    beans, peas = write(two.larch, "Beans"), write(two.larch, "Peas")
    two.connect()
    two.rounds()
    with two.larch.user.local("cli"):
        book = NoteBook(two.larch.kernel)
        with pytest.raises(HeinzelError, match="not in the trash"):
            drop(two.larch.kernel, beans)
        kept = (two.larch.root / "larch" / "Peas.md").read_text()
        for each in (beans, peas):
            book.delete(Whose(NoteBy()), each)
        (two.larch.root / "larch" / "Peas.md").write_text(kept)  # its person put it back in the Finder
        two.rounds()
        for each in (beans, peas):
            drop(two.larch.kernel, each)
    assert waits(two.larch, LONG_AGO) == ["birch"]
    two.rounds()
    assert copies(two.birch, two.larch) == ["Peas.md"]
    assert waits(two.larch, LONG_AGO) == []
    left = [each.name for each in (two.birch.root / ".trash").rglob("*.md")]
    assert not [each for each in left if "Beans" in each]


def test_the_built_in_hz_tells_the_others_and_deletes_their_copies(make_kernel):
    assert type(make_kernel(builtins=True).resolve(Between)._erased._erasing) is NotesErasing


def test_an_index_that_was_in_use_is_emptied_at_the_next_try(two: Two, monkeypatch):  # noqa: F811
    beans = write(two.larch, "Beans")
    two.connect()
    record = Record(id="erased-1", kind=ERASED, made=1.0, body=Gone(notes=[beans]).model_dump(mode="json"))
    wiped = []
    with two.birch.user.local("cli"), NoteBook(two.birch.kernel).looking() as look:
        assert look.by_id(beans) is not None  # so its words are in the index there

    def in_use(_):
        msg = "The index of the notes is in use; try again"
        raise HeinzelError(msg)

    with monkeypatch.context() as patched:
        patched.setattr(NoteIndex, "wipe", in_use)
        assert two.birch.between.take(two.birch.connection, record).fate == "refused"
    assert copies(two.birch, two.larch) == []  # the files went, their words may still be in the index
    monkeypatch.setattr(NoteIndex, "wipe", lambda _: wiped.append(1))
    assert two.birch.between.take(two.birch.connection, record).fate == "arrived"
    assert wiped
