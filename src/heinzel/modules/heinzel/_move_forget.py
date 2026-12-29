"""A Heinzel that is deleted for good takes along what its moves left on this computer (ADR 0225).

A move keeps the records as they came, byte for byte, and what was packed until the last word is said. That goes. What
stays of a move is its number and the last word on it, without the name: the other workspace may still ask, and hears
the same.

It needs neither the record of the Heinzel nor a connection, and does no harm when it is done again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_store",
]

import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_store import FOLDER as BETWEEN
from heinzel.modules.heinzel._move_store import FOLDER, MoveStore

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

_LEAVES = "It is moving to another workspace. Let it stay here first, on its page, or delete it once it lives there"
_WAITS = (
    "It is moving, and the other workspace has not said yet whether it lives there. Delete it once that is said; if "
    "that workspace never comes back, cut the connection and take the Heinzel back on its page first"
)
_COMES = "It is moving here from another workspace; delete it once it has arrived"
_SAYS = {"asked": _LEAVES, "packed": _LEAVES, "settling": _WAITS, "coming": _COMES}


def moving(crud: "SessionCrud", session_id: str) -> str:
    """Why deleting it has to wait, and what its person can do; empty when it is not on its way now.

    Ask before anything of it goes, holding both writers of its record: a move that is asked for afterwards can't begin
    any more, because it needs both of them, too.

    Raises:
        HeinzelError: If that can't be read now.
    """
    store = _store(crud)
    how = store.moves_of(session_id).values() if store.begun else ()
    return next((_SAYS[each] for each in how if each), "")


def forget(crud: "SessionCrud", session_id: str) -> None:
    """Remove all that the moves of this Heinzel left here.

    Raises:
        HeinzelError: If it is on its way now, or something can't be removed; ask again.
    """
    store = _store(crud)
    if not store.begun:
        return
    for move in store.moves_of(session_id):
        with store.alone(move):
            how = store.moves_of(session_id)[move]
            if how == "asked":  # it never stood still for it, so nothing of it left
                store.step(move, "asked", time.time(), state="stays")
            elif how:
                raise HeinzelError(_SAYS[how])
            try:
                _remove(store.folder, move)
            except OSError as exc:
                msg = f"What a move of it left can't be removed now: {type(exc).__name__}"
                raise HeinzelError(msg) from exc
            store.nameless(move)


def _store(crud: "SessionCrud") -> MoveStore:
    state = Path(crud.repository.search_storage_id).resolve()  # the folder of its owner's hz
    return MoveStore(state / BETWEEN.parent / FOLDER)


def _remove(folder: Path, move: str) -> None:
    for each in (*folder.glob(f"{move}.*"), *(folder / "closed").glob(f"{move}.*")):
        if each.name == f"{move}.lock":
            continue  # held right now, and empty
        if each.is_dir() and not each.is_symlink():
            shutil.rmtree(each)
        else:
            each.unlink(missing_ok=True)


__all__ = ["forget", "moving"]
