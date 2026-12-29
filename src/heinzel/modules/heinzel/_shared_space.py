"""The one folder all Heinzels share with their person: `~/Heinzel`, with `Notes`, `Files` and `Skills` (ADR 0218).

It stands in plain sight in the person's home folder. An hz that keeps its data somewhere else, such as one that is
only tried out, has its shared folder in there: it must never write among what the person's own Heinzels keep.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._models",
]

import contextlib
from pathlib import Path
from typing import Final

from heinzel import Config, Settings
from heinzel.modules.heinzel._models import HeinzelSettings

NAME: Final = "Heinzel"
NOTES: Final = "Notes"
"""The linked notes and the page of each Heinzel; only hz's note tools and the person write there."""
FILES: Final = "Files"
"""Whatever else Heinzels make."""
SKILLS: Final = "Skills"
"""How things are done, a folder for each skill (ADR 0237); only hz's skill tools and the person write there."""
_FOLDERS: Final = ("data_dir", "state_dir")


def shared_folder(settings: Settings) -> Path:
    """Where the shared space of this hz is: as the person chose it, else in their home folder.

    `settings`: those of the kernel. Nothing is made here.
    """
    chosen = Config.load(Path.home()).settings(HeinzelSettings, "heinzel").shared_folder
    if chosen is not None:
        return chosen.expanduser()
    return Path.home() / NAME if _in_its_usual_place(settings) else settings.data_dir / NAME


def lists_wanted() -> bool:
    """Whether hz keeps the lists beside the notes (`_okf_lists`)."""
    return Config.load(Path.home()).settings(HeinzelSettings, "heinzel").note_lists


def lies_in(file: Path, folder: Path) -> Path | None:
    """The folder above `file` that is `folder`, by whatever name; None if it lies elsewhere."""
    for above in file.parents:
        with contextlib.suppress(OSError):
            if above.samefile(folder):
                return above
    return None


def _in_its_usual_place(settings: Settings) -> bool:
    """Whether hz keeps its data where it always does on this computer."""
    usual = {name: Settings.model_fields[name].get_default(call_default_factory=True) for name in _FOLDERS}
    return all(Path(getattr(settings, name)).expanduser() == Path(place) for name, place in usual.items())


__all__ = ["FILES", "NAME", "NOTES", "SKILLS", "lies_in", "lists_wanted", "shared_folder"]
