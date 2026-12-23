"""The damaged copies that were told already, by name, in a small file of their own beside the notices."""

import contextlib
import time
from collections.abc import Callable
from pathlib import Path

from heinzel import NoticeKind
from heinzel.services.core._durable_state import kept_copies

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


COPIES_EVERY = 60.0
"""Seconds between two looks for files hz set aside."""


class DamagedNotices:
    """One notice for each saved file hz set aside as damaged, wherever that happened: the copies are the memory.

    Looks at most once a minute, so listing notices stays as fast as it was; each copy is told once (its key), once per
    process at least, and once for good when its name could be written to the small file.
    """

    def __init__(self, *beside: Path) -> None:
        """Nothing told yet, no look made yet; `beside` are more folders, such as the data and config ones."""
        self._beside = beside
        self._looking = False
        self._told: set[str] = set()
        self._looked = float("-inf")

    def report(self, emit_once: Callable[..., bool], directory: Path) -> None:
        """Tell each copy below the state folder (the parent of `directory`) and the other folders not told yet."""
        if self._looking or time.monotonic() - self._looked < COPIES_EVERY:
            return
        self._looking, self._looked = True, time.monotonic()
        try:
            told = self._told | told_names(directory)
            copies = {copy for root in (directory.parent, *self._beside) for copy in kept_copies(root)}
            for copy in sorted(copies):
                name = f"{copy.parent.name}/{copy.name}"
                if name in told:
                    continue
                self._told.add(name)
                if emit_once(
                    NoticeKind.DOCTOR,
                    "A saved file was damaged",
                    f"{copy.name.split('.damaged-')[0]} could not be used, so hz started it new. The old file lies in "
                    f"{copy}.",
                    route="/",
                    command="hz system doctor",
                    key=f"damaged:{name}",
                ):
                    remember(directory, name)
        finally:
            self._looking = False
