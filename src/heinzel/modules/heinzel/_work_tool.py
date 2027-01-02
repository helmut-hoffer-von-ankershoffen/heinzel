"""`file_work`: a copy of a file in the shared space, for a Heinzel to change with its commands (ADR 0232).

A file its person added to the talk stays as it was, and so does one in a folder they gave to look at. The copy keeps
the mark of its words: a command that sees it has no network, and other Heinzels get it only as marked.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._point_models",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_mark",
]

from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._point_models import SHARED
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, Whose
from heinzel.modules.heinzel._thing_folder import GivenFolder
from heinzel.modules.heinzel._thing_mark import read_marked
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._commands import Commands
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._thing_tools import Things

FILE_WORK: Final = "file_work"


class _Work(BaseModel):
    file: str = Field(max_length=40)
    path: str = Field(default="", max_length=1000)


class WorkTool:
    """The tool of one turn; it is there where commands and a file are."""

    names: Final = frozenset({FILE_WORK})

    def __init__(self, crud: "SessionCrud", session: str, things: "Things", hands: "Commands | None") -> None:
        """`hands`: the commands of this Heinzel; without them there is nothing to change a file with."""
        self._kept, self._session, self._things, self._hands = MadeThings(crud, session), session, things, hands

    def knows(self, name: str) -> bool:
        """Whether it is this tool, and it is offered now."""
        return name == FILE_WORK and self._hands is not None and self._things.offered

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees it."""
        if not self.knows(FILE_WORK):
            return []
        return [
            {
                "name": FILE_WORK,
                "description": "Get a file of this chat ready to be changed: hz puts a copy into `Files` and says "
                "where, and you change the copy with `run`. The file your person gave stays as it is. What your "
                "commands leave in `Files` stands under your answer, where your person opens, saves or undoes it: "
                "name it, and don't write its path or its content out. Not needed for a file that is in `Files` "
                "already, nor in a folder where you may change things: there you change the file itself.",
                "schema": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string", "description": "The id under `things` or `pointed`."},
                        "path": {"type": "string", "description": "Only for a folder: which file in it."},
                    },
                    "required": ["file"],
                    "additionalProperties": False,
                },
            }
        ]

    def dispatch(self, arguments: dict[str, JsonValue]) -> str:
        """Put the copy there; where it is, for the model.

        Raises:
            HeinzelError: If there is no such file.
        """
        asked = _Work.model_validate(arguments)
        if self._hands is None:
            msg = "You have no commands here, so there is nothing to change a file with"
            raise HeinzelError(msg)
        if asked.file == SHARED:
            return f"It is in `{FILES}` already: change it there with `run`."
        thing = self._things.thing(asked.file)
        name, mark = thing.name, GIVEN if thing.came_from == "chat" else STRANGER
        if thing.kind != "folder":
            raw = self._kept.for_work(thing)
            if thing.kind == "picture" and not raw.startswith((b"\x89PNG", b"RIFF")):
                name = f"{Path(name).stem}.jpg"  # hz keeps a photo as the JPEG it drew of it
        elif not asked.path:
            msg = "This is a folder; name one of its files in `path`"
            raise HeinzelError(msg)
        elif thing.change:
            return f"You may change this file where it is: call `run` with `folder` {thing.path!r}. Make no copy."
        else:
            hands = self._hands
            raw, path, its = read_marked(GivenFolder(thing.path), asked.path, lambda: hands.record(Path(thing.path)))
            name, mark = path.rpartition("/")[2], max(GIVEN, its)
        self._things.heard()  # what a command sees of it, this turn has read
        mine = Whose(self._session, "", "a copy to work on")
        with self._hands.safely(outside=mark, read=True):
            path = self._hands.record().put(name, raw, mine, outside=mark)
        needs = ", with `marked: true`" if mark == STRANGER else ""
        return f"A copy is in `{FILES}/{path}`. Change that one with `run`{needs}; a command begins in `{FILES}`."


__all__ = ["FILE_WORK", "WorkTool"]
