"""Private self-chat ledger persistence (ADR 0160)."""

import fcntl
import json
import os
import threading
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from heinzel.services.core._durable_state import StateUnreadableError, load, lock_exclusive

MAX_LEDGER = 500
"""Most entries one part of a self-chat ledger keeps; the oldest go first."""


class SelfChatLedger:
    """A small private JSON file of string maps, changed under an exclusive lock across processes (ADR 0160).

    What went to chat and the thread of each Heinzel chat: the web app's process and the daemon's tick both use it.
    Each part keeps at most `MAX_LEDGER` entries. A file that can't be read reads as empty but refuses every change
    (`StateUnreadableError`, nothing is written); a damaged one is kept beside the new one (`_durable_state`). What a
    newer hz put there, a part not named here or an entry that is no text, is not used and stays word for word.
    """

    __module__ = "heinzel.kernel.session._self_chat"

    def __init__(self, directory: Path, name: str, parts: Sequence[str]) -> None:
        """Keep `name.json` under `directory` with these parts; nothing is written until something changes."""
        self.directory = directory
        self.path = directory / f"{name}.json"
        self._lock = directory / f"{name}.lock"
        self._parts = tuple(parts)
        self._newer: dict[str, object] = {}
        """What a newer hz put into the file, as last read under the lock: whole parts, and entries by part."""
        self._dropped = False

    def unread(self, part: str) -> dict[str, object]:
        """The entries of `part` this version can't read; ask inside `locked`.

        Whoever keeps refusals has to: one left out there would allow what a person refused.
        """
        held = self._newer.get(part)
        return dict(cast("dict[str, object]", held)) if part in self._parts and isinstance(held, dict) else {}

    def drop_unread(self, part: str, key: str) -> None:
        """Forget one of `unread` with the change being made inside `locked`: a person decided about it here."""
        if key in self.unread(part):
            cast("dict[str, object]", self._newer[part]).pop(key)
            self._dropped = True

    @contextmanager
    def locked(self, *, change: bool = False) -> Generator[dict[str, dict[str, str]]]:
        """The ledger under an exclusive lock; what the block changed in it is written back, a pure read writes nothing.

        With `change`, a file that can't be read refuses at once: the block has to find something before it can change
        it, and an empty ledger would tell it that there is nothing to do.

        Yields:
            Each part's entries by key.

        Raises:
            StateUnreadableError: If the file can't be read and the block means to change it, or did.
        """
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self._lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a") as handle:
            lock_exclusive(handle, "The chat ledger")
            try:
                refused: StateUnreadableError | None = None
                try:
                    state = self._read()
                except StateUnreadableError as error:  # a read still works (empty), a change is refused
                    if change:
                        raise
                    refused = error
                    state = self._empty()
                before = _entries(state)
                yield state
                if refused is not None and _entries(state) != before:
                    raise refused
                # A live ask checks the owner every poll: rewriting an unchanged file each time is needless I/O.
                if _entries(state) != before or self._dropped:
                    self._write(state)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _empty(self) -> dict[str, dict[str, str]]:
        return {part: {} for part in self._parts}

    def _read(self) -> dict[str, dict[str, str]]:
        self._newer, self._dropped = {}, False
        return load(
            self.path, f"The saved list {self.path.name}", self._parse, lambda: {part: {} for part in self._parts}
        )

    def _parse(self, text: str) -> dict[str, dict[str, str]]:
        data: object = json.loads(text)
        if not isinstance(data, dict):
            msg = "not a table"
            raise ValueError(msg)  # noqa: TRY004 - kept as damage by `load`
        state: dict[str, dict[str, str]] = {part: {} for part in self._parts}
        self._newer = {part: value for part, value in cast("dict[str, object]", data).items() if part not in state}
        for part in self._parts:
            value: object = cast("dict[str, object]", data).get(part)
            if isinstance(value, dict):
                entries = cast("dict[str, object]", value)
                state[part] = {key: entry for key, entry in entries.items() if isinstance(entry, str)}
                self._newer[part] = {key: entry for key, entry in entries.items() if not isinstance(entry, str)}
        return state

    def _write(self, state: dict[str, dict[str, str]]) -> None:
        bounded: dict[str, object] = dict(self._newer)
        for part in self._parts:
            newer = cast("dict[str, object]", self._newer.get(part, {}))
            bounded[part] = newer | dict(list(state[part].items())[-MAX_LEDGER:])
        partial = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}")
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(bounded, handle)
        partial.replace(self.path)


def _entries(state: dict[str, dict[str, str]]) -> list[tuple[str, list[tuple[str, str]]]]:
    """The ledger's entries in order: the order decides which entries the bound drops first."""
    return [(part, list(entries.items())) for part, entries in state.items()]
