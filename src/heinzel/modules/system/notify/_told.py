"""The damaged copies that were told already, by name, in a small file of their own beside the notices."""

import contextlib
from pathlib import Path

TOLD_FILE = "damaged-told.txt"
"""The names of the damaged copies told already, one per line."""


def told_names(directory: Path) -> set[str]:
    """The names in the file; none when it can't be read now (the notice key and the process memory hold it back)."""
    with contextlib.suppress(OSError):
        return set((directory / TOLD_FILE).read_text(encoding="utf-8").split("\n"))
    return set()


def remember(directory: Path, name: str) -> None:
    """Add `name` to the file; a failure leaves the memory of the process only."""
    with contextlib.suppress(OSError):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (directory / TOLD_FILE).open("a", encoding="utf-8") as handle:
            handle.write(name + "\n")
