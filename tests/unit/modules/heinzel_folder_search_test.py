"""Words are found in every file of a folder, by ripgrep or by hz itself, and never beside it (ADR 0246)."""

import os
import random

import pytest

from heinzel.modules.heinzel import _folder_search, _folder_words, _thing_folder
from heinzel.modules.heinzel._folder_words import in_folder
from heinzel.modules.heinzel._thing_folder import SharedFolder

pytestmark = pytest.mark.unit

with_ripgrep = pytest.mark.skipif(_folder_search.ripgrep() is None, reason="this computer has no ripgrep")


@pytest.fixture(params=[pytest.param("ripgrep", marks=with_ripgrep), "hz"])
def engine(request, monkeypatch) -> str:
    """Whoever looks; both find the same."""
    if request.param == "hz":
        monkeypatch.setattr(_folder_words, "ripgrep", lambda: None)
    return request.param


@pytest.fixture
def files(tmp_path):
    top = tmp_path / "Files"
    top.mkdir()
    return top


def find(top, *words: str, below: str = "") -> str:
    return in_folder(SharedFolder(top), words, below)


@pytest.mark.usefixtures("engine")
def test_nothing_hidden_closed_or_linked_is_found(files, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("the boiler of somebody else")
    (files / "link.txt").symlink_to(outside / "a.txt")
    (files / "linked").symlink_to(outside)
    for closed in (".git", "Library", "node_modules", "deep/LIBRARY", "deep/.ssh"):
        (files / closed).mkdir(parents=True)
        (files / closed / "a.txt").write_text("a closed boiler")
    (files / ".hidden.txt").write_text("a hidden boiler")
    (files / "open.txt").write_text("the open boiler")
    said = find(files, "boiler")
    assert "the open boiler" in said
    assert not any(each in said for each in ("somebody", "closed", "hidden boiler"))
    assert "outside" not in find(files, "boiler", below="..")
    assert "somebody" not in find(files, "boiler", below="linked")


@pytest.mark.usefixtures("engine")
@pytest.mark.parametrize(
    ("raw", "word"),
    [
        ("Die Grüße der Müllerin".encode(), "MÜLLERIN"),
        ("Die Mu\u0308llerin".encode(), "Müllerin"),  # as a Mac names files, in two characters
        ("Die Müllerin".encode(), "Mu\u0308llerin"),
        ("Die Müllerin".encode("cp1252"), "müllerin"),
        ("Die Müllerin".encode("utf-16"), "müllerin"),
        (b"warm\n   water", "warm water"),
        (b"a (b) [c] $5.00 *", "(b) [c] $5.00 *"),
        (b"take --pre=cat with it", "--pre=cat"),
    ],
)
def test_a_word_is_found_however_it_is_written(files, raw, word):
    (files / "a.txt").write_bytes(raw)
    (files / "b.txt").write_text("another one, a5x00")
    said = find(files, word)
    assert "a.txt:" in said
    assert "b.txt:" not in said


@pytest.mark.usefixtures("engine")
def test_a_word_in_a_name_and_a_folder_to_look_in(files):
    (files / "Bu\u0308cher").mkdir()
    (files / "Bu\u0308cher" / "list.txt").write_text("roses")
    (files / "other.txt").write_text("roses")
    assert "In the names: 1" in find(files, "Bücher")
    only = find(files, "roses", below="Bu\u0308cher")
    assert "other.txt" not in only
    assert "list.txt:" in only


@pytest.mark.usefixtures("engine")
def test_every_file_is_looked_into_and_only_those_with_the_words_are_told(files, monkeypatch):
    for number in range(1_200):
        file = files / f"{number:04d}.txt"
        file.write_text("the key of the shed" if number in {3, 700} else "nothing")
        os.utime(file, (1_700_000_000 + number,) * 2)
    opened = list[str]()
    real = SharedFolder.read
    monkeypatch.setattr(SharedFolder, "read", lambda self, path, *more: opened.append(path) or real(self, path, *more))
    said = find(files, "KEY of")
    assert said.startswith("Looked into all 1,200 files. 2 with these words.")
    assert opened == ["0700.txt", "0003.txt"]
    assert said.index("0700.txt:") < said.index("0003.txt:")


@with_ripgrep
def test_an_answer_ends_at_its_limit_and_says_so(files, monkeypatch):
    for number in range(500):
        (files / f"{number:03d}.txt").write_text("roses " * 400)
    opened = list[str]()
    real = SharedFolder.read
    monkeypatch.setattr(SharedFolder, "read", lambda self, path, *more: opened.append(path) or real(self, path, *more))
    said = find(files, "roses")
    assert "500 with these words. Here are the newest" in said
    assert len(said) < 20_000
    assert len(opened) < 20


@with_ripgrep
def test_no_setting_and_no_ignore_file_changes_what_is_found(files, monkeypatch, tmp_path):
    (files / ".ignore").write_text("a.txt")
    (files / ".gitignore").write_text("a.txt")
    (files / "a.txt").write_text("roses")
    settings = tmp_path / "rg.conf"
    settings.write_text("--invert-match\n--follow\n")
    monkeypatch.setenv("RIPGREP_CONFIG_PATH", str(settings))
    assert "a.txt:" in find(files, "roses")


@with_ripgrep
def test_what_ripgrep_names_and_hz_did_not_see_is_never_told(files, monkeypatch, tmp_path):
    (tmp_path / "secret.txt").write_text("roses, a secret")
    (files / "a.txt").write_text("roses")
    (files / "later.txt").write_text("roses")

    def names(*_):
        (files / "later.txt").unlink()  # somebody puts a link there while ripgrep looks
        (files / "later.txt").symlink_to(tmp_path / "secret.txt")
        return {"a.txt", "later.txt", "../secret.txt", str(tmp_path / "secret.txt")}

    monkeypatch.setattr(_folder_words, "with_words", names)
    said = find(files, "roses")
    assert "a.txt:" in said
    assert "secret" not in said


def test_a_file_that_is_only_in_icloud_is_never_fetched_by_a_search(files, monkeypatch):
    (files / "a.txt").write_text("roses")
    (files / "b.txt").write_text("roses")
    away = (files / "b.txt").stat().st_ino
    monkeypatch.setattr(_thing_folder, "_is_here", lambda info: info.st_ino != away)
    monkeypatch.setattr(_folder_words, "with_words", lambda *_: pytest.fail("it would fetch every file"))
    opened = list[str]()
    real = _thing_folder._content
    monkeypatch.setattr(_thing_folder, "_content", lambda name, here: opened.append(name) or real(name, here))
    said = find(files, "roses")
    assert "a.txt:" in said
    assert "1 are only in iCloud" in said
    assert opened == ["a.txt"]


@with_ripgrep
def test_hz_and_ripgrep_answer_the_same_word_for_word(files, monkeypatch):
    rnd = random.Random(7)  # noqa: S311 - made-up files, the same each time
    parts = [
        "roses",
        "Müller",
        "Mu\u0308ller",
        "STRASSE",
        "straße",
        "a+b",
        "(x)",
        "warm\nwater",
        "£5",
        "\t",
        "é",
        "kein",
    ]
    for number in range(400):
        text = " ".join(rnd.choices(parts, k=rnd.randrange(1, 9)))
        raw = text.encode(rnd.choice(["utf-8", "utf-8", "utf-8-sig", "utf-16"])) if number % 7 else b"x\0 roses"
        name = (
            f"{rnd.choice(['one', 'two/deep', 'Library', '.git'])}/{number}.{rnd.choice(['txt', 'md', 'csv', 'jpg'])}"
        )
        (files / name).parent.mkdir(parents=True, exist_ok=True)
        (files / name).write_bytes(raw)
        os.utime(files / name, (1_700_000_000 + number,) * 2)
    asked = [["roses"], ["MÜLLER"], ["müller", "kein"], ["warm water"], ["a+b"], ["(X)"], ["£5"], ["É"], ["nowhere"]]
    by_ripgrep = [find(files, *words) for words in asked]
    monkeypatch.setattr(_folder_words, "ripgrep", lambda: None)
    assert [find(files, *words) for words in asked] == by_ripgrep
    assert ". 0 with these words" not in by_ripgrep[0]


def test_a_search_that_takes_too_long_says_how_far_it_came(files, monkeypatch):
    for number in range(5):
        (files / f"{number}.txt").write_text("roses")
    monkeypatch.setattr(_folder_words, "ripgrep", lambda: None)
    monkeypatch.setattr(_folder_words, "_SECONDS", -1.0)
    assert find(files, "roses").startswith("Looked into 1 of 5 files.")


@with_ripgrep
def test_when_ripgrep_fails_hz_looks_itself(files, monkeypatch, tmp_path):
    (files / "a.txt").write_text("roses")
    monkeypatch.setattr(_folder_words, "ripgrep", lambda: tmp_path / "gone")
    assert "a.txt:" in find(files, "roses")


@pytest.mark.usefixtures("engine")
def test_when_nothing_has_the_words_it_says_to_try_the_other_language(files):
    (files / "quinces.txt").write_text("Quinces keep until March.")
    assert "look again now with the same words in English" in find(files, "Quitten")
    assert "look again now with the same words in English" not in find(files, "March")
    assert "look again now with the same words in English" not in find(files, "quinces.txt")
