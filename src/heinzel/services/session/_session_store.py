"""Durable generic sessions, with a rebuildable SQLite metadata index (ADR 0049).

Spines are authoritative. The index is committed only after a spine append is durable; stale watermarks are repaired
when their session is next asked for. The private root is controlled by its owner: defending against that same user
replacing directories while SQLite opens them is outside the boundary, just as an installed plugin already executes with
that user's rights.

A question about one session looks into that one folder, however many there are. Readers share the index lock, and hold
it only while they ask the index; that its answer still describes the spine on disk is checked afterwards, by stat. In
any doubt the reader takes the lock for itself, brings the index up to date and asks again.
"""

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
from collections.abc import Callable, Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, cast

from pydantic import JsonValue, TypeAdapter, ValidationError

from heinzel.services.session import _index_kept
from heinzel.services.session._indexed_page import page_anchor, page_events, raw_lines
from heinzel.services.session._session_folders import (
    Rows,
    describes,
    folder_names,
    is_of,
    is_unchanged,
    open_spine,
    rows_of,
)
from heinzel.services.session._session_io import (
    JSON_VALUE,
    PRIVATE_FILE,
    append_line,
    child,
    directory,
    encoded,
    identifier,
    open_file,
    read_checkpoint,
    replace_checkpoint,
    scan,
    temporary_name,
)
from heinzel.services.session._session_lines import MAX_LINE
from heinzel.services.session._spine_memory import BodyMemory, Spine, SpineMemory
from heinzel.services.session._spine_tail import TAILS
from heinzel.spec._errors import HeinzelError
from heinzel.spec._session import SessionEvent, SessionHead, SessionProjector, SessionRead

_MAX_INDEXED_PAGE = 200
_PUBLISHED_MODULE = "heinzel.kernel.session._session_store"
_EXACT_LINES: Final = "exact-lines-v2"
_CHANGED: Final = "Session differs from its previously indexed checkpoint"

_BEGIN_SCHEMA = """
BEGIN;
CREATE TABLE IF NOT EXISTS meta (version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    session TEXT PRIMARY KEY, seq INTEGER NOT NULL, hash TEXT, size INTEGER NOT NULL,
    mtime INTEGER NOT NULL, inode INTEGER NOT NULL, updated TEXT, projection TEXT NOT NULL, problem TEXT
);
CREATE TABLE IF NOT EXISTS events (
    session TEXT NOT NULL, seq INTEGER NOT NULL, kind TEXT NOT NULL, turn TEXT, key TEXT, event TEXT NOT NULL,
    PRIMARY KEY (session, seq)
);
CREATE TABLE IF NOT EXISTS digest_meta (version TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS event_lines (
    session TEXT NOT NULL, seq INTEGER NOT NULL, digest TEXT NOT NULL, raw BLOB NOT NULL, PRIMARY KEY (session, seq)
);
CREATE INDEX IF NOT EXISTS event_keys ON events(session, kind, key);
CREATE INDEX IF NOT EXISTS event_turns ON events(session, turn, seq);
"""
SCHEMA = _BEGIN_SCHEMA + "COMMIT;"  # Standalone atomic schema script exported by the compatibility module.
PROJECTION = TypeAdapter(dict[str, JsonValue])


def _clock() -> datetime:
    return datetime.now(UTC)


def _last_data(_previous: dict[str, JsonValue], event: SessionEvent) -> dict[str, JsonValue]:
    return event.data


def _read_spine(folder: int) -> SessionRead:
    try:
        return scan(folder)
    except (OSError, HeinzelError):
        return SessionRead(problem="Session spine is not a readable private regular file")


_REMEMBERED: Final = SpineMemory()
_WORDS: Final = BodyMemory()


def _remembered(root: int, store: Path, session: str) -> Spine:
    with child(root, session) as folder:
        try:
            return _REMEMBERED.scan(store, session, folder)
        except (OSError, HeinzelError):
            problem = "Session spine is not a readable private regular file"
            return Spine(SessionRead(problem=problem), None, confirmed=False)


