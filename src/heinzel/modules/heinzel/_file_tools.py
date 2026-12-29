"""A Heinzel's hands in its person's files: find, read, make, change, into the trash (ADR 0248).

The rule is the calendar's. At once with Undo: the person has just asked for it here, watches, nothing of a stranger was
read in this answer, and the file is theirs alone. Everything else is a card, above all a file others can open.
What stands in a file may be a stranger's words, also in one this Heinzel made.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._file_hands",
    "heinzel.modules.heinzel._file_operations",
    "heinzel.modules.heinzel._hands_journal",
    "heinzel.modules.heinzel._hands_together",
    "heinzel.modules.heinzel._hands_words",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._said_changes",
]

import json
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, cast, override

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._calendar_tools import CalendarTools, RunCalendarTools
from heinzel.modules.heinzel._file_hands import OPEN, TOP
from heinzel.modules.heinzel._file_operations import shown_change, shown_text, who_sees
from heinzel.modules.heinzel._hands_journal import HandsJournal
from heinzel.modules.heinzel._hands_kit import TOLD, HandsKit, has
from heinzel.modules.heinzel._hands_together import file_of
from heinzel.modules.heinzel._hands_words import file_line
from heinzel.modules.heinzel._job_tools import short
from heinzel.modules.heinzel._said_changes import without_repeating
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._files import FileChange, FileDraft
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import FileContent, StoredFile
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._file_operations import FileDid, FilesFound

log = get_logger("hands")

FIND: Final = "drive_find"
READ: Final = "drive_read"
MAKE: Final = "drive_make"
CHANGE: Final = "drive_change"
_CHAT: Final = frozenset({FIND, READ, MAKE, CHANGE})
_RUN: Final = frozenset({FIND, READ})
_CARD: Final = (
    "Nothing is done yet: it stands on a card right below your answer, with everything it would do, and only the "
    "button on it counts. If they asked for more, go on: it joins the same card. Then say in one short sentence that "
    "the card waits for them. Don't repeat the card."
)
_ON_CARD: Final = (
    "Nothing was done: this file stands on the card and is not made yet. Call drive_make again with the same name and "
    "all that should be in it: that takes its place on the card."
)
_NO_FOLDER: Final = "Nothing was done: “{which}” is no folder."
_MOST_TEXT: Final = 20_000
_MOST_ROWS: Final = 200


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Find(_Args):
    words: str = ""
    in_folder: str = ""


class _Which(_Args):
    file: Annotated[str, Field(min_length=1, max_length=300)]
    in_folder: str = ""


class _Make(_Args):
    kind: Literal["folder", "document", "table", "slides", "text"]
    name: Annotated[str, Field(min_length=1, max_length=200)]
    in_folder: str = ""
    text: str = ""
    rows: list[list[str]] = Field(default_factory=list[list[str]])


class _Change(_Which):
    new_name: str | None = None
    move_to: str = ""
    find: str = ""
    put: str | None = None
    cell: str = ""
    rows: list[list[str]] = Field(default_factory=list[list[str]])
    trash: bool = False


def _text(description: str) -> JsonValue:
    return {"type": "string", "description": description}


_FILE: Final[dict[str, JsonValue]] = {
    "file": _text("Its name, or words of it, as your person says it; or its link. hz finds it."),
    "in_folder": _text("The name of its folder, only if they named one or several files fit."),
}
_ROWS: Final[JsonValue] = {
    "type": "array",
    "items": {"type": "array", "items": {"type": "string"}},
    "description": "Rows of a table, each a list of its cells. The first row of a new table is its headings.",
}


def schemas(*, run: bool) -> list[dict[str, JsonValue]]:
    """How the model sees the tools."""
    reads = [
        short(
            FIND,
            "Search your person's files and folders in their Drive. To change a file you need no search: name it.",
            {
                "words": _text("Words of its name or its text; empty lists the folder, or what changed last."),
                "in_folder": _text("The name of the folder to look in."),
            },
        ),
        short(READ, "Read a document, a table, slides or a text file in their Drive.", _FILE, ["file"]),
    ]
    if run:
        return reads
    return [
        *reads,
        short(
            MAKE,
            "Make a new folder, document, table, slides or text file in their Drive. hz says the link itself.",
            {
                "kind": {"type": "string", "enum": ["folder", "document", "table", "slides", "text"]},
                "name": _text("Its name, short, in their language."),
                "in_folder": _text("The name of the folder it goes into; make a new folder first."),
                "text": _text("What is in it: # heading, - point, - [ ] to tick off. In slides each # is a new one."),
                "rows": _ROWS,
            },
            ["kind", "name"],
        ),
        short(
            CHANGE,
            "Change one file in their Drive: a passage, cells, its name, its folder; or put it into the trash.",
            {
                **_FILE,
                "find": _text("The passage to replace, word for word. Left out, `put` is added at the end."),
                "put": _text("What stands there then."),
                "cell": _text("Of a table: the first cell to write, like B3. Left out, `rows` are added below."),
                "rows": _ROWS,
                "new_name": _text("A new name."),
                "move_to": _text(f"The name of the folder it moves to; {TOP} takes it out of all folders."),
                "trash": {"type": "boolean", "description": "true puts it into the trash; it can come back."},
            },
            ["file"],
        ),
    ]


@dataclass
class FilesKit(HandsKit):
    """The files in one turn."""

    waits = _CARD

    def __post_init__(self) -> None:
        """Remember nothing yet."""
        self._done = dict[str, str]()

    def do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Do what one of the tools says.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        if name == FIND:
            return self._find(_Find.model_validate(arguments))
        if name == READ:
            return self._look_into(_Which.model_validate(arguments))
        key = json.dumps([name, arguments], sort_keys=True)
        if key in self._done:
            return f"This was done already, by the same call just now. {self._done[key]}"
        try:
            told = (
                self._make(_Make.model_validate(arguments))
                if name == MAKE
                else self._change(_Change.model_validate(arguments))
            )
        except ValidationError as error:
            msg = f"Nothing was done: {error.errors(include_url=False)[0]['msg']}."
            raise HeinzelError(msg) from None
        self._done[key] = told
        return told

    # What a tool does -----------------------------------------------------------------------------------------------

    def _find(self, wish: _Find) -> str:
        self._may_read("documents")
        folder = self.file_named(wish.in_folder).ref if wish.in_folder else ""
        found = cast("FilesFound", self._read("heinzel", "files-find", query=wish.words, folder=folder)).files
        there = [each for each in found if not each.trashed]
        self._note()
        told = [
            {
                "name": each.title,
                "kind": each.kind,
                "changed": f"{each.updated_at:%Y-%m-%d %H:%M}" if each.updated_at else None,
                "link": each.url,
                "others_can_open_it": each.others,
            }
            for each in there
        ]
        none = "Nothing found. hz may see only files it made itself; to search all, they sign in again in Settings."
        return json.dumps({"files": told} if told else {"files": [], "note": none}, ensure_ascii=False)

    def _look_into(self, wish: _Which) -> str:
        self._may_read("documents")
        file = self.file_named(wish.file, wish.in_folder)
        content = cast("FileContent", self._read("heinzel", "files-content", ref=file.ref))
        self._note()
        rows = content.rows[:_MOST_ROWS]
        cut = content.cut or len(content.text) > _MOST_TEXT or len(rows) < len(content.rows)
        told: dict[str, object] = {"name": file.title, "link": file.url}
        told |= {"rows": rows} if file.kind == "table" else {"text": content.text[:_MOST_TEXT]}
        return json.dumps(told | ({"there_is_more": True} if cut else {}), ensure_ascii=False)

    def _make(self, wish: _Make) -> str:
        folder, where, alone = self._folder(wish.in_folder)
        draft = FileDraft(title=wish.name, kind=wish.kind, folder=folder or None, text=wish.text, rows=wish.rows)
        arguments: dict[str, Any] = {
            "session_id": self.turn.session,
            "name": draft.title,
            "what": f"A new {wish.kind}",
            "inside": where,
            "text": shown_text(draft),
            "expected_file": draft.model_dump(mode="json"),
            "expected_request_id": self.turn.turn,
        }
        words = [wish.name, wish.text, *(cell for row in wish.rows for cell in row)]
        return self._go("files-make", arguments, f"“{draft.title}” is made.", alone=alone, words=words)

    def _folder(self, which: str) -> tuple[str, str, bool]:
        """The folder somebody means: how a file names it, how the card says it, and whether only its person sees it.

        Raises:
            HeinzelError: If it is none.
        """
        if not which or which == TOP:
            return "", "", True
        if (made := self.turn.card.made(which)) is not None:
            number, name, kind = made
            if kind != "folder":
                raise HeinzelError(_NO_FOLDER.format(which=which))
            above = str(self.turn.card.files[number - 1].arguments.get("inside", ""))
            seen = OPEN if above.endswith(OPEN) else ""  # a folder in a shared one is shared like it
            return file_of(number), f"{name}, the new folder of step {number}{seen}", False  # it can only join the card
        found = self.file_named(which)
        if found.kind != "folder":
            raise HeinzelError(_NO_FOLDER.format(which=which))
        shown = f"{found.title}{OPEN if found.others else ''}"
        return found.ref, shown, found.mine and not found.others

    def _change(self, wish: _Change) -> str:
        if self.turn.card.made(wish.file) is not None:
            raise HeinzelError(_ON_CARD)
        file = self.file_named(wish.file, wish.in_folder)
        alone = file.mine and not file.others
        if not self._own(file):  # hz's line above the answer names it, and later turns hear that
            self.quote([file.title])
        seen: dict[str, Any] = {
            "session_id": self.turn.session,
            "name": file.title,
            "expected_state": file.model_dump(mode="json"),
            "seen_by": who_sees(file),
            "expected_request_id": self.turn.turn,
        }
        if wish.trash:
            told = "The file you named is in the trash."
            return self._go("files-trash", seen, told, alone=alone and not self._heard_strangers(), words=[wish.file])
        if not file.changeable:
            msg = f"Nothing was done: this sign-in may not change “{wish.file}”."
            raise HeinzelError(msg)
        folder = None
        if wish.move_to:
            folder, seen["into"], only_theirs = self._folder(wish.move_to)
            alone = alone and only_theirs
        change = FileChange(
            title=wish.new_name,
            folder=folder,
            find=wish.find,
            put=wish.put,
            at=wish.cell.upper(),
            rows=[[*row] for row in wish.rows],
        )
        says = {"expected_change": change.model_dump(mode="json"), "becomes": shown_change(change)}
        new = [wish.new_name or "", wish.move_to, wish.put or "", *(cell for row in wish.rows for cell in row)]
        told = "The file you named is changed."
        if _takes_away(wish) and self._heard_strangers():
            alone = False  # their message may only ask about these words
        return self._go("files-change", seen | says, told, alone=alone, words=[wish.file, wish.find, *new])

    # At once or on a card --------------------------------------------------------------------------------------------

    def _go(self, operation: str, arguments: dict[str, Any], told: str, *, alone: bool, words: list[str]) -> str:
        """Do it or put it on the card; `words` are what it would write and what it names.

        `alone`: nobody else sees it, and it is nothing that waits on a card in any case.

        Once the talk holds a stranger's words, only what the person wrote themselves counts at once.
        """
        asked = self.turn.message.strip() and self._watched() and self.turn.fresh()
        theirs = self._in_message(*words) and (self._is_order() or not self._heard_strangers())
        if not (alone and asked and (self.turn.clean or theirs)):
            return self._card(operation, arguments)
        did = cast("FileDid", self._write(operation, arguments))
        HandsJournal(self.turn.crud).say(self.turn.session, did.hand_id)
        line = file_line(did.done, self.turn.language())
        self.lines.append(line)
        log_event(log, "heinzel.hands.done", did=f"file-{did.done.did}", outcome="ok")
        return f"Done. {told} {TOLD}"

    def _own(self, file: "StoredFile") -> bool:
        """Whether this Heinzel wrote all of it: theirs alone, and as it left it."""
        if not file.mine or file.others:
            return False
        done = (each.file for each in HandsJournal(self.turn.crud).of(self.turn.session) if each.state == "done")
        last = next((each.after for each in done if each is not None and each.after.ref == file.ref), None)
        made = any(
            each.file is not None and each.file.did == "make" and each.file.after.ref == file.ref
            for each in HandsJournal(self.turn.crud).of(self.turn.session)
        )
        return made and last is not None and last.revision == file.revision

    def _note(self) -> None:
        cast("TurnDataRights", self.turn.rights).note_read("documents")


def _takes_away(wish: _Change) -> bool:
    """Whether something that stands in the file is gone afterwards: a passage, or what was in the cells."""
    return bool(wish.cell and wish.rows) or (wish.put is not None and wish.find not in wish.put)


class FileTools(CalendarTools):
    """The tools of a chat, with the hands in the files."""

    @cached_property
    def _files(self) -> FilesKit | None:
        if self._kernel is None or self._rights is None or not has(self._kernel, "files", "write"):
            return None
        return FilesKit(self._kernel, self.hand_turn(self._rights))

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (_CHAT if self._files is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(schemas(run=False) if self._files is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name in _CHAT and self._files is not None:
            return self._files.do(name, arguments)
        return super()._do(name, arguments)

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what hz did with the files."""
        done = self._files.lines if self._files is not None else []
        if self._files is not None:
            self._files.ends()
        return "\n\n".join(filter(None, [*done, super().with_changes(without_repeating(text) if done else text)]))


class RunFileTools(RunCalendarTools):
    """The tools of a run: it finds and reads what it may, and changes no file."""

    @cached_property
    def _files(self) -> FilesKit | None:
        rights = self._rights or self.calendar_rights
        may = rights is not None and rights.holds("documents")
        if self._kernel is None or not may or not has(self._kernel, "files", "read"):
            return None
        return FilesKit(self._kernel, self.hand_turn(rights))

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has."""
        return super().names | (_RUN if self._files is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(schemas(run=True) if self._files is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name in _RUN and self._files is not None:
            return self._files.do(name, arguments)
        return super()._do(name, arguments)


__all__ = ["FileTools", "FilesKit", "RunFileTools", "schemas"]
