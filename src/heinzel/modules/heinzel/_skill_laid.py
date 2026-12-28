"""The copy of the skills that programs read: a folder for each, laid out by hz (ADR 0237).

It holds only what counts and is made anew only where something is different. Whoever calls holds the list alone
(`_skill_list`). A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_folder",
]

import json
import shutil
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from heinzel.modules.heinzel._skill_folder import SkillFolder
from heinzel.services.core._private_control import private_directory, private_write

if TYPE_CHECKING:
    from heinzel.modules.heinzel._skill_records import Kept

LAID: Final = "as-they-count"


def laid_out(own: Path, rows: Sequence[sqlite3.Row], version: "Callable[[str, int], Kept | None]") -> dict[str, Path]:
    """The folder of each skill in `rows`, by its name, as the version that counts has it."""
    wanted = {str(row["name"]): f"{row['id']} {row['version']} {row['print']}" for row in rows}
    laid, stands = own / LAID, own / f"{LAID}.json"
    try:
        before = cast("dict[str, str]", json.loads(stands.read_bytes()))
    except (OSError, ValueError):
        before = {}
    private_directory(laid)
    there = {name: mark for name, mark in before.items() if (laid / name).is_dir()}
    if there == wanted:
        return {name: laid / name for name in wanted}
    private_write(stands, "{}")  # when hz ends in the middle of it, all is laid out anew
    for each in list(laid.iterdir()):
        if there.get(each.name) != wanted.get(each.name):
            _away(each)
    done = dict[str, str]()
    for row in rows:
        name = str(row["name"])
        if there.get(name) != wanted[name]:
            kept = version(row["id"], row["version"])
            if kept is None:
                continue  # nobody can say what had the yes
            _lay(own, name, kept.files)
        done[name] = wanted[name]
    private_write(stands, json.dumps(done))
    return {name: laid / name for name in done}


def _lay(own: Path, name: str, files: Mapping[str, str]) -> None:
    """Make one copy beside and put it in its place whole."""
    beside = SkillFolder(own / f".{LAID}-new")
    _away(beside.root)
    beside.write(name, files)
    (beside.root / name).rename(own / LAID / name)
    _away(beside.root)


def _away(place: Path) -> None:
    if place.is_symlink() or place.is_file():
        place.unlink()
    else:
        shutil.rmtree(place, ignore_errors=True)


__all__ = ["LAID", "laid_out"]
