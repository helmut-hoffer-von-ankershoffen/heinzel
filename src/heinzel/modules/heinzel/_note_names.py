"""Another name for notes whose file is called as a list, `index.md` or `log.md` (ADR 0218).

hz made such notes before these names were kept. Each gets a number behind its name, goes by its old one as well, and
the links of the others follow. What somebody wrote by hand under such a name is left alone, for another program may
write on in it: the app names these files.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_models",
]

import contextlib
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_folder import ENDING, is_kept_name
from heinzel.modules.heinzel._note_head import as_file, by_hand, taken_off
from heinzel.modules.heinzel._note_models import NoteBy

if TYPE_CHECKING:
    from heinzel.modules.heinzel._note_book import NoteBook, Open
    from heinzel.modules.heinzel._note_index import Look


def number_them(book: "NoteBook", paths: Sequence[str]) -> None:
    """Give these files of this workspace another name, while nobody else writes; one that can't get it stays."""
    done = dict[str, str]()
    for path in paths:
        with contextlib.suppress(HeinzelError, OSError):
            if to := _number(book, path):
                done[path] = to
    with contextlib.suppress(HeinzelError, OSError), book.index.looking() as look:
        for path, to in done.items():
            if (note := look.at_path(to)) is not None:
                for each in look.linked_from(note):
                    if each.note is not None:
                        book.mend(each.note, path, to)


def _number(book: "NoteBook", path: str) -> str:
    """Its new path; empty if it is no note of hz any more."""
    changed = (book.folder.root / path).stat().st_mtime
    head, text = taken_off(book.folder.read(path))
    if not head.note:
        return ""
    to = book.folder.with_a_number(path)
    old, new = (each.rpartition("/")[2].removesuffix(ENDING) for each in (path, to))
    head = replace(head, aliases=[old, *(each for each in head.aliases if each != old)])
    if by_hand(head, text):  # it stays the person's text, from the day they wrote it
        head = replace(head, by=NoteBy(), at=datetime.fromtimestamp(changed, UTC))
    book.folder.write(to, as_file(new, head, text))
    book.folder.take_away(path)
    return to


def title_again(book: "NoteBook", look: "Look", now: "Open", title: str) -> str:
    """The title an Undo gives a note back: the old one, with a number behind it if that is the name of a list now."""
    if not is_kept_name(title) or title == now.note.title:
        return title
    stem, _, number = now.note.title.rpartition(" ")
    if stem == title and number.isdecimal():
        return now.note.title  # it got its number since then
    folder, count = now.note.path.rpartition("/")[0], 2
    while ((there := look.titled(f"{title} {count}")) is not None and there.id != now.note.id) or book.folder.there(
        f"{folder}/{title} {count}{ENDING}"
    ):
        count += 1
    return f"{title} {count}"


__all__ = ["number_them", "title_again"]
