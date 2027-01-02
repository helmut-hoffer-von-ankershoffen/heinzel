"""The files an answer made or changed: they stand beside it, can be opened, saved and undone (ADR 0232).

A command says which files are different once it has ended (`_space_record`). hz then keeps each of them as this answer
left it, as a thing of the talk (`_thing_journal`), for as long as the talk is kept. So what stands beside an answer
stays what it was, whatever becomes of the file. Undo is the one of the record: it brings back what the file was before,
also in a folder of the person that the Heinzel may change.

The path of a file comes from the journal alone; the page only names a line of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_folder",
]

import base64
import contextlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import Field, JsonValue, TypeAdapter, ValidationError

from heinzel import CurrentUser, HeinzelError, Kernel, Module, SessionEvent
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._move_marks import moved_at
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId, SessionMessage
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import KEPT_DAYS, STRANGER, Whose, not_written
from heinzel.modules.heinzel._thing_folder import GivenFolder, SharedFolder
from heinzel.modules.heinzel._thing_journal import CAME, MADE, ThingJournal, added
from heinzel.modules.heinzel._thing_models import (
    MOST_BYTES,
    Added,
    MadeFile,
    MadeVersion,
    SavedFile,
    Thing,
    ThingId,
    switched_on,
)
from heinzel.spec._model import BaseModel
from heinzel.spec._outside_files import file_id, file_name

if TYPE_CHECKING:
    from heinzel.modules.heinzel._space_record import Change

UNDONE: Final = "files.undone"
BACK: Final = "files.back"
HEADS: Final = frozenset({"web"})
_MOST: Final = 40
"""So many files of one command are noted."""
_KEPT: Final = 10
"""So many of them hz keeps as they are."""
_SHEETS: Final = frozenset({"xlsx", "xls", "ods", "numbers"})
"""The endings of files whose cells hz shows as a table."""
_LARGE: Final = 5 * 1024 * 1024
"""A picture or PDF larger than this is kept, and not looked into: nobody waits for that at the end of a command."""


class _Line(BaseModel):
    """One file that is different since a command."""

    number: int
    """Of the change, in the record of its folder."""
    folder: str
    """The person's folder it is in; empty for the shared one."""
    path: str
    what: Literal["made", "changed", "removed"]
    before: bool
    """Whether the record keeps what it was."""
    thing: str = ""
    outside: int = STRANGER
    """Whose words may be in it, as the record says."""


_LINES: Final = TypeAdapter(list[_Line])


@dataclass(frozen=True, slots=True)
class _Of:
    """A line, and where in the journal it stands."""

    id: str
    line: _Line
    at: datetime

    @property
    def file(self) -> tuple[str, str]:
        return self.line.folder, self.line.path

    @property
    def entry(self) -> int:
        """The number of its entry in the journal."""
        return int(self.id.partition("-")[0])


@dataclass(frozen=True, slots=True)
class Version:
    """A state in which a turn left a file."""

    number: int
    id: str
    thing: str
    """The thing of the talk hz keeps it as; empty if it was too large, or one of too many."""
    at: datetime
    now: bool = False
    """Whether nobody went to another one since, as far as hz did it."""