def _as_indexed(result: SessionRead, row: sqlite3.Row | None) -> SessionRead:
    """The spine up to the confirmed line the index knows; one written meanwhile shows at the next read."""
    if row is not None and row["problem"]:
        result.problem = str(row["problem"])
        return result
    seq, digest = (int(row["seq"]), row["hash"]) if row is not None else (0, None)
    if len(result.events) < seq or (seq and result.hashes[seq - 1] != digest):
        result.problem = result.problem or _CHANGED
        return result
    del result.events[seq:], result.hashes[seq:]
    result.problem = None
    return result


def _read_body(parent: int, turn: str, expected_hash: str | None) -> list[JsonValue]:
    return [JSON_VALUE.validate_json(line) for line in _body_lines(parent, turn, expected_hash)]


def _body_lines(parent: int, turn: str, expected_hash: str | None) -> tuple[bytes, ...]:
    """The records of a body, each of them valid JSON, all together with this hash.

    Raises:
        HeinzelError: If the reference or the body is malformed, truncated or fails its hash.
        FileNotFoundError: If the body is no longer retained.
    """
    identifier(turn)
    if expected_hash is not None and re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
        msg = "A body checkpoint hash must be a SHA-256 hex digest"
        raise HeinzelError(msg)
    with child(parent, "turns") as folder:
        descriptor = open_file(folder, f"{turn}.jsonl", os.O_RDONLY)
        with os.fdopen(descriptor, "rb") as handle:
            lines: list[bytes] = []
            digest = hashlib.sha256()
            for line in handle:
                digest.update(line)
                if not line.endswith(b"\n"):
                    msg = "The turn body ends with an incomplete record"
                    raise HeinzelError(msg)
                try:
                    JSON_VALUE.validate_json(line)
                except ValidationError:
                    msg = "The turn body contains an invalid JSON record"
                    raise HeinzelError(msg) from None
                lines.append(line)
            if expected_hash is not None and digest.hexdigest() != expected_hash:
                msg = "The turn body differs from its saved checkpoint; restore the body before resuming"
                raise HeinzelError(msg)
            return tuple(lines)


class SessionBusyError(HeinzelError):
    """Another writer holds the session at this moment. Nothing was done, so the same call may be made again."""

    busy: Final = True
    """Read with `getattr`: a process that began before an update may hold a store without this class (ADR 0180)."""


@contextlib.contextmanager
def _lock(parent: int, name: str, *, wait: bool, shared: bool = False) -> Generator[None]:
    descriptor = open_file(parent, name, os.O_RDWR | os.O_CREAT)
    try:
        try:
            fcntl.flock(descriptor, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            msg = "This session has another writer; retry after its current turn finishes"
            raise SessionBusyError(msg) from None
        yield
    finally:
        os.close(descriptor)


def _still_linked(root: int, folder: int, session: str) -> None:
    """Refuse a lock won on a folder that `SessionWriter.remove` renamed away while this writer waited.

    Raises:
        HeinzelError: If the folder under the session's name is no longer the one this lock belongs to.
    """
    held = os.fstat(folder)
    try:
        with child(root, session) as opened:
            current = os.fstat(opened)
        linked = (current.st_dev, current.st_ino) == (held.st_dev, held.st_ino)
    except (FileNotFoundError, NotADirectoryError):
        linked = False
    if not linked:
        msg = "This session was removed while waiting for its writer"
        raise HeinzelError(msg)


def _removed_name(session: str) -> str:
    """The hidden name a removed session folder has until it is gone; the index never lists a dot name."""
    return f".removed-{session}"


def _purge(root: int, name: str) -> None:
    """Delete a hidden removed folder without following links; an absent one is already done."""
    with contextlib.suppress(FileNotFoundError):
        shutil.rmtree(name, dir_fd=root)
    os.fsync(root)


def _purge_quarantined_indexes(root: int) -> None:
    """Delete indexes set aside as damaged: derived copies of every session's lines, rebuilt from the spines."""
    with os.scandir(root) as entries:
        names = [entry.name for entry in entries if re.fullmatch(r"\.index-[0-9a-f]{24}\.sqlite", entry.name)]
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=root)
    if names:
        os.fsync(root)


