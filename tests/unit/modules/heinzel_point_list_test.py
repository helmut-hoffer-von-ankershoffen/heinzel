"""The list behind an `@`: names only, only of what was given, and fast (ADR 0232)."""

import os
import time
from pathlib import Path

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _point_index, _point_list, _thing_folder, _thing_models
from heinzel.modules.heinzel._point_index import Names, best, entry
from heinzel.modules.heinzel._point_models import Pointed, checked, places_of, target_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "switched_on", "nothing_kept")]

ALL = frozenset({"private:read", "private:write"})


@pytest.fixture
def switched_on(monkeypatch):
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)


@pytest.fixture
def nothing_kept(monkeypatch):
    """Each test begins without names in memory, looks anew at each question, and has time for that."""
    monkeypatch.setattr(_point_index, "_lists", {})
    monkeypatch.setattr(_point_index, "_FRESH", 0.0)
    monkeypatch.setattr(_point_list, "_WAIT", 10.0)


@pytest.fixture
def home(monkeypatch, tmp_path) -> Path:
    home = (tmp_path / "home").resolve()
    for folder in ("Garden/Beds", "Letters", "Library/Mail"):
        (home / folder).mkdir(parents=True)
    (home / "Garden" / "plan of the roses.md").write_text("Roses by the wall.", encoding="utf-8")
    (home / "Garden" / "Beds" / "north.csv").write_text("a;b", encoding="utf-8")
    (home / "Letters" / "june.md").write_text("Dear all", encoding="utf-8")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    return home


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def user(kernel) -> CurrentUser:
    return kernel.resolve(CurrentUser)


@pytest.fixture
def heinzels(kernel, user) -> tuple[str, str]:
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        return crud.new_chat("one", "Pip").session_id, crud.new_chat("two", "Emma").session_id


