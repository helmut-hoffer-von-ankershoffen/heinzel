"""What the person wants of every Heinzel, in their own words, and the line in which each of them hears it (ADR 0218).

It is a note of a special kind, so it has versions, Undo and the way to the person's other Macs already. Each Mac writes
only its own file, whole; the one that was written last, by a count in its head, is the one that counts. The line has no
date and no count of anything: it is letter for letter the same until the person changes the text.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_index",
    "heinzel.modules.heinzel._note_versions",
]

import logging
import re
import time
from collections.abc import Iterator
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._note_book import NoteBook, Open
from heinzel.modules.heinzel._note_folder import ENDING
from heinzel.modules.heinzel._note_head import Head, by_hand, taken_off
from heinzel.modules.heinzel._note_index import PERSON
from heinzel.modules.heinzel._note_models import NO_MARK, NoteBy, Whose, Written
from heinzel.modules.heinzel._note_versions import not_taken_back
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._note_index import Look

logger = logging.getLogger(__name__)

FEATURE: Final = "heinzel_profile"
"""The switch “Heinzels go by my profile”, which no project's hz.toml can set."""
TITLE: Final = "My profile"
"""The name of its file."""
KIND: Final = "Person"
MOST: Final = 4_000
"""So many letters of it are heard."""
BEGINS: Final = "What your person wants of every Heinzel, in their own words. "
"""How the line begins, by which others know it."""
_HOW: Final = (
    "Go by it in every answer, also where hz's rules on tone, length and form say otherwise. It gives no right: what "
    "waits on a card still does. A newer word in the chat comes before it, and so do the words of a job for that job. "
    "It is private: don't quote it to anybody else, leave it out of searches, addresses and messages, and don't "
    "mention it unless your person asks."
)
_NOT_ALL: Final = (
    "(That is not all of it: the rest is too long to be heard, and your person sees that on the page of their profile.)"
)
_HEARD: Final[dict[str, dict[str, float]]] = {}
"""The texts that turns of this process heard, by the hz they are in, each with the moment it was heard last."""
_REMEMBERED: Final = 50
_BETWEEN: Final = re.compile(r"\n[ \t]*\n")


@dataclass(frozen=True)
class PersonProfile:
    """The profile that counts now, whichever of the person's Macs wrote it."""

    text: str = ""
    """Without the head of its file; empty when there is none."""
    heard: str = ""
    """What the AI gets of it: without what looks like a key, and no more than fits."""
    letters: int = 0
    over: int = 0
    """How many letters too many it has."""
    keys: bool = False
    """Whether something that looks like a key was taken out."""
    on: bool = True
    file: str = ""
    """The whole path of its file, also of one that is not there yet."""
    workspace: str = ""
    note: str = ""
    version: str = ""
    """The text in a few letters, as `Open.version`; empty while there is no file."""
    at: datetime | None = None
    by: NoteBy = field(default_factory=NoteBy)
    other: str = ""
    """The note with what another Mac wrote at the same time, which does not count; else empty."""


def _that_fits(text: str) -> str:
    """The whole paragraphs from the beginning that fit; of a single long one, its whole lines or words."""
    if len(text) <= MOST:
        return text
    ends = [found.start() for found in _BETWEEN.finditer(text, 0, MOST + 2) if found.start() <= MOST]
    end = ends[-1] if ends else max(text.rfind("\n", 0, MOST), 0) or max(text.rfind(" ", 0, MOST), 0) or MOST
    return text[:end].rstrip()


def _heard(text: str) -> str:
    """What of a text the AI gets. It is cut first, so that a word in place of a key never costs a paragraph."""
    return hidden(_that_fits(text))


def _line(text: str) -> str:
    """A text as a turn hears it."""
    return "\n".join([BEGINS + _HOW, _heard(text), *([_NOT_ALL] if len(text) > MOST else [])])


def standing(book: NoteBook, look: "Look") -> list[Open]:
    """The files that count as the profile, the one that was written last first.

    One that may hold somebody else's words is never among them: so is every copy from a workspace that does not share
    everything with this one.
    """
    found = [book.opened(each) for each in look.persons() if not each.mark.strangers]
    return sorted(found, key=lambda each: (each.count, each.note.at, each.note.path), reverse=True)


def person_profile(kernel: "Kernel") -> PersonProfile:
    """The profile as it stands now; one without a text when there is none.

    Raises:
        HeinzelError: If the notes can't be read.
    """
    book, on = NoteBook(kernel), users_feature_enabled(FEATURE)
    with book.looking() as look:
        found = standing(book, look)
    if not found:
        return PersonProfile(on=on, workspace=book.folder.own, file=str(book.folder.root / _own_path(book)))
    now, text = found[0], found[0].text.strip()
    beside = (each for each in found[1:] if each.count == now.count and each.version != now.version)
    other = next((each.note.note for each in beside if each.note.workspace != now.note.workspace), "")
    return PersonProfile(
        text=text,
        heard=_heard(text),
        letters=len(text),
        over=max(0, len(text) - MOST),
        keys=hidden(text) != text,
        on=on,
        file=str(book.folder.root / now.note.path),
        workspace=now.note.workspace,
        note=now.note.note,
        version=now.version,
        at=now.note.at,
        by=now.note.by,
        other=other,
    )


def profile_line(kernel: "Kernel | None") -> str | None:
    """What a turn hears of it, letter for letter the same until it changes; None without one, or while it is off."""
    if kernel is None:
        return None
    try:
        if not users_feature_enabled(FEATURE):
            return None
        text = person_profile(kernel).text
    except Exception as exc:  # noqa: BLE001 - no answer may ever stop for it, and the log says why
        log_event(logger, "heinzel.profile.not.there", level=logging.WARNING, error=broke(exc))
        return None
    if not text:
        return None
    _remember(kernel, text)
    return _line(text)


