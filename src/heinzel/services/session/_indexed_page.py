"""A page of a session from the index: every line is held to its hash and to the line before it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib
import os
import sqlite3

from pydantic import ValidationError

from heinzel.services.session._session_io import open_file
from heinzel.services.session._session_lines import MAX_LINE
from heinzel.spec._errors import HeinzelError
from heinzel.spec._session import SessionEvent, SessionRead


def _line_digest(raw: object, digest: object) -> str:
    if not isinstance(raw, bytes) or not isinstance(digest, str) or hashlib.sha256(raw).hexdigest() != digest:
        msg = "The indexed session event differs from its checkpoint; rebuild or repair it"
        raise HeinzelError(msg)
    return digest


def raw_lines(folder: int, result: SessionRead) -> list[bytes]:
    if not result.events:
        return []
    descriptor = open_file(folder, "session.jsonl", os.O_RDONLY)
    with os.fdopen(descriptor, "rb") as handle:
        lines: list[bytes] = []
        for digest in result.hashes:
            line = handle.readline(MAX_LINE + 1)
            if hashlib.sha256(line).hexdigest() != digest:
                msg = "The session changed during index rebuild; retry after it settles"
                raise HeinzelError(msg)
            lines.append(line)
        return lines


def _indexed_event(raw: str | bytes) -> SessionEvent:
    try:
        return SessionEvent.model_validate_json(raw)
    except (ValueError, ValidationError):
        msg = "The indexed session contains an invalid event; rebuild or repair it"
        raise HeinzelError(msg) from None


def page_anchor(
    index: sqlite3.Connection, session: str, position: tuple[int, str | None], anchor: tuple[int, str | None] | None
) -> tuple[int, str | None]:
    row = index.execute("SELECT seq, hash, problem FROM sessions WHERE session = ?", (session,)).fetchone()
    if row is None or row["problem"]:
        msg = "The session index is unavailable or needs repair"
        raise HeinzelError(msg)
    after, previous = position
    high, high_hash = anchor if anchor is not None else (int(row["seq"]), row["hash"])
    if type(high) is not int or not 0 <= after <= high <= int(row["seq"]):
        msg = "Invalid indexed session page"
        raise HeinzelError(msg)
    if (after == 0) != (previous is None) or (high == 0) != (high_hash is None):
        msg = "Invalid indexed session page"
        raise HeinzelError(msg)
    if high:
        found = index.execute(
            "SELECT digest, raw FROM event_lines WHERE session = ? AND seq = ?", (session, high)
        ).fetchone()
        if found is None or _line_digest(found["raw"], found["digest"]) != high_hash:
            msg = "The indexed session checkpoint differs; rebuild or repair the session"
            raise HeinzelError(msg)
    return high, high_hash


def page_events(
    index: sqlite3.Connection,
    session: str,
    position: tuple[int, str | None],
    anchor: tuple[int, str | None],
    limit: int,
) -> SessionRead:
    after, previous = position
    high, high_hash = anchor
    rows = index.execute(
        "SELECT event_lines.raw, event_lines.digest FROM events LEFT JOIN event_lines "
        "ON events.session = event_lines.session AND events.seq = event_lines.seq "
        "WHERE events.session = ? AND events.seq > ? AND events.seq <= ? ORDER BY events.seq LIMIT ?",
        (session, after, high, limit),
    ).fetchall()
    result = SessionRead()
    for item in rows:
        digest = _line_digest(item["raw"], item["digest"])
        event = _indexed_event(item["raw"])
        if event.seq != after + 1 or event.prev != previous:
            msg = "The indexed session chain differs; rebuild or repair the session"
            raise HeinzelError(msg)
        previous = digest
        after = event.seq
        result.events.append(event)
        result.hashes.append(previous)
    if after < high and len(rows) < limit:
        msg = "The indexed session is incomplete; rebuild or repair the session"
        raise HeinzelError(msg)
    if after == high and previous != high_hash:
        msg = "The indexed session checkpoint differs; rebuild or repair the session"
        raise HeinzelError(msg)
    if after < high:
        following = index.execute(
            "SELECT raw, digest FROM event_lines WHERE session = ? AND seq = ?", (session, after + 1)
        ).fetchone()
        if following is None:
            msg = "The indexed session is incomplete; rebuild or repair the session"
            raise HeinzelError(msg)
        _line_digest(following["raw"], following["digest"])
        next_event = _indexed_event(following["raw"])
        if next_event.seq != after + 1 or next_event.prev != previous:
            msg = "The indexed session chain differs; rebuild or repair the session"
            raise HeinzelError(msg)
    return result