@pytest.fixture
def through(kernel, user, heinzels):
    """Call an operation as the person at the page, or as somebody else."""

    def call(name, /, session=heinzels[0], way="web-session", caller="person", **arguments):
        [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return kernel.invoke(let, session_id=session, **arguments)

    return call


@pytest.fixture
def listed(through):
    return lambda words="", **more: [(row.kind, row.name) for row in through("point-list", words=words, **more).rows]


@pytest.fixture
def space(kernel) -> Path:
    space = shared_folder(kernel.settings)
    for name in (FILES, NOTES):
        (space / name).mkdir(parents=True)
    return space


# What is in it --------------------------------------------------------------------------------------------------------


def test_the_list_has_what_this_heinzel_may_use_and_nothing_else(home, through, listed, heinzels, space):
    (space / FILES / "2026").mkdir()
    (space / FILES / "2026" / "offer.pdf").write_bytes(b"%PDF-")
    (space / NOTES / "My sister Nele.md").write_text("She likes figs.", encoding="utf-8")
    through("folder-add", path=str(home / "Garden"), change=True)
    assert listed("offer") == [("file", "offer.pdf")]
    assert listed("nele") == [("note", "My sister Nele")]
    assert listed("emma") == [("heinzel", "Emma")]
    assert listed("pip") == []  # nobody points at the one they speak to
    assert listed("roses") == [("file", "plan of the roses.md")]
    assert listed("june") == []  # its folder was never given
    assert listed("roses", session=heinzels[1]) == []
    [row] = through("point-list", words="north").rows
    assert (row.where, row.change) == ("Garden / Beds", True)
    assert target_of(row.ref).path == "Beds/north.csv"


def test_a_folder_that_was_taken_back_is_gone_from_the_next_list(home, through, listed):
    through("folder-add", path=str(home / "Garden"))
    assert listed("garden") == [("folder", "Garden"), ("folder", "Beds"), ("file", "north.csv")] or listed("garden")[
        0
    ] == ("folder", "Garden")
    through("take-folder", path=str(home / "Garden"))
    assert listed("garden") == listed("roses") == []


def test_a_file_of_the_talk_is_in_it(listed, through):
    import base64

    through("file-add", name="letter.txt", content=base64.b64encode(b"Dear Ada").decode())
    assert listed("letter") == [("file", "letter.txt")]


def test_hidden_names_the_library_and_links_stay_out(home, through, listed, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret plan.txt").write_text("x")
    garden = home / "Garden"
    (garden / ".secret").write_text("x")
    (garden / "Library").mkdir()
    (garden / "Library" / "secret keys.txt").write_text("x")
    (garden / "way out").symlink_to(outside)
    (garden / "secret link.txt").symlink_to(outside / "secret plan.txt")
    os.mkfifo(garden / "secret pipe")
    through("folder-add", path=str(garden))
    assert listed("secret") == listed("way") == listed("library") == []


def test_a_given_folder_that_becomes_a_link_shows_nothing(home, through, listed, tmp_path):
    through("folder-add", path=str(home / "Garden"))
    assert listed("roses")
    (home / "Garden").rename(tmp_path / "elsewhere")
    (home / "Garden").symlink_to(tmp_path / "elsewhere")
    assert listed("roses") == []


def test_what_comes_and_goes_is_seen_at_the_next_question(home, through, listed):
    through("folder-add", path=str(home / "Garden"))
    assert listed("tulips") == []
    (home / "Garden" / "Beds" / "tulips.txt").write_text("x")
    assert listed("tulips") == [("file", "tulips.txt")]
    (home / "Garden" / "Beds" / "tulips.txt").unlink()
    assert listed("tulips") == []


@pytest.mark.parametrize(("way", "caller"), [("web-session", "claude-code"), ("mcp", "person"), ("token", "person")])
def test_nobody_but_the_person_asks_for_it(through, way, caller):
    with pytest.raises(HeinzelError):
        through("point-list", way=way, caller=caller)


# Finding and time -----------------------------------------------------------------------------------------------------


def names(words: str, *there: str) -> list[str]:
    return [each.path for _, each in best([entry(path.rpartition("/")[2], path) for path in there], words, 10)]


def test_the_name_that_begins_so_comes_first_and_accents_and_capitals_do_not_count():
    there = ("a/my offer.pdf", "offers/list.txt", "Offer.pdf", "roffer.txt", "Büro/Übersicht.md")
    assert names("offer", *there) == ["Offer.pdf", "a/my offer.pdf", "roffer.txt", "offers/list.txt"]
    assert names("ubers", *there) == ["Büro/Übersicht.md"]
    assert names("offer my", *there) == ["a/my offer.pdf"]
    assert names("offer", "a/Offer.draft.pdf", "a much longer folder/Offer.pdf") == [
        "a much longer folder/Offer.pdf",
        "a/Offer.draft.pdf",
    ]
    assert names("mofr", *there) == ["a/my offer.pdf"]  # the letters stand apart, in this order
    assert names("nothing", *there) == []


def test_twenty_thousand_files_are_filtered_in_less_than_a_tenth_of_a_second_and_never_opened(tmp_path, monkeypatch):
    create = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    for number in range(200):
        folder = tmp_path / f"{number % 10}" / f"folder {number}"
        folder.mkdir(parents=True)
        # All files are new. Create them directly in each open folder.
        parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for each in range(100):
                os.close(os.open(f"invoice {number}-{each}.pdf", create, 0o600, dir_fd=parent))
        finally:
            os.close(parent)
    opened = list[str]()
    real = os.open
    monkeypatch.setattr(os, "open", lambda path, *a, **k: (opened.append(str(path)), real(path, *a, **k))[1])
    here = Names(tmp_path.resolve())
    here.begin()
    assert not here.wait(time.monotonic() + 20)
    assert len(here.entries) == 20_000 + 200 + 10
    times = list[float]()
    for words in ("", "i", "invoice 19", "199-99", "folder 7", "xyzzy"):
        began = time.perf_counter()
        here.begin()
        here.wait(time.monotonic() + 0.08)
        best(here.entries, words, 30)
        times.append(time.perf_counter() - began)
    assert not [each for each in opened if each.endswith(".pdf")]
    assert sorted(times)[len(times) // 2] < 0.1, times


# What a message says --------------------------------------------------------------------------------------------------


def at(text: str, name: str, ref: str = "space:offer.pdf") -> Pointed:
    return Pointed(ref=ref, kind="file", name=name, at=text.index(f"@{name}"))


def test_a_name_counts_where_it_stands_and_nowhere_else():
    text = "🌳 Read @offer.pdf and @other.pdf"
    one = at(text, "offer.pdf")
    assert checked(text, [one]) == [one]
    assert checked(text, None) == []
    for wrong in (one.model_copy(update={"at": 0}), one.model_copy(update={"name": "offer.txt"})):
        with pytest.raises(HeinzelError, match="doesn't stand in its text"):
            checked(text, [wrong])
    with pytest.raises(HeinzelError, match="doesn't stand"):
        checked(text, [one, one])
    with pytest.raises(HeinzelError, match="20 things"):
        checked("@a " * 21, [Pointed(ref="space:a", kind="file", name="a", at=3 * n) for n in range(21)])


@pytest.mark.parametrize(
    "ref",
    [
        "space:../x",
        "space:a//b",
        "space:/etc/passwd",
        "space:",
        "given:f-222222:a/../..",
        "talk:../x",
        "place:x",
        "x:y",
    ],
)
def test_no_reference_leads_out(ref):
    with pytest.raises(HeinzelError):
        target_of(ref)


def test_the_journal_says_which_folders_and_never_a_path():
    points = [
        Pointed(ref=ref, kind="file", name="a", at=0) for ref in ("space:a/b.txt", "given:f-222222:c", "note:N.md")
    ]
    assert places_of(points) == ["files", "f-222222"]
