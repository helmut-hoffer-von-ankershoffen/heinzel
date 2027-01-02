"""Where a file comes from that a Heinzel works on, and where the result goes (ADR 0236).

A file is named by its id in the chat, by its place in the shared `Files`, or by a folder its person gave and its place
in there. A result lies in `Files`, or in a folder given to look and change. What was there before is kept by the record
of that folder (ADR 0224) and beside the answer (ADR 0232), so it can be brought back.

Nobody's file is replaced by accident: hz replaces one only if it still is what this talk saw of it last.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_mark",
]

import contextlib
import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from secrets import token_hex
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import GIVEN, STRANGER, Whose
from heinzel.modules.heinzel._thing_folder import GivenFolder, SharedFolder, same_name
from heinzel.modules.heinzel._thing_mark import read_marked

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._given_folders import GivenTo
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._space_record import SpaceRecord
    from heinzel.modules.heinzel._thing_models import Thing
    from heinzel.modules.heinzel._thing_tools import Things

SHARED: Final = "files"
_LONGEST: Final = 180
"""Bytes of a name; macOS takes 255, and a number may come behind it."""


@dataclass(frozen=True, slots=True)
class Source:
    """A file to work on."""

    raw: bytes = field(repr=False)
    name: str
    key: str
    """How this talk calls it."""
    where: tuple[str, str] | None = None
    """The folder it lies in, empty for the shared one, and its place there; None for one that is only in the chat."""
    newest: str | None = None
    """The print of what stands at that place by what this talk knows; None if it may not be replaced."""
    by_folder: bool = False
    """Whether it was found in the folder the result goes to."""


@dataclass(frozen=True, slots=True)
class Saved:
    """A result, where it is now."""

    thing: str
    place: str
    version: int
    same: bool
    """Whether it is what stood there before."""
    undo: bool
    """Whether its person can go back to what was there."""


class Places:
    """The files one turn may work on, and where its results go."""

    def __init__(  # noqa: PLR0913 - one turn, and what it may
        self,
        kernel: "Kernel",
        crud: "SessionCrud",
        session: str,
        turn: str,
        things: "Things",
        *,
        heard: Callable[[int], None],
        outside: Callable[[], int],
        read: Callable[[], bool],
        watched: bool,
    ) -> None:
        """`heard`: told whose words a file may hold before the model sees them. `outside`: whose this turn has read.

        `read`: whether private data of its person is in this chat, and so may be in a result.
        """
        self._crud, self._session, self._turn, self._things = crud, session, turn, things
        self._hands = Commands(kernel, crud, session)
        self.kept = MadeThings(crud, session)
        self._heard, self._outside, self._read, self._watched = heard, outside, read, watched
        self._results = dict[str, tuple[str, str]]()
        """Where the result of a file lies that this turn has worked on: asked once more, it takes the same place."""
        self._made = dict[tuple[str, str], str]()
        """What this turn has made, by its place."""
        self._lock = threading.Lock()

    def looks_into(self) -> list[tuple[str, GivenFolder]]:
        """The folders this turn may look into, each as it can name it, and `Files` last."""
        given, here = folders_of(self._crud, self._session), {each.path for each in self._things.here.values()}
        found = [
            (_called(each, given), GivenFolder(str(each.path)))
            for each in given
            if not each.why and (self._things.hears_all or str(each.path) in here)
        ]
        return [*found, *([(FILES, SharedFolder(self._hands.files()))] if self._things.hears_all else [])]

    def folder(self, said: str) -> tuple[str, str, GivenFolder]:
        """The folder these words name, to look into: the given one it is in, empty for `Files`, and the way in it.

        Raises:
            HeinzelError: If it was not given, or this turn goes without it.
        """
        top, below = self._folder(said)
        if ".." in below.split("/"):
            msg = "Your person has not given you this folder"
            raise HeinzelError(msg)
        if not self._things.hears_all and top not in {each.path for each in self._things.here.values()}:
            msg = "You go without your earlier answers here, so name a folder that came with this message"
            raise HeinzelError(msg)
        return top, below, GivenFolder(top) if top else SharedFolder(self._hands.files())

    def record(self, folder: str) -> "SpaceRecord":
        """What hz knows of the files in a given folder, or in `Files`."""
        return self._record(folder)

    def to_change(self) -> list[str]:
        """The folders of its person in which it may change something, as it can name them."""
        given = folders_of(self._crud, self._session)
        return [f"“{_called(each, given)}”" for each in given if each.change and not each.why]

    # What there is ----------------------------------------------------------------------------------------------------

    def source(self, file: str, path: str = "", folder: str = "") -> Source:
        """The file the model names; `folder`: where the result goes, and often it means that the file lies there too.

        Raises:
            HeinzelError: If there is none, there are two, or it can't be read.
        """
        file, path = file.strip(), path.strip().strip("/")
        if re.fullmatch(r"f-\w{6}", file) and (thing := self._thing(file)).kind != "folder":
            return self._of_thing(thing)
        if not self._things.hears_all and file not in self._things.here:
            return self._made_now("/".join(filter(None, [file.strip("/"), path])))
        if (found := self._named(file)) is not None:
            return self._in(found[0], "/".join(filter(None, [found[1], path])))
        first, _, rest = file.strip("/").partition("/")
        shared = not first or same_name(first, FILES)
        if shared and (path or not rest):
            return self._in("", "/".join(filter(None, [rest, path])))
        if path and not shared:  # a folder in `Files`, said without it
            with contextlib.suppress(HeinzelError):
                return self._in("", f"{file.strip('/')}/{path}")
        named = rest if shared else file
        chat = [each for each in self.kept.all() if each.came_from == "chat" and each.file in self._things.here]
        here = next((each for each in chat if each.name == named), None)
        there = None if shared else self._by_folder(named, folder)
        if here is not None and there is not None and there.where is not None:
            top = Path(there.where[0]).name or FILES
            msg = (
                f"“{named}” is in this chat and in “{top}”. Say which: `file` {here.file}, or `file` “{top}” with "
                f"`path` “{there.where[1]}”"
            )
            raise HeinzelError(msg)
        if there is None:
            there = self._of_thing(here) if here is not None else self._in("", named)
        return there

    def _made_now(self, said: str) -> Source:
        """What this turn made itself, by its name: all that a turn without earlier answers may name.

        Raises:
            HeinzelError: If it made none of this name.
        """
        for (top, path), thing in reversed(self._made.items()):
            ways = (f"{Path(top).name if top else FILES}/{path}", path, path.rpartition("/")[2])
            if any(same_name(said, each) for each in ways):
                return self._of_thing(self.kept.get(thing))
        here = ", ".join(self._things.here) or "none"
        msg = f"You go without your earlier answers here, so name a file by its id ({here}), or one that you just made"
        raise HeinzelError(msg)

    def given(self, said: str) -> tuple[str, str] | None:
        """The given folder these words begin with, and the way in it; None for any other file.

        Raises:
            HeinzelError: If two folders have this name.
        """
        return self._named(said.strip())

    def _by_folder(self, named: str, folder: str) -> Source | None:
        """The file of this name in the folder the result goes to; None if it is a file from elsewhere."""
        top, below = self._folder(folder)
        if not folder.strip() or not (top or below):
            return None
        try:
            return replace(self._in(top, f"{below}/{named}" if below else named), by_folder=True)
        except HeinzelError:
            return None

    def _named(self, said: str) -> tuple[str, str] | None:
        """The given folder these words begin with, by its id, its place or its name, and the way in it.

        `Files` is always the shared folder; one that was given and is called so goes by its place.

        Raises:
            HeinzelError: If two have this name.
        """
        given = folders_of(self._crud, self._session)
        ids = {thing.file: thing.path for thing in self.kept.folders()}
        if said in ids:
            return next(((str(each.path), "") for each in given if str(each.path) == ids[said]), None)
        if said.startswith(("/", "~")):
            with contextlib.suppress(RuntimeError):  # ~ of somebody who is not here
                at = Path(said).expanduser()
                inside = [each.path for each in given if at.is_relative_to(each.path)]
                if inside:
                    top = max(inside, key=lambda each: len(each.parts))
                    way = str(at.relative_to(top))
                    return str(top), "" if way == "." else way
            return None
        first, _, rest = said.strip("/").partition("/")
        found = [each for each in given if same_name(each.name, first) and not same_name(first, FILES)]
        if len(found) > 1:
            msg = f"Two folders are called “{first}”. Name it by its place: {' or '.join(str(e.path) for e in found)}"
            raise HeinzelError(msg)
        return (str(found[0].path), rest) if found else None

    def _thing(self, file: str) -> "Thing":
        found = next((each for each in self.kept.all() if each.file == file), None)
        if found is not None and found.came_from == "here":
            return found
        return self._things.thing(file)

    def _of_thing(self, thing: "Thing") -> Source:
        self._heard(GIVEN if thing.came_from == "chat" else 0)
        where = next(
            (
                each.file
                for lines in self.kept.lines().values()
                for each in reversed(lines)
                if each.line.thing == thing.file
            ),
            None,
        )
        if where is not None:
            self._heard(self._record(where[0]).mark_of(where[1]))
        return Source(self.kept.for_work(thing), thing.name, thing.file, where, self._newest(where))

    def _newest(self, where: tuple[str, str] | None) -> str | None:
        """The print of what this talk left at that place last."""
        states = self.kept.versions(*where) if where is not None else []
        thing = next((each.thing for each in reversed(states) if each.now), states[-1].thing if states else "")
        return self.kept.digest(self.kept.whole(self.kept.get(thing))) if thing else None

    def _in(self, folder: str, path: str) -> Source:
        """A file in the shared folder, or in one that was given.

        Raises:
            HeinzelError: If there is none.
        """
        if not path:
            msg = "This is a folder; name one of its files in `path`"
            raise HeinzelError(msg)
        try:
            opened = GivenFolder(folder) if folder else SharedFolder(self._hands.files())
            raw, path, mark = read_marked(opened, path, lambda: self._record(folder))
        except HeinzelError as exc:
            if folder:
                raise
            here, given = ", ".join(self._things.here) or "none", folders_of(self._crud, self._session)
            names = ", ".join(f"“{_called(each, given)}”" for each in given)
            more = f". For one in a folder say the folder in `file` and the file in `path`: {names}" if given else ""
            msg = f"{exc}. Name a file by its id ({here}) or by its place in `{FILES}`{more}"
            raise HeinzelError(msg) from None
        self._heard(GIVEN if folder else 0)
        self._heard(mark)
        may = not folder or self._may_change(folder)
        return Source(
            raw, path.rpartition("/")[2], f"{folder}/{path}", (folder, path), self.kept.digest(raw) if may else None
        )

    def is_there(self, source: Source, folder: str) -> bool:
        """Whether `folder` only says where this file lies already, so that the result takes its place."""
        if not folder.strip() or source.by_folder:
            return True
        top, below = self._folder(folder)
        return source.where is not None and source.where[0] == top and same_name(_above(source.where[1]), below)

    def _may_change(self, folder: str) -> bool:
        """Asked anew each time: its person may have taken the folder back."""
        given = [each for each in folders_of(self._crud, self._session) if str(each.path) == folder]
        return bool(given) and given[0].change is True and not given[0].why

    def _record(self, folder: str) -> "SpaceRecord":
        return self._hands.record(Path(folder) if folder else None)

    # Where it goes ----------------------------------------------------------------------------------------------------

    def save(  # noqa: PLR0913 - a result, what it is made of, and where to
        self,
        raw: bytes,
        name: str,
        *,
        of: Source | None = None,
        folder: str = "",
        replace: bool = False,
        shows: bytes | None = None,
        what: str = "",
    ) -> Saved:
        """Put a result where it belongs, keep it for the answer, and say where it is.

        `of`: the file it was made from. `replace`: it takes the place of that one; else it lies beside it. A second
        result of the same file in one answer takes the place of the first.

        Raises:
            HeinzelError: If it can't be written there, or somebody else changed that file in the meantime.
        """
        with self._lock:
            again = self._results.get(of.key) if of is not None else None
            if again is not None and again[1].rpartition("/")[2] == name:
                where, over = again, self._newest(again)
            elif of is not None and replace and of.where is not None and of.where[1].rpartition("/")[2] == name:
                where, over = of.where, of.newest
                if over is None:
                    where = ("", name)
            else:
                top, below = self._folder(folder)
                where, over = (top, f"{below}/{name}" if below else name), None
            if where[0]:
                self._may_write(where[0])
            thing = self.kept.keep(raw, name, self._turn, shows=shows).file
            record, mine = self._record(where[0]), Whose(self._session, "", what[:80])
            outside = self._outside()
            with self._hands.safely(outside=outside, read=self._read()):
                change = record.placed(where[1], raw, mine, outside=outside, over=over)
            self.kept.made(self._turn, f"m-{token_hex(6)}", [(record.folder, where[0], change)])
            if of is not None:
                self._results[of.key] = (where[0], change.path)
            self._results[thing] = (where[0], change.path)
            self._made[where[0], change.path] = thing
            states = self.kept.versions(where[0], change.path)
            top = Path(where[0]).name if where[0] else FILES
            return Saved(
                thing, f"{top}/{change.path}", states[-1].number if states else 1, change.number == 0, change.before
            )

    def _may_write(self, folder: str) -> None:
        """Hold a change in a folder of the person to what they gave.

        Raises:
            HeinzelError: If this turn may not change it.
        """
        if not self._may_change(folder):
            msg = f"You may only look into “{Path(folder).name}”. Leave `folder` out: then it goes into `{FILES}`"
            raise HeinzelError(msg)
        if not self._watched or self._outside() >= STRANGER:
            msg = (
                "After a stranger's words, or while nobody watches, hz changes nothing in a folder of your person. "
                f"Leave `folder` out: then it goes into `{FILES}`, and say so"
            )
            raise HeinzelError(msg)

    def _folder(self, said: str) -> tuple[str, str]:
        """The folder a result goes to: a given one, or one in the shared space; and the way in it.

        Raises:
            HeinzelError: If it is a folder that was not given.
        """
        said = said.strip()
        plain = said.strip("/")
        if plain.casefold() in {"", FILES.casefold()}:
            return "", ""
        if (found := self._named(said)) is not None:
            return found
        given = folders_of(self._crud, self._session)
        if said.startswith(("/", "~")) or ".." in plain.split("/"):
            names = ", ".join(f"“{_called(each, given)}”" for each in given if each.change)
            msg = (
                "Your person has not given you this folder. "
                + (f"These you may change: {names}. " if names else "They can give it with the plus beside the field. ")
                + f"Without `folder` it goes into `{FILES}`"
            )
            raise HeinzelError(msg)
        first, _, rest = plain.partition("/")
        below = rest if same_name(first, FILES) else plain
        return "", "/".join(name_for(part) for part in below.split("/") if part)


def _called(folder: "GivenTo", given: "Sequence[GivenTo]") -> str:
    """How to name a given folder so that no other one is meant."""
    alike = [each for each in given if same_name(each.name, folder.name)]
    return folder.name if len(alike) == 1 and not same_name(folder.name, FILES) else str(folder.path)


def _above(path: str) -> str:
    return path.rpartition("/")[0]


def name_for(said: str, ending: str = "") -> str:
    """A name a file can have, close to the one that was wished for; `ending`: the one it gets if it has none."""
    said = re.sub(r"\s*[/\\:]\s*", "-", said.strip())
    stem, dot, own = said.rpartition(".")
    if not dot or not re.fullmatch(r"\w{1,5}", own) or (ending and own.casefold() != ending.casefold()):
        stem, own = said if not dot or not re.fullmatch(r"[A-Za-z]{2,5}", own) else stem, ending
    stem = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]", "", stem)
    stem = " ".join(stem.split()).strip(" .") or "file"
    while len(stem.encode()) > _LONGEST:
        stem = stem[:-1]
    return f"{stem.strip()}.{own}" if own else stem.strip()


__all__ = ["SHARED", "Places", "Saved", "Source", "name_for"]
