"""The skills of one person: make one, change, take back, retire, bring one in, and who used which (ADR 0237).

The folder counts: what a person changes there with an editor is the skill from then on, and hz keeps it as a version
of theirs. A folder hz did not make waits for the person's yes, and so does one that came from the web: a stranger's
text must not become a skill by lying in the right place. Who wrote what, every version, every use and for whom a
skill is off is kept beside it, in hz's own folder.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._skill_text",
]

import contextlib
import fcntl
import json
import os
import secrets
import shutil
import sqlite3
import time
from collections.abc import Generator, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._shared_space import SKILLS, shared_folder
from heinzel.modules.heinzel._skill_folder import Contents, SkillFolder
from heinzel.modules.heinzel._skill_models import (
    MAX_WHY,
    SkillState,
    SkillUse,
    Went,
)
from heinzel.modules.heinzel._skill_records import (
    NO_REASON,
    ChangedMeanwhileError,
    Kept,
    Known,
    Opened,
    Reason,
    ThereAlreadyError,
    about_of,
    checked,
    known_of,
    opened_of,
    print_of,
    written,
)
from heinzel.modules.heinzel._skill_text import (
    as_file,
    name_for,
    taken_apart,
    with_needs,
)
from heinzel.services.core._private_control import private_directory, private_write
from heinzel.spec._skill_declarations import (
    SKILL_FILE,
)

if TYPE_CHECKING:
    from heinzel import Kernel

IN_TRASH: Final = timedelta(days=30)
"""So long a retired skill can come back."""
MAX_VERSIONS: Final = 100
_USES_KEPT: Final = 500
_WAIT: Final = 15.0
_LAID: Final = "as-they-count"
_SINCE: Final = "“{name}” has changed since, so nothing was taken back; look at it again"
_TABLES: Final = """
CREATE TABLE IF NOT EXISTS skills (id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL,
  version INTEGER NOT NULL, print TEXT NOT NULL, seen TEXT NOT NULL, about TEXT NOT NULL, writer TEXT NOT NULL,
  at TEXT NOT NULL, source TEXT NOT NULL, gone TEXT, was TEXT NOT NULL DEFAULT 'on');
CREATE TABLE IF NOT EXISTS off (skill TEXT NOT NULL, heinzel TEXT NOT NULL, PRIMARY KEY (skill, heinzel));
CREATE TABLE IF NOT EXISTS uses (number INTEGER PRIMARY KEY AUTOINCREMENT, skill TEXT NOT NULL, heinzel TEXT NOT NULL,
  name TEXT NOT NULL, at TEXT NOT NULL, version INTEGER NOT NULL, turn TEXT NOT NULL, job TEXT NOT NULL,
  run TEXT NOT NULL, went TEXT NOT NULL, why TEXT NOT NULL, UNIQUE (skill, turn));
