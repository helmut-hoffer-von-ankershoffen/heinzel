"""An index of the notes: their words and their links, made from the files and never the other way round (ADR 0218).

Before each look it compares the folder with what it knows, by size and time of each file, and reads what is different:
so it finds what a person wrote with an editor, and what came from another workspace. It holds nothing that is not in a
file, and whoever deletes it only makes the next look take longer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._okf_links",
    "heinzel.modules.heinzel._okf_lists",
]

import contextlib
import fcntl
import json
import math
import os
import sqlite3
from collections.abc import Callable, Generator, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from hashlib import sha256
from pathlib import Path
from typing import Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_folder import ENDING, NoteFolder, Seen, is_a_list
from heinzel.modules.heinzel._note_head import by_hand, said_beside, standing_in, taken_off
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_standing import STANDS, Standing
from heinzel.modules.heinzel._note_text import (
    around,
    flat,
    key_of,
    links_in,
    months_in,
    plain,
    root_of,
    stem,
    words_of,
)
from heinzel.modules.heinzel._okf_links import leads
from heinzel.modules.heinzel._okf_lists import is_theirs
from heinzel.services.core._private_control import private_write

_VERSION: Final = 7
"""Another number makes every index anew."""
PERSON: Final = "person"
"""What the profile of the person is about (`_person_profile`); its head says it with the same word."""
_WAIT: Final = 20.0
"""So many seconds a look waits for somebody else who has the index."""
_SCHEMA: Final = """
CREATE TABLE notes(
  id INTEGER PRIMARY KEY, path TEXT NOT NULL UNIQUE, changed INTEGER NOT NULL, size INTEGER NOT NULL,
  note TEXT NOT NULL, workspace TEXT NOT NULL, folder TEXT NOT NULL, title TEXT NOT NULL,
  key TEXT NOT NULL, at REAL NOT NULL, by TEXT NOT NULL, mark TEXT NOT NULL, tags TEXT NOT NULL,
  begins TEXT NOT NULL, unread INTEGER NOT NULL, length INTEGER NOT NULL, kind TEXT NOT NULL,
  about TEXT NOT NULL, standing TEXT NOT NULL);
CREATE INDEX by_note ON notes(note);
CREATE INDEX by_about ON notes(about);
CREATE TABLE names(key TEXT NOT NULL, id INTEGER NOT NULL, other INTEGER NOT NULL);
CREATE INDEX by_key ON names(key);
CREATE INDEX names_of ON names(id);
CREATE TABLE tags(tag TEXT NOT NULL, id INTEGER NOT NULL);
CREATE INDEX by_tag ON tags(tag);
CREATE INDEX tags_of ON tags(id);
CREATE TABLE links(id INTEGER NOT NULL, place INTEGER NOT NULL, key TEXT NOT NULL, folder TEXT NOT NULL,
  title TEXT NOT NULL, around TEXT NOT NULL);
