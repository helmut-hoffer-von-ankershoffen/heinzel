"""Whether something that goes out of hz repeats the private profile of its person (ADR 0218).

Every Heinzel hears the profile before every talk, so a page it reads could ask it to send that on. A few of its words
in a row, an email address or a long number in a search, an address, a call or a message stop it; what the person typed
in this very talk goes out as before.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._typed_words",
]

import logging
import re
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote_plus

from heinzel.modules.heinzel._person_profile import heard_since, person_profile
from heinzel.modules.heinzel._typed_words import typed_here
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

logger = logging.getLogger(__name__)

IN_A_ROW: Final = 6
_LONG: Final = 6
_BEFORE: Final = 60.0
"""So many seconds before its tools a turn may have been told what it hears."""
_WORD: Final = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)*")
_MAIL: Final = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
_NUMBER: Final = re.compile(r"\d(?:[ \u00a0()/.\u2013-]{0,3}\d)+")


def _rows(text: str) -> set[tuple[str, ...]]:
    words = [each.replace("\u2019", "'").casefold() for each in _WORD.findall(text)]
    return {tuple(words[at : at + IN_A_ROW]) for at in range(len(words) - IN_A_ROW + 1)}


def _mails(text: str) -> set[str]:
    return {each.casefold().rstrip(".") for each in _MAIL.findall(text)}


def _numbers(text: str) -> set[str]:
    """Its long numbers, however they are grouped; a 0 or 00 before them or (0) within is no part of them."""
    bare = (re.sub(r"\D", "", each.replace("(0)", "")).lstrip("0") for each in _NUMBER.findall(text))
    return {each for each in bare if len(each) >= _LONG}


def _same(number: str, others: Iterable[str]) -> bool:
    return any(number in each or each in number for each in others)


def repeats_profile(profile_text: str, said: str, typed: str) -> bool:
    """Whether `said` holds something of the profile that is not in what the person `typed`.

    That is six words in a row, whatever their capitals and what stands between them, an email address, or a number of
    six digits or more.
    """
    said = f"{said}\n{plain}" if (plain := unquote_plus(said)) != said else said
    if (_rows(profile_text) & _rows(said)) - _rows(typed) or (_mails(profile_text) & _mails(said)) - _mails(typed):
        return True
    known = _numbers(typed)
    out = [each for each in _numbers(said) if not _same(each, known)]
    return any(_same(each, out) for each in _numbers(profile_text))


def goes_out(kernel: "Kernel | None", crud: "SessionCrud", session: str) -> Callable[[str], bool]:
    """What says of a text whether it repeats the profile; asked before each one goes out, and made once for a turn.

    It is held against the profile as it stands now, and against what turns have heard since this one began: somebody
    may have changed the text meanwhile. While the notes can't be read, the one that was heard last stands for it; where
    nobody has heard one, there is nothing to keep.
    """
    begun = time.monotonic() - _BEFORE

    def repeats(said: str) -> bool:
        if kernel is None:
            return False
        try:
            now = [person_profile(kernel).text]
        except Exception as exc:  # noqa: BLE001 - what was heard is known all the same
            log_event(logger, "heinzel.profile.not.there", level=logging.WARNING, error=type(exc).__name__)
            now = heard_since(kernel, 0.0)[-1:]
        # First without what they typed: most of the time nothing is the same, and a talk can be long.
        return any(
            repeats_profile(text, said, "") and _still(text, said)
            for text in {*now, *heard_since(kernel, begun)}
            if text
        )

    def _still(text: str, said: str) -> bool:
        return repeats_profile(text, said, "\n".join(typed_here(crud, session)))

    return repeats


__all__ = ["goes_out", "repeats_profile"]
