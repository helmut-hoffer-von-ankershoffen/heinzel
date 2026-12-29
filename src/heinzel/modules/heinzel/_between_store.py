"""What this workspace knows of the ones it is connected to, in one private file (ADR 0219).

SQLite, because the web server and the background service both write it, and "is this code still open? then it is used"
has to be one step. A file that can't be read or isn't this one refuses everything: it is never begun anew. Messages and
notes are not in it; those have their own journal and their own files.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Handed, NoteName, Person, Shares, Stand, Together
from heinzel.services.core._private_control import private_directory

FOLDER: Final = Path("heinzel") / "between"
FILE: Final = "between.db"
VERSION: Final = 1
MOST_NONCES: Final = 2_000
"""Requests of one connection within the time a request counts; a full list refuses, it never forgets one."""
PAUSES: Final = (10.0, 60.0, 120.0, 240.0, 480.0, 600.0)
"""Between two tries for a workspace that is not there; the last one stays."""
_TABLES: Final = """
CREATE TABLE connection (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, name TEXT NOT NULL, address TEXT NOT NULL, shares TEXT NOT NULL,
  peer_key TEXT NOT NULL, made REAL NOT NULL, code_key TEXT NOT NULL DEFAULT '', until REAL,
  wrong INTEGER NOT NULL DEFAULT 0, heard REAL, there INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0,
  next_try REAL NOT NULL DEFAULT 0,
  people TEXT, people_at REAL, notes TEXT NOT NULL DEFAULT '', folder TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE TABLE nonce (
  connection TEXT NOT NULL, nonce TEXT NOT NULL, until REAL NOT NULL, PRIMARY KEY (connection, nonce)
) STRICT;
CREATE TABLE copy (connection TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
  PRIMARY KEY (connection, path)
) STRICT;
CREATE TABLE handed (connection TEXT NOT NULL, kind TEXT NOT NULL, what TEXT NOT NULL,
  PRIMARY KEY (connection, kind, what)
) STRICT;
CREATE TABLE refused (connection TEXT NOT NULL, id TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY (connection, id)
) STRICT;
"""
_LATER: Final = """
CREATE TABLE IF NOT EXISTS nameless (connection TEXT NOT NULL, heinzel TEXT NOT NULL,
  PRIMARY KEY (connection, heinzel)
) STRICT;
CREATE TABLE IF NOT EXISTS erased (connection TEXT NOT NULL, note TEXT NOT NULL,
  PRIMARY KEY (connection, note)
) STRICT;
CREATE TABLE IF NOT EXISTS had_notes (connection TEXT NOT NULL PRIMARY KEY) STRICT;
CREATE TABLE IF NOT EXISTS switched_off (connection TEXT NOT NULL, what TEXT NOT NULL,
  PRIMARY KEY (connection, what)
) STRICT;
CREATE TABLE IF NOT EXISTS skills_with (connection TEXT NOT NULL, mac TEXT NOT NULL,
  PRIMARY KEY (connection, mac)
) STRICT;
CREATE TABLE IF NOT EXISTS parted (name TEXT NOT NULL, address TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY (name, address)
) STRICT;
CREATE TABLE IF NOT EXISTS chats (connection TEXT NOT NULL PRIMARY KEY, lets INTEGER NOT NULL DEFAULT 0,
  shut INTEGER NOT NULL DEFAULT 0, there INTEGER NOT NULL DEFAULT 0, used REAL
) STRICT;
CREATE TABLE IF NOT EXISTS kept (n INTEGER PRIMARY KEY AUTOINCREMENT, connection TEXT NOT NULL, heinzel TEXT NOT NULL,
  request TEXT NOT NULL, body TEXT NOT NULL, at REAL NOT NULL, why TEXT NOT NULL DEFAULT '',
  UNIQUE (connection, request)
) STRICT;
CREATE TABLE IF NOT EXISTS facts (connection TEXT NOT NULL PRIMARY KEY, hz TEXT NOT NULL DEFAULT '',
  said TEXT NOT NULL DEFAULT '', at REAL NOT NULL DEFAULT 0, unheard TEXT NOT NULL DEFAULT ''
) STRICT
"""
"""Beside the first tables, also in a file an hz from before made; that one leaves them alone."""
_DAMAGED: Final = "What hz knows of your other workspaces can't be read"


@dataclass(frozen=True, slots=True)
class Connection:
    """One connection as it stands here."""

    id: str
    state: Stand
    name: str
    address: str
    shares: Shares
    peer_key: str
    made: float
    code_key: str
    """Only while `invited`: the public half of the code's key, which a proof is checked with."""
    until: float | None
    wrong: int
    heard: float | None
    there: bool
    tries: int
    next_try: float
    people: list[Person] | None
    people_at: float | None
    notes: str
    """The hash of all its notes when they were last fetched to the end."""
    folder: str
    """The folder of the copies of its notes: what it was called when it was connected."""

    @property
    def joined(self) -> bool:
        """Whether both sides said yes."""
        return self.state == "joined"


@dataclass(frozen=True, slots=True)
class ChatsStand:
    """How the chats of a connection stand (ADR 0243). Nothing is written before a press, so without a row it is off."""

    lets: bool = False
    """The person's press here: that workspace may open the chats of this one."""
    shut: bool = False
    """The person switched off here that the chats of that one open in this one."""
    there: bool = False
    """That workspace said last that its chats may be opened from here."""
    used: float | None = None
    """When a chat here was last used from there."""


@dataclass(frozen=True, slots=True)
class Kept:
    """A message for a Heinzel of another workspace that waits here until that one is there."""

    heinzel: str
    request: str
    body: str
    """What the page asked, word for word: sent as often as it takes, it can only ever count once."""
    at: float
    why: str
    """Why it will not go; empty while it waits."""


@dataclass(frozen=True, slots=True)
class KeptFacts:
    """How another workspace said it is (ADR 0265)."""

    hz: str
    """The version that runs there; empty when it did not say."""
    said: str
    """Its facts as JSON, only what was found to be facts; empty for one that says no more than its version."""
    at: float
    unheard: Literal["", "unreadable", "refuses"]
    """Why it told nothing though it answered last."""


def _connection(row: sqlite3.Row) -> Connection:
    values = dict(row)
    people = values["people"]
    values["people"] = None if people is None else [Person.model_validate_json(each) for each in json.loads(people)]
    values["there"] = bool(values["there"])
    return Connection(**values)


def lets_chats(connection: Connection, chats: ChatsStand) -> bool:
    """Whether chats here may be opened from there: its person pressed so, and the two share everything."""
    return connection.joined and connection.shares == "everything" and chats.lets


def opens_chats(connection: Connection, chats: ChatsStand) -> bool:
    """Whether the chats of that workspace open here: it said so, and its person did not switch that off here."""
    return connection.joined and connection.shares == "everything" and chats.there and not chats.shut


class Store:
    """Everything about connections but their keys."""

    def __init__(self, state_dir: Path) -> None:
        """Keep it below hz's state folder; nothing is made before there is something to keep."""
        self.folder = state_dir.expanduser().absolute() / FOLDER
        self.path = self.folder / FILE

    @property
    def begun(self) -> bool:
        """Whether there ever was a connection."""
        return self.path.exists()

    @contextlib.contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        """The file within one transaction, which other processes wait for.

        Yields:
            The open file; what is written counts once the block ends well.

        Raises:
            HeinzelError: If it can't be read or written, or is not what this wrote.
        """
        try:
            private_directory(self.folder)
            # Made by hand first, so that nobody else can ever read it, and a link in its place is refused.
            os.close(os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            with contextlib.closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA synchronous = FULL")
                db.execute("PRAGMA secure_delete = ON")  # a message that may not go is gone from the file, too
                db.execute("BEGIN IMMEDIATE")
                try:
                    self._made(db)
                    yield db
                except BaseException:
                    db.execute("ROLLBACK")
                    raise
                db.execute("COMMIT")
        except (sqlite3.Error, OSError, ValueError) as exc:
            msg = f"{_DAMAGED}: {type(exc).__name__}"
            raise HeinzelError(msg) from exc

    @staticmethod
    def _made(db: sqlite3.Connection) -> None:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == VERSION:
            Store._later(db)
            return
        if version or db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
            msg = f"{_DAMAGED}: another hz wrote it"
            raise HeinzelError(msg)
        for statement in _TABLES.split(";"):
            db.execute(statement)
        Store._later(db)
        db.execute(f"PRAGMA user_version={VERSION}")

    @staticmethod
    def _later(db: sqlite3.Connection) -> None:
        for statement in _LATER.split(";"):
            db.execute(statement)

    def lock(self, connection: str) -> Path:
        """The file that one visit at a time holds, whichever process makes it."""
        return self.folder / f"{connection}.lock"

    # Connections ------------------------------------------------------------------------------------------------------

    def connections(self) -> list[Connection]:
        """All of them, the newest first."""
        if not self.begun:
            return []
        with self._open() as db:
            return [_connection(row) for row in db.execute("SELECT * FROM connection ORDER BY made DESC, id")]

    def connection(self, connection: str) -> Connection | None:
        """One of them; None when there is none with this id."""
        if not self.begun:
            return None
        with self._open() as db:
            row = db.execute("SELECT * FROM connection WHERE id=?", (connection,)).fetchone()
            return None if row is None else _connection(row)

    def add(  # noqa: PLR0913 - what a connection begins with
        self,
        connection: str,
        state: Stand,
        *,
        name: str,
        address: str,
        shares: Shares,
        made: float,
        until: float,
        peer_key: str = "",
        code_key: str = "",
        folder: str = "",
    ) -> None:
        """Begin a connection; `until` it needs both presses."""
        with self._open() as db:
            db.execute(
                "INSERT INTO connection (id, state, name, address, shares, peer_key, made, code_key, until, folder)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (connection, state, name, address, shares, peer_key, made, code_key, until, folder),
            )

    def change(self, connection: str, *states: Stand, **values: str | float | None) -> bool:
        """Set `values` if it is in one of `states`, in one step; whether it was."""
        columns = ", ".join(f"{name}=?" for name in values)  # names from this package's code, never from outside
        marks = ",".join("?" * len(states))
        with self._open() as db:
            done = db.execute(
                f"UPDATE connection SET {columns} WHERE id=? AND state IN ({marks})",  # noqa: S608 - see above
                (*values.values(), connection, *states),
            )
            return done.rowcount == 1

    def wrong_proof(self, connection: str, most: int) -> None:
        """Count a wrong proof; the code ends with the `most`th."""
        with self._open() as db:
            db.execute("UPDATE connection SET wrong=wrong+1 WHERE id=? AND state='invited'", (connection,))
            db.execute("UPDATE connection SET until=0 WHERE id=? AND state='invited' AND wrong>=?", (connection, most))

    def lapse(self, now: float) -> list[str]:
        """Forget codes nobody used in time and presses that never came; whose they were."""
        if not self.begun:
            return []
        with self._open() as db:
            late = "state IN ('invited','asks','asked') AND until IS NOT NULL AND until<?"
            gone = [row["id"] for row in db.execute(f"SELECT id FROM connection WHERE {late}", (now,))]  # noqa: S608
            db.execute(f"DELETE FROM connection WHERE {late}", (now,))  # noqa: S608 - the same fixed words
            return gone

    def forget(self, connection: str) -> None:
        """Drop a connection and all that belongs to it, also what the person handed over to it."""
        with self._open() as db:
            beside = ("nameless", "erased", "had_notes", "switched_off", "skills_with", "chats", "kept", "facts")
            for table in ("nonce", "handed", "copy", "refused", *beside):
                db.execute(f"DELETE FROM {table} WHERE connection=?", (connection,))  # noqa: S608 - fixed names
            db.execute("DELETE FROM connection WHERE id=?", (connection,))

    def heard(self, connection: str, now: float) -> None:
        """The other side said something that was signed: it is there."""
        self.change(connection, "joined", "asks", "asked", heard=now, there=1, tries=0, next_try=0.0)

    def silent(self, connection: str, now: float) -> None:
        """It did not answer: ask again after a longer pause."""
        with self._open() as db:
            row: sqlite3.Row | None = db.execute("SELECT tries FROM connection WHERE id=?", (connection,)).fetchone()
            if row is None:
                return
            pause = PAUSES[min(int(row["tries"]), len(PAUSES) - 1)]
            db.execute("UPDATE connection SET there=0, tries=tries+1, next_try=? WHERE id=?", (now + pause, connection))

    def later(self, connection: str, at: float) -> None:
        """Ask again then, and leave it open whether it is there: what failed was something else."""
        self.change(connection, "joined", "asked", next_try=at)

    def people(
        self, connection: str, people: Sequence[Person] | None, now: float, nameless: Sequence[str] = ()
    ) -> None:
        """Keep who lives there; `nameless`: those whose name that workspace does not tell.

        A Heinzel that another workspace has named already stays that one's: an id lives in one place.
        """
        with self._open() as db:
            words = "SELECT people FROM connection WHERE id<>? AND state='joined' AND people IS NOT NULL"
            taken = {
                Person.model_validate_json(each).id
                for row in db.execute(words, (connection,))
                for each in json.loads(row["people"])
            }
            said = None if people is None else [each.model_dump_json() for each in people if each.id not in taken]
            db.execute(
                "UPDATE connection SET people=?, people_at=? WHERE id=? AND state='joined'",
                (None if said is None else json.dumps(said), now, connection),
            )
            db.execute("DELETE FROM nameless WHERE connection=?", (connection,))
            db.executemany("INSERT INTO nameless VALUES (?,?)", [(connection, each) for each in {*nameless}])

    def nameless(self) -> frozenset[tuple[str, str]]:
        """The Heinzels of other workspaces whose names were not told, each with its connection."""
        if not self.begun:
            return frozenset()
        with self._open() as db:
            return frozenset((row["connection"], row["heinzel"]) for row in db.execute("SELECT * FROM nameless"))

    def claim(self, connection: str, nonce: str, until: float, now: float) -> bool | None:
        """Remember a nonce until its request can't count any more: False when it was there, None when it is full."""
        with self._open() as db:
            db.execute("DELETE FROM nonce WHERE until<?", (now,))
            if db.execute("SELECT 1 FROM nonce WHERE connection=? AND nonce=?", (connection, nonce)).fetchone():
                return False
            if db.execute("SELECT count(*) FROM nonce WHERE connection=?", (connection,)).fetchone()[0] >= MOST_NONCES:
                return None
            db.execute("INSERT INTO nonce VALUES (?,?,?)", (connection, nonce, until))
            return True

    # What was turned away ---------------------------------------------------------------------------------------------

    def set_aside(self, connection: str, record: str, now: float) -> None:
        """The other side will never take this one: it is not tried again."""
        with self._open() as db:
            db.execute(
                "INSERT INTO refused SELECT id,?,? FROM connection WHERE id=? ON CONFLICT DO NOTHING",
                (record, now, connection),
            )

    def aside(self, connection: str) -> frozenset[str]:
        """What is not tried again."""
        with self._open() as db:
            return frozenset(
                row["id"] for row in db.execute("SELECT id FROM refused WHERE connection=?", (connection,))
            )

    # What was deleted for good ----------------------------------------------------------------------------------------

    def erased_there(self, connection: str) -> frozenset[str]:
        """The notes whose copies that workspace has deleted for good, too."""
        with self._open() as db:
            rows = db.execute("SELECT note FROM erased WHERE connection=?", (connection,))
            return frozenset(row["note"] for row in rows)

    def erased_at(self, connection: str, notes: Sequence[str]) -> None:
        """That workspace says that these are gone."""
        with self._open() as db:
            words = "INSERT INTO erased SELECT id,? FROM connection WHERE id=? ON CONFLICT DO NOTHING"
            db.executemany(words, [(note, connection) for note in notes])

    def part(self, connection: Connection, now: float) -> None:
        """A connection ends that has carried notes: that workspace keeps its copies, and nothing reaches them now."""
        with self._open() as db:
            words = "INSERT INTO parted VALUES (?,?,?) ON CONFLICT DO UPDATE SET at=excluded.at"
            db.execute(words, (connection.name, connection.address, now))

    def parted(self) -> list[str]:
        """The names of the workspaces that were cut and may still have copies; none that is connected again."""
        if not self.begun:
            return []
        with self._open() as db:
            words = (
                "SELECT DISTINCT name FROM parted AS cut WHERE NOT EXISTS (SELECT 1 FROM connection AS now"
                " WHERE now.state='joined' AND now.name=cut.name AND now.address=cut.address) ORDER BY name"
            )
            return [row["name"] for row in db.execute(words)]

    # Chats ------------------------------------------------------------------------------------------------------------

    def chats(self, connection: str) -> ChatsStand:
        """How the chats of a connection stand; all off for one that is not there."""
        if not self.begun:
            return ChatsStand()
        with self._open() as db:
            row = db.execute("SELECT * FROM chats WHERE connection=?", (connection,)).fetchone()
        if row is None:
            return ChatsStand()
        return ChatsStand(bool(row["lets"]), bool(row["shut"]), bool(row["there"]), row["used"])

    def any_lets(self) -> bool:
        """Whether any workspace may open chats here."""
        if not self.begun:
            return False
        with self._open() as db:
            return db.execute("SELECT 1 FROM chats WHERE lets=1").fetchone() is not None

    def set_chats(
        self,
        connection: str,
        *,
        lets: bool | None = None,
        shut: bool | None = None,
        there: bool | None = None,
        used: float | None = None,
    ) -> None:
        """Change what is given of it, for a connection that both sides said yes to."""
        given = {"lets": lets, "shut": shut, "there": there, "used": used}
        values = {name: value for name, value in given.items() if value is not None}
        columns = ", ".join(f"{name}=?" for name in values)  # the names above, never from outside
        with self._open() as db:
            db.execute(
                "INSERT INTO chats (connection) SELECT id FROM connection WHERE id=? AND state='joined'"
                " ON CONFLICT DO NOTHING",
                (connection,),
            )
            db.execute(f"UPDATE chats SET {columns} WHERE connection=?", (*values.values(), connection))  # noqa: S608 - see above

    def keep(self, connection: str, kept: Kept) -> None:
        """Keep a message for a workspace that is not there; the same one is kept once."""
        with self._open() as db:
            db.execute(
                "INSERT INTO kept (connection, heinzel, request, body, at) SELECT id,?,?,?,? FROM connection"
                " WHERE id=? AND state='joined' ON CONFLICT DO NOTHING",
                (kept.heinzel, kept.request, kept.body, kept.at, connection),
            )

    def kept(self, connection: str) -> list[Kept]:
        """What waits here for the Heinzels of a workspace, the oldest first."""
        if not self.begun:
            return []
        with self._open() as db:
            rows = db.execute("SELECT * FROM kept WHERE connection=? ORDER BY n", (connection,))
            return [Kept(row["heinzel"], row["request"], row["body"], row["at"], row["why"]) for row in rows]

    def kept_no_more(self, connection: str, request: str | None = None) -> None:
        """It is there, or its person took it back; without a `request` everything that waits for that workspace."""
        with self._open() as db:
            db.execute("DELETE FROM kept WHERE connection=? AND request=coalesce(?, request)", (connection, request))

    def kept_for_nothing(self, connection: str, request: str, why: str) -> None:
        """It will never go; its person reads why."""
        with self._open() as db:
            db.execute("UPDATE kept SET why=? WHERE connection=? AND request=?", (why, connection, request))

    # How it is --------------------------------------------------------------------------------------------------------

    def keep_facts(self, connection: str, hz: str, said: str, now: float) -> None:
        """Keep what a workspace said of itself, in the place of what it said before."""
        with self._open() as db:
            db.execute(
                "INSERT INTO facts (connection, hz, said, at) SELECT id,?,?,? FROM connection WHERE id=? AND"
                " state='joined' ON CONFLICT DO UPDATE SET hz=excluded.hz, said=excluded.said, at=excluded.at,"
                " unheard=''",
                (hz, said, now, connection),
            )

    def no_facts(self, connection: str, why: Literal["unreadable", "refuses"]) -> None:
        """It answered and told nothing; what it said before stays, with its time."""
        with self._open() as db:
            db.execute(
                "INSERT INTO facts (connection, unheard) SELECT id,? FROM connection WHERE id=? AND state='joined'"
                " ON CONFLICT DO UPDATE SET unheard=excluded.unheard",
                (why, connection),
            )

    def kept_facts(self, connection: str) -> KeptFacts | None:
        """What it said of itself last; None when it never did."""
        if not self.begun:
            return None
        with self._open() as db:
            row = db.execute("SELECT hz, said, at, unheard FROM facts WHERE connection=?", (connection,)).fetchone()
            return None if row is None else KeptFacts(**dict(row))

    # Notes ------------------------------------------------------------------------------------------------------------

    def copies(self, connection: str) -> dict[str, NoteName]:
        """The notes of the other side that are here, by file name."""
        with self._open() as db:
            rows = db.execute("SELECT * FROM copy WHERE connection=?", (connection,))
            return {row["path"]: NoteName(path=row["path"], sha256=row["sha256"], size=row["size"]) for row in rows}

    def copied(self, connection: str, note: NoteName) -> None:
        """This note is here now."""
        with self._open() as db:
            db.execute(
                "INSERT INTO copy SELECT id,?,?,? FROM connection WHERE id=?"  # nothing once it was cut
                " ON CONFLICT DO UPDATE SET sha256=excluded.sha256, size=excluded.size",
                (note.path, note.sha256, note.size, connection),
            )

    def uncopied(self, connection: str, path: str) -> None:
        """This note is not here any more."""
        with self._open() as db:
            db.execute("DELETE FROM copy WHERE connection=? AND path=?", (connection, path))

    # Skills -----------------------------------------------------------------------------------------------------------

    def shares_skills(self, connection: Connection) -> bool:
        """Whether the skills go there."""
        return self.allows(connection, "skills")

    def allows(self, connection: Connection, what: Together) -> bool:
        """Whether the person lets this go there and come here: yes where all is shared, until they switch it off."""
        if not connection.joined or connection.shares != "everything":
            return False
        with self._open() as db:
            words = "SELECT 1 FROM switched_off WHERE connection=? AND what=?"
            return db.execute(words, (connection.id, what)).fetchone() is None

    def allow(self, connection: str, what: Together, *, on: bool) -> None:
        """Switch it on or off; nothing for a connection that is not there any more."""
        put = "INSERT INTO switched_off SELECT id, ?2 FROM connection WHERE id=?1 ON CONFLICT DO NOTHING"
        drop = "DELETE FROM switched_off WHERE connection=?1 AND what=?2"
        with self._open() as db:
            db.execute(drop if on else put, (connection, what))

    def new_macs(self, connection: str, names: Iterable[str]) -> list[str]:
        """Note who gets the skills by way of this connection, and say which of them are new."""
        with self._open() as db:
            words = "SELECT mac FROM skills_with WHERE connection=?"
            known = {row["mac"] for row in db.execute(words, (connection,))}
            new = sorted({*names} - known)
            put = "INSERT INTO skills_with SELECT id, ? FROM connection WHERE id=? ON CONFLICT DO NOTHING"
            db.executemany(put, [(name, connection) for name in new])
        return new

    # What the person hands over ---------------------------------------------------------------------------------------

    def handed(self, connection: str, kind: Handed) -> frozenset[str]:
        """The own notes, or the own Heinzels, that a workspace gets which gets only what is handed over."""
        words = "SELECT what FROM handed WHERE connection=? AND kind=?"
        with self._open() as db:
            return frozenset(row["what"] for row in db.execute(words, (connection, kind)))

    def hand_over(self, connection: str, kind: Handed, what: str, *, on: bool) -> None:
        """Hand one over, or stop doing so."""
        put = "INSERT INTO handed VALUES (?,?,?) ON CONFLICT DO NOTHING"
        with self._open() as db:
            db.execute(
                put if on else "DELETE FROM handed WHERE connection=? AND kind=? AND what=?", (connection, kind, what)
            )
            if kind == "note":
                db.execute("INSERT INTO had_notes VALUES (?) ON CONFLICT DO NOTHING", (connection,))

    def can_have_copies(self, connection: Connection) -> bool:
        """Whether that workspace can have a copy of a note of this one, also one that is not handed over any more."""
        if connection.shares == "everything":
            return True
        words = (
            "SELECT 1 FROM had_notes WHERE connection=? UNION ALL SELECT 1 FROM handed WHERE connection=? AND kind=?"
        )
        with self._open() as db:
            return db.execute(words, (connection.id, connection.id, "note")).fetchone() is not None