CREATE INDEX links_of ON links(id);
CREATE INDEX links_to ON links(key);
CREATE VIRTUAL TABLE words USING fts5(title, tags, text, tokenize = 'unicode61', prefix = '4 5 6');
"""
_UNREAD, _THEIR_LIST, _NOTE_AS_LIST, _LIST = 1, 2, 3, 4
"""What `unread` says of a file that is no note: it can't be read, or it is called as a list: by hand, by an hz from
before these names were kept, or as the list of hz it is."""
_ALPHABET: Final = "0123456789abcdefghijklmnopqrstuvwxyz"
_TITLE: Final = 3.0
_TAG: Final = 2.0
"""So much more a word counts that stands in a title or is a tag."""
_BEGINS: Final = 160
_INSIDE: Final = 5
"""From so many letters on a word that no note has is looked for inside others: “allergie” in “Nussallergie”."""
_LONG_NOTE: Final = 3_000
"""A longer note has more words, so each of them says less about it."""


@dataclass(frozen=True, slots=True)
class Indexed:
    """A note as the index knows it."""

    id: int
    path: str
    note: str
    workspace: str
    title: str
    at: datetime
    by: NoteBy
    mark: NoteMark
    tags: list[str]
    begins: str
    kind: str
    about: str = ""
    """The Heinzel whose page it is; `person` for the profile of the person."""
    standing: Standing = STANDS
    """How far it holds."""

    @property
    def folder(self) -> str:
        """The folder its file is in."""
        return self.path.rpartition("/")[0]


@dataclass(slots=True)
class Hit:
    """A note that fits a search."""

    note: Indexed
    score: float = 0.0
    words: set[str] = field(default_factory=set[str])
    """The words of the question it has."""
    in_title: bool = False
    steps: int | None = None
    """How many links away it is from the note the search began at."""


@dataclass(slots=True)
class _Fits:
    """How well one note fits the words of a search."""

    score: float = 0.0
    words: set[str] = field(default_factory=set[str])
    in_title: bool = False


@dataclass(frozen=True, slots=True)
class Leads:
    """A link as one end of it sees it."""

    title: str
    note: Indexed | None
    around: str


class FolderGoneError(HeinzelError):
    """The folder with the notes can't be read now: it was moved, or its disk is not there."""

    def __init__(self, folder: Path) -> None:
        super().__init__(
            f"The folder of the notes can't be read now: {folder}. Nothing was changed; bring it back, or make an "
            "empty one there to begin anew"
        )


