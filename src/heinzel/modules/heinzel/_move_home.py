"""What a move does to a real Heinzel, on the side it leaves and on the side it comes to (ADR 0225).

`Leaving` lets it stand still, packs its things and lets it go or go on. `Arriving` checks what came as a whole, before
anything of it is kept, and lets it live here. Each act can be done any number of times: after a power cut it is done
again from its beginning.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._context",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._move_gave",
    "heinzel.modules.heinzel._move_letters",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._move_notes",
    "heinzel.modules.heinzel._move_record",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._this_workspace",
]

import contextlib
import os
import shutil
from collections.abc import Callable, Generator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, override

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionStore
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._at_work import nobody_at_work
from heinzel.modules.heinzel._between_store import Store
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._context import first_unanswered
from heinzel.modules.heinzel._helper_record import known as helpers_of
from heinzel.modules.heinzel._job_records import ANSWERED, CREW, ENDED, STARTED, TAKEN, facts_of, outcome_of
from heinzel.modules.heinzel._move_gave import gave
from heinzel.modules.heinzel._move_letters import Letters
from heinzel.modules.heinzel._move_luggage import (
    HEAD,
    Luggage,
    Maker,
    Part,
    Place,
    Source,
    first_line,
    named,
    pack,
    packed,
    part_of,
    place_in,
    unpack,
)
from heinzel.modules.heinzel._move_marks import MOVED, MOVES, leaves_by
from heinzel.modules.heinzel._move_notes import OwnNotes
from heinzel.modules.heinzel._move_record import (
    goes_on_with,
    owner_of,
    put_in_place,
    raw_of,
    read_whole,
    write_beside,
)
from heinzel.modules.heinzel._moves import Arrives, Goes, NobodyWaitsError
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._this_workspace import workspace_name
from heinzel.services.core import _jobs_changed
from heinzel.services.core._private_control import private_directory

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._move_store import MoveStore

_SPARE: Final = 1024**3
"""Bytes that stay free on the disk after its things are here."""
_STORES: Final[tuple[Place, Place]] = ("main", "control")
_TEXTS: Final[dict[Place, Place]] = {"main": "main-text", "control": "control-text"}
_ENDINGS: Final = (".pdf", ".jpg", ".txt", ".csv", ".words", ".whole")


def _nothing(_before: "dict[str, JsonValue]", _event: SessionEvent) -> "dict[str, JsonValue]":
    return {}


class _Home:
    """What both sides know of this workspace."""

    def __init__(self, kernel: "Kernel", folder: Path) -> None:
        """`folder`: where the moves keep what is on its way."""
        self._kernel, self._crud, self._folder = kernel, kernel.resolve(SessionCrud), folder

    def _store(self, place: str) -> SessionStore:
        # Only its folder and its locks are used; what stands in it is read and written by the repository.
        return self._crud.repository.owner_store(place, _nothing, "place-only")

    def _who(self) -> "dict[str, JsonValue]":
        repository = self._crud.repository
        return {"owner": repository.principal_id, "origin": repository.authentication}

    def _events(self, heinzel: str) -> list[SessionEvent]:
        return self._crud.repository.control_read(heinzel).events

    def _things(self, heinzel: str) -> Path:
        return ThingJournal(self._crud, heinzel).above() / heinzel

    def _tell(self) -> None:
        _jobs_changed.tell(self._kernel.settings.state_dir)


class Leaving(_Home, Goes):
    """A Heinzel of this workspace that leaves."""

    def _file(self, move: str) -> Path:
        return self._folder / f"{move}.leaves"

    @override
    def stand_still(self, heinzel: str, move: str) -> bool:
        repository = self._crud.repository
        # A helper lost with its process is written down as that by this look: at the new home nobody could tell.
        if any(each.ended is None for each in helpers_of(repository, self._kernel.settings.state_dir, heinzel)):
            return False
        try:
            with (
                repository.main_writer(heinzel),
                nobody_at_work(self._crud, heinzel) as alone,
                repository.mover_writer(heinzel) as writer,
            ):
                events = self._events(heinzel)
                if leaves_by(events) == move:
                    return True
                _not_retired(events)
                if not alone or _busy(events):
                    return False
                writer.append("heinzel.retired", key=f"leaves-{move}", data={MOVES: move, **self._who()})
        except HeinzelError as exc:
            if getattr(exc, "busy", False):
                return False
            raise
        self._tell()
        Commands(self._kernel, self._crud, heinzel).end_all("moved")
        return True

    @override
    def pack(self, heinzel: str, move: str) -> tuple[str, int]:
        private_directory(self._folder)
        parts, sources = list[Part](), list[Source]()

        def add(place: Place, name: str, source: Source) -> None:
            parts.append(part_of(place, name, source))
            sources.append(source)

        for place in _STORES:
            folder = self._store(place).root / heinzel
            add(place, "session.jsonl", raw_of(folder))
            for path in _files(folder / "turns", (".jsonl",)):
                add(_TEXTS[place], path.name, path)
        for path in _files(self._things(heinzel), _ENDINGS):
            add("thing", path.name, path)
        own = OwnNotes(self._kernel)
        notes = own.of(heinzel)
        for note in notes:
            text, versions = own.files(note)
            add("note", f"{note.note}.md", text)
            for name, version in versions.items():
                add("version", name, version)
        for name, letter in Letters(self._crud).of(heinzel).items():
            add("message", name, letter)
        head = Luggage(
            form=1,
            move=move,
            heinzel=heinzel,
            name=profile_of(self._crud, heinzel).name,
            home=workspace_name(self._kernel.settings.state_dir),
            packed_at=datetime.now(UTC),
            made_by=self._maker(heinzel),
            notes=notes,
            parts=parts,
        )
        return pack(head, sources, self._file(move))

    def _maker(self, heinzel: str) -> Maker | None:
        """In whose chat it was made: a record of that Heinzel says so, or its own when it moved before.

        Without its name where that may repeat what it had read: at the new home nobody can find that out any more.
        """
        for each in self._events(heinzel):
            if each.kind == MOVED and isinstance(made := each.data.get("made_by"), dict):
                return Maker.model_validate(made)
        for head in self._crud.repository.heads():
            with contextlib.suppress(HeinzelError, OSError):
                for each in self._events(head.session):
                    if (each.kind == ANSWERED and each.data.get("made") == heinzel) or (
                        each.kind == CREW and each.data.get("other") == heinzel and each.data.get("did") == "made"
                    ):
                        return Maker(heinzel=head.session, name=self._name_told(head.session))
        return None

    def _name_told(self, heinzel: str) -> str:
        """Its name, unless that may repeat what it had read, or can't be read now."""
        with contextlib.suppress(HeinzelError, OSError):
            if ("", "name") not in withheld(self._crud, heinzel):
                return profile_of(self._crud, heinzel).name
        return ""

    @override
    def piece(self, move: str, at: int, most: int) -> bytes:
        try:
            descriptor = os.open(self._file(move), os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            msg = "Its things are not packed"
            raise HeinzelError(msg) from None
        try:
            return os.pread(descriptor, most, at)
        finally:
            os.close(descriptor)

    @override
    def goes_on(self, heinzel: str, move: str) -> None:
        with self._crud.repository.mover_writer(heinzel) as writer:
            if leaves_by(self._events(heinzel)) == move:
                writer.append("heinzel.restored", key=f"stays-{move}", data={MOVES: move, **self._who()})
        self._tell()

    @override
    def lives(self, heinzel: str, move: str, connection: str, there: str) -> str:
        between = self._between_store().connection(connection)
        name = between.name if between is not None else ""
        Letters(self._crud).leave(move, heinzel, connection, name)
        file = self._file(move)
        kept = OwnNotes(self._kernel).leave(
            first_line(file).notes, lambda note: packed(file, "note", f"{note.note}.md"), name or "its new home"
        )
        titles = " and ".join(f"“{each}”" for each in kept)
        return f"What was written into its notes while it moved is here, in {titles}" if kept else ""

    def _between_store(self) -> Store:
        return Store(self._kernel.settings.state_dir)

    @override
    def unpack(self, move: str) -> None:
        self._file(move).unlink(missing_ok=True)


def _busy(events: list[SessionEvent]) -> bool:
    """Whether somebody waits for an answer of it, or one of its runs goes on."""
    ended, now = {each.key for each in events if each.kind == ENDED}, datetime.now(UTC)
    return first_unanswered(events) is not None or any(
        each.kind == STARTED and each.key not in ended and outcome_of(each, None, now) == "running" for each in events
    )


def _not_retired(events: list[SessionEvent]) -> None:
    """Let only one go that works here.

    Raises:
        HeinzelError: If its person retired it.
    """
    if is_retired(events):
        msg = "This Heinzel is retired"
        raise HeinzelError(msg)


def _files(folder: Path, endings: tuple[str, ...]) -> list[Path]:
    """The plain files of a folder with one of these endings; none when there is no folder."""
    try:
        with os.scandir(folder) as entries:
            names = [
                each.name
                for each in entries
                if each.is_file(follow_symlinks=False) and not each.name.startswith(".") and each.name.endswith(endings)
            ]
    except FileNotFoundError:
        return []
    return [folder / name for name in sorted(names)]


def _head_of(folder: Path) -> Luggage:
    """What was laid out here, as its first line said it.

    Raises:
        HeinzelError: If nothing was.
    """
    try:
        return Luggage.model_validate_json((folder / HEAD).read_bytes())
    except (OSError, ValidationError):
        msg = "The things of this Heinzel are not laid out"
        raise HeinzelError(msg) from None


@contextlib.contextmanager
def _opened(folder: Path) -> Generator[int]:
    """A folder, to wait until the disk has what was put into it.

    Yields:
        It, open.
    """
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


class Arriving(_Home, Arrives):
    """A Heinzel that comes to live here."""

    def __init__(self, kernel: "Kernel", folder: Path, store: "MoveStore") -> None:
        """`store`: what was said about the move that brings it."""
        super().__init__(kernel, folder)
        self._moves = store

    def _file(self, move: str) -> Path:
        return self._folder / f"{move}.comes"

    def _laid_out(self, move: str) -> Path:
        return self._folder / f"{move}.things"

    @override
    def room(self, size: int) -> bool:
        private_directory(self._folder)
        return shutil.disk_usage(self._folder).free > 3 * size + _SPARE

    @override
    def have(self, move: str) -> int:
        try:
            return self._file(move).stat(follow_symlinks=False).st_size
        except FileNotFoundError:
            return 0

    @override
    def add(self, move: str, at: int, piece: bytes) -> None:
        private_directory(self._folder)
        descriptor = os.open(self._file(move), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "r+b") as handle:
            if os.fstat(handle.fileno()).st_size != at:
                return  # another visit was quicker
            handle.seek(at)
            handle.write(piece)
            handle.flush()
            os.fsync(handle.fileno())

    @override
    def make(self, move: str, sealed: str, connection: str) -> str:
        head = self._lay_out(move, sealed)
        folder = self._laid_out(move)
        OwnNotes(self._kernel).check(head.notes, head.heinzel, folder)
        Letters(self._crud).check(head.heinzel, folder)
        return head.heinzel

    def _lay_out(self, move: str, sealed: str) -> Luggage:
        """Unpack its things, and write beside them how its records go on here.

        Raises:
            HeinzelError: If anything of them is not as it should be.
        """
        coming, folder = self._moves.coming(move), self._laid_out(move)
        head = unpack(self._file(move), sealed, folder)
        if coming is None or head.heinzel != coming.heinzel or head.move != move:
            msg = "These are not the things of the Heinzel that wants to come"
            raise HeinzelError(msg)
        self._check_records(head, folder)
        self._check_files(head, folder)
        return head

    @override
    def works(self, heinzel: str, move: str) -> bool:
        if heinzel not in self._known():
            return False
        events = self._events(heinzel)
        return leaves_by(events) is None and any(
            each.kind == MOVED and each.data.get("move") == move for each in events
        )

    def _check_records(self, head: Luggage, folder: Path) -> None:
        """Read both records from their first entry to their last, and write beside them how they go on here.

        Raises:
            HeinzelError: If anything of them is not as it should be.
        """
        came = {place: read_whole(folder / place) for place in _STORES}
        was, now = owner_of(came["main"].events), self._crud.repository.principal_id
        if leaves_by(came["control"].events) != head.move:
            msg = "It did not stand still when its things were packed"
            raise HeinzelError(msg)
        if self._crud.repository.was_deleted(head.heinzel):
            msg = "It was deleted for good there, so it can't go back there"
            raise HeinzelError(msg)
        known = head.heinzel in self._known()
        for place, read in came.items():
            stands = self._store(place).root / head.heinzel
            here = (self._read(place, head.heinzel) if known else None) or ([], None)
            new = goes_on_with(here[0], read.events, was, now)
            write_beside(raw_of(stands) if known else b"", here[1], new, folder / f"{place}.new")

    def _known(self) -> Sequence[str]:
        return self._crud.repository.reserved_session_ids()

    def _read(self, place: str, heinzel: str) -> tuple[list[SessionEvent], str | None]:
        repository = self._crud.repository
        read = repository.main_read(heinzel) if place == "main" else repository.control_read(heinzel)
        if place == "control" and read.events and leaves_by(read.events) is None:
            msg = "This Heinzel lives here already"
            raise HeinzelError(msg)
        return read.events, read.hashes[-1] if read.hashes else None

    def _check_files(self, head: Luggage, folder: Path) -> None:
        """Nothing that stands here is written over by another text of the same name.

        Raises:
            HeinzelError: If it would be.
        """
        for place, target in self._targets(head):
            for name in named(head, place):
                there = target / name
                if there.exists() and there.read_bytes() != place_in(folder, place, name).read_bytes():
                    msg = "Another text stands here under the same name"
                    raise HeinzelError(msg)

    def _targets(self, head: Luggage) -> list[tuple[Place, Path]]:
        return [
            *((_TEXTS[place], self._store(place).root / head.heinzel / "turns") for place in _STORES),
            ("thing", self._things(head.heinzel)),
        ]

    @override
    def begin(self, heinzel: str, move: str, may: Callable[[], bool]) -> None:
        folder, repository = self._laid_out(move), self._crud.repository
        try:
            head = _head_of(folder)
        except HeinzelError:
            works, coming = self.works(heinzel, move), self._moves.coming(move)
            if works and not self._file(move).exists():
                return  # all of it is done, and what it came with is gone
            sealed = (coming.sealed if coming is not None else None) or ""
            head = unpack(self._file(move), sealed, folder) if works else self._lay_out(move, sealed)
        with contextlib.ExitStack() as locks:
            for place in _STORES:
                locks.enter_context(self._store(place).writer(heinzel, wait=True))
            for place, target in self._targets(head):
                self._put(folder, head, place, target)
            repository.take_in(heinzel, move)
            for place in _STORES:
                put_in_place(folder / f"{place}.new", self._store(place).root, heinzel)
        try:
            self._bring_the_rest(head, folder)
        finally:  # whatever is wrong with a note, it lives here; the next visit tries the rest again
            self._goes_on_here(head, may)
        self._close(folder, move)

    def _bring_the_rest(self, head: Luggage, folder: Path) -> None:
        Letters(self._crud).bring(head.move, head.heinzel, self._connection(head.move), head.home, folder)
        OwnNotes(self._kernel).bring(head.notes, folder)

    def _put(self, folder: Path, head: Luggage, place: Place, target: Path) -> None:
        if not (names := list(named(head, place))):
            return
        for each in reversed([target, *target.parents][:2]):
            private_directory(each)
        for name in names:
            source = place_in(folder, place, name)
            if source.exists():
                source.replace(target / name)
        with _opened(target) as descriptor:
            os.fsync(descriptor)

    def _connection(self, move: str) -> str:
        coming = self._moves.coming(move)
        return coming.connection if coming is not None else ""

    def _goes_on_here(self, head: Luggage, may: Callable[[], bool]) -> None:
        """Say in its record that it lives here now, and let it work."""
        with self._crud.repository.mover_writer(head.heinzel):
            events = self._events(head.heinzel)
            if leaves_by(events) != head.move:
                return  # it was begun before
            sealed = self._moves.coming(head.move)
            data: dict[str, JsonValue] = {
                "move": head.move,
                "from": head.home,
                "to": workspace_name(self._kernel.settings.state_dir),
                "sealed": sealed.sealed if sealed is not None else None,
                "made_by": head.made_by.model_dump(mode="json") if head.made_by is not None else None,
                "gave": gave(self._crud, head.heinzel, events),
            }
            marks: list[tuple[str, str, dict[str, JsonValue]]] = [(MOVED, f"moved-{head.move}", data)]
            if facts_of(events).access is not None:  # said once more in a word that an older hz knows
                marks.append((TAKEN, f"moved-{head.move}", self._who()))
            marks.append(("heinzel.restored", f"came-{head.move}", {MOVES: head.move, **self._who()}))
            self._mark(head.heinzel, marks, self._laid_out(head.move) / "begins.new", may)
        self._tell()

    def _mark(
        self,
        heinzel: str,
        marks: "Sequence[tuple[str, str, dict[str, JsonValue]]]",
        beside: Path,
        may: Callable[[], bool],
    ) -> None:
        """Write all marks at one stroke, for half of them would shut its way here for good; the caller holds its lock.

        Raises:
            NobodyWaitsError: If it may not begin any more. Then none of them stands.
        """
        store, read = self._store("control"), self._crud.repository.control_read(heinzel)
        new = [
            SessionEvent(seq=read.events[-1].seq + number, ts=store.clock(), kind=kind, key=key, data=data, prev=None)
            for number, (kind, key, data) in enumerate(marks, 1)
        ]
        write_beside(raw_of(store.root / heinzel), read.hashes[-1], new, beside)
        if not may():  # with the next line it works; the disk may have kept this waiting, or the computer slept
            raise NobodyWaitsError
        put_in_place(beside, store.root, heinzel)

    def _close(self, folder: Path, move: str) -> None:
        """Keep both records as they came, byte for byte."""
        closed = self._folder / "closed"
        private_directory(closed)
        for place in _STORES:
            source = folder / place / "session.jsonl"
            if source.exists():
                source.replace(closed / f"{move}.{place}.jsonl")

    @override
    def drop(self, move: str) -> None:
        self._file(move).unlink(missing_ok=True)
        with contextlib.suppress(FileNotFoundError):
            shutil.rmtree(self._laid_out(move))
