"""What else is asked of the shared folder: whether hz keeps lists there, and whether a file lies in it.

A file of its own, which no published hz has loaded (ADR 0180): `_shared_space` of an older hz, still
in memory after an update, lacks these.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._models",
]

import contextlib
from pathlib import Path

from heinzel import Config
from heinzel.modules.heinzel._models import HeinzelSettings


def lists_wanted() -> bool:
    """Whether hz keeps the lists beside the notes (`_okf_lists`)."""
    settings = Config.load(Path.home()).settings(HeinzelSettings, "heinzel")
    return getattr(settings, "note_lists", True)  # the settings of an older hz in memory do not know it


def lies_in(file: Path, folder: Path) -> Path | None:
    """The folder above `file` that is `folder`, by whatever name; None if it lies elsewhere."""
    for above in file.parents:
        with contextlib.suppress(OSError):
            if above.samefile(folder):
                return above
    return None
