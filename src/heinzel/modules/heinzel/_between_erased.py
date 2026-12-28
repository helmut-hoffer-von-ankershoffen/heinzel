"""Notes the person deleted for good go in their other workspaces too (ADR 0218, ADR 0219).

A deleted note goes to the trash there, like here. One that is deleted for good must not lie there either. So its id
goes over as a record of its own kind, waits as long as the other workspace is off, and is done once that one says so.
It takes its copies away, also from its trash, and nothing else: only in the folder it keeps for this workspace.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_erase",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import fcntl
import hashlib
import json
import logging
import os
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Annotated, Final, override

from pydantic import Field, ValidationError

from heinzel import HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_models import Record, Taken, Wire
from heinzel.modules.heinzel._between_rounds import Cargo
from heinzel.modules.heinzel._between_store import Connection, Store
from heinzel.modules.heinzel._note_erase import erase_copies, erased
from heinzel.modules.heinzel._this_workspace import same_name, workspace_name

_EVENTS = get_logger("heinzel.between")
ERASED: Final = "erased"
AT_ONCE: Final = 200
"""Ids in one record."""
NOT_YET: Final = "It can't be deleted there now; it is tried again"
_NoteId = Annotated[str, Field(pattern=r"^n-[0-9a-z]{10}$")]


class Gone(Wire):
    """Which notes were deleted for good, by id alone."""

    notes: Annotated[list[_NoteId], Field(min_length=1, max_length=AT_ONCE)]


class Erasing:
    """What the notes know of that. This one stands for no notes: nothing is told, and no copy is deleted here."""

    def erased(self) -> Mapping[str, datetime]:
        """The notes of this workspace that were deleted for good, and when."""
        return {}

    def erase_copies(self, folder: str, notes: Iterable[str]) -> int:
        """Delete the copies of these in the folder of another workspace, and in its trash; how many went.

        Raises:
            HeinzelError: Always: the other side hears "not yet", never that they are gone.
        """
        del folder, notes
        raise HeinzelError(NOT_YET)


class NotesErasing(Erasing):
    """The same from the notes of this hz."""

    def __init__(self, kernel: Kernel) -> None:
        """Ask them only when it is needed."""
        self._kernel = kernel

    @override
    def erased(self) -> Mapping[str, datetime]:
        return erased(self._kernel)

    @override
    def erase_copies(self, folder: str, notes: Iterable[str]) -> int:
        if same_name(folder) == same_name(workspace_name(self._kernel.settings.state_dir)):
            return 0  # the notes of this workspace itself, which no other one deletes: there are no copies there
        return erase_copies(self._kernel, folder, notes)


class WithErased(Cargo):
    """What is handed over: the messages, and before them what was deleted for good."""

    def __init__(
        self, messages: Cargo, erasing: Erasing, store: Store, as_owner: Callable[[str], AbstractContextManager[None]]
    ) -> None:
        """`store`: what each workspace has confirmed; `as_owner`: a visit is no call of theirs, the notes are."""
        self._messages, self._erasing, self._store, self._as_owner = messages, erasing, store, as_owner
        self._too_old = set[str]()
        """The connections whose hz does not know this kind of record."""

    def problem(self, connection: Connection) -> str:
        """What the person has to do so that what is deleted for good goes there, too; empty when that is nothing."""
        if connection.id not in self._too_old:
            return ""
        return f"Notes you deleted for good are still there. Update hz on {connection.name}"

    def open_there(self, connection: Connection) -> dict[str, datetime]:
        """What that workspace has not confirmed yet, and when it was deleted here.

        Raises:
            HeinzelError: If the list can't be read now.
        """
        done = self._erasing.erased()
        if not done or not self._store.can_have_copies(connection):
            return {}
        confirmed = self._store.erased_there(connection.id)
        return {note: at for note, at in done.items() if note not in confirmed}

    @override
    def waiting(self, connection: Connection) -> Sequence[Record]:
        try:
            with self._as_owner(connection.id):
                still = sorted(self.open_there(connection).items(), key=lambda each: (each[1], each[0]))
        except HeinzelError as exc:
            log_event(_EVENTS, "between.erased.unread", level=logging.WARNING, problem=type(exc).__name__)
            still = []  # the messages go on; it is read again at the next visit
        records = list[Record]()
        for begin in range(0, len(still), AT_ONCE):
            part = still[begin : begin + AT_ONCE]
            notes = [note for note, _ in part]
            which = hashlib.sha256(json.dumps(notes).encode()).hexdigest()[:40]
            body = Gone(notes=notes).model_dump(mode="json")
            records.append(Record(id=f"erased-{which}", kind=ERASED, made=part[0][1].timestamp(), body=body))
        return [*records, *self._messages.waiting(connection)]

    @override
    def took(self, connection: Connection, record: Record, taken: Taken) -> None:
        if record.kind != ERASED:
            self._messages.took(connection, record, taken)
            return
        self._too_old.discard(connection.id)
        if taken.fate == "refused":
            if taken.why != NOT_YET:
                self._too_old.add(connection.id)
        else:
            self._store.erased_at(connection.id, Gone.model_validate(record.body).notes)

    @override
    def delayed(self, connection: Connection, why: str) -> None:
        self._messages.delayed(connection, why)

    @override
    def given_up(self, connection: Connection, why: str) -> None:
        self._messages.given_up(connection, why)

    @override
    def take(self, connection: Connection, record: Record) -> Taken:
        if record.kind != ERASED:
            return self._messages.take(connection, record)
        try:
            notes = Gone.model_validate(record.body).notes
            with _nobody_copies(self._store, connection):
                if connection.folder:
                    self._erasing.erase_copies(connection.folder, notes)
        except (HeinzelError, OSError, ValidationError):
            return Taken(id=record.id, fate="refused", why=NOT_YET)
        return Taken(id=record.id, fate="arrived")


@contextlib.contextmanager
def _nobody_copies(store: Store, connection: Connection) -> Generator[None]:
    """Hold off the visit that could just now write a copy it fetched before the note was deleted.

    Yields:
        Nothing.

    Raises:
        BlockingIOError: If one is on its way: the other side asks again.
    """
    path = store.lock(connection.id)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


__all__ = ["ERASED", "Erasing", "NotesErasing", "WithErased"]
