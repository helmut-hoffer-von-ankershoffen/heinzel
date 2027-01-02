"""The files a Heinzel made, changed and removed, by its commands and by hz's tools, from the first day on (ADR 0242).

The list of each folder says what changed and which commands ran then (`_space_record`). When several did, hz can't
tell which it was, and says so. What is shown of a file comes from hz's copies alone, never from the folder.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_journal",
]

import base64
import difflib
import hashlib
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._done_answers import Answers, looks_for
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_models import (
    LONGEST,
    DoneBy,
    DoneEarlier,
    DoneFile,
    DoneFileOpened,
    DoneFiles,
    DoneLine,
)
from heinzel.modules.heinzel._helper_record import helpers_in
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._shared_space import FILES
from heinzel.modules.heinzel._space_record import Page
from heinzel.modules.heinzel._thing_journal import told_by_its_bytes

if TYPE_CHECKING:
    from heinzel.modules.heinzel._command_models import Command
    from heinzel.modules.heinzel._commands import Commands, Known
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._space_record import Change, Newest, SpaceRecord, State, Whose

PIECE: Final = 40
_COMPARED: Final = 4_000
"""A text with more lines is shown, and not compared line by line."""
_LINES: Final = 400
_AROUND: Final = 2
_LARGE: Final = 1_600
"""The longer side of a picture, in pixels."""


class Files:
    """What one Heinzel did to files."""

    def __init__(self, crud: "SessionCrud", session: str, hands: "Commands", commands: "Sequence[Known]") -> None:
        """`commands`: all of this Heinzel, also those that ended long ago."""
        self._session, self._hands = session, hands
        events = crud.repository.control_read(session).events
        self._answers, self._helpers = Answers(crud, session, events), helpers_in(events, session)
        self._commands: dict[str, Command] = {each.about.id: each.about for each in commands}
        lines = MadeThings(crud, session).lines(events=events)
        self._made = {(each.line.folder, each.line.number): turn for turn, its in lines.items() for each in its}
        """Which answer hz's own tools made a change for, by the folder and the number of the change."""
        given = [*(each.given for each in self._commands.values()), *(folder for folder, _ in self._made)]
        self._folders = {_short(each): each for each in ["", *given]}
        """By the short name a page calls each by; hz makes no path from what a page sends."""
        self._crud, self._names = crud, dict[str, str]()

    def record_lists(self) -> Iterator[tuple[str, str, Path]]:
        """List the folders this Heinzel could have worked in.

        Yields:
            A folder's short id, display name and path to its journal.
        """
        for short, folder in self._folders.items():
            path = Path(folder) if folder else None
            yield short, path.name if path else FILES, self._hands.record_list(path)

    def _record(self, folder: str) -> "SpaceRecord":
        return self._hands.record(Path(folder) if folder else None)

    def page(
        self, *, before: str = "", words: str = "", command: str = "", file: str = "", most: int = PIECE
    ) -> DoneFiles:
        """A piece of the list, the newest first.

        Each file stands in it once, by its newest change. With `file`, a change of it, all changes of that file;
        with `command` all that this one may have done.

        Raises:
            HeinzelError: If `before` is no place in it.
        """
        cursor = self._place(before)
        holds = looks_for(words) if words.strip() else None
        found = list[tuple["Change", str, DoneEarlier | None]]()
        only = self._change(file) if file else None
        for short, folder in self._folders.items():
            if only is not None and only[0] != folder:
                continue
            after = (cursor[0], cursor[2] if cursor[1] == short else 0) if cursor is not None else None
            path = only[1].path if only is not None else ""
            wanted = Page(most + 1, self._session, self._looked(holds, folder), after, command, path)
            if command or path:
                found += [(change, folder, None) for change in self._record(folder).page(wanted)]
            else:
                found += [(each.change, folder, _earlier(each)) for each in self._record(folder).files(wanted)]
        found.sort(key=lambda each: (each[0].at, each[0].number), reverse=True)
        piece = found[:most]
        restored = {
            (folder, number)
            for folder in {folder for _, folder, _ in piece}
            for number in self._record(folder).brought_back([each.number for each, its, _ in piece if its == folder])
        }
        files = [
            self._shown(change, folder, back=(folder, change.number) in restored).model_copy(
                update={"earlier": earlier}
            )
            for change, folder, earlier in piece
        ]
        last = piece[-1] if len(found) > most else None
        return DoneFiles(
            able=True,
            files=files,
            before=f"{last[0].at!r} {_short(last[1])} {last[0].number}" if last is not None else "",
        )

    @staticmethod
    def _looked(holds: Callable[[str], bool] | None, folder: str) -> Callable[[str], bool] | None:
        return None if holds is None else lambda said: holds(f"{Path(folder).name if folder else FILES}/{said}")

    def _place(self, before: str) -> tuple[float, str, int] | None:
        if not before:
            return None
        try:
            at, folder, number = before.split(" ")
            return float(at), folder, int(number)
        except ValueError:
            msg = "hz doesn't know this place in the list"
            raise HeinzelError(msg) from None

    def _shown(self, change: "Change", folder: str, *, back: bool) -> DoneFile:
        who = [self._by(each) for each in change.whose]
        turns = {each.turn if (each := self._commands.get(by.command)) else "" for by in change.whose}
        turn = turns.pop() if len(turns) == 1 else ""  # also when two commands of one answer ran at once
        if len(change.whose) == 1:
            turn = turn or self._made.get((folder, change.number), "")
        return DoneFile(
            id=f"{_short(folder)}-{change.number}",
            at=datetime.fromtimestamp(change.at, UTC),
            what=change.what,
            path=change.path,
            where=Path(folder).name if folder else FILES,
            size=change.size,
            who=who,
            why=self._answers.of(turn) if turn else None,
            number=change.number,
            folder=folder,
            can_restore=change.before and not back,
            restored=back,
            outside=change.outside > 0,
        )

    def _by(self, whose: "Whose") -> DoneBy:
        about = self._commands.get(whose.command)
        helper = self._helpers.get(about.turn.partition(".")[2]) if about is not None else None
        return DoneBy(
            session_id=whose.session,
            heinzel=self._name(whose.session),
            helper=hidden(helper.name) if helper is not None else "",
            command=whose.command,
            name=hidden(whose.name),
        )

    def _name(self, session: str) -> str:
        if session not in self._names:
            try:
                self._names[session] = self._crud.snapshot(session, limit=1).name if session else ""
            except HeinzelError:
                self._names[session] = ""
        return self._names[session]

    # One of them ------------------------------------------------------------------------------------------------------

    def opened(self, which: str) -> DoneFileOpened:
        """One file after a change, and what is different; only a change this Heinzel may have made.

        Raises:
            HeinzelError: If there is none.
        """
        _, _, before, after = self._change(which)
        return _opened(which, before, after)

    def _change(self, which: str) -> "tuple[str, Change, State, State]":
        """One change this Heinzel may have made: its folder, itself, and the file before and after it.

        Raises:
            HeinzelError: If there is none.
        """
        short, _, number = which.partition("-")
        where = self._folders.get(short)
        if where is not None and number.isdecimal():
            change, before, after = self._record(where).states(int(number))
            if any(each.session == self._session for each in change.whose):
                return where, change, before, after
        msg = "There is no such change here"
        raise HeinzelError(msg)


