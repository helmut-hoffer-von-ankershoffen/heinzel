"""What one answer changed is told of that answer alone: its notes, each once (ADR 0242)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._answer_done import _notes
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TURN, BEFORE = "interactive-aa", "interactive-bb"


def whose(turn, mark=None, name="hz-nele"):
    by = NoteBy(heinzel=name, name="Nele", turn=turn)
    return Whose(by, mark) if mark else Whose(by)


@pytest.fixture
def book(make_kernel):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        yield NoteBook(kernel)


def rows(book, *, ended=True):
    now = datetime.now(UTC)
    events = [SimpleNamespace(kind="interactive.started", key=TURN, ts=now - timedelta(minutes=1))]
    if ended:
        events.append(SimpleNamespace(kind="message.replied", key=TURN, ts=now + timedelta(seconds=1)))
    crud = SimpleNamespace(repository=SimpleNamespace(control_read=lambda _: SimpleNamespace(events=events)))
    return [(each.did, each.title) for each in _notes(book.kernel, crud, "hz-nele", TURN)]


def test_a_note_stands_there_once_and_a_new_one_stays_new(book):
    beans = book.make(whose(TURN), "Beans", "In May.").note
    book.go_on(whose(TURN), beans, title="Green beans")
    assert rows(book) == [("new", "Green beans")]


def test_another_answer_and_another_heinzel_do_not_count(book):
    beans = book.make(whose(BEFORE), "Beans", "In May.").note
    book.go_on(whose(TURN, name="hz-tom"), beans, add="Water them.")
    assert rows(book) == []
    book.go_on(whose(TURN), beans, add="Daily.")
    assert rows(book) == [("changed", "Beans")]


def test_a_note_put_away_counts_and_the_person_reads_every_title(book):
    old = book.make(whose(BEFORE), "Old", "Gone soon.").note
    book.make(whose(TURN, NoteMark(strangers=True)), "Offer of the painter", "900 euros.")
    book.delete(whose(TURN), old)
    assert sorted(rows(book)) == [("deleted", "Old"), ("new", "Offer of the painter")]


def test_an_answer_without_an_end_has_nothing_yet(book):
    book.make(whose(TURN), "Beans", "In May.")
    assert rows(book, ended=False) == []
