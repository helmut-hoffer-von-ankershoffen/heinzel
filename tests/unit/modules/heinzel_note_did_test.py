"""What one Heinzel wrote into the notes in a time, for whoever asks what it did (ADR 0218)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel import _note_did
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_did import noted
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NELE = NoteBy(heinzel="hz-nele", name="Nele", turn="t-1")
TOM = Whose(NoteBy(heinzel="hz-tom", name="Nele"))  # another one, called the same
FROM, TO = datetime(2020, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC)


@pytest.fixture
def book(make_kernel):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        yield NoteBook(kernel)


def rows(book, since=FROM, until=TO, *, hears_all=False):
    return [(each.did, each.title) for each in noted(book.kernel, "hz-nele", since, until, hears_all=hears_all)]


def test_what_it_wrote_stands_there_newest_first_and_nothing_of_others(book):
    beans = book.make(Whose(NELE), "Beans", "In May.").note
    book.go_on(TOM, beans, add="Water them.")
    book.go_on(Whose(NELE), beans, title="Green beans")
    old = book.make(TOM, "Old", "Gone soon.").note
    book.delete(Whose(NELE), old)
    assert rows(book) == [("deleted", "Old"), ("changed", "Green beans"), ("new", "Beans")]
    book.undo(Whose(NELE), beans)
    assert rows(book)[0][0] == "undone"
    assert noted(book.kernel, "hz-nele", FROM, TO, hears_all=False)[-1].turn == "t-1"
    book.bring_back(TOM, old)
    assert ("deleted", "Old") not in rows(book)


def test_a_deletion_in_the_second_the_time_begins_in_is_not_missed(book):
    old = book.make(TOM, "Old", "Gone soon.").note
    since = datetime.now(UTC)
    book.delete(Whose(NELE), old)
    assert rows(book, since) == [("deleted", "Old")]


def test_the_time_begins_with_its_first_moment_and_ends_before_its_last(book):
    noon = datetime.now(UTC).replace(microsecond=0)
    for hours, title in ((-1, "Morning"), (0, "Noon"), (1, "Evening")):
        book.make(Whose(NELE, at=noon + timedelta(hours=hours)), title, "Said.")
    assert rows(book, noon - timedelta(hours=1), noon + timedelta(hours=1)) == [("new", "Noon"), ("new", "Morning")]


def test_no_title_is_told_that_the_turn_may_not_hear(book):
    book.make(Whose(NELE, NoteMark(strangers=True)), "Offer of the painter", "900 euros.")
    book.make(Whose(NELE, NoteMark(private=["mail"])), "Letter of the bank", "It is due.")
    assert rows(book) == [("new", ""), ("new", "")]
    assert rows(book, hears_all=True) == [("new", "Letter of the bank"), ("new", "")]
    assert [(each.strangers, each.private) for each in noted(book.kernel, "hz-nele", FROM, TO, hears_all=False)] == [
        (False, True),
        (True, False),
    ]


def test_there_is_an_end_to_it(book, monkeypatch):
    monkeypatch.setattr(_note_did, "MOST_NOTED", 2)
    for title in ("Beans", "Roses", "Shed"):
        book.make(Whose(NELE), title, "Said.")
    assert rows(book) == [("new", "Shed"), ("new", "Roses")]
    assert noted(book.kernel, "hz-nobody", FROM, TO, hears_all=True) == []
