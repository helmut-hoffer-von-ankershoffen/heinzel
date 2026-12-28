"""Which skills the commands of a Heinzel can read (ADR 0237); `_skill_shared` has them for the person's own AI.

Both read a copy that hz makes of the version that has the yes, never the folder a person or a program may change at any
time. A command can start a program beside a skill. It gets a copy of its own, of what its Heinzel can use at that
moment: what is laid out, changed or brought in while it runs never reaches it. From 0.9.99rc88 on, an hz whose files
are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_folder",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._space_record",
]

from collections.abc import Mapping
from pathlib import Path

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._skill_folder import SkillFolder
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._space_record import STRANGER


def skills_for_commands(kernel: Kernel, session: str, outside: int, *, network: bool) -> dict[str, Mapping[str, str]]:
    """The files of each skill a command can read, by its name; nothing when there is none for it.

    `outside`: whose words it may read; a skill that was brought in is a stranger's. `network`: it could send what it
    reads, so it gets neither such a skill nor one that was written after reading something.
    """
    try:
        shelf = SkillShelf(kernel)
        meant = [
            each
            for each in shelf.for_(session)
            if not (each.source and (network or outside < STRANGER)) and not (network and each.after_reading)
        ]
        return {each.name: files for each in meant if (files := shelf.texts(each)) is not None}
    except (HeinzelError, OSError):
        return {}


def lay_for_a_command(place: Path, skills: Mapping[str, Mapping[str, str]]) -> None:
    """Put them into this folder, which is one command's alone; also when there is none, so that it can be listed.

    Raises:
        HeinzelError: If one can't be written.
        OSError: If the folder can't be made.
    """
    place.mkdir(mode=0o700)
    for name, files in skills.items():
        SkillFolder(place).write(name, files)


__all__ = ["lay_for_a_command", "skills_for_commands"]
