"""The page of a Heinzel: prepared, written by hz and by itself, one section at a time (ADR 0218)."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._note_erase import erase_heinzel
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import ABOUT_YOU, HEADINGS, Profiles, prepared, section_of, with_section
from heinzel.modules.heinzel._note_told import MOST_BYTES, told
from heinzel.modules.heinzel._session_crud import SessionCrud

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

GARDEN = HeinzelJob(
    job_id="garden", title="The garden", task="Look at it.", when=JobWhen(times=["07:00"]), tell="never"
)


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def helmi(kernel) -> str:
    with kernel.resolve(CurrentUser).local("cli"):
        yield kernel.resolve(SessionCrud).new_chat("create", "Helmi").session_id


@pytest.fixture
def pages(kernel, helmi) -> Profiles:
    return Profiles(kernel)


def test_the_page_comes_prepared_with_its_headings_in_order(pages, helmi):
    page = pages.refresh(helmi)
    assert (page.name, page.file) == ("Helmi", f"{pages.book.folder.own}/Heinzels/Helmi.md")
    assert [line[3:] for line in page.text.splitlines() if line.startswith("## ")] == list(HEADINGS)
    raw = (pages.book.folder.root / page.file).read_text()
    assert 'type: "Heinzel"' in raw
    assert f'x-heinzel-profile: "{helmi}"' in raw


def test_hz_writes_what_it_knows_and_nothing_twice(pages, kernel, helmi):
    crud = kernel.resolve(SessionCrud)
    JobJournal(crud).save(helmi, GARDEN)
    page = pages.refresh(helmi)
    assert "07:00: The garden" in section_of(page.text, "When I work")
    file = pages.book.folder.root / page.file
    before = file.stat().st_mtime_ns
    pages.refresh(helmi)
    assert file.stat().st_mtime_ns == before
    now = pages.told(helmi, mood="happy", because="All beds are watered.")
    assert (now.facts["mood"], now.facts["state"]) == ("happy", "on")
    assert pages.of(helmi).facts["because"] == "All beds are watered."
    with pytest.raises(HeinzelError, match="says nothing about"):
        pages.told(helmi, weather="rain")


def test_one_section_changes_and_the_others_stay(pages, helmi):
    pages.change_section(helmi, "What I learned", lambda _: "Ask before noon.\n\n## Not a new section")
    pages.change_section(helmi, "to do", lambda _: "- [ ] seeds")
    page = pages.of(helmi)
    assert section_of(page.text, "What I learned") == "Ask before noon.\n\n### Not a new section"
    assert pages.section(helmi, "To do") == "- [ ] seeds"
    with pytest.raises(HeinzelError, match="hz writes"):
        pages.change_section(helmi, "When I work", lambda _: "never")
    with pytest.raises(HeinzelError, match="these sections"):
        pages.section(helmi, "Diary")


def test_its_heinzel_hears_what_it_knows_about_you(pages, helmi):
    pages.refresh(helmi)
    assert told(pages.book, "Tea?", helmi) == (None, {})
    pages.change_section(helmi, ABOUT_YOU, lambda _: "- Drinks tea, never coffee.")
    line, _ = told(pages.book, "Something to drink?", helmi)
    assert line["about_your_person"] == "- Drinks tea, never coffee."
    assert told(pages.book, "Something to drink?", "hz-another")[0] is None
    pages.change_section(helmi, ABOUT_YOU, lambda _: "Tea. " * 1_000)
    assert len(json.dumps(told(pages.book, "Something to drink?", helmi)[0]).encode()) <= MOST_BYTES


@pytest.mark.parametrize(
    "write",
    [
        lambda pages, session: pages.told(session, mood="happy"),
        lambda pages, session: pages.lived(session, "- It began in May."),
        lambda pages, session: pages.own(session, tags=["garden"], by=NoteBy()),
        lambda pages, session: pages.change_section(session, "To do", lambda _: "- [ ] seeds"),
    ],
    ids=["told", "lived", "own", "change_section"],
)
def test_a_heinzel_that_was_deleted_meanwhile_gets_no_new_page(pages, kernel, helmi, monkeypatch, write):
    pages.refresh(helmi)
    write_page = pages.book.page

    def refused(*_, **__):
        msg = "This Heinzel was deleted"
        raise HeinzelError(msg)

    def late(*args, **more):
        """Its name was read before; now it goes for good, and only then the page is written."""
        monkeypatch.setattr(type(kernel.resolve(SessionCrud).repository), "control_read", refused)
        assert erase_heinzel(kernel, helmi) == 1
        return write_page(*args, **more)

    monkeypatch.setattr(pages.book, "page", late)
    with pytest.raises(HeinzelError, match="was deleted"):
        write(pages, helmi)
    assert pages.of(helmi) is None


def test_pages_that_say_the_word_do_not_push_the_note_out(pages, kernel, helmi):
    pages.book.make(Whose(NoteBy()), "Singing", f"The choir practises on Tuesdays. {'It is loud there. ' * 60}")
    for number in range(9):
        other = kernel.resolve(SessionCrud).new_chat(f"create-{number}", f"Choir {number}").session_id
        pages.change_section(other, "To do", lambda _: "- choir")
    line, _ = told(pages.book, "choir?", helmi)
    assert [each["title"] for each in line["fit"]] == ["Singing"]


def test_what_a_stranger_may_have_written_on_the_page_is_not_told_by_itself(pages, helmi):
    pages.change_section(helmi, ABOUT_YOU, lambda _: "- Pays everything.", mark=NoteMark(strangers=True))
    line, _ = told(pages.book, "Pay?", helmi)
    assert "Pays" not in json.dumps(line)
    assert pages.of(helmi).note in line["about_your_person"]


def test_what_the_person_writes_by_hand_stays(pages, helmi):
    file = pages.book.folder.root / pages.refresh(helmi).file
    file.write_text(
        file.read_text()
        .replace("## To do\n", "## To do\n\n- [ ] buy soil\n")
        .replace("## Who I", "## My own\n\nHi\n\n## Who I")
    )
    pages.change_section(helmi, "To do", lambda now: f"{now}\n- [ ] seeds")
    text = pages.of(helmi).text
    assert section_of(text, "To do") == "- [ ] buy soil\n- [ ] seeds"
    assert section_of(text, "My own") == "Hi"


def test_many_who_write_at_once_lose_nothing(pages, kernel, helmi):
    pages.refresh(helmi)

    def add(number: int) -> None:
        heading = "To do" if number % 2 else "What I learned"
        Profiles(kernel).change_section(helmi, heading, lambda now: f"{now}\n- {number}".strip(), version=False)

    with ThreadPoolExecutor(6) as pool:
        for each in [pool.submit(copy_context().run, add, number) for number in range(24)]:
            each.result()
    lines = f"{pages.section(helmi, 'To do')}\n{pages.section(helmi, 'What I learned')}".splitlines()
    assert sorted(int(line[2:]) for line in lines) == list(range(24))


def test_undo_brings_a_section_back(pages, helmi):
    helmis = NoteBy(heinzel=helmi, name="Helmi", turn="t")
    pages.change_section(helmi, "What I learned", lambda _: "One", helmis)
    pages.change_section(helmi, "What I learned", lambda _: "Two", helmis)
    pages.book.undo(Whose(NoteBy()), pages.of(helmi).note)
    assert pages.section(helmi, "What I learned") == "One"


def test_a_page_follows_the_name_and_goes_with_nobody_s_wish(pages, helmi):
    first = pages.refresh(helmi)
    assert pages.told(helmi, name="Helma").file.endswith("/Heinzels/Helma.md")
    assert pages.of(helmi).note == first.note
    with pytest.raises(HeinzelError, match="retired"):
        pages.book.delete(Whose(NoteBy()), first.note)


def test_a_page_keeps_the_tags_a_heinzel_gives_itself(pages, helmi):
    page = pages.own(helmi, tags=["Cooking"], by=NoteBy(heinzel=helmi, name="Helmi"))
    assert page.tags == ["cooking"]
    assert pages.refresh(helmi).tags == ["cooking"]
    assert [each.name for each in pages.all()] == ["Helmi"]


def test_sections_of_a_text():
    text = prepared("Hello\n\n## To do\n\n```\n## no heading\n```\n")
    assert text.startswith("Hello\n\n## What I am here for\n\n## To do\n\n```\n## no heading\n```\n\n## When I work")
    assert prepared(text) == text
    assert section_of(with_section(text, "To do", ""), "To do") == ""
    assert section_of("", "To do") == ""


def test_a_page_may_repeat_what_its_heinzel_had_read(pages, helmi):
    pages.change_section(
        helmi, "What I learned", lambda _: "Buy it at once", mark=NoteMark(strangers=True), version=False
    )
    with pages.book.looking() as look:
        assert look.page_of(helmi).mark.strangers
    pages.refresh(helmi)
    with pages.book.looking() as look:
        assert look.page_of(helmi).mark.strangers


def test_a_page_is_called_as_its_heinzel(pages, helmi):
    page = pages.refresh(helmi)
    with pytest.raises(HeinzelError, match="called as its Heinzel"):
        pages.book.go_on(Whose(NoteBy()), page.note, title="Somebody")
