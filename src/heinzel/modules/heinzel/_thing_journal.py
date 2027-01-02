"""The files of one Heinzel: what came, under which name, and where hz keeps it (ADR 0214).

The records are in the Heinzel's own journal, the files in a folder beside it that only its person can read. Nobody
outside this file learns where. What hz keeps of a picture is what it drew itself, never the file: so no note in it
stays, such as where a photo was taken. A PDF and a text stay as they came.

A file belongs to one Heinzel. One its person sent stays with their chat; one they added and never sent goes after a
day, and any other that nobody asked to keep after 30.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._picture_destination",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._thing_folder",
]

import base64
import contextlib
import json
import os
import re
import secrets
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, cast

from pydantic import JsonValue, TypeAdapter, ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel import _thing_text as reading
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._picture_destination import may_read_picture
from heinzel.modules.heinzel._point_models import Pointed, places_of
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._thing_folder import to_give
from heinzel.modules.heinzel._thing_models import (
    AT_ONCE,
    MOST_ABOUT,
    MOST_BYTES,
    MOST_DAYS,
    UNSENT_HOURS,
    Added,
    Kind,
    Place,
    Thing,
)
from heinzel.services.core._private_control import private_directory
from heinzel.spec._outside_files import ID, OutsideFile, file_id, file_name

if TYPE_CHECKING:
    from heinzel.modules.heinzel._picture_destination import PictureDestination
    from heinzel.modules.heinzel._session_crud import SessionCrud

CAME: Final = "thing.came"
NOTED: Final = "thing.noted"
GONE: Final = "thing.gone"
MADE: Final = "files.made"
"""The files the commands of a turn made or changed; they stand beside its answer (ADR 0232)."""
PICTURED: Final = "pictures.shown"
"""The pictures from the web that stand in an answer (ADR 0257)."""
_STAYS: Final = {"message.accepted": "sent", MADE: "shown", PICTURED: "shown"}
"""The lines after which a file is part of the talk, and what it is called then."""
_YOUNG: Final = 3600
"""So many seconds a file may be on the disk before its line in the journal is there."""
_LOST: Final = "This file is no longer on this computer"
NAMED: Final = "thing.named"
"""A file that came with something the Heinzel read, and that nobody has opened yet."""
KEPT_EDGE: Final = 3_000
"""The longer side of the picture hz keeps, in pixels: small print on a photographed page can still be read."""
MOST_TOGETHER: Final = 1024**3
"""How much one Heinzel's files may take in all."""
_FOLDER: Final = "things"
_STARTS: Final[dict[bytes, Literal["jpeg", "png"]]] = {b"\xff\xd8\xff": "jpeg", b"\x89PNG\r\n\x1a\n": "png"}
_HEIC: Final = frozenset({b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif"})
_TABLES: Final = frozenset({"csv", "tsv"})
_ENDS: Final[dict[Kind, str]] = {"pdf": "pdf", "picture": "jpg", "text": "txt", "table": "csv", "file": "whole"}
_PAGES: Final = TypeAdapter(list[str])

type _Opened = Literal["pdf", "jpeg", "png", "webp", "text", "table"]


@dataclass(frozen=True, slots=True)
class Named:
    """A file hz knows of and has not fetched."""

    file: str
    name: str
    bytes: int | None
    source: tuple[str, ...]


def told_by_its_bytes(raw: bytes, name: str) -> _Opened:
    """What kind of file it is, by its first bytes; what the sender calls it only tells a table from a text.

    Raises:
        UnreadableError: If it is none that hz reads.
    """
    if b"%PDF-" in raw[:1024]:
        return "pdf"
    for start, kind in _STARTS.items():
        if raw.startswith(start):
            return kind
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    if raw[4:8] == b"ftyp" and raw[8:12] in _HEIC:
        msg = "it is a HEIC picture. Save it as JPEG and add it again"
        raise fence.UnreadableError(msg)
    if raw.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")):
        msg = "hz can't read Office files and archives yet; as a PDF it can"
        raise fence.UnreadableError(msg)
    try:
        reading.as_text(raw)
    except HeinzelError:
        msg = "hz reads PDFs, pictures (JPEG, PNG, WebP), plain texts and CSV tables, and it is none of them"
        raise fence.UnreadableError(msg) from None
    return "table" if name.rpartition(".")[2].casefold() in _TABLES else "text"


class ThingJournal:
    """The files of the Heinzel `session`."""

    def __init__(self, crud: "SessionCrud", session: str, *, file_destination: str | None = None) -> None:
        self._crud, self.session = crud, session
        self._destination = file_destination  # None for the person's view, empty for an unverified model

    # What there is ------------------------------------------------------------------------------------------------

    def _events(self) -> list[SessionEvent]:
        return self._crud.repository.control_read(self.session).events

    def _body(self, event: SessionEvent) -> "dict[str, JsonValue]":
        """What a line of the journal says; nothing if it can't be read, and then its file is not among the others."""
        try:
            return cast("dict[str, JsonValue]", self._crud.read_body(self.session, event))
        except (FileNotFoundError, HeinzelError):
            return {}

    def all(self, now: datetime | None = None, events: Sequence[SessionEvent] | None = None) -> list[Thing]:
        """Its files, the newest first; one whose time is over is no longer among them."""
        found = dict[str, Thing]()
        for event in self._events() if events is None else events:
            file = str(event.data.get("file", ""))
            if event.kind == CAME:
                with contextlib.suppress(ValidationError):
                    found[file] = Thing.model_validate(self._body(event) | {"came_at": event.ts})
            elif event.kind == NOTED and file in found:
                with contextlib.suppress(ValidationError):
                    found[file] = Thing.model_validate(found[file].model_dump() | self._body(event))
            elif event.kind in _STAYS:
                for each in cast("list[str]", event.data.get("things", [])):
                    if each in found:
                        found[each] = found[each].model_copy(update={_STAYS[event.kind]: True})
            elif event.kind == GONE:
                found.pop(file, None)
            elif event.kind == MOVED:  # a folder was given on another computer, even if one here is called the same
                closed = {"given": False, "sent": False, "change": False}
                found = {
                    key: each.model_copy(update=closed) if each.kind == "folder" else each
                    for key, each in found.items()
                }
        now = now or datetime.now(UTC)
        visible = (each for each in found.values() if self._visible(each))
        return sorted((each for each in visible if (end := goes_at(each)) is None or end > now), key=_when)[::-1]

    def _visible(self, thing: Thing) -> bool:
        return (
            self._destination is None
            or (thing.expected_goes_to is None and thing.expected_destination_id is None)
            or may_read_picture(thing.expected_destination_id, self._destination)
        )

    def check_destination(self, sending: Sequence[str]) -> None:
        """Refuse a queued message before its turn starts if its picture is for a different AI.

        Raises:
            HeinzelError: If the selected model is not its person's choice for this picture.
        """
        if sending:
            for thing in ThingJournal(self._crud, self.session).all():
                if thing.file in sending and not self._visible(thing):
                    msg = f"This picture was shared only with {thing.expected_goes_to}. Select that AI to send it."
                    raise HeinzelError(msg)

    def get(self, file: str) -> Thing:
        """One of its files.

        Raises:
            HeinzelError: If it has no such file.
        """
        for each in self.all():
            if each.file == file:
                return each
        msg = "There is no such file here, or its time was over"
        raise HeinzelError(msg)

    def named(self, file: str) -> Named | None:
        """A file that came with something it read, by the id it heard then."""
        for event in reversed(self._events()):
            if event.kind == NAMED and file in cast("list[str]", event.data.get("files", [])):
                said = cast("dict[str, JsonValue]", self._body(event).get(file) or {})
                source = tuple(map(str, cast("list[JsonValue]", said.get("source", []))))
                size = said.get("bytes")
                if source:
                    return Named(file, str(said.get("name", "file")), size if isinstance(size, int) else None, source)
        return None

    def beside(self, messages: Iterable[list[str]], events: Sequence[SessionEvent]) -> list[list[Added]]:
        """The files of each message, by the ids it took along; one that is gone keeps its place and its name."""
        here = {each.file: added(each) for each in self.all(events=events)}
        return [[here.get(file) or self._gone(file, events) for file in ids] for ids in messages]

    def _gone(self, file: str, events: Sequence[SessionEvent]) -> Added:
        came = next((each for each in events if each.kind == CAME and each.data.get("file") == file), None)
        try:
            thing = Thing.model_validate(self._body(came) | {"came_at": came.ts}) if came is not None else None
        except ValidationError:
            thing = None
        if thing is None:
            return Added(id=file, kind="text", name="A file", bytes=0, sent=True, here=False)
        return added(thing).model_copy(update={"sent": True, "here": False, "goes_at": None})

    def waiting(self) -> list[Thing]:
        """What its person has added to the next message and not sent."""
        return [each for each in self.all() if each.came_from == "chat" and not each.sent]

    def to_send(self, files: list[str], pointed: Sequence[Pointed] = ()) -> dict[str, JsonValue]:
        """What the event of a message says of the files it takes along, once all are here, and of what it points at.

        Raises:
            HeinzelError: If one is not, or there are too many.
        """
        if len(files) > AT_ONCE:
            msg = f"A message takes {AT_ONCE} files along at most"
            raise HeinzelError(msg)
        here = {each.file for each in self.all()} if files else set[str]()
        if any(file not in here for file in files) or len(set(files)) != len(files):
            msg = "One of these files is no longer here; add it again"
            raise HeinzelError(msg)
        said: dict[str, JsonValue] = {"things": [*files]} if files else {}
        if pointed:
            said["pointed"] = [*places_of(pointed)]
        return said

    # What comes ---------------------------------------------------------------------------------------------------

    def name(self, files: Iterable[OutsideFile], turn: str | None = None) -> None:
        """Remember the files that came with something it read, so that it can open them by their ids."""
        known = {
            file
            for event in self._events()
            if event.kind == NAMED
            for file in cast("list[str]", event.data.get("files", []))
        }
        fresh = {each.file: each for each in files if each.source and each.file not in known}
        if not fresh:
            return
        said: dict[str, JsonValue] = {
            file: {"name": each.name, "bytes": each.bytes, "source": list(each.source)} for file, each in fresh.items()
        }
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(writer, NAMED, said, {"files": list(fresh)}, turn=turn)

    def take(  # noqa: PLR0913 - a file and where it came from
        self,
        raw: bytes,
        name: str,
        came_from: Place,
        *,
        whose: str = "",
        private: bool = False,
        destination: "PictureDestination | None" = None,
        file: str = "",
        turn: str | None = None,
        rows: bool = False,
    ) -> Thing:
        """Open a file once, keep what hz needs of it, and give it its place among the others.

        The same file again is the one that is there already. `rows`: a text is the rows of a table, whatever its name.

        Raises:
            UnreadableError: If hz can't open it, or it has no room for it; the text is for a person.
        """
        name = file_name(name)
        if not raw or len(raw) > MOST_BYTES:
            why = f"it is larger than {MOST_BYTES // 1024**2} MB" if raw else "it is empty"
            raise fence.UnreadableError(_untaken(name, why))
        digest = _digest(raw)
        expected, recipient = destination or (None, None)
        file = file or (
            file_id("picture-for", self.session, recipient, digest)
            if recipient is not None
            else file_id("here", self.session, digest)
        )
        for each in self.all():
            if each.file == file and (each.expected_goes_to, each.expected_destination_id) != (expected, recipient):
                msg = "A file with a different AI destination already uses this id."
                raise fence.UnreadableError(msg)
            if each.file == file and self._path(each).is_file():
                return each
        thing = Thing(
            file=file,
            name=name,
            kind="text",
            bytes=len(raw),
            came_from=came_from,
            whose=whose[:MOST_ABOUT],
            came_at=datetime.now(UTC),
            private=private,
            expected_goes_to=expected,
            expected_destination_id=recipient,
        )
        try:
            raw, words, about = _opened(raw, "rows.csv" if rows else name)
        except HeinzelError as exc:
            raise fence.UnreadableError(_untaken(name, str(exc))) from None
        thing = Thing.model_validate(thing.model_dump() | about | {"bytes": len(raw)})
        if destination is not None and (not destination.id or not destination.label.strip() or thing.kind != "picture"):
            msg = "Only a picture can be bound to a named AI destination."
            raise fence.UnreadableError(msg)
        self.has_room(len(raw), name)
        self._store(self._path(thing), raw)
        if words:
            self._store(self._words(thing), json.dumps(words).encode())
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(writer, CAME, thing.model_dump(mode="json", exclude={"came_at"}), {"file": file}, turn=turn)
        return thing

    def has_room(self, more: int, name: str) -> None:
        """Hold to what one Heinzel's files may take in all.

        Raises:
            UnreadableError: If this one is too much.
        """
        if sum(each.bytes for each in self.all()) + more > MOST_TOGETHER:
            raise fence.UnreadableError(_untaken(name, "this Heinzel's files take 1 GB already; put some away first"))

    @staticmethod
    def digest(raw: bytes) -> str:
        """The same for the same file."""
        return _digest(raw)

    def give(self, path: str, *, change: bool = False) -> Thing:
        """Give this Heinzel a folder, to look or to look and change, and put it beside the field.

        Raises:
            HeinzelError: If it can't be given.
        """
        seen = to_give(path)
        thing = Thing(
            file=file_id("folder", self.session, seen.path),
            name=file_name(seen.name),
            kind="folder",
            bytes=0,
            files=seen.files,
            path=seen.path,
            given=True,
            change=change,
            came_from="chat",
            came_at=datetime.now(UTC),
        )
        if (before := next((each for each in self.all() if each.file == thing.file), None)) is not None:
            if (before.files, before.given, before.change) == (thing.files, True, change):
                return before
            thing = thing.model_copy(update={"sent": before.sent})
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(
                writer, CAME, thing.model_dump(mode="json", exclude={"came_at"}), {"file": thing.file}, turn=None
            )
        return thing

    def folders(self) -> list[Thing]:
        """The folders it may use, in the order they were given; before there were two choices, sending was the yes."""
        return [each for each in reversed(self.all()) if each.kind == "folder" and (each.given or each.sent)]

    def let_change(self, path: str, *, change: bool) -> None:
        """Say whether it may change what is in a folder it was given.

        Raises:
            HeinzelError: If it was not given.
        """
        thing = next((each for each in self.folders() if each.path == path), None)
        if thing is None:
            msg = "This folder is not given to your Heinzel"
            raise HeinzelError(msg)
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(writer, NOTED, {"given": True, "change": change}, {"file": thing.file}, turn=None)

    def take_back(self, path: str) -> None:
        """Close a folder it was given, for its file tools and its commands alike."""
        for each in self.folders():
            if each.path == path:
                self.drop(each.file)

    # What is done with one ----------------------------------------------------------------------------------------

    def note(self, file: str, *, name: str | None = None, about: str | None = None, turn: str | None = None) -> Thing:
        """Keep a file under a name, with a sentence on what it is.

        Raises:
            HeinzelError: If there is no such file.
        """
        now = self.get(file)
        said: dict[str, JsonValue] = {
            "name": file_name(name) if name and name.strip() else now.name,
            "about": now.about if about is None else " ".join(about.split())[:MOST_ABOUT],
            "kept": True,
        }
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(writer, NOTED, said, {"file": file}, turn=turn)
        return self.get(file)

    def drop(self, file: str) -> None:
        """Take a file away for good.

        Raises:
            HeinzelError: If there is no such file.
        """
        thing = self.get(file)
        with self._crud.repository.control_writer(self.session) as writer:
            writer.append(GONE, data={"file": file})
        self._remove(thing.file)

    def tidy(self, now: datetime | None = None) -> int:
        """Remove from the disk what is no longer among its files; how many bytes that frees.

        What this hz can't read stays, for a newer one may have written it, and so does what came a moment ago.
        """
        folder, now, freed = self._folder(), now or datetime.now(UTC), 0
        if not folder.is_dir() or folder.is_symlink():
            return 0
        events = self._events()
        ever = {each.file: each for each in self._ever(events)}
        stays = {each.file for each in self.all(now, events)}
        unknown = {str(each.data.get("file", "")) for each in events if each.kind == CAME} - set(ever)
        for path in sorted(folder.iterdir()):
            file, info = path.name.split(".")[0], path.lstat()
            young = file not in ever and now.timestamp() - info.st_mtime < _YOUNG
            if file not in stays | unknown and not young and re.match(ID[:-1], file):
                freed += info.st_size
                path.unlink(missing_ok=True)
        return freed

    def forget(self) -> None:
        """Remove every file of a chat that is deleted for good; it needs nothing of the chat's record.

        Raises:
            HeinzelError: If this names no chat.
            OSError: If something can't be removed now.
        """
        if self._crud.repository.deletion_state(self.session) == "live":  # also refuses an id that is none
            msg = "Only a chat that is being deleted loses all its files"
            raise HeinzelError(msg)
        folder = self.above() / self.session
        if folder.is_symlink():
            folder.unlink()
        elif folder.exists():
            shutil.rmtree(folder)

    def _ever(self, events: Sequence[SessionEvent]) -> list[Thing]:
        """Every file that ever came, as it came, also those that are gone."""
        found = list[Thing]()
        for event in events:
            if event.kind == CAME:
                with contextlib.suppress(ValidationError):
                    found.append(Thing.model_validate(self._body(event) | {"came_at": event.ts}))
        return found

    def raw(self, thing: Thing) -> bytes:
        """What hz keeps of it.

        Raises:
            HeinzelError: If it is no longer there.
        """
        if not self._visible(thing):
            msg = "This picture belongs to a different AI destination."
            raise HeinzelError(msg)
        return self._load(self._path(thing))

    def pages(self, thing: Thing) -> list[str]:
        """The text of its pages, as it was read when the file came; a page that is only a picture has none.

        Raises:
            HeinzelError: If it is no longer there.
        """
        try:
            return _PAGES.validate_json(self._load(self._words(thing)))
        except ValidationError:
            raise HeinzelError(_LOST) from None

    def opened(self, thing: Thing) -> "Opened":
        """One of its files, to read."""
        return Opened(thing.kind, self.raw(thing), self.pages(thing) if thing.kind in {"pdf", "text", "table"} else [])

    def picture(self, thing: Thing, page: int, edge: int) -> fence.Picture:
        """One page of it, or the picture, drawn at the size `edge`.

        Raises:
            HeinzelError: If it can't be drawn.
        """
        if thing.kind == "pdf":
            return fence.pdf_page(self.raw(thing), page, edge)
        if thing.kind == "picture":
            return fence.picture(self.raw(thing), "jpeg", edge)
        msg = "It is a text, so there is no picture of it"
        raise HeinzelError(msg)

    # The disk -----------------------------------------------------------------------------------------------------

    def _write(
        self,
        writer: SessionWriter,
        kind: str,
        said: "dict[str, JsonValue]",
        data: "dict[str, JsonValue]",
        *,
        turn: str | None,
    ) -> None:
        """One record; what a stranger or a Heinzel wrote is in its body, beside the journal."""
        body = immutable_body(writer, "thing", said, control=True)
        writer.append(kind, turn=turn, data={**data, **body.model_dump(mode="json")})

    def _folder(self) -> Path:
        self._crud.repository.control_read(self.session)  # refuses a Heinzel that is not this person's
        return self.above() / self.session

    def above(self) -> Path:
        """Where the files of every chat of this person are."""
        repository = self._crud.repository
        owner = repository.current.directory.parent / "heinzel-sessions" / repository.principal_id  # type: ignore[attr-defined]
        return cast("Path", owner) / _FOLDER

    def _path(self, thing: Thing) -> Path:
        # A host from before destination binding must never find these bytes at its ordinary picture path.
        identity = thing.expected_destination_id or thing.expected_goes_to
        destination = f".{_digest(identity.encode())}" if identity is not None else ""
        return self._folder() / f"{thing.file}{destination}.{_ENDS[thing.kind]}"

    def _words(self, thing: Thing) -> Path:
        return self._folder() / f"{thing.file}.words"

    def _store(self, path: Path, data: bytes) -> None:
        private_directory(path.parent.parent)
        private_directory(path.parent)
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _load(path: Path) -> bytes:
        try:
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
                return handle.read()
        except OSError:
            raise HeinzelError(_LOST) from None

    def _remove(self, file: str) -> None:
        for path in self._folder().glob(f"{file}.*"):
            path.unlink(missing_ok=True)


def goes_at(thing: Thing) -> datetime | None:
    """When it goes by itself; None for one that stays: what was sent or stands beside an answer is part of the talk."""
    if thing.kept or thing.given or thing.sent or thing.shown:
        return None
    return thing.came_at + (timedelta(hours=UNSENT_HOURS) if thing.came_from == "chat" else timedelta(days=MOST_DAYS))


@dataclass(frozen=True, slots=True)
class Opened:
    """A file as a Heinzel reads it."""

    kind: Kind
    raw: bytes = field(repr=False)
    words: list[str] = field(repr=False)
    """The text of its pages; a page that is only a picture has none. Of a table, what hz added up when it came."""

    def pages(self) -> list[str]:
        """Its text, a page at a time."""
        return self.words if self.kind != "table" else reading.in_pages(reading.as_text(self.raw))

    def table(self) -> reading.Table:
        """Its rows."""
        return reading.as_table(reading.as_text(self.raw))

    def sums(self, table: reading.Table) -> str:
        """What the columns of all its rows come to: added up once, for a large table takes seconds."""
        return self.words[0] if self.words else reading.sums(table, table.rows)

    def picture(self, page: int, edge: int) -> bytes:
        """One page of it, or the picture, as a JPEG whose longer side is `edge` at most."""
        drawn = fence.pdf_page(self.raw, page, edge) if self.kind == "pdf" else fence.picture(self.raw, "jpeg", edge)
        return drawn.jpeg


def open_file(raw: bytes, name: str, *, words_only: bool = False) -> Opened:
    """Open a file hz does not keep, such as one in a folder.

    Raises:
        HeinzelError: If hz can't open it, or it has no words and only those are wanted.
    """
    if words_only and told_by_its_bytes(raw, name) not in {"pdf", "table", "text"}:
        msg = "it has no words"
        raise HeinzelError(msg)
    raw, words, about = _opened(raw, name)
    return Opened(cast("Kind", about["kind"]), raw, words)


def _opened(raw: bytes, name: str) -> "tuple[bytes, list[str], dict[str, object]]":
    """What hz keeps of a file, the text of its pages, and what it is.

    Raises:
        HeinzelError: If hz can't open it.
    """
    opened = told_by_its_bytes(raw, name)
    if opened == "pdf":
        pages, words = fence.pdf_text(raw)
        says = f"Only the first {len(words)} of its {pages} pages can be read" if len(words) < pages else ""
        return raw, words, {"kind": "pdf", "pages": pages, "says": says}
    if opened == "table":
        table = reading.as_table(reading.as_text(raw))
        says = f"Only its first {len(table.rows):,} rows can be read" if table.cut else ""
        return raw, [reading.sums(table, table.rows)], {"kind": "table", "says": says}
    if opened == "text":
        words = reading.in_pages(reading.as_text(raw))
        return raw, words, {"kind": "text", "pages": len(words)}
    drawn = fence.picture(raw, opened, KEPT_EDGE)
    return drawn.jpeg, [], {"kind": "picture", "width": drawn.width, "height": drawn.height}


def added(thing: Thing, preview: fence.Picture | None = None) -> Added:
    """A file as its person sees it in the chat."""
    return Added(
        id=thing.file,
        expected_goes_to=thing.expected_goes_to,
        expected_destination_id=thing.expected_destination_id,
        kind=thing.kind,
        name=thing.name,
        bytes=thing.bytes,
        pages=thing.pages,
        width=thing.width,
        height=thing.height,
        files=thing.files,
        change=thing.change,
        says=thing.says,
        preview=base64.b64encode(preview.jpeg).decode("ascii") if preview is not None else "",
        sent=thing.sent,
        at=thing.came_at,
        goes_at=goes_at(thing),
    )


def tidy_all(crud: "SessionCrud") -> int:
    """The same for every chat that has files; how many bytes that frees."""
    freed, above = 0, ThingJournal(crud, "").above()
    for folder in sorted(above.iterdir()) if above.is_dir() and not above.is_symlink() else []:
        with contextlib.suppress(HeinzelError, OSError):  # one damaged chat does not keep the others from it
            files = ThingJournal(crud, folder.name)
            if crud.repository.deletion_state(folder.name) == "live":
                freed += files.tidy()
            else:
                files.forget()  # one that arrived in the moment its chat was deleted
    return freed


def _digest(raw: bytes) -> str:
    import hashlib  # noqa: PLC0415 - only a file that comes needs it

    return hashlib.sha256(raw).hexdigest()


def _when(thing: Thing) -> datetime:
    return thing.came_at


def _untaken(name: str, why: str) -> str:
    return f"“{name}” can't be opened: {why}."


__all__ = [
    "CAME",
    "GONE",
    "MADE",
    "NAMED",
    "NOTED",
    "PICTURED",
    "Named",
    "Opened",
    "ThingJournal",
    "added",
    "goes_at",
    "open_file",
    "tidy_all",
    "told_by_its_bytes",
]