def made_up_id(path: str) -> str:
    """The id of a note hz has never written: the same as long as its file is called the same."""
    number = int.from_bytes(sha256(key_of(path).encode(errors="replace")).digest()[:8])
    return "n-" + "".join(_ALPHABET[(number // 36**place) % 36] for place in range(10))


class NoteIndex:
    """What the notes say, for whoever looks for something."""

    def __init__(self, folder: NoteFolder, file: Path, trusted: Callable[[str], bool] = lambda _: False) -> None:
        """`file`: where the index is kept, in a folder only its owner can open.

        `trusted`: whether the notes copied from a workspace count as written by this person's own Heinzels, so that
        only their own mark holds. It is asked at each look, for the answer changes while the files stay the same.
        """
        self._folder, self._file, self._trusted = folder, file, trusted
        self.moved = False
        """Whether a file of this workspace was different at a look, so that the lists beside the notes are old."""

    @contextlib.contextmanager
    def looking(self) -> Generator["Look"]:
        """The index as the files are now; it holds until the context ends.

        Yields:
            What can be asked.

        Raises:
            HeinzelError: If it can neither be read nor made anew.
        """
        db = self._fresh()
        try:
            yield Look(db, self._folder.own, self._trusted)
        except sqlite3.DatabaseError:
            msg = "The index of the notes can't be read; try again"
            raise HeinzelError(msg) from None
        finally:
            db.close()

    @property
    def is_there(self) -> bool:
        """Whether there is an index; without one no words of a note are in it."""
        return self._file.exists()

    def wipe(self) -> None:
        """Take out what files that are gone said, also from what the index has not written into its file yet.

        Raises:
            HeinzelError: If the index can't be read or made anew.
        """
        # Two lists written in one tick may have the same size. No cached preview may keep an erased name.
        db = self._fresh(refresh_lists=True)
        try:
            busy = bool(db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0])  # it says so and raises nothing
        except sqlite3.DatabaseError:
            busy = True
        finally:
            db.close()
        if busy:
            msg = "The index of the notes is in use; try again"
            raise HeinzelError(msg)

    def _fresh(self, *, refresh_lists: bool = False) -> sqlite3.Connection:
        """The index as the files are now; a damaged one is made anew, for it holds nothing that is not in a file.

        Raises:
            FolderGoneError: If the folder can't be read.
            HeinzelError: If somebody else has the index for too long, or it can't be made.
        """
        damaged: int | None = None
        for _ in range(2):
            db: sqlite3.Connection | None = None
            try:
                self._file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with self._one_at_a_time():
                    if damaged is not None and self._which() == damaged:  # else somebody made it anew meanwhile
                        for ending in ("", "-wal", "-shm"):
                            self._file.with_name(self._file.name + ending).unlink(missing_ok=True)
                    db = sqlite3.connect(self._file, timeout=_WAIT, isolation_level=None)
                    damaged = self._which()
                    _set_up(db)
                self._catch_up(db, refresh_lists=refresh_lists)
            except FolderGoneError:
                if db is not None:
                    db.close()
                raise
            except (sqlite3.DatabaseError, OSError) as exc:
                if db is not None:
                    db.close()
                if _in_use(exc):
                    msg = "The index of the notes is in use; try again"
                    raise HeinzelError(msg) from None
            else:
                return db
        msg = "The index of the notes can't be made; check the free space on this computer"
        raise HeinzelError(msg)

    def _which(self) -> int | None:
        """The number of the file that is there now; another one has another number."""
        with contextlib.suppress(FileNotFoundError):
            return self._file.stat().st_ino
        return None

    @contextlib.contextmanager
    def _one_at_a_time(self) -> Generator[None]:
        """Open the index, set it up, make it anew or begin its folder while nobody else does, in any process.

        SQLite does not wait where two set a new one up, and to delete it under another one can end that whole process.

        Yields:
            Nothing, while nobody else opens it. It takes a moment: the notes are read into it afterwards.
        """
        descriptor = os.open(self._file.with_name("index.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            os.close(descriptor)

    def _catch_up(self, db: sqlite3.Connection, *, refresh_lists: bool) -> None:
        """Read what is different in the folder since the last look.

        Raises:
            FolderGoneError: If the folder is not there or can't be read, which never means that all notes are gone.
        """
        with self._one_at_a_time():
            self._know_the_folder()
        try:
            there = {each.path: each for each in self._folder.every()}
        except OSError:
            raise FolderGoneError(self._folder.root) from None
        asked = "SELECT path, changed, size FROM notes"
        known = {row["path"]: (row["changed"], row["size"]) for row in db.execute(asked)}
        gone = known.keys() - there.keys()
        news = [
            each
            for path, each in there.items()
            if known.get(path) != (each.changed, each.size) or (refresh_lists and is_a_list(path))
        ]
        if not gone and not news:
            return
        with _writing(db):
            for path in [*gone, *(each.path for each in news)]:
                _forget(db, path)
            for each in news:
                self._add(db, each)
            _one_id_each(db, self._folder.own)
        own = f"{self._folder.own}/"
        self.moved |= any(
            path.startswith(own) and not is_a_list(path) for path in (*gone, *(each.path for each in news))
        )

    def _know_the_folder(self) -> None:
        """Remember which folder this is, and go on in it when the workspace got another name.

        Raises:
            FolderGoneError: If it was there and is not now.
        """
        began, here = self._file.with_name("folder"), f"{self._folder.root}\n{self._folder.own}"
        said = began.read_text(encoding="utf-8") if began.exists() else ""
        root, _, own = said.partition("\n")
        same = root == str(self._folder.root)
        if same and not own and not self._folder.is_there():
            own = self._began_as()
        if same and own and own != self._folder.own:
            self._folder.take_over(own)
        if not self._folder.is_there():
            if same:
                raise FolderGoneError(self._folder.root)
            self._folder.begin()
        if said != here:
            private_write(began, here)

    def _began_as(self) -> str:
        """The folder an early hz began here, which kept no name: only notes written here have versions.

        Every note in it must have them, for the folder of another workspace can hold a copy of one from here. Empty
        when there is none, or more than one could be it.
        """
        versions, found = self._file.with_name("versions"), dict[str, bool]()
        try:
            files = [each.path for each in self._folder.files()]
        except OSError:
            return ""  # a folder that was read in part could look like one that is all from here
        for path in files:
            name = self._folder.workspace_of(path)
            if name == self._folder.own or found.get(name) is False:
                continue
            try:
                note = taken_off(self._folder.read(path))[0].note
            except HeinzelError:
                found[name] = False
                continue
            if note:
                found[name] = "/" not in note and (versions / note).is_dir()
        ours = [name for name, whole in found.items() if whole]
        return ours[0] if len(ours) == 1 else ""

    def _add(self, db: sqlite3.Connection, seen: Seen) -> None:
        folder, _, name = seen.path.rpartition("/")
        title = name[: -len(ENDING)]
        try:
            head, text = taken_off(self._folder.read(seen.path))
            unread = head.broken
        except HeinzelError:
            head, text = taken_off("")
            unread = True
        written = by_hand(head, text)
        workspace = self._folder.workspace_of(seen.path)
        own = workspace == self._folder.own
        at = datetime.fromtimestamp(seen.changed / 1e9, UTC) if written or head.at is None else head.at
        by = NoteBy() if written else head.by
        listed = is_a_list(seen.path)
        no_note = _UNREAD if unread else 0
        if listed:
            no_note = _NOTE_AS_LIST if head.note else _THEIR_LIST if is_theirs(text) or unread else _LIST
        row = db.execute(
            "INSERT INTO notes(path, changed, size, note, workspace, folder, title, key, at, by, mark, tags, begins, "
            "unread, length, kind, about, standing) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                seen.path,
                seen.changed,
                seen.size,
                made_up_id(seen.path) if listed or not head.note else head.note,
                workspace,
                folder,
                title,
                key_of(title),
                at.timestamp(),
                by.model_dump_json(),
                (
                    head.mark.with_(NoteMark(strangers=True)) if unread and (listed or not own) else head.mark
                ).model_dump_json(),
                json.dumps(head.tags, ensure_ascii=False),
                plain(text[: 8 * _BEGINS])[:_BEGINS],
                no_note,
                len(text),
                head.kind,
                str(head.facts.get("profile") or (PERSON if head.facts.get(PERSON) is True else "")),
                standing_in(head, by_hand=written).model_dump_json(exclude_defaults=True),
            ),
        ).lastrowid
        if listed:
            return
        db.executemany("INSERT INTO tags VALUES(?, ?)", [(tag, row) for tag in head.tags])
        names = [(key_of(title), row, 0), *((key_of(name), row, 1) for name in head.aliases)]
        db.executemany("INSERT INTO names VALUES(?, ?, ?)", names)
        db.executemany(
            "INSERT INTO links VALUES(?, ?, ?, ?, ?, ?)",
            [
                (row, place, key_of(link.title), link.folder, link.title, around(text, link))
                for place, link in enumerate(links_in(text, folder))
            ],
        )
        beside = " ".join(said_beside(head).values())
        db.execute(
            "INSERT INTO words(rowid, title, tags, text) VALUES(?, ?, ?, ?)",
            (
                row,
                flat(" ".join([title, *head.aliases])),
                flat(" ".join(head.tags)),
                flat(f"{text}\n{beside}\n{months_in(text)} {months_in(beside)}"),
            ),
        )


def _in_use(exc: Exception) -> bool:
    """Whether somebody else has the index, which says nothing against it."""
    return getattr(exc, "sqlite_errorcode", sqlite3.SQLITE_OK) & 0xFF in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}


def _set_up(db: sqlite3.Connection) -> None:
    """Set the index up, and make its tables if it has none or older ones."""
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("PRAGMA synchronous = OFF")  # it can be made anew at any time
    db.execute("PRAGMA secure_delete = ON")  # what a person deletes is gone from here as well
    if db.execute("PRAGMA user_version").fetchone()[0] != _VERSION:
        with _writing(db):
            if db.execute("PRAGMA user_version").fetchone()[0] != _VERSION:
                for name in ("words", "notes", "names", "tags", "links"):
                    db.execute(f"DROP TABLE IF EXISTS {name}")
                for statement in filter(str.strip, _SCHEMA.split(";")):
                    db.execute(statement)
                db.execute("INSERT INTO words(words, rank) VALUES('secure-delete', 1)")
                db.execute(f"PRAGMA user_version = {_VERSION}")


@contextlib.contextmanager
def _writing(db: sqlite3.Connection) -> Generator[None]:
    """Change the index as a whole or not at all; another process waits.

    Yields:
        Nothing; the change counts when the context ends well.
    """
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def _forget(db: sqlite3.Connection, path: str) -> None:
    row = db.execute("SELECT id FROM notes WHERE path = ?", (path,)).fetchone()
    if row is not None:
        for statement in (
            "DELETE FROM words WHERE rowid = ?",
            "DELETE FROM links WHERE id = ?",
            "DELETE FROM names WHERE id = ?",
            "DELETE FROM tags WHERE id = ?",
            "DELETE FROM notes WHERE id = ?",
        ):
            db.execute(statement, (row["id"],))


def _one_id_each(db: sqlite3.Connection, own: str) -> None:
    """Give a copied file an id of its own; the one written here keeps the id, else the one with the shorter name."""
    twice = db.execute(
        "SELECT id, path, note FROM notes WHERE note IN (SELECT note FROM notes GROUP BY note HAVING count(*) > 1) "
        "ORDER BY note, workspace = ? DESC, length(path), path",
        (own,),
    ).fetchall()
    seen = set[str]()
    for row in twice:
        if row["note"] in seen:
            db.execute("UPDATE notes SET note = ? WHERE id = ?", (made_up_id(row["path"]), row["id"]))
        seen.add(row["note"])


class Look:
    """One look into the index."""

    def __init__(self, db: sqlite3.Connection, own: str, trusted: Callable[[str], bool]) -> None:
        self._db, self._own, self._trusted = db, own, trusted
        self._trust = {own: True}

    def trusts(self, workspace: str) -> bool:
        """Whether what is written in this workspace counts as written by the person's own Heinzels."""
        if workspace not in self._trust:
            self._trust[workspace] = self._trusted(workspace)
        return self._trust[workspace]

    def _row(self, row: sqlite3.Row) -> Indexed:
        """A note as it counts here: a copy from a workspace that is not trusted is a stranger's, whatever it says."""
        held = dict(row)
        mark = NoteMark.model_validate_json(held["mark"])
        return Indexed(
            id=held["id"],
            path=held["path"],
            note=held["note"],
            workspace=held["workspace"],
            title=held["title"],
            at=datetime.fromtimestamp(held["at"], UTC),
            by=NoteBy.model_validate_json(held["by"]),
            mark=mark if self.trusts(held["workspace"]) else mark.with_(NoteMark(strangers=True)),
            tags=cast("list[str]", json.loads(held["tags"])),
            begins=held["begins"],
            kind=held["kind"],
            about=held["about"],
            standing=Standing.model_validate_json(held["standing"]),
        )

    # One note ---------------------------------------------------------------------------------------------------------

    def all(self) -> list[Indexed]:
        """Every note that can be read, the newest first."""
        return list(map(self._row, self._db.execute("SELECT * FROM notes WHERE NOT unread ORDER BY at DESC, path")))

    def newest(self, most: int) -> tuple[list[Indexed], int]:
        """The newest notes and pages of this workspace, `most` at most, and how many it has.

        The profile of the person is none of them: a command may read the lists made from this, and never that.
        """
        held, whose = "FROM notes WHERE workspace = ? AND about != ? AND NOT unread", (self._own, PERSON)
        rows = self._db.execute(f"SELECT * {held} ORDER BY at DESC, path LIMIT ?", (*whose, most))
        return list(map(self._row, rows)), self._db.execute(f"SELECT count(*) {held}", whose).fetchone()[0]

    def at_path(self, path: str) -> Indexed | None:
        """The note in this file, which counts from the folder of all notes on."""
        row = self._db.execute("SELECT * FROM notes WHERE path = ? AND NOT unread", (path,)).fetchone()
        return self._row(row) if row is not None else None

    def instead(self, note: Indexed) -> Indexed | None:
        """The note that takes the place of a retired one, however often that was done; None if none does."""
        seen, now = {note.id}, note
        while now.standing.status == "deprecated" and now.standing.superseded_by:
            way = leads(now.standing.superseded_by, now.folder)
            there = self.at_path(way.path) if way.kind == "inside" else None
            if there is None or there.id in seen:
                break
            seen.add(there.id)
            now = there
        return now if now is not note else None

    def unread(self) -> list[str]:
        """The files that can't be read as a note."""
        return [row["path"] for row in self._db.execute("SELECT path FROM notes WHERE unread = 1 ORDER BY path")]

    def called_as_lists(self, *, by_hand: bool = False) -> list[str]:
        """The notes of this workspace called as a list; `by_hand`: those somebody else than hz wrote."""
        asked = "SELECT path FROM notes WHERE unread = ? AND workspace = ? ORDER BY path"
        rows = self._db.execute(asked, (_THEIR_LIST if by_hand else _NOTE_AS_LIST, self._own))
        return [row["path"] for row in rows]

    def closed(self) -> list[str]:
        """The files that hold a mark of their own or the profile of the person, or can't be read as a note."""
        asked = "SELECT path FROM notes WHERE unread = 1 OR mark != ? OR about = ? ORDER BY path"
        return [row["path"] for row in self._db.execute(asked, (NoteMark().model_dump_json(), PERSON))]

    @cached_property
    def written(self) -> int:
        """How many notes there are without the pages of Heinzels: the same ones as a search without words lists."""
        asked = "SELECT count(*) FROM notes WHERE NOT unread AND about = ''"
        return cast("int", self._db.execute(asked).fetchone()[0])

    def page_of(self, session: str) -> Indexed | None:
        """The page of a Heinzel that lives here."""
        asked = "SELECT * FROM notes WHERE about = ? AND workspace = ? AND NOT unread ORDER BY path"
        row = self._db.execute(asked, (session, self._own)).fetchone()
        return self._row(row) if row is not None else None

    def pages(self) -> list[Indexed]:
        """The pages of all Heinzels, also of those in other workspaces."""
        asked = "SELECT * FROM notes WHERE about NOT IN ('', ?) AND NOT unread ORDER BY workspace = ? DESC, path"
        return list(map(self._row, self._db.execute(asked, (PERSON, self._own))))

    def persons(self) -> list[Indexed]:
        """The files that say they are the profile of the person: the one written here, and copies of others."""
        asked = "SELECT * FROM notes WHERE about = ? AND NOT unread ORDER BY workspace = ? DESC, path"
        return list(map(self._row, self._db.execute(asked, (PERSON, self._own))))

    @cached_property
    def kept(self) -> int:
        """How many files there are, the pages of Heinzels too: what the app lists; a turn is told `written`."""
        return cast("int", self._db.execute("SELECT count(*) FROM notes WHERE NOT unread").fetchone()[0])

    def tags(self) -> dict[str, list[Indexed]]:
        """Every tag with the notes that have it, the most used first."""
        notes = {note.id: note for note in self.all()}
        found = dict[str, list[Indexed]]()
        for row in self._db.execute("SELECT tag, id FROM tags ORDER BY tag"):
            if row["id"] in notes:
                found.setdefault(row["tag"], []).append(notes[row["id"]])
        return dict(sorted(found.items(), key=lambda each: (-len(each[1]), each[0])))

    def tag_counts(self) -> dict[str, int]:
        """Every tag with how many notes have it, in the order of `tags`; no note is made up for that."""
        asked = (
            "SELECT tags.tag, count(*) AS many FROM tags JOIN notes ON notes.id = tags.id "
            "WHERE NOT notes.unread GROUP BY tags.tag ORDER BY many DESC, tags.tag"
        )
        return {row[0]: row[1] for row in self._db.execute(asked)}

    def workspaces(self) -> list[tuple[str, int]]:
        """The workspaces there are notes of, each with how many."""
        asked = "SELECT workspace, count(*) FROM notes WHERE NOT unread GROUP BY workspace ORDER BY workspace"
        return [(row[0], row[1]) for row in self._db.execute(asked)]

    def by_id(self, note: str) -> Indexed | None:
        """The note with this id."""
        row = self._db.execute("SELECT * FROM notes WHERE note = ? AND NOT unread", (note,)).fetchone()
        return self._row(row) if row is not None else None

    def titled(self, title: str, *, folder: str = "") -> Indexed | None:
        """The note with this title, best one in `folder`, then in its workspace; an old title leads to it, too."""
        folder = folder or self._own
        found = self._db.execute(
            "SELECT notes.* FROM names JOIN notes ON notes.id = names.id WHERE names.key = ? AND NOT notes.unread "
            "ORDER BY names.other, notes.folder = ? DESC, notes.workspace = ? DESC, notes.workspace = ? DESC, "
            "length(notes.path), notes.path",
            (key_of(title), folder, folder.partition("/")[0], self._own),
        ).fetchone()
        return self._row(found) if found is not None else None

    def alike(self, title: str) -> list[Indexed]:
        """The notes whose titles have every word that says something in this one, or the other way round."""
        words = words_of(title)
        found = dict[int, Indexed]()
        for word in words:
            rows = self._db.execute(
                "SELECT notes.* FROM words JOIN notes ON notes.id = words.rowid WHERE words MATCH ? AND NOT unread "
                "LIMIT 50",
                (f"title : {_asked(word)}",),
            )
            found |= {row["id"]: self._row(row) for row in rows}
        stems = set(map(root_of, words))

        def near(note: Indexed) -> bool:
            theirs = set(map(root_of, words_of(note.title)))
            return bool(theirs) and (theirs <= stems or stems <= theirs)

        return [note for note in found.values() if near(note)]

    # Links ------------------------------------------------------------------------------------------------------------

    def links_to(self, note: Indexed) -> list[Leads]:
        """The notes it links to, each once, in the order of its text."""
        rows = self._db.execute("SELECT * FROM links WHERE id = ? ORDER BY place", (note.id,)).fetchall()
        first = {row["key"]: row for row in reversed(rows)}
        found = [
            Leads(row["title"], self.titled(row["title"], folder=row["folder"] or note.folder), row["around"])
            for row in dict(reversed(first.items())).values()
        ]
        return [each for each in found if each.note is None or each.note.id != note.id]

    def linked_from(self, note: Indexed) -> list[Leads]:
        """The notes that link to it, the newest first."""
        rows = self._db.execute(
            "SELECT notes.*, links.title AS said, links.folder AS leads, links.around AS around FROM links "
            "JOIN notes ON notes.id = links.id WHERE links.key IN (SELECT key FROM names WHERE id = ?) "
            "AND links.id != ? AND NOT notes.unread ORDER BY notes.at DESC, notes.path, links.place",
            (note.id, note.id),
        ).fetchall()
        found = dict[int, Leads]()
        for row in rows:
            if row["id"] not in found:
                leads = self.titled(row["said"], folder=row["leads"] or row["folder"])
                if leads is not None and leads.id == note.id:
                    found[row["id"]] = Leads(row["title"], self._row(row), row["around"])
        return list(found.values())

    def around(self, note: Indexed, steps: int) -> dict[int, tuple[Indexed, int]]:
        """The notes so many links away, either way, each with how many; the note itself is not one of them."""
        found, edge = {note.id: (note, 0)}, [note]
        for step in range(1, steps + 1):
            new = list[Indexed]()
            for each in edge:
                for other in [*self.links_to(each), *self.linked_from(each)]:
                    if other.note is not None and other.note.id not in found:
                        found[other.note.id] = (other.note, step)
                        new.append(other.note)
            edge = new
        del found[note.id]
        return found

    def edges(self) -> list[tuple[Indexed, Indexed | None, str]]:
        """Every link as the note it stands in, the one it leads to, and its title; each pair once."""
        notes = {note.id: note for note in self.all()}
        names = dict[str, list[tuple[int, Indexed]]]()
        for row in self._db.execute("SELECT key, id, other FROM names"):
            if row["id"] in notes:
                names.setdefault(row["key"], []).append((row["other"], notes[row["id"]]))
        seen, found = set[tuple[int, int | str]](), list[tuple[Indexed, Indexed | None, str]]()
        for row in self._db.execute("SELECT id, key, folder, title FROM links ORDER BY id, place"):
            if (start := notes.get(row["id"])) is None:
                continue
            home = row["folder"] or start.folder
            end = min(
                names.get(row["key"], []),
                key=lambda each: (
                    each[0],
                    each[1].folder != home,
                    each[1].workspace != home.partition("/")[0],
                    each[1].workspace != self._own,
                    len(each[1].path),
                    each[1].path,
                ),
                default=(0, None),
            )[1]
            pair = (start.id, end.id if end is not None else row["key"])
            if pair not in seen and end is not start:
                seen.add(pair)
                found.append((start, end, row["title"]))
        return found

    def how_many_links(self, notes: Iterable[Indexed]) -> dict[int, int]:
        """How many other notes each of these links to or is linked from."""
        return {
            note.id: len(
                {each.note.id if each.note else each.title for each in [*self.links_to(note), *self.linked_from(note)]}
            )
            for note in notes
        }

    # Words ------------------------------------------------------------------------------------------------------------

    def search(  # noqa: PLR0913 - each is one way to ask for less
        self,
        words: Sequence[str] = (),
        *,
        tag: str = "",
        workspace: str = "",
        kind: str = "",
        turn: str = "",
        near: tuple[Indexed, int] | None = None,
        pages: bool = True,
        person: bool = True,
        begin: int = 0,
        limit: int = 50,
    ) -> tuple[int, list[Hit]]:
        """How many notes fit, and those from `begin` on, the best first.

        Without `words` it is the nearest first, then the newest. `pages`: also those about Heinzels, and
        `person`: the profile of the person as well.
        """
        steps = self.around(*near) if near is not None else None
        scored = self._scored(words) if words else None
        asked = (
            "SELECT id, at, length, path FROM notes WHERE NOT unread AND (?1 = '' OR workspace = ?1) "
            "AND (?2 = '' OR kind = ?2) AND (?3 = '' OR id IN (SELECT id FROM tags WHERE tag = ?3)) "
            "AND (?4 = '' OR json_extract(by, '$.turn') = ?4) AND (?5 OR about = '') AND (?6 OR about != ?7)"
        )
        found = list[tuple[float, int, float, str, int]]()
        for id_, at, length, path in self._db.execute(asked, (workspace, kind, tag, turn, pages, person, PERSON)):
            if (scored is None or id_ in scored) and (steps is None or id_ in steps):
                score = scored[id_].score / (1 + math.log10(1 + length / _LONG_NOTE)) if scored is not None else 0.0
                found.append((-score, steps[id_][1] if steps is not None else 0, -at, path, id_))
        found.sort()
        hits = list[Hit]()
        for score, far, _, _, id_ in found[begin : begin + limit]:
            row = self._db.execute("SELECT * FROM notes WHERE id = ?", (id_,)).fetchone()
            fits = scored[id_] if scored is not None else _Fits()
            hits.append(Hit(self._row(row), -score, fits.words, fits.in_title, far or None))
        return len(found), hits

    def _scored(self, words: Sequence[str]) -> dict[int, "_Fits"]:
        kept, found = max(self.kept, 1), dict[int, _Fits]()
        for word in words:
            text = self._matches(_asked(word)) or self._inside(word)
            weight = math.log(1 + kept / max(len(text), 1))
            title, tag = self._matches(f"title : {_asked(word)}"), self._matches(f"tags : {_asked(word)}")
            for id_ in text:
                fits = found.setdefault(id_, _Fits())
                fits.score += weight * (_TITLE if id_ in title else _TAG if id_ in tag else 1.0)
                fits.words.add(word)
                fits.in_title |= id_ in title
        return found

    def _matches(self, asked: str) -> set[int]:
        return {row[0] for row in self._db.execute("SELECT rowid FROM words WHERE words MATCH ?", (asked,))}

    def _inside(self, word: str) -> set[int]:
        """The notes that have a word only inside another one."""
        if len(part := stem(word)) < _INSIDE:
            return set()
        rows = self._db.execute("SELECT rowid FROM words WHERE title LIKE ?1 OR text LIKE ?1", (f"%{part}%",))
        return {row[0] for row in rows}


def _asked(word: str) -> str:
    """A word as the index is asked for it: a long one by its beginning, a short one also with an “s”."""
    begin, whole = stem(word), flat(word)
    if len(whole) >= _INSIDE:
        return f'"{begin}"*'
    return f'("{whole}" OR "{begin}" OR "{begin}s")'
