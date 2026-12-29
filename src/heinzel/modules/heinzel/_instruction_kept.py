"""Which text of an instruction file counts for a Heinzel, and what the record of its chat keeps of that (ADR 0214).

What a person changes counts at once. What a Heinzel changed, what came from the web, and what may be either for all hz
can tell, waits for their yes to exactly that text; until then the text that counted before goes on counting. So no
Heinzel, no command and no download can give a Heinzel instructions by itself.

The record is in the control journal of the chat: each text once by its fingerprint, which text was taken when and by
whom, what was switched off, and what each answer heard.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._space_record",
]

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple, cast

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._context_had import sum_of
from heinzel.modules.heinzel._instructions import Instructs
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._space_record import STRANGER

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._file_makers import FileMakers
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._space_changes import Change

TEXT: Final = "instructions.text"
TAKEN: Final = "instructions.taken"
OFF: Final = "instructions.off"
HEARD: Final = "instructions.heard"
NOTICED: Final = "instructions.noticed"
"""The first answer that met a text which waits for a yes."""

type State = Literal["on", "off", "waits", "not-taken"]
type By = Literal["given", "changed", "yes"]


class Took(NamedTuple):
    """The text of one file that was taken last."""

    digest: str
    mark: int
    """Whose words may be in it, as it was then."""
    at: datetime
    by: By


class HeardOf(NamedTuple):
    """One file an answer had."""

    folder: str
    path: str
    digest: str
    whole: bool

    @property
    def place(self) -> str:
        """Its whole path."""
        return str(Path(self.folder, self.path))


@dataclass(frozen=True, slots=True)
class Stands:
    """One file, and what of it counts now."""

    file: Instructs
    state: State
    text: str = field(default="", repr=False)
    """What a Heinzel gets: while a new text waits, the one before."""
    mark: int = 0
    change: "Change | None" = None
    """The Heinzel's change that waits, if it is one."""

    @property
    def outside(self) -> bool:
        """Whether it waits because it came from the web; with neither a change nor that, hz can't tell who made it."""
        return self.state == "waits" and self.change is None and self.file.mark >= STRANGER

    @property
    def digest(self) -> str:
        """The fingerprint of what counts."""
        return sum_of(self.text)


@dataclass(slots=True)
class _Record:
    """What the journal says."""

    taken: dict[str, Took] = field(default_factory=dict[str, Took])
    off: set[str] = field(default_factory=set[str])
    texts: dict[str, SessionEvent] = field(default_factory=dict[str, SessionEvent])
    times: int = 0
    """How often anything was taken or switched."""