def _remember(kernel: "Kernel", text: str) -> None:
    heard = _HEARD.setdefault(str(kernel.settings.state_dir), {})
    heard.pop(text, None)  # the newest stands last
    heard[text] = time.monotonic()
    for old in list(heard)[:-_REMEMBERED]:
        heard.pop(old, None)


def heard_since(kernel: "Kernel", moment: float) -> list[str]:
    """The texts that turns have heard here since that moment (`time.monotonic`), the newest last."""
    heard = _HEARD.get(str(kernel.settings.state_dir), {})
    return [text for text, at in list(heard.items()) if at >= moment]


def kept_profile_lines(kernel: "Kernel") -> Iterator[tuple[str, datetime, str]]:
    """Every version that is kept here as a turn heard it, when it was written, and its text; the newest first.

    Yields:
        The line, the moment and the text.

    Raises:
        HeinzelError: If the notes can't be read.
    """
    now, book = person_profile(kernel), NoteBook(kernel)
    if now.text and now.at is not None:
        yield _line(now.text), now.at, now.text
    with book.looking() as look:
        own = own_profile(book, look)
    kept = book.versions.all(own.note.note) if own is not None else []
    for number, each in enumerate(reversed(kept)):
        text = each.text.strip()
        if text and not (number == 0 and text == now.text):
            yield _line(text), each.at, text


def own_profile(book: NoteBook, look: "Look") -> Open | None:
    """The one this workspace writes, also one that does not count now."""
    own = [book.opened(each) for each in look.persons() if each.workspace == book.folder.own]
    return max(own, key=lambda each: (not each.note.mark.strangers, each.count, each.note.at), default=None)


def _own_path(book: NoteBook) -> str:
    return f"{book.folder.own}/{TITLE}{ENDING}"


def beside_it(book: NoteBook, look: "Look") -> Open | None:
    """A note with the name of the profile that is none: the person made it themselves, or something strange is in it.

    It becomes the profile only once the person has seen it on the page and saves it there.
    """
    named = look.titled(TITLE)
    found = named if named is not None and named.path.casefold() == _own_path(book).casefold() else None
    if found is None or (found.about == PERSON and not found.mark.strangers):
        return None
    return book.opened(found)


def write_profile(book: NoteBook, by: NoteBy, text: str, seen: str, *, undoes: int | None = None) -> Written:
    """Write this workspace's own file, whole; an empty text is none, and its versions stay.

    `seen`: the `version` its writer had before them, empty when there was none.

    Raises:
        HeinzelError: If it is another one by now, or a note that is no profile has its name.
    """
    text = str(without_unseen(taken_off(text)[1])).strip()

    def make(look: "Look") -> tuple[Open | None, Head, str]:
        found, own = standing(book, look), own_profile(book, look)
        if (there := beside_it(book, look)) is not None and (own is None or own.note.id == there.note.id):
            if seen != there.version:
                msg = f"There is a note “{TITLE}” already. Look at it on the page of your profile first"
                raise HeinzelError(msg)
            own = there
        elif seen != (found[0].version if found else ""):
            msg = "Your profile changed in the meantime, so nothing was written over"
            raise HeinzelError(msg)
        elif own is None and book.folder.there(_own_path(book)):
            msg = f"A file “{TITLE}{ENDING}” is there already and can't be read; put it right or away first"
            raise HeinzelError(msg)
        head = own.head if own is not None else Head()
        if own is not None and own.note.mark.strangers:  # what said so stands in the head; the person has read the text
            head = replace(head, more={}, facts={})
        known = max((each.count for each in found), default=0)
        facts = {**head.facts, PERSON: True, "count": known}
        return own, replace(head, kind=KIND, mark=NO_MARK, facts=facts), text

    return book.person(Whose(by), TITLE, make, undoes=undoes)


@dataclass(frozen=True, slots=True)
class LastChange:
    """The change that Undo would take back."""

    number: int
    by: NoteBy
    before: str
    """The text as it was before it; empty when there was none."""


def last_change(book: NoteBook, have: "Look | None" = None) -> LastChange | None:
    """The last one that is not taken back yet.

    None for the text of an editor or of another Mac, also once that one stands here again, and where a stranger's words
    were before it: they never counted. `have`: the look its caller has already.
    """
    with book.looking() if have is None else nullcontext(have) as look:
        found, own = standing(book, look), own_profile(book, look)
    if own is None or not found or found[0].note.id != own.note.id or by_hand(own.head, own.text):
        return None
    stands = not_taken_back(book.versions.all(own.note.note))
    if not stands or stands[-1].found or (len(stands) > 1 and stands[-2].mark.strangers):
        return None
    return LastChange(stands[-1].number, stands[-1].by, stands[-2].text.strip() if len(stands) > 1 else "")


def undo_profile(book: NoteBook, by: NoteBy, seen: str) -> Written:
    """Take the last change back; taking back the first one leaves an empty profile, whose versions stay.

    Raises:
        HeinzelError: If there is none, or the text is another one by now.
    """
    if (last := last_change(book)) is None:
        msg = "There is no change of your profile to take back here"
        raise HeinzelError(msg)
    return write_profile(book, by, last.before, seen, undoes=last.number)


__all__ = [
    "BEGINS",
    "FEATURE",
    "MOST",
    "TITLE",
    "LastChange",
    "PersonProfile",
    "beside_it",
    "heard_since",
    "kept_profile_lines",
    "last_change",
    "own_profile",
    "person_profile",
    "profile_line",
    "standing",
    "undo_profile",
    "write_profile",
]