CREATE TABLE IF NOT EXISTS once_called (name TEXT PRIMARY KEY, skill TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS uses_of ON uses (skill, number);
"""


class SkillShelf:
    """All skills of whoever is signed in."""

    def __init__(self, kernel: "Kernel") -> None:
        """Look up where they are; somebody else who signs in to this hz has a folder of their own."""
        current, settings = kernel.resolve(CurrentUser), kernel.settings
        person = current.principal()
        self.own = current.directory.parent / "heinzel-sessions" / person.id / "skills"
        """What hz keeps beside the skills: who wrote and used them, and the versions."""
        root = shared_folder(settings) / SKILLS if person == current.owner() else self.own / "files"
        self.folder = SkillFolder(root)

    # Under one lock ---------------------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def _alone(self) -> Generator[sqlite3.Connection]:
        """Let one in at a time, in any process, with the list as the folder has it now.

        Yields:
            The list; what is written into it counts when the block ends well.

        Raises:
            HeinzelError: If somebody else is in there for too long, or the list can't be read.
        """
        private_directory(self.own)
        lock = os.open(self.own / "lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            until = time.monotonic() + _WAIT
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > until:
                        msg = "Somebody else is writing skills right now; try again"
                        raise HeinzelError(msg) from None
                    time.sleep(0.02)
            db = sqlite3.connect(self.own / "shelf.sqlite")
            try:
                db.row_factory = sqlite3.Row
                db.executescript(_TABLES)
                self._settle(db)
                db.commit()
                yield db
                db.commit()
            except sqlite3.Error as exc:
                msg = f"The list of the skills can't be used: {exc}"
                raise HeinzelError(msg) from None
            finally:
                db.close()
        finally:
            os.close(lock)

    def _settle(self, db: sqlite3.Connection) -> None:
        """Find what somebody did in the folder since the last look, and what has been in the trash for too long."""
        here, now = self.folder.names(), datetime.now(UTC)
        known = {row["name"]: row for row in db.execute("SELECT * FROM skills WHERE state != 'retired'")}
        new = [name for name in here if name not in known]
        for name, row in known.items():
            if name in here:
                self._look_again(db, row, now)
            elif self.folder.root.is_dir():  # a disk that is away takes no skill with it
                to = next((each for each in new if self._same(row, each)), None)
                if to is not None:
                    new.remove(to)
                    taken = self._was_another(db, to, row["id"]) is not None
                    renamed = (to, "waits" if taken else row["state"], row["id"])
                    db.execute("UPDATE skills SET name = ?, state = ?, seen = '' WHERE id = ?", renamed)
                    self._goes_along(db, name, to, row["id"])
                    self._look_again(db, self._row(db, row["id"]), now)
                else:
                    gone = (now.isoformat(), row["id"])
                    db.execute("UPDATE skills SET was = state, state = 'retired', gone = ? WHERE id = ?", gone)
        for name in new:
            with contextlib.suppress(HeinzelError, OSError):  # `problems` names it
                if not self._is_back(db, name):
                    self._found(db, name, now)
        for row in db.execute("SELECT id, gone FROM skills WHERE state = 'retired'").fetchall():
            if now - datetime.fromisoformat(row["gone"]) > IN_TRASH:
                self._forget(db, row["id"])

    def _is_back(self, db: sqlite3.Connection, name: str) -> bool:
        """Whether a folder that was gone is there again, letter for letter: then the skill is what it was before."""
        found = self.folder.read(name)
        wanted = (name, print_of(found.texts))
        gone = "SELECT * FROM skills WHERE state = 'retired' AND name = ? AND print = ? ORDER BY gone DESC"
        row = db.execute(gone, wanted).fetchone()
        if row is None or self.folder.in_trash(row["id"]):  # that one was thrown away here, so this is another folder
            return False
        state = "waits" if found.outside else row["was"]
        db.execute("UPDATE skills SET state = ?, gone = NULL, seen = '' WHERE id = ?", (state, row["id"]))
        self._look_again(db, self._row(db, row["id"]), datetime.now(UTC))
        return True

    def _same(self, row: sqlite3.Row, name: str) -> bool:
        """Whether this folder is that skill under another name: a person renamed it."""
        try:
            files = self.folder.read(name).texts
        except HeinzelError:
            return False
        held = dict(row)
        last = self._version(held["id"], held["version"])
        rest = {path: text for path, text in files.items() if path != SKILL_FILE}
        return (
            last is not None
            and rest == {p: t for p, t in last.files.items() if p != SKILL_FILE}
            and (taken_apart(files[SKILL_FILE]).body == taken_apart(last.files[SKILL_FILE]).body)
        )

    def _look_again(self, db: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> None:
        """Take up what a person wrote in the folder of a skill."""
        held = dict(row)
        try:
            seen = json.dumps(self.folder.print(held["name"]))
            if seen == held["seen"]:
                return
            found = self.folder.read(held["name"])
            text = taken_apart(found.texts[SKILL_FILE])
        except (HeinzelError, OSError):
            return  # it stays as it was until it can be read again; `problems` names it
        about = about_of(text, found, marked=json.loads(held["about"])["after_reading"])
        if print_of(found.texts) == held["print"]:
            db.execute("UPDATE skills SET seen = ?, about = ? WHERE id = ?", (seen, about, held["id"]))
            return
        number = held["version"] + 1
        before = self._version(held["id"], held["version"])
        kept = Kept(
            number=number,
            name=held["name"],
            files=found.texts,
            by=NoteBy(),
            at=now,
            what="by-hand",
            after_reading=before is None or before.after_reading,
        )
        self._keep(held["id"], kept)
        db.execute(
            "UPDATE skills SET seen = ?, about = ?, print = ?, version = ?, writer = ?, at = ?, state = ? WHERE id = ?",
            (
                *(seen, about, print_of(found.texts), number, NoteBy().model_dump_json(), now.isoformat()),
                "waits" if found.outside else held["state"],
                held["id"],
            ),
        )

    def _found(self, db: sqlite3.Connection, name: str, now: datetime) -> None:
        """Note a folder that hz did not make; it waits for a yes."""
        found = self.folder.read(name)
        text = taken_apart(found.texts[SKILL_FILE])
        if name_for(name) != name:
            return
        kept = Kept(number=1, name=name, files=found.texts, by=NoteBy(), at=now, what="brought-in")
        seen = json.dumps(self.folder.print(name))
        self._insert(db, kept, about_of(text, found), state="waits", source="your Skills folder", seen=seen)

    def _insert(  # noqa: PLR0913 - one row of the list
        self, db: sqlite3.Connection, kept: Kept, about: str, *, state: SkillState, source: str, seen: str = ""
    ) -> str:
        skill = f"s-{secrets.token_hex(6)}"
        self._keep(skill, kept)
        db.execute(
            "INSERT INTO skills VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'on')",
            (
                *(skill, kept.name, state, kept.number, print_of(kept.files), seen, about),
                *(kept.by.model_dump_json(), kept.at.isoformat(), source),
            ),
        )
        return skill

    @staticmethod
    def _row(db: sqlite3.Connection, skill: str) -> sqlite3.Row:
        """A line of the list.

        Raises:
            HeinzelError: If somebody deleted it meanwhile.
        """
        row = cast("sqlite3.Row | None", db.execute("SELECT * FROM skills WHERE id = ?", (skill,)).fetchone())
        if row is None:
            msg = "This skill is gone for good"
            raise HeinzelError(msg)
        return row

    # Versions ---------------------------------------------------------------------------------------------------------

    def _keep(self, skill: str, kept: Kept) -> None:
        place = self.own / "versions" / skill
        private_write(place / f"{kept.number:06d}.json", kept.model_dump_json())
        for path in sorted(place.glob("*.json"))[1:-MAX_VERSIONS]:
            path.unlink(missing_ok=True)

    def _version(self, skill: str, number: int) -> Kept | None:
        with contextlib.suppress(OSError, ValidationError):
            path = self.own / "versions" / skill / f"{number:06d}.json"
            return Kept.model_validate_json(path.read_bytes())
        return None

    def texts(self, known: Known) -> Mapping[str, str] | None:
        """The files of just this version, whatever its folder holds by now; None if hz can't read them any more."""
        return kept.files if (kept := self._version(known.id, known.version)) is not None else None

    def versions(self, known: Known) -> list[Kept]:
        """Every version of a skill, the newest first; a damaged one is left out."""
        found = [self._version(known.id, number) for number in range(known.version, 0, -1)]
        return [each for each in found if each is not None]

    def first_and_last(self, known: Known) -> tuple[Kept | None, Kept | None]:
        """The version it began with, and the one that counts; None for one that can't be read."""
        last = self._version(known.id, known.version)
        return last if known.version == 1 else self._version(known.id, 1), last

    # Reading ----------------------------------------------------------------------------------------------------------

    def all(self) -> list[Known]:
        """Every skill, those that wait and those in the trash too, by name."""
        if not self.own.is_dir() and not self.folder.names():
            return []  # nobody has any yet, so nothing is made for them
        with self._alone() as db:
            return [known_of(row) for row in db.execute("SELECT * FROM skills ORDER BY name, gone DESC")]

    def problems(self) -> list[str]:
        """The folders beside the skills that are none hz can read, and why."""
        taken, said = {each.name for each in self.all()}, list[str]()
        for name in self.folder.names():
            try:
                taken_apart(self.folder.read(name).texts[SKILL_FILE])
                if name not in taken:
                    said.append(f"{name}: rename its folder to {name_for(name)}, in small letters with dashes")
            except HeinzelError as exc:
                said.append(f"{name}: {exc}")
        return said

    def named(self, name: str, *states: SkillState) -> Known:
        """The skill of this name; also when it is said as people write it.

        Raises:
            HeinzelError: If there is none.
        """
        states = states or ("on", "waits")
        with contextlib.suppress(HeinzelError):
            wanted = name_for(name)
            found = [each for each in self.all() if each.name in {name.strip(), wanted} and each.state in states]
            if found:
                return found[0]
        there = ", ".join(each.name for each in self.all() if each.state == "on")
        msg = f"There is no skill “{name[:80]}”. There are: {there or 'none yet'}"
        raise HeinzelError(msg)

    def now_called(self) -> dict[str, str]:
        """Every name a job may know a skill by, with its name of today: a job goes on when its skill is renamed."""
        with self._alone() as db:
            rows = db.execute("SELECT name, id FROM skills WHERE state != 'retired'").fetchall()
            old = db.execute("SELECT name, skill FROM once_called").fetchall()
        today = {row["id"]: str(row["name"]) for row in rows}
        return {name: name for name in today.values()} | {
            row["name"]: today[row["skill"]] for row in old if row["skill"] in today
        }

    @staticmethod
    def _was_another(db: sqlite3.Connection, name: str, skill: str = "") -> str | None:
        """What the skill is called today that had this name once: jobs may still know it by that."""
        row = db.execute(
            "SELECT s.name FROM once_called o JOIN skills s ON s.id = o.skill "
            "WHERE o.name = ? AND s.id != ? AND s.state != 'retired'",
            (name, skill),
        ).fetchone()
        return str(row["name"]) if row is not None else None

    def _is_free(self, db: sqlite3.Connection, name: str, skill: str = "") -> None:
        """Let a skill have this name.

        Raises:
            HeinzelError: If another one had it, whose jobs would go by this one from then on.
        """
        if (other := self._was_another(db, name, skill)) is not None:
            msg = f"“{other}” was called “{name}” before, and jobs may still go by that name; take another one"
            raise HeinzelError(msg)
        db.execute("DELETE FROM once_called WHERE name = ?", (name,))

    @staticmethod
    def _goes_along(db: sqlite3.Connection, name: str, to: str, skill: str) -> None:
        """Keep the name a skill had, for the jobs that say it."""
        db.execute("INSERT OR IGNORE INTO once_called VALUES (?, ?)", (name, skill))
        db.execute("DELETE FROM once_called WHERE name = ? AND skill = ?", (to, skill))

    def open(self, known: Known) -> Opened:
        """A skill with its text, as its version that counts has it."""
        kept = self._version(known.id, known.version)
        files = self.folder.read(known.name).texts if kept is None else kept.files
        return opened_of(known, files)

    def open_version(self, known: Known, number: int) -> Opened:
        """A skill as it was in an older version.

        Raises:
            HeinzelError: If that is not kept.
        """
        kept = self._version(known.id, number)
        if kept is None:
            msg = f"Version {number} is not kept any more"
            raise HeinzelError(msg)
        return opened_of(known, kept.files)

    # Writing ----------------------------------------------------------------------------------------------------------

    def make(  # noqa: PLR0913 - what a skill begins with
        self,
        by: NoteBy,
        name: str,
        description: str,
        body: str,
        files: Mapping[str, str] | None = None,
        *,
        needs: Sequence[str] = (),
        why: str = "",
        after_reading: bool = False,
        reason: Reason = NO_REASON,
    ) -> Known:
        """Write a new skill. `after_reading`: its writer had read something private or from outside.

        Raises:
            ThereAlreadyError: If there is one of this name.
            HeinzelError: If something about it does not fit.
        """
        name = name_for(name)
        text = written(description, body, with_needs({}, needs))
        return self._new(
            by,
            name,
            {SKILL_FILE: as_file(name, text), **(files or {})},
            what="made",
            why=why,
            after_reading=after_reading,
            reason=reason,
        )

    @staticmethod
    def called(name: str, contents: Contents, folder: str) -> str:
        """What a skill from somewhere else is called here: as somebody says, as it says itself, or as its folder."""
        return name_for(name.strip() or taken_apart(contents.texts[SKILL_FILE]).name or folder)

    def bring_in(self, name: str, contents: Contents, source: str) -> Known:
        """Take in a skill from somewhere else, as the person has just seen and wanted it.

        Raises:
            ThereAlreadyError: If there is one of this name.
            HeinzelError: If something about it does not fit.
        """
        name = name_for(name)
        text = taken_apart(contents.texts[SKILL_FILE])
        files = contents.texts | {SKILL_FILE: as_file(name, text)}
        return self._new(NoteBy(), name, files, what="brought-in", source=source, left_out=contents.left_out)

    def _new(  # noqa: PLR0913 - the same for one made here and one brought in
        self,
        by: NoteBy,
        name: str,
        files: Mapping[str, str],
        *,
        what: str,
        why: str = "",
        source: str = "",
        left_out: Sequence[str] = (),
        after_reading: bool = False,
        reason: Reason = NO_REASON,
    ) -> Known:
        files = checked(files)
        text = taken_apart(files[SKILL_FILE])
        with self._alone() as db:
            there = db.execute("SELECT * FROM skills WHERE name = ? AND state != 'retired'", (name,)).fetchone()
            if there is not None:
                raise ThereAlreadyError(known_of(there))
            if self.folder.there(name):
                msg = f"A folder “{name}” is there already and can't be read as a skill; take another name"
                raise HeinzelError(msg)
            self._is_free(db, name)
            kept = Kept(
                number=1,
                name=name,
                files=files,
                by=by,
                at=datetime.now(UTC),
                what=what,
                why=why[:MAX_WHY],
                after_reading=after_reading,
                how=reason.how,
                yes=reason.yes,
                said=list(reason.said),
            )
            self.folder.write(name, files)
            about = about_of(text, Contents(files, list(left_out)), marked=after_reading)
            seen = json.dumps(self.folder.print(name))
            return known_of(self._row(db, self._insert(db, kept, about, state="on", source=source, seen=seen)))

    def change(  # noqa: PLR0913 - everything that can be different about a skill
        self,
        by: NoteBy,
        known: Known,
        *,
        description: str | None = None,
        body: str | None = None,
        files: Mapping[str, str | None] | None = None,
        name: str = "",
        needs: Sequence[str] | None = None,
        saw: str = "",
        why: str = "",
        after_reading: bool = False,
        reason: Reason = NO_REASON,
    ) -> Known:
        """Write the next version of a skill. `files`: those that differ, None for one that goes. `saw`: its `print`.

        Raises:
            ChangedMeanwhileError: If it is another one by now.
            HeinzelError: If something about it does not fit.
        """
        with self._alone() as db:
            now = self._still(db, known, saw)
            opened = self.open(now)
            text = written(
                opened.text.description if description is None else description,
                opened.text.body if body is None else body,
                opened.text.head if needs is None else with_needs(opened.text.head, needs),
            )
            to = name_for(name) if name.strip() else now.name
            wanted = checked({p: t for p, t in {**opened.texts, **(files or {})}.items() if t is not None})
            next_ = {SKILL_FILE: as_file(to, text), **wanted}
            marked = after_reading or now.after_reading  # what was repeated once may stand there still
            return self._next(db, now, by, to, next_, what="changed", why=why, after_reading=marked, reason=reason)

    def _still(self, db: sqlite3.Connection, known: Known, saw: str) -> Known:
        row = self._row(db, known.id)
        now = known_of(row)
        if now.state == "retired":
            msg = f"“{known.name}” is retired; bring it back first"
            raise HeinzelError(msg)
        if saw and saw != now.print:
            raise ChangedMeanwhileError(now.name)
        return now

    def _next(  # noqa: PLR0913 - all of a version
        self,
        db: sqlite3.Connection,
        now: Known,
        by: NoteBy,
        name: str,
        files: Mapping[str, str],
        *,
        what: str,
        why: str = "",
        undoes: int | None = None,
        after_reading: bool = False,
        reason: Reason = NO_REASON,
    ) -> Known:
        files = checked(files)
        text = taken_apart(files[SKILL_FILE])
        before = self._version(now.id, now.version)
        if (before.files if before is not None else None) == files and name == now.name:
            return now
        if name != now.name:
            if db.execute("SELECT 1 FROM skills WHERE name = ? AND state != 'retired'", (name,)).fetchone():
                msg = f"There is a skill “{name}” already; take another name"
                raise HeinzelError(msg)
            self._is_free(db, name, now.id)
            self.folder.rename(now.name, name)
            self._goes_along(db, now.name, name, now.id)
        at, number = datetime.now(UTC), now.version + 1
        kept = Kept(
            number=number,
            name=name,
            files=files,
            by=by,
            at=at,
            what=what,
            why=why[:MAX_WHY],
            undoes=undoes,
            after_reading=after_reading,
            how=reason.how,
            yes=reason.yes,
            said=list(reason.said),
        )
        self._keep(now.id, kept)
        gone = {path: None for path in now.files if path not in files}
        self.folder.write(name, {**gone, **files})
        about = about_of(text, Contents(dict(files), list(now.left_out)), marked=after_reading)
        db.execute(
            "UPDATE skills SET name = ?, version = ?, print = ?, seen = ?, about = ?, writer = ?, at = ? WHERE id = ?",
            (
                *(name, number, print_of(files), json.dumps(self.folder.print(name)), about),
                *(by.model_dump_json(), at.isoformat(), now.id),
            ),
        )
        return known_of(self._row(db, now.id))

    def undo(self, by: NoteBy, known: Known, version: int = 0) -> Known:
        """Take the last change back, and with the next one the change before it; the first one puts it in the trash.

        `version`: the one that is meant; 0: whichever counts.

        Raises:
            HeinzelError: If there is nothing to take back, or another version counts than the one that is meant.
        """
        if known.state == "retired":
            return self.bring_back(by, known, version)
        with self._alone() as db:
            now = self._meant(db, known, version)
            stands = {each.number: each for each in self.versions(now)}
            at = now.version
            while (each := stands.get(at)) is not None and each.undoes is not None:
                at = each.undoes - 1  # that one is taken back already, so the one before it is meant
            to = stands.get(at - 1)
            if to is not None:
                return self._next(
                    db, now, by, to.name, to.files, what="undone", undoes=at, after_reading=to.after_reading
                )
            if at > 1:
                msg = "The version before this one is not kept any more"
                raise HeinzelError(msg)
        return self.retire(by, known, version)

    def _meant(self, db: sqlite3.Connection, known: Known, version: int) -> Known:
        """The skill as it is now, for whoever takes back or puts away the version they saw.

        Raises:
            HeinzelError: If another one counts by now.
        """
        now = self._still(db, known, "")
        if version and version != now.version:
            msg = _SINCE.format(name=now.name)
            raise HeinzelError(msg)
        return now

    def back_to(self, by: NoteBy, known: Known, number: int) -> Known:
        """Make an older version the one that counts; it becomes the newest.

        Raises:
            HeinzelError: If it is not kept.
        """
        with self._alone() as db:
            now = self._still(db, known, "")
            old = self._version(now.id, number)
            if old is None:
                msg = f"Version {number} is not kept any more"
                raise HeinzelError(msg)
            return self._next(db, now, by, old.name, old.files, what="back", after_reading=old.after_reading)

    def retire(self, by: NoteBy, known: Known, version: int = 0) -> Known:
        """Put a skill into the trash: nobody finds it any more, and it can come back for 30 days."""
        with self._alone() as db:
            now = self._meant(db, known, version)
            self.folder.throw_away(now.name, now.id)
            db.execute(
                "UPDATE skills SET was = state, state = 'retired', gone = ?, writer = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), by.model_dump_json(), now.id),
            )
            return known_of(self._row(db, now.id))

    def bring_back(self, by: NoteBy, known: Known, version: int = 0) -> Known:
        """Take a skill out of the trash, as what it was before: one that waited waits again.

        Raises:
            HeinzelError: If another one has its name by now, its text is gone, or a Heinzel takes back what waited.
        """
        with self._alone() as db:
            now = known_of(self._row(db, known.id))
            if version and (now.state != "retired" or version != now.version):
                msg = _SINCE.format(name=now.name)
                raise HeinzelError(msg)
            if now.state != "retired":
                return now
            if by.heinzel and now.was != "on":
                msg = f"“{now.name}” never had your person's yes; only they can take it out of the trash"
                raise HeinzelError(msg)
            self._is_free(db, now.name, now.id)
            if self.folder.there(now.name):
                msg = f"There is a skill “{now.name}” again; rename that one first"
                raise HeinzelError(msg)
            kept = self._version(now.id, now.version)
            if not self.folder.bring_back(now.id, now.name) and kept is None:
                msg = f"The text of “{now.name}” is gone"
                raise HeinzelError(msg)
            if kept is not None:
                self.folder.write(now.name, kept.files)
            db.execute(
                "UPDATE skills SET state = was, gone = NULL, seen = '', writer = ? WHERE id = ?",
                (by.model_dump_json(), now.id),
            )
            return known_of(self._row(db, now.id))

    def say_yes(self, known: Known, saw: str) -> Known:
        """Let a skill that waits be one, as the person has just read it.

        Raises:
            ChangedMeanwhileError: If it is another one than they read.
        """
        with self._alone() as db:
            now = self._still(db, known, saw)
            self._is_free(db, now.name, now.id)
            kept = self._version(now.id, now.version)
            if kept is not None:
                self.folder.write(now.name, kept.files)  # without what nobody could see, and without the web's mark
            db.execute("UPDATE skills SET state = 'on', seen = '' WHERE id = ?", (now.id,))
            return known_of(self._row(db, now.id))

    def drop(self, known: Known) -> None:
        """Delete a skill in the trash for good, with all its versions."""
        with self._alone() as db:
            if known_of(self._row(db, known.id)).state == "retired":
                self._forget(db, known.id)

    def _forget(self, db: sqlite3.Connection, skill: str) -> None:
        self.folder.drop(skill)
        shutil.rmtree(self.own / "versions" / skill, ignore_errors=True)
        for table, column in (("skills", "id"), ("off", "skill"), ("uses", "skill"), ("once_called", "skill")):
            db.execute(f"DELETE FROM {table} WHERE {column} = ?", (skill,))  # noqa: S608 - names of our own

    # For programs, which read files -----------------------------------------------------------------------------------

    @property
    def laid(self) -> Path:
        """Where hz lays out what counts, a folder for each skill."""
        return self.own / _LAID

    def lay_out(self) -> dict[str, Path]:
        """A copy of every skill that counts, by name, made by hz from the version that has the yes.

        Commands and the person's own AI read this one and never the folder itself: there may lie what hz left out, what
        came a moment ago, or what nobody was shown.
        """
        if not any(each.state == "on" for each in self.all()):
            return {}
        with self._alone() as db:
            rows = db.execute("SELECT id, name, version, print FROM skills WHERE state = 'on'").fetchall()
            wanted = {str(row["name"]): f"{row['id']} {row['version']} {row['print']}" for row in rows}
            stands = self.own / f"{_LAID}.json"
            try:
                before = cast("dict[str, str]", json.loads(stands.read_bytes()))
            except (OSError, ValueError):
                before = {}
            private_directory(self.laid)
            there = {name: mark for name, mark in before.items() if (self.laid / name).is_dir()}
            if there == wanted:
                return {name: self.laid / name for name in wanted}
            private_write(stands, "{}")  # when hz ends in the middle of it, all is laid out anew
            for each in list(self.laid.iterdir()):
                if there.get(each.name) != wanted.get(each.name):
                    _away(each)
            laid = dict[str, str]()
            for row in rows:
                name = str(row["name"])
                if there.get(name) != wanted[name]:
                    kept = self._version(row["id"], row["version"])
                    if kept is None:
                        continue  # nobody can say what had the yes
                    self._lay(name, kept.files)
                laid[name] = wanted[name]
            private_write(stands, json.dumps(laid))
            return {name: self.laid / name for name in laid}

    def _lay(self, name: str, files: Mapping[str, str]) -> None:
        """Make one copy beside and put it in its place whole."""
        beside = SkillFolder(self.own / f".{_LAID}-new")
        _away(beside.root)
        beside.write(name, files)
        (beside.root / name).rename(self.laid / name)
        _away(beside.root)

    # For whom, and how it went ----------------------------------------------------------------------------------------

    def switch(self, known: Known, heinzel: str, *, on: bool) -> None:
        """Keep a skill from one Heinzel, or let it have it again."""
        with self._alone() as db:
            if on:
                db.execute("DELETE FROM off WHERE skill = ? AND heinzel = ?", (known.id, heinzel))
            else:
                db.execute("INSERT OR IGNORE INTO off VALUES (?, ?)", (known.id, heinzel))

    def off(self) -> dict[str, set[str]]:
        """The Heinzels each skill is kept from, by its id."""
        found = dict[str, set[str]]()
        with self._alone() as db:
            for skill, heinzel in db.execute("SELECT skill, heinzel FROM off"):
                found.setdefault(skill, set()).add(heinzel)
        return found

    def for_(self, heinzel: str) -> list[Known]:
        """The skills a Heinzel may use, by name."""
        found = [each for each in self.all() if each.state == "on"]
        if not found:
            return []
        off = self.off()
        return [each for each in found if heinzel not in off.get(each.id, ())]

    def used_in(self, turn: str) -> list[Known]:
        """The skills an answer or a run went by."""
        if not turn or not self.own.is_dir():
            return []
        with self._alone() as db:
            rows = db.execute("SELECT skill FROM uses WHERE turn = ? ORDER BY number", (turn,)).fetchall()
            found = [db.execute("SELECT * FROM skills WHERE id = ?", (row["skill"],)).fetchone() for row in rows]
            return [known_of(row) for row in found if row is not None]

    def used(self, known: Known, use: SkillUse) -> None:
        """Note that a Heinzel opened a skill; in one answer it counts once."""
        with self._alone() as db:
            db.execute(
                "INSERT INTO uses (skill, heinzel, name, at, version, turn, job, run, went, why) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (skill, turn) DO NOTHING",
                (
                    *(known.id, use.heinzel, use.name, use.at.isoformat(), use.version),
                    *(use.turn or secrets.token_hex(8), use.job, use.run, use.went, use.why[:MAX_WHY]),
                ),
            )
            old = "DELETE FROM uses WHERE skill = ? AND number <= (SELECT MAX(number) FROM uses WHERE skill = ?) - ?"
            db.execute(old, (known.id, known.id, _USES_KEPT * 20))

    def ended(self, run: str, went: Went, why: str = "") -> None:
        """Note how a run ended, for every skill it used."""
        if not self.own.is_dir():
            return
        with self._alone() as db:
            db.execute("UPDATE uses SET went = ?, why = ? WHERE run = ? AND run != ''", (went, why[:MAX_WHY], run))

    def uses(self, skills: Iterable[str] | None = None) -> dict[str, list[SkillUse]]:
        """When each skill was used, by its id, the newest first."""
        wanted, found = set(skills) if skills is not None else None, dict[str, list[SkillUse]]()
        with self._alone() as db:
            for row in db.execute("SELECT * FROM uses ORDER BY number DESC"):
                if wanted is None or row["skill"] in wanted:
                    fields: dict[str, Any] = {name: row[name] for name in SkillUse.model_fields}
                    found.setdefault(row["skill"], []).append(SkillUse.model_validate(fields))
        return found

    def went_wrong(self, times: int = 2) -> list[tuple[Known, list[SkillUse]]]:
        """The skills whose version that counts went wrong this often, with those runs: what the night could mend."""
        uses, found = self.uses(), list[tuple[Known, list[SkillUse]]]()
        for known in self.all():
            wrong = [each for each in uses.get(known.id, ()) if (each.version, each.went) == (known.version, "wrong")]
            if known.state == "on" and len(wrong) >= times:
                found.append((known, wrong))
        return found


def _away(place: Path) -> None:
    if place.is_symlink() or place.is_file():
        place.unlink()
    else:
        shutil.rmtree(place, ignore_errors=True)


__all__ = [
    "IN_TRASH",
    "ChangedMeanwhileError",
    "Kept",
    "Known",
    "Opened",
    "SkillShelf",
    "ThereAlreadyError",
    "print_of",
]