class InstructionBook:
    """The instruction files of one Heinzel."""

    def __init__(
        self,
        crud: "SessionCrud",
        session: str,
        makers: "FileMakers | None" = None,
    ) -> None:
        """`makers`: what knows who made a file what it is now; None where nothing does, as no Heinzel changes any."""
        self._crud, self._session, self._makers = crud, session, makers

    # What counts ------------------------------------------------------------------------------------------------------

    def stands(self, folder: Path, files: Iterable[Instructs]) -> list[Stands]:
        """What counts of each of these files of a given folder; nothing is written."""
        record = self._record()
        return [self._stands(folder, each, record) for each in files]

    def _stands(self, folder: Path, file: Instructs, record: _Record) -> Stands:
        if file.why:
            return Stands(file, "not-taken")
        place = str(folder / file.path)
        if place in record.off:
            return Stands(file, "off")
        before = record.taken.get(place)
        if before is not None and before.digest == file.digest:
            return Stands(file, "on", file.text, max(file.mark, before.mark))
        waits, change = self._doubt(folder, file)
        if not waits:
            return Stands(file, "on", file.text, file.mark)
        former = self._text(record, before.digest) if before is not None else None
        if before is None or former is None:
            return Stands(file, "waits", change=change)
        return Stands(file, "waits", former, before.mark, change)

    def _doubt(self, folder: Path, file: Instructs) -> "tuple[bool, Change | None]":
        """Whether somebody else than the person may have made it what it is, and the Heinzel's change if it is one."""
        if (makers := self._makers) is None:
            return file.mark >= STRANGER, None
        found = [makers.of(folder / each) for each in dict.fromkeys((file.path, *file.parts, *file.links))]
        if (change := next((each.change for each in found if each.change is not None), None)) is not None:
            return True, change
        # Who made a link nobody can say, so one in a folder where Heinzels work needs a yes.
        linked = any(makers.watches(folder / each) for each in file.links)
        return linked or file.mark >= STRANGER or any(each.unsure for each in found), None

    # What was written down --------------------------------------------------------------------------------------------

    def text(self, digest: str) -> str | None:
        """A text that counted once, by its fingerprint."""
        return self._text(self._record(), digest)

    def texts(self) -> frozenset[str]:
        """The fingerprints of all of them."""
        return frozenset(self._record().texts)

    def took(self, folder: Path, path: str) -> Took | None:
        """The text of this file that was taken last."""
        return self._record().taken.get(str(folder / path))

    def heard(self, turn: str) -> list[HeardOf] | None:
        """The files one answer had, each once; None if it is from before hz wrote that down, or had none."""
        found = [each for each in self._events() if each.kind == HEARD and each.turn == turn]
        rows = [HeardOf(**cast("dict[str, Any]", row)) for each in found for row in cast("list[Any]", _files(each))]
        return list({each.place: each for each in rows}.values()) if found else None

    def _text(self, record: _Record, digest: str) -> str | None:
        if (event := record.texts.get(digest)) is None:
            return None
        try:
            text = self._crud.read_body(self._session, event)
        except (HeinzelError, OSError):
            return None
        return text if isinstance(text, str) and sum_of(text) == digest else None

    def _events(self) -> Sequence[SessionEvent]:
        return self._crud.repository.control_read(self._session).events

    def _record(self) -> _Record:
        record = _Record()
        for event in self._events():
            data = event.data
            if event.kind == TEXT:
                record.texts[str(data["sum"])] = event
            elif event.kind in {TAKEN, OFF}:
                place = str(Path(str(data["folder"]), str(data["path"])))
                record.times += 1
                if event.kind == OFF:
                    (record.off.discard if data["on"] else record.off.add)(place)
                else:
                    mark = data.get("mark")
                    by = cast("By", data["by"])
                    record.taken[place] = Took(str(data["sum"]), mark if isinstance(mark, int) else 0, event.ts, by)
        return record

    # Writing it down --------------------------------------------------------------------------------------------------

    def gives(self, folder: Path, given: Sequence[tuple[Stands, bool]], turn: str) -> None:
        """Write down what an answer is about to hear of these files, and whether all of it."""
        with self._crud.repository.control_writer(self._session) as writer:
            record = self._record()
            for each, _ in given:
                self._take(writer, record, folder, each, turn)
            rows: list[JsonValue] = [
                {"folder": str(folder), "path": each.file.path, "digest": each.digest, "whole": whole}
                for each, whole in given
            ]
            key = f"instructions-heard-{turn}-{sum_of(str(rows))}"
            writer.append(HEARD, key=key, turn=turn, data={"files": rows})

    def _take(self, writer: SessionWriter, record: _Record, folder: Path, each: Stands, turn: str) -> None:
        """The text that counts is kept, and that it was taken where it is a new one."""
        self._keep(writer, record, each.text)
        before = record.taken.get(str(folder / each.file.path))
        if each.state == "on" and (before is None or before.digest != each.digest):
            self._took(
                writer, record, (folder, each.file.path), each.digest, each.mark, "changed" if before else "given", turn
            )

    def _keep(self, writer: SessionWriter, record: _Record, text: str) -> None:
        if (digest := sum_of(text)) in record.texts:
            return
        body = immutable_body(writer, "instructions", text, control=True)
        data = {"sum": digest, **body.model_dump(mode="json")}
        record.texts[digest] = writer.append(TEXT, key=f"instructions-text-{digest}", data=data)

    @staticmethod
    def _took(  # noqa: PLR0913, PLR0917 - one line of the record
        writer: SessionWriter, record: _Record, where: tuple[Path, str], digest: str, mark: int, by: By, turn: str = ""
    ) -> None:
        folder, path = where
        data: dict[str, JsonValue] = {"folder": str(folder), "path": path, "sum": digest, "by": by, "mark": mark}
        writer.append(TAKEN, key=f"instructions-taken-{record.times}", turn=turn or None, data=data)
        record.times += 1

    def notices(self, folder: Path, each: Stands, turn: str) -> None:
        """Write down that this answer was the first to meet a text that waits for a yes."""
        by = each.change.whose[0] if each.change is not None and each.change.whose else None
        digest = each.file.digest
        key = f"instructions-noticed-{sum_of(str(folder / each.file.path))}-{digest}"
        with self._crud.repository.control_writer(self._session) as writer:
            if any(event.key == key for event in self._events()):
                return
            data: dict[str, JsonValue] = {"folder": str(folder), "path": each.file.path, "sum": digest}
            data |= {"heinzel": by.session if by is not None else ""}
            writer.append(NOTICED, key=key, turn=turn, data=data)

    def says_yes(self, folder: Path, file: Instructs, digest: str) -> None:
        """The person takes exactly the text they have seen.

        Raises:
            HeinzelError: If the file has another text by now, or none.
        """
        if file.why or file.digest != digest:
            msg = "This file has changed since you looked at it. Look at it again, then say yes"
            raise HeinzelError(msg)
        with self._crud.repository.control_writer(self._session) as writer:
            record, place = self._record(), str(folder / file.path)
            before = record.taken.get(place)
            if before is not None and before.digest == digest:
                return
            self._keep(writer, record, file.text)
            self._took(writer, record, (folder, file.path), digest, file.mark, "yes")

    def switch(self, folder: Path, path: str, *, on: bool) -> None:
        """Let the Heinzel go by this file, or not."""
        with self._crud.repository.control_writer(self._session) as writer:
            record = self._record()
            if (str(folder / path) not in record.off) is on:
                return
            data: dict[str, JsonValue] = {"folder": str(folder), "path": path, "on": on}
            writer.append(OFF, key=f"instructions-off-{record.times}", data=data)


def noticed_in(events: Iterable[SessionEvent], turn: str) -> list[str]:
    """The texts that wait for a yes and that this answer was the first to meet, by their fingerprints."""
    return [str(each.data["sum"]) for each in events if each.kind == NOTICED and each.turn == turn]


def _files(event: SessionEvent) -> object:
    return event.data.get("files") or []


__all__ = [
    "HEARD",
    "NOTICED",
    "OFF",
    "TAKEN",
    "TEXT",
    "HeardOf",
    "InstructionBook",
    "Stands",
    "State",
    "Took",
    "noticed_in",
]