class MadeThings(ThingJournal):
    """The things of a talk, with those its Heinzel makes."""

    def keep(self, raw: bytes, name: str, turn: str, shows: bytes | None = None) -> Thing:
        """Keep a file as it is, and what hz can show of it; one hz can't look into is kept all the same.

        `shows`: what to look at in its place, such as the PDF hz drew of a letter. Its person saves `raw`.

        Raises:
            HeinzelError: If there is no room for it.
        """
        try:
            return self._keep(raw, name, turn, shows)
        except OSError as exc:
            raise HeinzelError(not_written(name, exc)) from exc

    def _keep(self, raw: bytes, name: str, turn: str, shows: bytes | None) -> Thing:
        own = file_id("made", self.session, self.digest(raw))
        if (there := next((each for each in self.all() if each.file == own), None)) is not None:
            return there
        if shows is not None:
            self.has_room(len(raw) + len(shows), name)
            with contextlib.suppress(fence.UnreadableError):
                self._store(self._whole(own), raw)
                rows = name.rpartition(".")[2].casefold() in _SHEETS
                return self.take(shows, name, "here", file=own, turn=turn, rows=rows)
        elif len(raw) <= _LARGE:
            with contextlib.suppress(fence.UnreadableError):
                thing = self.take(raw, name, "here", turn=turn)
                if thing.kind == "picture" and not self._whole(thing.file).is_file():
                    self._store(self._whole(thing.file), raw)  # hz draws a picture anew; saved it is the one made
                return thing
        about = Thing(
            file=own,
            name=file_name(name),
            kind="file",
            bytes=len(raw),
            came_from="here",
            came_at=datetime.now(UTC),
        )
        self.has_room(len(raw), about.name)
        self._store(self._whole(about.file), raw)
        with self._crud.repository.control_writer(self.session) as writer:
            said = about.model_dump(mode="json", exclude={"came_at"})
            self._write(writer, CAME, said, {"file": about.file}, turn=turn)
        return about

    def for_work(self, thing: Thing) -> bytes:
        """Bytes for a tool that can leave copies in shared folders.

        Raises:
            HeinzelError: If a copy would lose its AI destination.
        """
        if thing.expected_goes_to is not None or thing.expected_destination_id is not None:
            msg = "This picture is shared only with its named AI and cannot be copied to a shared folder."
            raise HeinzelError(msg)
        return self.whole(thing)

    def whole(self, thing: Thing) -> bytes:
        """The file as it came, or as it was made.

        Raises:
            HeinzelError: If it is no longer there.
        """
        place = self._whole(thing.file)
        return self._load(place) if place.is_file() else self.raw(thing)

    def _whole(self, file: str) -> Path:
        return self._folder() / f"{file}.whole"

    def lines(self, turn: str | None = None, events: Sequence[SessionEvent] | None = None) -> dict[str, list[_Of]]:
        """What each turn made and changed, in that order; `turn`: only this one."""
        found = dict[str, list[_Of]]()
        for event in self._events() if events is None else events:
            if event.kind != MADE or not event.turn or (turn is not None and event.turn != turn):
                continue
            try:
                lines = _LINES.validate_python(self._body(event).get("files", []))
            except ValidationError:
                continue
            here = found.setdefault(event.turn, [])
            here += [_Of(f"{event.seq}-{number}", line, event.ts) for number, line in enumerate(lines)]
        return found

    def made(self, turn: str, key: str, changes: "Iterable[tuple[Path, str, Change]]") -> None:
        """Write down what a turn of this talk made, changed and removed, and keep the files it left.

        `key`: one of its own for each command and each call, so that several in one turn all count.
        `changes`: each with the folder it was looked at in, and the person's name for that; empty for the shared one.
        """
        lines = list[_Line]()
        for folder, given, change in changes:
            if len(lines) == _MOST:
                break
            line = _Line(number=change.number, folder=given, path=change.path, what=change.what, before=change.before)
            line.outside = change.outside
            small = change.size is not None and change.size <= MOST_BYTES
            if change.what != "removed" and small and sum(bool(each.thing) for each in lines) < _KEPT:
                with contextlib.suppress(HeinzelError, OSError):
                    raw = (GivenFolder(given) if given else SharedFolder(folder)).read(change.path)
                    line.thing = self.keep(raw, change.path.rpartition("/")[2], turn).file
            lines.append(line)
        if not lines:
            return
        things = list(dict.fromkeys(each.thing for each in lines if each.thing))
        with self._crud.repository.control_writer(self.session) as writer:
            said: dict[str, JsonValue] = {"files": [each.model_dump(mode="json") for each in lines]}
            body = immutable_body(writer, "made", said, control=True)
            data: dict[str, JsonValue] = {"command": key, "things": [*things], **body.model_dump(mode="json")}
            writer.append(MADE, key=f"made-{key}", turn=turn, data=data)

    def beside_answers(self, turns: Iterable[str], events: Sequence[SessionEvent]) -> dict[str, list[MadeFile]]:
        """The files to show beside the answer of each of these turns."""
        wanted = set(turns)
        if not any(event.kind == MADE and event.turn in wanted for event in events):
            return {}
        here = {each.file: added(each) for each in self.all(events=events)}
        lines = self.lines(events=events)
        states = _states(lines, events)
        return {turn: [_shown(of, here, states) for of in _in_one(lines[turn])] for turn in lines if turn in wanted}

    def versions(self, folder: str, path: str) -> list[Version]:
        """Every state the turns of this talk left a file in, the oldest first; `folder`: empty for the shared one."""
        events = self._events()
        found = _states(self.lines(events=events), events).versions.get((folder, path), [])
        return list({each.number: each for each in found}.values())


