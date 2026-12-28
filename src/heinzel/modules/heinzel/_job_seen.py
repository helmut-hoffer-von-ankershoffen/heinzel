"""What a person can see of a question before it is asked: each folder by its real path, and no hidden character.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._blanks",
]

import os

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._blanks import blanks_written_out
from heinzel.modules.heinzel._job_models import Access, MayFolder, NewHeinzel
from heinzel.spec._model import BaseModel
from heinzel.spec._unseen import show_unseen, without_unseen


def placed(access: Access) -> Access:
    """What it may use with every folder as the real path it leads to, for that is what the person approves."""
    may = [
        each.model_copy(update={"folder": os.path.realpath(os.path.expanduser(each.folder))})  # noqa: PTH111 - `~/` only
        if isinstance(each, MayFolder)
        else each
        for each in access.may
    ]
    return Access.model_validate({"may": [each.model_dump() for each in may]})


def seen[M: BaseModel](model: M) -> M:
    """`model` as the person can see all of it, without characters nobody sees.

    A folder is never changed: with such a character in it, it is refused.

    Raises:
        HeinzelError: If a folder holds a character nobody sees, or a text holds nothing else.
    """
    access = model if isinstance(model, Access) else model.access if isinstance(model, NewHeinzel) else Access()
    for may in access.may:
        if isinstance(may, MayFolder) and (shown := blanks_written_out(show_unseen(may.folder))) != may.folder:
            msg = f"This folder holds a character nobody sees, so it can't be approved: {shown}"
            raise HeinzelError(msg)
    try:
        return type(model).model_validate(without_unseen(model.model_dump(mode="json")))
    except ValidationError:
        msg = "A text holds only characters nobody sees; write it again"
        raise HeinzelError(msg) from None


__all__ = ["placed", "seen"]
