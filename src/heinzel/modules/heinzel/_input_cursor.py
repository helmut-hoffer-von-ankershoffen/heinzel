"""Input wakes on `tracker.issues_updated`: a durable cursor per contract input, and deduplicated wakes (ADR 0021).

Each look fingerprints the rows it read by `(key, updated_at, state)`. The cursor keeps the newest `updated_at` seen
and the fingerprints at that instant, so a row that moved past it wakes the contract with cause `input`, once: the
dedupe key is `(contract, key, updated_at)`. A look records its wakes as pending in the same atomic write that moves
the cursor, and a wake leaves pending only when the caller acknowledges it, so a restart mid-look loses none and the
tracker read again repeats none. The first look of an input only sets the cursor: a new contract is not woken for
every row that already exists. `recheck` (5m to 7d) decides when to look; looking never wakes by itself.
"""

import contextlib
import json
import os
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

from heinzel.kernel import HeinzelError
from heinzel.kernel._logging import get_logger, log_event
from heinzel.services.core._durable_state import load
from heinzel.spec._duration import parse_duration

log = get_logger("heinzel.input")

FILENAME = "input-cursors.json"
WATCHED = "tracker.issues_updated"
"""The one read an input wake watches: its rows have a key, a state and when they last changed."""
RECHECK_MIN = timedelta(minutes=5)
RECHECK_MAX = timedelta(days=7)
KEEP_DONE = 1000
"""Acknowledged wakes kept per input for dedupe; older ones are behind the cursor and cannot come back."""


def parse_recheck(value: object) -> timedelta:
    """`5m` to `7d`, as an input's `recheck` is written.

    Raises:
        ValueError: If it is no duration or outside 5m to 7d.
    """
    span = parse_duration(value)
    if not RECHECK_MIN <= span <= RECHECK_MAX:
        msg = f"recheck {value!r} must be between 5m and 7d"
        raise ValueError(msg)
    return span


@dataclass(frozen=True, slots=True)
class Row:
    """One tracker row as the cursor fingerprints it."""

    key: str
    updated_at: datetime
    state: str

    @property
    def fingerprint(self) -> str:
        """`key|updated_at|state`: what moved when any of them changed."""
        return f"{self.key}|{self.updated_at.isoformat()}|{self.state}"


@dataclass(frozen=True, slots=True)
class InputWake:
    """A contract woken because one row of its input moved."""

    contract: str
    input: str
    key: str
    updated_at: datetime
    state: str
    cause: str = "input"

    @property
    def dedupe(self) -> str:
        """`contract|key|updated_at`: the same row at the same instant wakes a contract once."""
        return f"{self.contract}|{self.key}|{self.updated_at.isoformat()}"

    def as_json(self) -> dict[str, str]:
        """For the state file."""
        return {"key": self.key, "updated_at": self.updated_at.isoformat(), "state": self.state}


