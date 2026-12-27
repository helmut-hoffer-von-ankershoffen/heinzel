"""Which skills the commands of a Heinzel can read (ADR 0237); `_skill_shared` has them for the person's own AI.

Both read a copy that hz makes of the version that has the yes, never the folder a person or a program may change at any
time. A command can start a program beside a skill. It only reads, and only what its Heinzel can use.
A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._space_record",
]

from pathlib import Path

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._space_record import STRANGER


def skills_for_commands(
    kernel: Kernel, session: str, outside: int, *, network: bool
) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    """Where the skills lie for a command, and what of it stays closed; nothing when there is none for it.

    `outside`: whose words it may read; a skill that was brought in is a stranger's. `network`: it could send what it
    reads, so it gets neither such a skill nor one that was written after reading something.
    """
    try:
        shelf = SkillShelf(kernel)
        open_ = {
            each.name
            for each in shelf.for_(session)
            if not (each.source and (network or outside < STRANGER)) and not (network and each.after_reading)
        }
        laid = shelf.lay_out() if open_ else {}
        closed = tuple(place.resolve() for name, place in laid.items() if name not in open_)
        return ((shelf.laid.resolve(),), closed) if open_ & set(laid) else ((), ())
    except (HeinzelError, OSError):
        return (), ()


def skills_place(kernel: Kernel) -> Path | None:
    """The folder a command finds them in, also when there is none for it; None when nobody is signed in."""
    try:
        return SkillShelf(kernel).laid
    except (HeinzelError, OSError):
        return None


__all__ = ["skills_for_commands", "skills_place"]
