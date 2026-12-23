"""How the end of an answer is written down: one line in the history, and a save that is tried again for a moment.

A file of its own: a published hz that has replaced its files still holds its older `_attention_store` in memory, which
lacks these names (`tests/unit/cross_version_imports_test.py`).
"""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError
from heinzel.services.core._attention import Done

SAVE_FOR, SAVE_AGAIN = 2.0, 0.1
"""Seconds an approval tries to keep what became of it, and between two tries."""


def history(folder: Path, key: str, done: Done, via: str | None = None) -> None:
    """One line per finished object: its digest, how it ended and when, and who asked; no titles."""
    descriptor = os.open(folder / "attention-history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(
            json.dumps({"id": key, "kind": done.kind, "at": done.at, **({} if via is None else {"via": via})}) + "\n"
        )


def within_moments[T](save: Callable[[], T]) -> T:
    """What `save` gives, tried again for `SAVE_FOR` while the store can't be read or written.

    Raises:
        HeinzelError: If it still can't.
    """
    until = time.monotonic() + SAVE_FOR
    while True:
        try:
            return save()
        except HeinzelError:
            if time.monotonic() >= until:
                raise
        time.sleep(SAVE_AGAIN)