class InputCursors:
    """The cursors of every contract input in one state folder; one writer, the daemon's tick."""

    def __init__(self, directory: Path) -> None:
        """Keep the cursors in `directory/input-cursors.json`."""
        self._path = directory / FILENAME

    def due(self, contract: str, input_id: str, recheck: timedelta | None, now: datetime) -> bool:
        """Whether `recheck` allows another look now; without one, every tick looks."""
        last = self._entry(self._load(), contract, input_id).get("looked_at")
        return recheck is None or not isinstance(last, str) or now - datetime.fromisoformat(last) >= recheck

    def pending(self, contract: str, input_id: str) -> list[InputWake]:
        """The wakes recorded and not yet acknowledged, oldest first: a daemon stopped before handing them on."""
        entry = self._entry(self._load(), contract, input_id)
        return [self._wake(contract, input_id, item) for item in entry.get("pending", [])]

    def look(self, contract: str, input_id: str, rows: Iterable[Row], now: datetime) -> list[InputWake]:
        """Record what moved since the cursor; returns every wake still pending, earlier unacknowledged ones first.

        Raises:
            HeinzelError: If the state file cannot be written.
        """
        state = self._load()
        entry = self._entry(state, contract, input_id)
        seen = list(rows)
        cursor = entry.get("cursor")
        pending: list[dict[str, str]] = list(entry.get("pending", []))
        if isinstance(cursor, dict):
            known = {item["updated_at"] + "|" + item["key"] for item in pending} | set(entry.get("done", []))
            fresh = self._moved(cast("dict[str, Any]", cursor), seen)
            for row in fresh:
                wake = InputWake(contract, input_id, row.key, row.updated_at, row.state)
                if f"{wake.updated_at.isoformat()}|{wake.key}" not in known:
                    pending.append(wake.as_json())
                    known.add(f"{wake.updated_at.isoformat()}|{wake.key}")
        entry["cursor"] = self._advance(cast("dict[str, Any]", cursor) if isinstance(cursor, dict) else None, seen)
        entry["pending"] = pending
        entry["looked_at"] = now.isoformat()
        self._save(state)
        wakes = [self._wake(contract, input_id, item) for item in pending]
        log_event(log, "heinzel.input.look", outcome="ok", contract=contract, rows=len(seen), pending=len(wakes))
        return wakes

    def acknowledge(self, wake: InputWake) -> None:
        """The wake was handed on: it leaves pending and stays in the dedupe list.

        Raises:
            HeinzelError: If the state file cannot be written.
        """
        state = self._load()
        entry = self._entry(state, wake.contract, wake.input)
        mark = f"{wake.updated_at.isoformat()}|{wake.key}"
        entry["pending"] = [item for item in entry.get("pending", []) if f"{item['updated_at']}|{item['key']}" != mark]
        entry["done"] = [*[item for item in entry.get("done", []) if item != mark], mark][-KEEP_DONE:]
        self._save(state)

    @staticmethod
    def _moved(cursor: dict[str, Any], rows: list[Row]) -> list[Row]:
        at = datetime.fromisoformat(cursor["at"])
        prints = set(cursor.get("prints", []))
        return [row for row in rows if row.updated_at > at or (row.updated_at == at and row.fingerprint not in prints)]

    @staticmethod
    def _advance(cursor: dict[str, Any] | None, rows: list[Row]) -> dict[str, Any] | None:
        if not rows:
            return cursor
        newest = max(row.updated_at for row in rows)
        if cursor is not None and datetime.fromisoformat(cursor["at"]) > newest:
            return cursor  # a narrower read never moves the cursor back
        prints = {row.fingerprint for row in rows if row.updated_at == newest}
        if cursor is not None and datetime.fromisoformat(cursor["at"]) == newest:
            prints |= set(cursor.get("prints", []))
        return {"at": newest.isoformat(), "prints": sorted(prints)}

    @staticmethod
    def _wake(contract: str, input_id: str, item: dict[str, str]) -> InputWake:
        return InputWake(contract, input_id, item["key"], datetime.fromisoformat(item["updated_at"]), item["state"])

    @staticmethod
    def _entry(state: dict[str, Any], contract: str, input_id: str) -> dict[str, Any]:
        return cast("dict[str, Any]", state.setdefault(contract, {}).setdefault(input_id, {}))

    @property
    def path(self) -> Path:
        """The cursor file."""
        return self._path

    def _load(self) -> dict[str, Any]:
        """The cursors; a file that can't be read refuses the look (`StateUnreadableError`) and is left as it is."""
        return load(self._path, "The input cursors", self._parse, dict)

    @staticmethod
    def _parse(text: str) -> dict[str, Any]:
        data: object = json.loads(text)
        if not isinstance(data, dict):
            msg = "not a table"
            raise ValueError(msg)  # noqa: TRY004 - read as damage by `load`
        return cast("dict[str, Any]", data)

    def _save(self, state: dict[str, Any]) -> None:
        temporary = self._path.with_name(f".{FILENAME}.{secrets.token_hex(6)}")
        try:
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(state, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            Path(temporary).replace(self._path)  # one atomic step: the cursor and its pending wakes move together
        except OSError:
            msg = f"The input cursors in {self._path.parent} could not be saved"
            raise HeinzelError(msg) from None
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
