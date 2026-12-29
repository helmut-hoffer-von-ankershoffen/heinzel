"""A chat that is deleted for good takes its commands along (ADR 0224).

What still runs is ended first. Then all goes that hz kept of them: what they were, what they printed, and their names
in the lists of changed files. The files themselves stay, for they are their person's; so does what they were before.

It needs neither the record of the chat nor its Heinzel, and does no harm when it is done again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_ending",
    "heinzel.modules.heinzel._command_keeper",
    "heinzel.modules.heinzel._command_kept",
    "heinzel.modules.heinzel._command_mark",
    "heinzel.modules.heinzel._repository_copy",
    "heinzel.modules.heinzel._space_record",
]

import json
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import TypeAdapter

from heinzel import HeinzelError
from heinzel.modules.heinzel import _folder_rehearsal
from heinzel.modules.heinzel._command_ending import FOLDER, STOPPING, alone, end, keeper_of
from heinzel.modules.heinzel._command_keeper import again
from heinzel.modules.heinzel._command_kept import forgotten
from heinzel.modules.heinzel._command_mark import end_inside
from heinzel.modules.heinzel._repository_copy import forget_copies
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._space_record import NOBODY, RECORDS

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

_SESSION: Final = TypeAdapter[str](SessionId)


def forget(crud: "SessionCrud", session_id: str) -> None:
    """End the commands of this chat and remove all hz knows of them, with what its runs in a folder left.

    Raises:
        HeinzelError: If one can't be ended or something can't be removed, so ask again later. The person reads it.
    """
    session = _SESSION.validate_python(session_id)
    state = Path(crud.repository.search_storage_id).resolve()  # the folder of its owner's hz
    if (state / FOLDER).is_dir():
        with alone(state / FOLDER):
            _remove(state / FOLDER / session)
    _folder_rehearsal.forget(state, session)
    for place in (state / RECORDS).glob("*/space.sqlite"):
        _blank(place, session)
    forget_copies(state, session)


def _remove(mine: Path) -> None:
    try:
        for place in mine.glob("c-*"):
            (place / "told").touch(mode=0o600)  # nobody wakes its Heinzel any more
            _end(place)
        if mine.exists():
            shutil.rmtree(mine, onexc=again)
        forgotten()
    except OSError as exc:
        msg = "What the commands of this chat left can't be removed now"
        raise HeinzelError(msg) from exc
    if mine.exists():
        msg = "Some of what the commands of this chat left can't be removed"
        raise HeinzelError(msg)


def _end(place: Path) -> None:
    """End one with all it started, and wait until its keeper has tidied up.

    The keeper then becomes the program that tells its Heinzel, which finds nothing to tell any more.

    Raises:
        HeinzelError: If something of it still runs.
    """
    if not (end(place, "retired").gone or end_inside(place.name)):
        msg = "A command of this chat can't be ended yet. If that stays so, restart this Mac"
        raise HeinzelError(msg)
    until = time.monotonic() + STOPPING
    while keeper_of(place) and (place / "home").exists() and time.monotonic() < until:
        time.sleep(0.03)


def _blank(place: Path, session: str) -> None:
    """Take this chat and its commands out of one list of changed files.

    Raises:
        HeinzelError: If the list can't be written.
    """
    try:
        with closing(sqlite3.connect(place, timeout=20, isolation_level=None)) as db:
            db.execute("PRAGMA secure_delete = ON")  # else the old lines stay in the file until they are written over
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT number, whose FROM changes WHERE instr(whose, ?) > 0", (session,)).fetchall()
            for number, whose in rows:
                left = [NOBODY if each[0] == session else each for each in json.loads(whose)]
                db.execute("UPDATE changes SET whose = ? WHERE number = ?", (json.dumps(left), number))
            db.execute("COMMIT")
    except (sqlite3.Error, ValueError) as exc:
        msg = "The list of changed files still names this chat and can't be written now"
        raise HeinzelError(msg) from exc


__all__ = ["forget"]