@dataclass(slots=True)
class _States:
    """What became of every file of a talk."""

    moved: int
    """The entry it moved to this workspace with; a file of before is on another computer. 0: it never did."""

    versions: dict[tuple[str, str], list[Version]]
    """One for each line that left a file; the same content twice in a row has the same number."""
    undone: set[str]


def _states(lines: dict[str, list[_Of]], events: Sequence[SessionEvent]) -> _States:
    states = _States(moved_at(events), {}, set())
    every = {each.id: each for of in lines.values() for each in of}
    starts = dict[int, list[_Of]]()
    for each in every.values():
        starts.setdefault(each.entry, []).append(each)
    now = dict[tuple[str, str], int]()
    """The number of the version a file is now."""
    for event in events:
        for each in starts.get(event.seq, []):
            if each.line.what == "removed":
                now.pop(each.file, None)
                continue
            before = states.versions.setdefault(each.file, [])
            same = bool(before and each.line.thing) and before[-1].thing == each.line.thing
            number = before[-1].number + (not same) if before else 1
            before.append(Version(number, each.id, each.line.thing, each.at))
            now[each.file] = number
        if event.kind not in {UNDONE, BACK} or (of := every.get(str(event.data.get("made")))) is None:
            continue
        if event.kind == UNDONE:
            states.undone.add(of.id)
            now.pop(of.file, None)
        else:
            states.undone -= {each.id for each in every.values() if each.file == of.file}
            now[of.file] = next(each.number for each in states.versions[of.file] if each.id == of.id)
    for file, found in states.versions.items():
        states.versions[file] = [replace(each, now=each.number == now.get(file)) for each in found]
    return states


def _in_one(lines: Sequence[_Of]) -> list[tuple[_Of, _Of]]:
    """The first and the last of each file; one that was made and taken away again in the same answer is left out."""
    files = dict[tuple[str, str], tuple[_Of, _Of]]()
    for each in lines:
        name = (each.line.folder, each.line.path)
        files[name] = (files[name][0], each) if name in files else (each, each)
    return [(a, z) for a, z in files.values() if not (a.line.what == "made" and z.line.what == "removed")]


def _shown(of: tuple[_Of, _Of], here: dict[str, Added], states: _States) -> MadeFile:
    first, last = of
    every = states.versions.get(last.file, [])
    mine = [each for each in every if int(each.id.partition("-")[0]) <= int(last.id.partition("-")[0])]
    kept = [each for each in every if each.thing in here and int(each.id.partition("-")[0]) > states.moved]
    newest = {each.number: each for each in kept} if mine and mine[-1] == every[-1] else {}
    above, _, name = first.line.path.rpartition("/")
    top = Path(first.line.folder).name if first.line.folder else FILES
    young = datetime.now(UTC) - first.at < timedelta(days=KEPT_DAYS)
    return MadeFile(
        id=first.id,
        name=name,
        where=" / ".join([top, *filter(None, above.split("/"))]),
        what="made" if first.line.what == "made" else "removed" if last.line.what == "removed" else "changed",
        thing=here.get(last.line.thing),
        can_undo=first.line.what != "made" and first.line.before and young and first.entry > states.moved,
        undone=first.id in states.undone,
        version=mine[-1].number if mine else 1,
        versions=[MadeVersion(id=each.id, number=each.number, at=each.at, now=each.now) for each in newest.values()][
            ::-1
        ]
        if len(newest) > 1
        else [],
    )


def with_made(
    crud: SessionCrud, session: str, events: Sequence[SessionEvent], read: list[SessionMessage]
) -> list[SessionMessage]:
    """These messages, each answer with the files its turn made."""
    turns = [each.turn_id for each in read if each.role == "assistant" and each.turn_id]
    found = MadeThings(crud, session).beside_answers(turns, events) if turns else {}
    if not found:
        return read
    return [
        each.model_copy(update={"made": found[each.turn_id]})
        if each.role == "assistant" and each.turn_id in found
        else each
        for each in read
    ]


def _person_only(current: CurrentUser) -> None:
    try:
        from heinzel.modules.heinzel._job_operations import owner_only  # noqa: PLC0415 - an hz in memory loads this file

        owner_only(current)
    except HeinzelError:
        msg = "Only you open, save and undo what your Heinzels made, and no agent does it for you"
        raise HeinzelError(msg) from None


