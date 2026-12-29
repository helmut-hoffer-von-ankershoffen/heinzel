"""The tags of all notes: two that mean the same become one (ADR 0218). Who follows one is in `_topics`.

Joining two tags changes every note and every page of this workspace at once, and is taken back at once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_text",
]

import logging
import secrets
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_head import as_file, by_hand
from heinzel.modules.heinzel._note_models import MAX_TAGS, NoteBy, TagJoin
from heinzel.modules.heinzel._note_text import tags_of
from heinzel.services.core._durable_state import load
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._private_control import private_write
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._note_book import NoteBook

logger = logging.getLogger(__name__)

_KEPT: Final = 50
"""So many joins can be taken back."""

type Retag = Callable[[list[str]], list[str]]
"""How the tags of a note become other ones."""


class _Joins(BaseModel):
    joins: list[TagJoin] = Field(default_factory=list[TagJoin])


class Tags:
    """The tags of the notes of this workspace."""

    def __init__(self, book: "NoteBook") -> None:
        """`book`: the notes of whoever is signed in."""
        self._kernel, self._book, self._file = book.kernel, book, book.own / "tag-joins.json"

    def join(self, old: str, new: str, by: NoteBy) -> TagJoin:
        """Put `new` in the place of `old` in every note and page of this workspace, and for whoever follows it.

        Raises:
            HeinzelError: If they are one already, or nothing here has the old one.
        """
        from heinzel.modules.heinzel._topics import Topics  # noqa: PLC0415 - it needs the tags itself

        topics = Topics(self._kernel)
        followed = topics.known()
        with self._book.looking() as look:
            noted = look.tag_counts()
        there = [*noted, *followed]
        [old] = tags_of([old], there)
        [new] = tags_of([new], [tag for tag in there if tag != old])
        if old == new:
            msg = "These are one tag already"
            raise HeinzelError(msg)
        for each in self.joins():
            if not each.undone and each.old in {old, new} and each.old not in noted:
                msg = f"“{each.old}” became “{each.new}” already; take that back first, or use “{each.new}”"
                raise HeinzelError(msg)
        changed: dict[bool, list[str]] = {True: [], False: []}
        for note, before in self._each_with(old):
            changed[new in before].append(note)
        if not changed[True] and not changed[False] and old not in followed:
            msg = f"No note of this workspace has the tag “{old}”, and nobody follows it"
            raise HeinzelError(msg)
        self._retag({note: _instead(old, new) for note in [*changed[True], *changed[False]]})
        those = topics.follow_instead(old, new)
        done = TagJoin(
            join=f"t-{secrets.token_hex(5)}",
            old=old,
            new=new,
            at=datetime.now(UTC),
            by=by,
            notes=changed[False],
            both=changed[True],
            followers=those,
        )
        with self._book.writing():
            self._save([*self.joins(), done])
        return done

    def undo(self, join: str) -> TagJoin:
        """Bring both tags back where they were; a note that got the new one since keeps it.

        Raises:
            HeinzelError: If there is no such join, or it was taken back already.
        """
        found = next((each for each in self.joins() if each.join == join and not each.undone), None)
        if found is None:
            msg = "There is nothing to take back"
            raise HeinzelError(msg)
        back = {note: _instead(found.new, found.old) for note in found.notes}
        back |= {note: _beside(found.old) for note in found.both}
        self._retag(back)
        from heinzel.modules.heinzel._topics import Topics  # noqa: PLC0415 - as above

        Topics(self._kernel).follow_back(found.followers, found.new, found.old)
        done = found.model_copy(update={"undone": True})
        with self._book.writing():
            self._save([done if each.join == join else each for each in self.joins()])
        return done

    def meant(self, wanted: Iterable[str], noted: Iterable[str]) -> tuple[list[str], tuple[str, ...]]:
        """The tags a note gets for these words, and which of them nobody has used before.

        `noted`: the tags of the notes. A word that none of them has may be a topic somebody follows or wrote to, or a
        tag that became another. A note is written also when that can't be read.
        """
        from heinzel.modules.heinzel._topics import Topics  # noqa: PLC0415 - as above

        noted = frozenset(noted)
        tags = tags_of(wanted, noted)
        if noted.issuperset(tags):
            return tags, ()
        try:
            topics = Topics(self._kernel)
            tags = list(dict.fromkeys(tag if tag in noted else topics.named(tag) for tag in tags))
            there = noted.union(topics.known())
        except (HeinzelError, OSError, sqlite3.Error) as exc:
            log_event(logger, "heinzel.note.topics.unread", level=logging.WARNING, error=broke(exc))
            there = noted
        return tags, tuple(tag for tag in tags if tag not in there)

    def joins(self) -> list[TagJoin]:
        """The joins so far, the oldest first."""
        return load(self._file, "the list of joined tags", _Joins.model_validate_json, _Joins).joins

    def _each_with(self, tag: str) -> list[tuple[str, list[str]]]:
        """The notes and pages of this workspace with a tag, each with all its tags."""
        with self._book.looking() as look:
            notes = look.tags().get(tag, [])
        return [(note.note, note.tags) for note in notes if note.workspace == self._book.folder.own]

    def _retag(self, changes: Mapping[str, Retag]) -> None:
        """Give many notes other tags at once; no text changes, so no version is kept."""
        folder = self._book.folder
        with self._book.writing(), self._book.looking() as look:
            for note, how in changes.items():
                found = look.by_id(note)
                if found is None or found.workspace != folder.own:
                    continue
                opened = self._book.opened(found)
                tags = how(opened.head.tags)[:MAX_TAGS]
                if tags == opened.head.tags or opened.head.broken:
                    continue
                head = replace(opened.head, tags=tags, note=found.note)
                if by_hand(opened.head, opened.text):  # it stays the person's text
                    head = replace(head, by=NoteBy(), at=found.at)
                folder.write(found.path, as_file(found.title, head, opened.text))
                self._book.tells_of(found.about)

    def _save(self, joins: Sequence[TagJoin]) -> None:
        private_write(self._file, _Joins(joins=list(joins[-_KEPT:])).model_dump_json())


def _instead(old: str, new: str) -> Retag:
    return lambda tags: list(dict.fromkeys(new if each == old else each for each in tags))


def _beside(tag: str) -> Retag:
    return lambda tags: list(dict.fromkeys([*tags, tag]))
