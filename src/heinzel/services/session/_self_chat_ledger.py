"""Private self-chat ledger persistence (ADR 0160)."""

import fcntl
import json
import os
import threading
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import cast

MAX_LEDGER = 500
"""Most entries one part of a self-chat ledger keeps; the oldest go first."""


class SelfChatLedger:
    """A small private JSON file of string maps, changed under an exclusive lock across processes (ADR 0160).

    What went to chat and the thread of each Heinzel chat: the web app's process and the daemon's tick both use it.
    Each part keeps at most `MAX_LEDGER` entries; a damaged file reads as empty.
    """

    __module__ = "heinzel.kernel.session._self_chat"

    def __init__(self, directory: Path, name: str, parts: Sequence[str]) -> None:
        """Keep `name.json` under `directory` with these parts; nothing is written until something changes."""
        self.directory = directory
        self.path = directory / f"{name}.json"
        self._lock = directory / f"{name}.lock"
        self._parts = tuple(parts)

    @contextmanager
    def locked(self) -> Generator[dict[str, dict[str, str]]]:
        """The ledger under an exclusive lock; what the block changed in it is written back, a pure read writes nothing.

        Yields:
            Each part's entries by key.
        """
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self._lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                state = self._read()
                before = _entries(state)
                yield state
                # A live ask checks the owner every poll: rewriting an unchanged file each time is needless I/O.
                if _entries(state) != before:
                    self._write(state)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)

    def _read(self) -> dict[str, dict[str, str]]:
        try:
            data: object = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        state: dict[str, dict[str, str]] = {part: {} for part in self._parts}
        if isinstance(data, dict):
            for part in self._parts:
                value: object = cast("dict[str, object]", data).get(part)
                if isinstance(value, dict):
                    state[part] = {str(k): str(v) for k, v in cast("dict[object, object]", value).items()}
        return state

    def _write(self, state: dict[str, dict[str, str]]) -> None:
        bounded = {part: dict(list(state[part].items())[-MAX_LEDGER:]) for part in self._parts}
        partial = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}")
        descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(bounded, handle)
        partial.replace(self.path)


def _entries(state: dict[str, dict[str, str]]) -> list[tuple[str, list[tuple[str, str]]]]:
    """The ledger's entries in order: the order decides which entries the bound drops first."""
    return [(part, list(entries.items())) for part, entries in state.items()]