class SessionStore:
    """Private append-only sessions, independent of a model provider and of module vocabularies."""

    __module__ = _PUBLISHED_MODULE

    def __init__(
        self,
        root: Path,
        *,
        clock: Callable[[], datetime] = _clock,
        project: SessionProjector = _last_data,
        projection_version: str = "last-data-v1",
    ) -> None:
        """Use `root`, with an injected clock and a pure metadata projection; create nothing until first use."""
        self.root = root.absolute()
        self.clock = clock
        self.project = project
        self.projection_version = projection_version
        self.told: Callable[[str, str], object] | None = None
        """Hears of every record that was added, by its session and its kind, once it stands (`_heinzel_news`)."""

    @contextlib.contextmanager
    def writer(self, session: str, *, wait: bool = False) -> Generator["SessionWriter"]:
        """Hold one session's writer lock across a turn; index locks are held only during checkpoints.

        `wait=True` is for short control/catalog journals whose callers never acquire a long turn writer while
        holding them. The default refuses a busy writer immediately, preserving one active turn per session.

        Yields:
            The writer, valid only until the context exits.

        Raises:
            HeinzelError: If the id, directory or lock is unsafe, or another writer holds this session.
            OSError: If the private storage cannot be opened.
        """
        identifier(session)
        with (
            directory(self.root) as root,
            child(root, session, create=True) as folder,
            _lock(folder, "lock", wait=wait),
        ):
            _still_linked(root, folder, session)
            writer = SessionWriter(self, root, folder, session)
            try:
                yield writer
            finally:
                writer.active = False

    def heads(self) -> list[SessionHead]:
        """List indexed metadata; unchanged spines are checked by stat, never opened.

        Raises:
            HeinzelError: If storage is unsafe or the projection fails.
            OSError: If storage cannot be read.
        """
        with directory(self.root) as root:
            return self._asked(root, None, self._heads)

    def read(self, session: str, *, kinds: set[str] | None = None) -> SessionRead:
        """Read a verified prefix and damage report, filtering unknown kinds only after chain verification.

        Raises:
            HeinzelError: If the id or file is unsafe.
            OSError: If the private storage cannot be read.
        """
        identifier(session)
        result = _REMEMBERED.unchanged(self.root, session)
        if result is None:
            with directory(self.root) as root:
                result = self._read(root, session)
        if kinds is not None:
            pairs = [
                (event, digest)
                for event, digest in zip(result.events, result.hashes, strict=True)
                if event.kind in kinds
            ]
            result.events = [event for event, _ in pairs]
            result.hashes = [digest for _, digest in pairs]
        return result

    def _read(self, root: int, session: str) -> SessionRead:
        spine: Spine | None = None
        with contextlib.suppress(FileNotFoundError):
            spine = _remembered(root, self.root, session)
            if spine.confirmed:
                return spine.read
        row = self._asked(root, session, lambda _index, rows: rows.get(session))
        if spine is None or not is_of(row, spine):  # it went on meanwhile, or something is wrong with it
            spine = _remembered(root, self.root, session)
        if is_of(row, spine):
            _REMEMBERED.confirm(self.root, session, spine)
        return _as_indexed(spine.read, row)

    def indexed_page(
        self, session: str, *, position: tuple[int, str | None], anchor: tuple[int, str | None] | None, limit: int
    ) -> tuple[SessionRead, tuple[int, str | None]]:
        """Read a bounded contiguous indexed page; damaged or mismatched indexes fail closed.

        Raises:
            HeinzelError: If the index, anchor, page, or session is invalid.
            OSError: If private storage cannot be read.
        """
        identifier(session)
        if (
            type(position[0]) is not int
            or position[0] < 0
            or type(limit) is not int
            or not 1 <= limit <= _MAX_INDEXED_PAGE
        ):
            msg = "Invalid indexed session page"
            raise HeinzelError(msg)

        def page(index: sqlite3.Connection, _rows: Rows) -> tuple[SessionRead, tuple[int, str | None]]:
            chosen = page_anchor(index, session, position, anchor)
            return page_events(index, session, position, chosen, limit), chosen

        with directory(self.root) as root:
            return self._asked(root, session, page)

    def reindex(self) -> list[SessionHead]:
        """Rebuild metadata from all spines, preserving damage reports and the original files.

        Raises:
            HeinzelError: If storage is unsafe or the projection fails.
            OSError: If storage cannot be read.
        """
        with directory(self.root) as root, self._index(root) as index:
            self._sync(root, index, force=True)
            index.commit()
            return self._heads(index, rows_of(index, None))

    def body_inventory(
        self, session: str, *, known: tuple[int, int, int, int] | None
    ) -> tuple[tuple[int, int, int, int] | None, frozenset[str] | None]:
        """List retained private body IDs only when their directory changes.

        Raises:
            HeinzelError: If storage is unsafe or changes while it is being inspected.
            OSError: If private storage cannot be read.
        """
        identifier(session)
        try:
            with directory(self.root) as root, child(root, session) as folder, child(folder, "turns") as turns:
                before = os.fstat(turns)
                signature = (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_ctime_ns)
                if signature == known:
                    return signature, None
                ids: set[str] = set()
                with os.scandir(turns) as entries:
                    for entry in entries:
                        if not entry.name.endswith(".jsonl"):
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except FileNotFoundError:
                            msg = "Retained message bodies changed during inspection; retry the search"
                            raise HeinzelError(msg) from None
                        if (
                            stat.S_ISREG(info.st_mode)
                            and info.st_uid == os.getuid()
                            and stat.S_IMODE(info.st_mode) == PRIVATE_FILE
                            and info.st_nlink == 1
                        ):
                            ids.add(entry.name.removesuffix(".jsonl"))
                after = os.fstat(turns)
                if signature != (after.st_dev, after.st_ino, after.st_mtime_ns, after.st_ctime_ns):
                    msg = "Retained message bodies changed during inspection; retry the search"
                    raise HeinzelError(msg)
                return signature, frozenset(ids)
        except FileNotFoundError:
            return None, frozenset()

    def body(self, session: str, turn: str, *, expected_hash: str) -> list[JsonValue]:
        """Read a committed body without taking a writer lock, verifying its exact saved bytes.

        Use a body id and hash from a verified checkpoint. A caller using immutable body ids can read a committed
        snapshot while another turn writes the session. A changed or incomplete body is refused, never returned.

        Raises:
            HeinzelError: If an id, hash, directory or file is unsafe, or its content differs from the checkpoint.
            OSError: If the body is absent, expired or cannot be read.
        """
        identifier(session)
        if re.fullmatch(r"[0-9a-f]{64}", expected_hash) is None:
            msg = "A body checkpoint hash must be a SHA-256 hex digest"
            raise HeinzelError(msg)
        identifier(turn)
        asked = str(self.root), session, turn, expected_hash
        if (lines := _WORDS.unchanged(asked)) is None:
            began, seal = _WORDS.held.forgotten, _WORDS.seal(asked)
            with directory(self.root) as root, child(root, session) as folder:
                lines = _body_lines(folder, turn, expected_hash)
            _WORDS.keep(asked, lines, seal, began)
        return [JSON_VALUE.validate_json(line) for line in lines]

    def _asked[Answer](
        self, root: int, session: str | None, question: Callable[[sqlite3.Connection, Rows], Answer]
    ) -> Answer:
        """The index's answer about one session, or with None about all, as it stands on disk at this moment."""
        with contextlib.suppress(FileNotFoundError, sqlite3.DatabaseError, HeinzelError):
            with _lock(root, "index.lock", wait=True, shared=True), contextlib.ExitStack() as opened:
                index = self._open(root, opened, os.O_RDWR)
                known = self._is_current(index)
                rows = rows_of(index, session)
                answer = question(index, rows)
            # Rows first, then the disk: a spine that still matches has not changed since they were read.
            if known and describes(root, rows, folder_names(root, session)):
                return answer
        with self._index(root, session) as index:
            return question(index, rows_of(index, session))

    @contextlib.contextmanager
    def _index(self, root: int, session: str | None = None) -> Generator[sqlite3.Connection]:
        # Lock order: an optional session lock, then this short global index lock. Reindex takes no session locks.
        # With a session only its spine is brought up to date: each of the others is when somebody asks for it.
        with _lock(root, "index.lock", wait=True), contextlib.ExitStack() as opened:
            index = self._current(root, opened)
            if index is not None:
                self._sync(root, index, session=session)
            else:
                index = self._connect(root, opened)
                self._sync(root, index, session=session)
                marker = index.execute("SELECT version FROM digest_meta").fetchone()
                if marker is None or marker["version"] != _EXACT_LINES:
                    index.execute("DELETE FROM digest_meta")
                    index.execute("INSERT INTO digest_meta VALUES (?)", (_EXACT_LINES,))
            # Publish schema, versions and synchronized checkpoints in one fully durable transaction.
            index.commit()
            yield index
            index.commit()
            opened.pop_all()  # it did all it was asked: the next writer goes on with it
            _index_kept.put(self.root, root, index)

    def _is_current(self, index: sqlite3.Connection) -> bool:
        found = index.execute(
            "SELECT (SELECT version FROM meta), (SELECT version FROM digest_meta), (SELECT count(*) FROM sqlite_master"
            " WHERE type = 'table' AND name IN ('sessions', 'events', 'event_lines'))"
        )
        return tuple(found.fetchone()) == (self.projection_version, _EXACT_LINES, 3)

    def _current(self, root: int, opened: contextlib.ExitStack) -> sqlite3.Connection | None:
        """An index that is there with this schema and these versions; None if it must be made, brought up or mended."""
        with contextlib.suppress(FileNotFoundError, sqlite3.DatabaseError), contextlib.ExitStack() as mine:
            index = _index_kept.take(self.root, root)
            if index is not None:
                mine.callback(index.close)
            else:
                index = self._open(root, mine, os.O_RDWR)
                index.execute("PRAGMA synchronous = FULL")
                index.execute("PRAGMA journal_mode = TRUNCATE")  # as durable as deleting it, for less work
                index.execute("PRAGMA secure_delete = ON")  # as in `_connect`: each connection says it for itself
            if self._is_current(index):
                opened.push(mine.pop_all())
                return index
        return None

    def _open(self, root: int, opened: contextlib.ExitStack, flags: int) -> sqlite3.Connection:
        descriptor = open_file(root, "index.sqlite", flags)
        try:
            before = os.fstat(descriptor)
            root_before = os.fstat(root)
            index = sqlite3.connect(self.root / "index.sqlite", timeout=30, check_same_thread=False)
            opened.callback(index.close)
            after = os.stat("index.sqlite", dir_fd=root, follow_symlinks=False)
            root_after = self.root.stat(follow_symlinks=False)
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino) or (
                root_before.st_dev,
                root_before.st_ino,
            ) != (root_after.st_dev, root_after.st_ino):
                msg = "The session index changed while it was being opened"
                raise HeinzelError(msg)
        finally:
            os.close(descriptor)
        index.row_factory = sqlite3.Row
        return index

    def _connect(self, root: int, opened: contextlib.ExitStack) -> sqlite3.Connection:
        for _attempt in range(2):
            index = self._open(root, opened, os.O_RDWR | os.O_CREAT)
            try:
                index.execute("PRAGMA synchronous = FULL")
                # Deleted index rows hold raw journal lines: overwrite their pages, never leave them free (ADR 0148).
                index.execute("PRAGMA secure_delete = ON")
                had_lines = (
                    index.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'event_lines'"
                    ).fetchone()
                    is not None
                )
                index.executescript(_BEGIN_SCHEMA)
                digest_revision = index.execute("SELECT version FROM digest_meta").fetchone()
                if not had_lines or digest_revision is None or digest_revision["version"] != _EXACT_LINES:
                    index.execute("UPDATE sessions SET mtime = -1")
                revision = index.execute("SELECT version FROM meta").fetchone()
                if revision is None or revision["version"] != self.projection_version:
                    # Reproject without discarding the previous checkpoint used to detect changed tails.
                    index.execute("UPDATE sessions SET mtime = -1")
                    index.execute("DELETE FROM meta")
                    index.execute("INSERT INTO meta VALUES (?)", (self.projection_version,))
            except sqlite3.DatabaseError:
                opened.close()
                # It contains no authoritative record; quarantine damage, then reconstruct from the spines.
                os.rename("index.sqlite", temporary_name(), src_dir_fd=root, dst_dir_fd=root)
                os.fsync(root)
                continue
            return index
        msg = "The session index cannot be rebuilt; check free disk space and directory permissions"
        raise HeinzelError(msg)

    def _sync(self, root: int, index: sqlite3.Connection, *, session: str | None = None, force: bool = False) -> None:
        known = rows_of(index, session)
        found: set[str] = set()
        for name in folder_names(root, session):
            with open_spine(root, name) as spine:
                if isinstance(spine, str):
                    if name in known:
                        found.add(name)
                        index.execute("UPDATE sessions SET problem = ?, mtime = -1 WHERE session = ?", (spine, name))
                elif spine is not None:
                    found.add(name)
                    self._refresh(index, name, *spine, known.get(name), force=force)
        for missing in known.keys() - found:
            index.execute("UPDATE sessions SET problem = ? WHERE session = ?", ("Session spine is missing", missing))

    def _refresh(  # noqa: PLR0913 - one spine and its previous indexed checkpoint
        self,
        index: sqlite3.Connection,
        session: str,
        folder: int,
        info: os.stat_result,
        previous: sqlite3.Row | None,
        *,
        force: bool,
    ) -> None:
        if not force and previous and is_unchanged(previous, info):
            return
        result = _read_spine(folder)
        if previous and int(previous["seq"]) > 0:
            watermark = int(previous["seq"])
            if len(result.events) < watermark or result.hashes[watermark - 1] != previous["hash"]:
                result.problem = _CHANGED
        lines = raw_lines(folder, result)
        projection: dict[str, JsonValue] = {}
        index.execute("DELETE FROM events WHERE session = ?", (session,))
        index.execute("DELETE FROM event_lines WHERE session = ?", (session,))
        for event, digest, raw in zip(result.events, result.hashes, lines, strict=True):
            projection = PROJECTION.validate_python(self.project(projection, event))
            self._insert(index, session, event)
            self._insert_line(index, session, event.seq, digest, raw)
        if previous and result.problem:
            # Preserve the original checkpoint: a second reindex must not legitimize the damaged tail.
            index.execute(
                "UPDATE sessions SET size = ?, mtime = ?, inode = ?, problem = ? WHERE session = ?",
                (info.st_size, info.st_mtime_ns, info.st_ino, result.problem, session),
            )
        else:
            self._save_head(index, session, result, projection, info)

    def _heads(self, _index: sqlite3.Connection, rows: Rows) -> list[SessionHead]:
        return [self._head(rows[session]) for session in sorted(rows)]

    @staticmethod
    def _head(row: sqlite3.Row) -> SessionHead:
        fields = dict(row)
        return SessionHead(
            session=str(fields["session"]),
            seq=int(fields["seq"]),
            hash=fields["hash"],
            updated=datetime.fromisoformat(fields["updated"]) if fields["updated"] else None,
            projection=json.loads(fields["projection"]),
            problem=fields["problem"],
        )

    @staticmethod
    def _insert(index: sqlite3.Connection, session: str, event: SessionEvent) -> None:
        index.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)",
            (session, event.seq, event.kind, event.turn, event.key, event.model_dump_json()),
        )

    @staticmethod
    def _insert_line(index: sqlite3.Connection, session: str, seq: int, digest: str, raw: bytes) -> None:
        index.execute("INSERT INTO event_lines VALUES (?, ?, ?, ?)", (session, seq, digest, raw))

    @staticmethod
    def _save_head(
        index: sqlite3.Connection,
        session: str,
        result: SessionRead,
        projection: dict[str, JsonValue],
        info: os.stat_result,
    ) -> None:
        last = result.events[-1] if result.events else None
        index.execute(
            "INSERT OR REPLACE INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session,
                last.seq if last else 0,
                result.hashes[-1] if last else None,
                info.st_size,
                info.st_mtime_ns,
                info.st_ino,
                last.ts.isoformat() if last else None,
                json.dumps(projection, allow_nan=False),
                result.problem,
            ),
        )


