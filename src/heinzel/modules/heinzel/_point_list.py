"""The list behind an `@` in the chat: what a person can point at, filtered while they type (ADR 0232).

It names what this Heinzel may use anyway: the files of the shared space, the folders its person gave it, what was added
to this talk, the notes, the other Heinzels and the connectors that work. No file is opened for it. Which folders are
given is asked at each question, so one that was taken back is gone from the next list.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_places",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._thing_models",
]

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._chat_places import off_here
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_operations import owner_only
from heinzel.modules.heinzel._note_folder import ENDING
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._point_index import Entry, Kept, Names, best, entry, kept
from heinzel.modules.heinzel._point_models import PointKind, PointList, PointRow
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._thing_folder import way_to
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._thing_models import switched_on
from heinzel.services.session._tool_places import McpPlaces

if TYPE_CHECKING:
    from heinzel.modules.heinzel._thing_models import Thing

HEADS: Final = frozenset({"web"})
_WAIT: Final = 0.08
"""Seconds an answer waits for folders that are still being gone through."""
_FEW: Final = 5
"""So many of each kind before anything is typed."""
_WORKS: Final = frozenset({"ready", "signed-in"})
_KINDS: Final[tuple[PointKind, ...]] = ("heinzel", "connector", "folder", "file", "note")
"""Of names that fit alike the ones there are few of come first."""


@dataclass(frozen=True, slots=True)
class _Source:
    """Where names come from, and how a name becomes a line."""

    names: Kept
    row: Callable[[Entry], PointRow]


def _where(top: str, path: str) -> str:
    return " / ".join([top, *path.split("/")[:-1]])


def _shared(kernel: Kernel) -> list[_Source]:
    space = shared_folder(kernel.settings)
    files, notes = (space / FILES).resolve(), (space / NOTES).resolve()

    def file(each: Entry) -> PointRow:
        kind: PointKind = "folder" if each.folder else "file"
        return PointRow(
            ref=f"space:{each.path}", kind=kind, name=each.name, where=_where(FILES, each.path), change=True
        )

    def note(each: Entry) -> PointRow:
        return PointRow(ref=f"note:{each.path}", kind="note", name=each.name[: -len(ENDING)], where="")

    return [
        _Source(kept(("files", files), lambda: Names(files)), file),
        _Source(kept(("notes", notes), lambda: Names(notes, ending=ENDING)), note),
    ]


def _given(folders: "Iterable[Thing]") -> list[_Source]:
    """What is in the folders this Heinzel was given; one that is closed now has nothing in the list."""
    found = list[_Source]()
    for each in folders:
        try:
            top, parts = way_to(each.path)
        except HeinzelError:
            continue

        def row(at: Entry, folder: "Thing" = each) -> PointRow:
            kind: PointKind = "folder" if at.folder else "file"
            where = _where(folder.name, at.path)
            return PointRow(
                ref=f"given:{folder.file}:{at.path}", kind=kind, name=at.name, where=where, change=folder.change
            )

        found.append(_Source(kept(("given", top, parts), partial(Names, top, parts)), row))
    return found


class _Now(Kept):
    """Names that are there already and need no look."""

    def __init__(self, entries: Sequence[Entry]) -> None:
        super().__init__()
        self.entries = entries

    def begin(self) -> None:
        """Nothing to begin."""


def _talk(things: "Sequence[Thing]") -> list[_Source]:
    """What was added to this talk, and the given folders themselves.

    What hz keeps of a file a Heinzel made stays out: the file itself is in the list, as it is now.
    """

    def row(each: Entry) -> PointRow:
        thing = by_id[each.path]
        if thing.kind == "folder":
            return PointRow(ref=f"given:{thing.file}:", kind="folder", name=thing.name, change=thing.change)
        return PointRow(ref=f"talk:{thing.file}", kind="file", name=thing.name)

    mine = [each for each in things if each.came_from != "here"]
    by_id = {each.file: each for each in mine if each.kind != "folder" or each.given or each.sent}
    named = [entry(each.name, each.file, changed=each.came_at.timestamp()) for each in by_id.values()]
    return [_Source(_Now(named), row)]


def _heinzels(kernel: Kernel, crud: SessionCrud, session: str) -> _Source:
    def look() -> list[Entry]:
        return [entry(each.name, each.session) for each in Others(JobJournal(crud), session).living()]

    names = kept(("heinzels", kernel.settings.state_dir, crud.repository.principal_id, session), lambda: Kept(look))
    return _Source(names, lambda each: PointRow(ref=f"heinzel:{each.path}", kind="heinzel", name=each.name))


def _connectors(kernel: Kernel, crud: SessionCrud, session: str) -> _Source:
    def look() -> list[Entry]:
        if not kernel.provides(McpPlaces):
            return []
        off = off_here(crud.repository.control_read(session).events)
        places = kernel.resolve(McpPlaces).places()
        return [entry(each.name, each.place) for each in places if each.state in _WORKS and each.place not in off]

    names = kept(("connectors", kernel.settings.state_dir, session), lambda: Kept(look))
    return _Source(names, lambda each: PointRow(ref=f"place:{each.path}", kind="connector", name=each.name))


def _best(sources: Sequence[_Source], words: str, limit: int) -> list[PointRow]:
    found = list[tuple[tuple[int, int, float], PointRow]]()
    for source in sources:
        for how, each in best(source.names.entries, words, limit if words.strip() else _FEW):
            row = source.row(each)
            found.append(((how, _KINDS.index(row.kind), -each.changed), row))
    if not words.strip():
        # Files of all folders together: the newest few. Everything else keeps its own few.
        files = sorted((each for each in found if each[1].kind == "file"), key=lambda each: each[0][2])[:_FEW]
        found = [*files, *sorted((each for each in found if each[1].kind != "file"), key=lambda each: each[0])]
        return [row for _, row in found][:limit]
    return [row for _, row in sorted(found, key=lambda each: each[0])][:limit]


def point_rows(kernel: Kernel, crud: SessionCrud, session: str, words: str, limit: int) -> PointList:
    """What fits `words`, in at most `_WAIT` seconds of waiting."""
    until = time.monotonic() + _WAIT
    journal = ThingJournal(crud, session)
    things = journal.all() if switched_on() else []  # refuses a Heinzel that is not this person's
    folders = [each for each in things if each.kind == "folder" and (each.given or each.sent)]
    shared = _shared(kernel) if switched_on() else []
    sources = [
        *_talk(things),
        *shared,
        *_given(folders),
        _heinzels(kernel, crud, session),
        _connectors(kernel, crud, session),
    ]
    for each in sources:
        each.names.begin()
    more = [each.names.wait(until) for each in sources]
    return PointList(rows=_best(sources, words, limit), more=any(more))


def register_point_operations(module: Module) -> None:
    """Declare the list behind an `@`."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def point_list(  # noqa: PLR0913, PLR0917 - whose chat, which words, how many
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Annotated[SessionId, Field(description="The Heinzel whose chat it is.")],
        words: Annotated[str, Field(max_length=100, description="What stands behind the @; none for the newest.")] = "",
        limit: Annotated[int, Field(ge=1, le=50, description="How many at most.")] = 30,
    ) -> PointList:
        """List what a message can point at with an @: files, folders, notes, Heinzels and connectors, by name.

        Raises:
            HeinzelError: If somebody else asks, or an agent.
        """
        try:
            owner_only(current)
        except HeinzelError:
            msg = "Only you see what your messages can point at, and no agent does it for you"
            raise HeinzelError(msg) from None
        return point_rows(kernel, service, session_id, words, limit)


__all__ = ["point_rows", "register_point_operations"]