def _undo(kernel: Kernel, crud: SessionCrud, session: str, made: str) -> MadeFile:
    """Bring back what a file was before an answer.

    Raises:
        HeinzelError: If that is not kept, or was done already.
    """
    things = MadeThings(crud, session)
    events = crud.repository.control_read(session).events
    pairs = {first.id: turn for turn, lines in things.lines(events=events).items() for first, _ in _in_one(lines)}
    shown = (
        next((e for e in things.beside_answers({pairs[made]}, events)[pairs[made]] if e.id == made), None)
        if (made in pairs)
        else None
    )
    if shown is None or not shown.can_undo or not Commands.its_owners(kernel, crud):
        msg = f"What it was before is not kept; hz keeps it for {KEPT_DAYS} days, and only of files up to 10 MB"
        raise HeinzelError(msg)
    if shown.undone:
        return shown
    line = next(each.line for each in things.lines(pairs[made], events)[pairs[made]] if each.id == made)
    Commands(kernel, crud, session).restore(line.number, Path(line.folder) if line.folder else None)
    with crud.repository.control_writer(session) as writer:
        writer.append(UNDONE, turn=pairs[made], data={"made": made})
    return shown.model_copy(update={"undone": True})


def _back(kernel: Kernel, crud: SessionCrud, session: str, made: str) -> MadeVersion:
    """Make a file what it was after an earlier answer.

    Raises:
        HeinzelError: If that is not kept, or what is there now would be lost.
    """
    things = MadeThings(crud, session)
    of = next((each for lines in things.lines().values() for each in lines if each.id == made), None)
    if of is not None and of.entry <= moved_at(crud.repository.control_read(session).events):
        msg = "This file is on the computer where this Heinzel lived before; you can save it from here"
        raise HeinzelError(msg)
    if of is None or not of.line.thing or not Commands.its_owners(kernel, crud):
        msg = "This version is not kept"
        raise HeinzelError(msg)
    raw = things.whole(things.get(of.line.thing))
    hands, line = Commands(kernel, crud, session), of.line
    record = hands.record(Path(line.folder) if line.folder else None)
    over = None
    with contextlib.suppress(FileNotFoundError):
        over = record.digest(line.path)
    versions = things.versions(*of.file)
    if over is not None and not record.keeps(line.path):
        kept = {things.digest(things.whole(things.get(each.thing))) for each in versions if each.thing}
        if over not in kept:
            msg = "The file as it is now can't be kept by hz, so it stays. Save it elsewhere first"
            raise HeinzelError(msg)
    if over != things.digest(raw):
        mine = Whose(session, "", "back to an earlier version")
        with hands.safely(outside=line.outside, read=line.outside > 0):
            record.placed(line.path, raw, mine, outside=line.outside, over=over)
    with crud.repository.control_writer(session) as writer:
        writer.append(BACK, data={"made": made})
    version = next(each for each in things.versions(*of.file) if each.now)
    return MadeVersion(id=version.id, number=version.number, at=version.at, now=True)


def register_made_operations(module: Module) -> None:
    """Declare what a person does with the files beside an answer."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def made_file(
        current: CurrentUser,
        service: SessionCrud,
        session_id: Annotated[SessionId, Field(description="The Heinzel whose chat it is.")],
        file: ThingId,
    ) -> SavedFile:
        """Give one file of this chat whole, to save it on this device.

        Raises:
            HeinzelError: If it is a folder, or no longer there.
        """
        _person_only(current)
        things = MadeThings(service, session_id)
        thing = things.get(file)
        if thing.kind == "folder" or not switched_on():
            msg = "This can't be saved from here"
            raise HeinzelError(msg)
        return SavedFile(name=thing.name, content=base64.b64encode(things.whole(thing)).decode("ascii"))

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def made_undo(
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Annotated[SessionId, Field(description="The Heinzel whose chat it is.")],
        made: Annotated[str, Field(pattern=r"^\d{1,12}-\d{1,3}$", description="Which file, as its answer names it.")],
    ) -> MadeFile:
        """Bring back what a file was before an answer changed or removed it; what is there now is kept too."""
        _person_only(current)
        return _undo(kernel, service, session_id, made)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def made_back(
        kernel: Kernel,
        current: CurrentUser,
        service: SessionCrud,
        session_id: Annotated[SessionId, Field(description="The Heinzel whose chat it is.")],
        made: Annotated[str, Field(pattern=r"^\d{1,12}-\d{1,3}$", description="Which version, as the card names it.")],
    ) -> MadeVersion:
        """Make a file an earlier version again; every other version and what is there now are kept."""
        _person_only(current)
        return _back(kernel, service, session_id, made)


__all__ = ["BACK", "UNDONE", "MadeThings", "Version", "register_made_operations", "with_made"]