class SessionWriter:
    """A session lock's scoped writer; it cannot be used after leaving `SessionStore.writer`."""

    __module__ = _PUBLISHED_MODULE

    def __init__(self, store: SessionStore, root: int, folder: int, session: str) -> None:
        """Bind a writer to the store's already-open directories and session lock."""
        self.store, self.root, self.folder, self.session = store, root, folder, session
        self.active = True

    def _require_active(self) -> None:
        if not self.active:
            msg = "A session writer can only be used inside its writer context"
            raise HeinzelError(msg)

    def checkpoint(self, name: str) -> dict[str, JsonValue] | None:
        """Read a scoped atomic checkpoint while holding this session's writer lock."""
        self._require_active()
        return read_checkpoint(self.folder, name)

    def replace_checkpoint(self, name: str, value: dict[str, JsonValue]) -> None:
        """Durably replace a bounded session checkpoint without appending audit-history events.

        Raises:
            HeinzelError: If the checkpoint name or payload is unsafe or exceeds the storage limit.
            OSError: If the private file cannot be atomically replaced or synced.
        """
        self._require_active()
        payload = PROJECTION.validate_python(value, strict=True)
        replace_checkpoint(self.folder, name, payload)

    def append(
        self,
        kind: str,
        *,
        data: dict[str, JsonValue] | None = None,
        turn: str | None = None,
        key: str | None = None,
    ) -> SessionEvent:
        """Durably append a checkpoint; repeating its kind and key returns the same event.

        Raises:
            HeinzelError: If the session is damaged, the key conflicts, or the envelope is oversized.
            OSError: If storage cannot be written.
            ValidationError: If the envelope is invalid.
        """
        self._require_active()
        payload = PROJECTION.validate_python({} if data is None else data, strict=True)
        with self.store._index(self.root, self.session) as index:  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - scoped writer
            row = index.execute("SELECT * FROM sessions WHERE session = ?", (self.session,)).fetchone()
            if row and row["problem"]:
                raise HeinzelError(str(row["problem"]))
            event = SessionEvent(
                seq=int(row["seq"]) + 1 if row else 1,
                ts=self.store.clock(),
                prev=row["hash"] if row else None,
                kind=kind,
                turn=turn,
                key=key,
                data=payload,
            )
            if key is not None:
                duplicate = index.execute(
                    "SELECT event FROM events WHERE session = ? AND kind = ? AND key = ?", (self.session, kind, key)
                ).fetchone()
                if duplicate:
                    original = SessionEvent.model_validate_json(duplicate["event"])
                    if encoded(original.data) != encoded(payload) or original.turn != turn:
                        msg = "This checkpoint key already identifies different data; use a new key for a new event"
                        raise HeinzelError(msg)
                    return original
            line = encoded(cast("JsonValue", event.model_dump(mode="json")))
            if len(line) > MAX_LINE:
                msg = "A session checkpoint is too large; put content in a turn body"
                raise HeinzelError(msg)
            projection = PROJECTION.validate_python(
                self.store.project(json.loads(row["projection"]) if row else {}, event)
            )
            append_line(self.folder, "session.jsonl", line)
            self.store._insert(  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - scoped writer
                index, self.session, event
            )
            self.store._insert_line(  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - scoped writer
                index, self.session, event.seq, hashlib.sha256(line).hexdigest(), line
            )
            info = os.stat("session.jsonl", dir_fd=self.folder, follow_symlinks=False)
            self.store._save_head(  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - scoped writer
                index,
                self.session,
                SessionRead(events=[event], hashes=[hashlib.sha256(line).hexdigest()]),
                projection,
                info,
            )
        _REMEMBERED.appended(self.store.root, self.session, line, info)  # only now does the index know it on disk
        TAILS.appended(self.store.root, self.session, line, info)
        if (told := getattr(self.store, "told", None)) is not None:  # a store from before an update has none
            told(self.session, kind)
        return event

    def append_body(self, turn: str, value: JsonValue) -> str:
        """Append opaque conversation JSON to a private turn body and return its complete content hash.

        Raises:
            HeinzelError: If the writer, id or file is unsafe.
            OSError: If storage cannot be read or written.
        """
        self._require_active()
        identifier(turn)
        with child(self.folder, "turns", create=True) as folder:
            with contextlib.suppress(FileNotFoundError):
                self.body(turn)
            append_line(folder, f"{turn}.jsonl", encoded(JSON_VALUE.validate_python(value, strict=True)))
            descriptor = open_file(folder, f"{turn}.jsonl", os.O_RDONLY)
            with os.fdopen(descriptor, "rb") as handle:
                return hashlib.file_digest(handle, "sha256").hexdigest()

    def body(self, turn: str, *, expected_hash: str | None = None) -> list[JsonValue]:
        """Read a turn's conversation records; an expired body is an explicit missing file.

        Raises:
            HeinzelError: If the writer, id or file is unsafe, or the body is incomplete.
            OSError: If the body is absent or cannot be read.
        """
        self._require_active()
        return _read_body(self.folder, turn, expected_hash)

    def remove(self) -> None:
        """Remove this whole session for good: spine, bodies, checkpoints and index rows; the writer ends here.

        The folder is first renamed to a hidden name the index ignores, then its index rows go, then the folder.
        Each step is a no-op when already done, so after a crash the caller resumes by opening a writer again
        (which recreates an empty folder) and removing it once more. A writer that waited for this lock refuses.

        Raises:
            HeinzelError: If the writer is no longer active, or the index can't be rewritten now.
            OSError: If the private storage cannot be changed.
        """
        self._require_active()
        hidden = _removed_name(self.session)
        _purge(self.root, hidden)
        os.rename(self.session, hidden, src_dir_fd=self.root, dst_dir_fd=self.root)
        os.fsync(self.root)
        try:
            with self.store._index(self.root) as index:  # pyright: ignore[reportPrivateUsage]  # noqa: SLF001 - scoped writer
                for table in ("sessions", "events", "event_lines"):
                    index.execute(f"DELETE FROM {table} WHERE session = ?", (self.session,))  # noqa: S608 - fixed names
                index.commit()
                # Rewrite the file so no page written before secure deletion still holds this session's lines.
                index.execute("VACUUM")
        except sqlite3.Error as exc:  # rewriting needs as much room again
            msg = "Its record can't be removed yet; check the free space on this computer"
            raise HeinzelError(msg) from exc
        _purge_quarantined_indexes(self.root)
        _purge(self.root, hidden)
        self.active = False