def _short(folder: str) -> str:
    return hashlib.sha256(folder.encode("utf-8", "surrogateescape")).hexdigest()[:12] if folder else "0"


def _earlier(newest: "Newest") -> DoneEarlier:
    return DoneEarlier(made=newest.made, changed=newest.changed, removed=newest.removed, later=newest.later)


def _opened(which: str, before: "State", after: "State") -> DoneFileOpened:
    shown = after if after.there else before
    found = DoneFileOpened(id=which, kind="other", kept_before=before.raw is not None, kept_after=after.raw is not None)
    if shown.raw is None:
        return found
    if (text := _text(shown.raw)) is None:
        picture = _picture(shown.raw)
        return found.model_copy(update={"kind": "picture", "picture": picture}) if picture else found
    clean = hidden(text)
    old = _text(before.raw) if before.raw is not None else "" if not before.there else None
    lines, whole = list[DoneLine](), True
    if after.there and before.there and old is not None:
        lines, whole = _changed(hidden(old), clean)
    return found.model_copy(
        update={
            "kind": "text",
            "text": clean[:LONGEST],
            "lines": lines,
            "whole": whole and len(clean) <= LONGEST,
            "hidden": clean != text or (old is not None and hidden(old) != old),
        }
    )


def _text(raw: bytes) -> str | None:
    if b"\0" in raw[:8000]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _picture(raw: bytes) -> str:
    """Hz's own drawing of a picture or of the first page of a PDF; empty when it can't look into the file."""
    try:
        kind = told_by_its_bytes(raw, "")
        if kind == "pdf":
            drawn = fence.pdf_page(raw, 1, _LARGE)
        elif kind in {"jpeg", "png", "webp"}:
            drawn = fence.picture(raw, cast("fence.Opens", kind), _LARGE)
        else:
            return ""
    except HeinzelError:
        return ""
    return base64.b64encode(drawn.jpeg).decode("ascii")


def _changed(old: str, new: str) -> tuple[list[DoneLine], bool]:
    """The lines that are different, with two around each; and whether that is all of them."""
    before, after = old.splitlines(), new.splitlines()
    if len(before) > _COMPARED or len(after) > _COMPARED:
        return [], False
    lines = list(_between(before, after))
    return lines[:_LINES], len(lines) <= _LINES


def _between(before: list[str], after: list[str]) -> Iterator[DoneLine]:
    match = difflib.SequenceMatcher(None, before, after, autojunk=len(before) + len(after) > _LINES)
    for number, group in enumerate(match.get_grouped_opcodes(_AROUND)):
        if number or group[0][1]:
            yield DoneLine(sign="@", text="")
        for tag, a, b, c, d in group:
            if tag == "equal":
                yield from (DoneLine(sign=" ", text=line) for line in before[a:b])
                continue
            yield from (DoneLine(sign="-", text=line) for line in before[a:b])
            yield from (DoneLine(sign="+", text=line) for line in after[c:d])


__all__ = ["PIECE", "Files"]
