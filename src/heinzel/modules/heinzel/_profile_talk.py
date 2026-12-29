"""The profile of the person, changed by what they say in a chat (ADR 0218).

It goes into every answer of every Heinzel. So the Heinzel names the piece its person typed, and hz looks that up,
letter for letter, in its own records of this chat. Found, and nobody else's words in the turn: what the Heinzel makes
of it counts at once, with a line above the answer that shows it. With a stranger's words or private data in the turn,
at once only what the person typed word for word; all else stands on a card with before and after.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._said_changes",
]

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._person_profile import MOST, last_change, person_profile, undo_profile, write_profile
from heinzel.modules.heinzel._profile_models import PAGE, ProfileAsk
from heinzel.modules.heinzel._said_changes import SAID_FOR_GOOD, one_press

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._note_book import NoteBook
    from heinzel.modules.heinzel._note_models import NoteBy

NEWEST: Final = 10
"""So many of the person's newest messages are looked at."""
_WORDS: Final = 2
_AT_ONCE: Final = 300
"""The most letters that count at once in a turn with somebody else's words."""
_QUOTED: Final = 120
_ELSEWHERE: Final = "\n\0\n"
_NOT_THEIRS: Final = re.compile(
    r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)|`[^`\n]*`|(?m:^[ \t]*>.*$)"
    r"|“[^”]*(?:”|\Z)|„[^“”]*(?:[“”]|\Z)|«[^»]*(?:»|\Z)|\"[^\"]*(?:\"|\Z)"
    r"|\u201a[^\u2018\u2019\n]*[\u2018\u2019]|\u2018[^\u2019\n]*\u2019|(?<!\w)'[^'\n]+'(?!\w)",
    re.DOTALL,
)
"""What stands in quotes or in code: the person may have copied it from somewhere."""
_TOKEN: Final = re.compile(r"\w+(?:['\u2019]\w+)*|[.!?;\n\0]")
_ENDS: Final = frozenset(".!?;\n\0")
_NO: Final = frozenset(
    {
        *("no", "not", "never", "none", "without", "stop", "don't", "doesn't", "didn't", "won't", "can't", "cannot"),
        *("isn't", "aren't", "shouldn't", "nicht", "nie", "niemals", "kein", "keine", "keinen", "keinem", "keiner"),
        "ohne",
    }
)
"""A line that leaves out such a word before it says the opposite of what they typed."""
_LINES: Final[Mapping[str, tuple[str, str, str]]] = {
    "": (
        "In [your profile]({page}), for all Heinzels: “{line}”. Say “undo” to take it back.",
        "Taken out of [your profile]({page}), for all Heinzels: “{line}”. Say “undo” to bring it back.",
        "[Your profile]({page}) is again as it was before the last change.",
    ),
    "German": (
        "In [deinem Profil]({page}), für alle Heinzel: „{line}“. Sag „rückgängig“, um es zurückzunehmen.",
        "Aus [deinem Profil]({page}) genommen, für alle Heinzel: „{line}“. Sag „rückgängig“, um es zurückzuholen.",
        "[Dein Profil]({page}) ist wieder, wie es vor der letzten Änderung war.",
    ),
}


_OFF: Final[Mapping[str, str]] = {
    "": "Its switch is off, so no Heinzel goes by it now.",
    "German": "Sein Schalter ist aus, deshalb richtet sich gerade kein Heinzel danach.",
}


def theirs(message: str) -> str:
    """What of a message the person wrote themselves, without quotes and code."""
    return _NOT_THEIRS.sub(_ELSEWHERE, message)


def is_typed(piece: str, typed: Sequence[str]) -> bool:
    """Whether the person typed this piece, letter for letter; how many blanks are between two words is no letter."""
    said = " ".join(piece.split())
    enough = len([each for each in _TOKEN.findall(said) if each not in _ENDS]) >= _WORDS
    return enough and any(said in " ".join(theirs(each).split()) for each in typed)


def _words(text: str) -> list[str]:
    return [each.replace("\u2019", "'").casefold() for each in _TOKEN.findall(text)]


def word_for_word(line: str, typed: Sequence[str]) -> bool:
    """Whether the words of a line stand in one message just so, and no “not” before them was left out."""
    wanted = [each for each in _words(line) if each not in _ENDS]
    if not wanted:
        return False
    for message in typed:
        tokens = _words(theirs(message))
        at = [place for place, each in enumerate(tokens) if each not in _ENDS]
        for first in range(len(at) - len(wanted) + 1):
            its = at[first : first + len(wanted)]
            if [tokens[place] for place in its] != wanted or "\0" in tokens[its[0] : its[-1]]:
                continue
            begins = next((place + 1 for place in range(its[0] - 1, -1, -1) if tokens[place] in _ENDS), 0)
            if not _NO.intersection(tokens[begins : its[0]]):
                return True
    return False


@dataclass(frozen=True, slots=True)
class _Different:
    """What is different between two texts, by whole lines."""

    new: list[str]
    gone: list[str]

    @classmethod
    def between(cls, before: str, after: str) -> "_Different":
        old, now = (Counter(line for each in text.splitlines() if (line := each.strip())) for text in (before, after))
        return cls(list((now - old).elements()), list((old - now).elements()))


@dataclass(slots=True)
class ProfileTalk:
    """The profile as one turn of a chat may change it."""

    book: "NoteBook"
    by: "Callable[[], NoteBy]"
    typed: Callable[[], Sequence[str]]
    """The person's own messages here, the newest first."""
    just_typed: bool
    """Whether they typed what this turn answers."""
    heard: Callable[[], str]
    """Whose words are in this turn beside theirs, for the model; empty when nobody's."""
    ask: Callable[[ProfileAsk], None]
    language: Callable[[], str] = lambda: ""
    elsewhere: Callable[[], bool] = lambda: False
    """Whether they wrote it at another computer: then it waits for their press here (ADR 0243)."""
    saw: str = field(init=False)
    """The version this turn hears."""
    _did: list[str] = field(default_factory=list[str], init=False)

    def __post_init__(self) -> None:
        """Remember which text this turn began with."""
        self.saw = person_profile(self.book.kernel).version

    def write(
        self, *, text: str | None, add: str, changes: "Sequence[tuple[str, str]]", undo: bool, piece: str
    ) -> "dict[str, JsonValue]":
        """Write what is asked for, or put it on a card.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        now = person_profile(self.book.kernel)
        if undo:
            return self._take_back()
        if text is not None and (now.version != self.saw or now.over or now.keys or not now.on):
            msg = "You have not heard all of the profile as it stands now, so change it with `add` or `changes`"
            raise HeinzelError(msg)
        after = _with(now.text if text is None else text, add, changes).strip()
        what = _Different.between(now.text, after)
        if not what.new and not what.gone and (after == now.text or text is None):
            return {"done": "All of this stands in the profile already."}
        if len(after) > max(MOST, len(now.text)):
            msg = (
                f"The profile holds {MOST:,} letters, and this would be {len(after) - MOST:,} too many. Say so; your "
                f"person shortens it on [their profile]({PAGE}), or tells you what may go"
            )
            raise HeinzelError(msg)
        because = self._why_not_yet(piece, what)
        if because:
            return self._on_a_card(ProfileAsk(before=now.text, after=after, saw=now.version), because)
        write_profile(self.book, self.by(), after, now.version)
        return self._done(0 if what.new else 1, " ".join(what.new or what.gone))

    def _why_not_yet(self, piece: str, what: _Different) -> str:
        """Why it has to wait for a press; empty when it counts at once."""
        if self.elsewhere():
            return "your person wrote this at another computer, and the profile counts for every Heinzel"
        typed = self.typed()[:NEWEST]
        if not is_typed(piece, typed):
            return "hz did not find `your_person_said` in what your person typed in this chat"
        if not self.just_typed:
            return "your person did not type what this answer is about"
        if not (heard := self.heard()):
            return ""
        named = all(word_for_word(line, typed) for line in [*what.new, *what.gone])
        if named and (what.new or what.gone) and sum(map(len, what.new)) <= _AT_ONCE:
            return ""
        return f"you read or heard {heard} in this chat, and these are not your person's very words"

    def _take_back(self) -> "dict[str, JsonValue]":
        """Take the last change back: at once if this very Heinzel made it and nobody else's words are here.

        Raises:
            HeinzelError: If there is none.
        """
        now, last = person_profile(self.book.kernel), last_change(self.book)
        if last is None:
            msg = f"There is no change to take back; your person sees every version on [their profile]({PAGE})"
            raise HeinzelError(msg)
        by = self.by()
        heard = self.heard()
        if self.just_typed and not heard and last.by.heinzel == by.heinzel:
            undo_profile(self.book, by, now.version)
            return self._done(2, "")
        why = f"you read or heard {heard} in this chat" if heard else "that change was not made in this chat"
        return self._on_a_card(ProfileAsk(before=now.text, after=last.before, saw=now.version), why)

    def _on_a_card(self, wanted: ProfileAsk, because: str) -> "dict[str, JsonValue]":
        self.ask(wanted)
        how = one_press("That would count for every Heinzel")
        return {"not_done_yet": f"{because}, so it stands on a card right below your answer. {how}"}

    def _done(self, which: int, line: str) -> "dict[str, JsonValue]":
        now = person_profile(self.book.kernel)
        self.saw = now.version
        line = line if len(line) <= _QUOTED else f"{line[: _QUOTED - 2].rstrip()} …"
        said = _LINES.get(self.language(), _LINES[""])[which].format(
            page=PAGE, line=unmarked(re.sub(r"^(?:[-*+]|#{1,6})\s+", "", line)).rstrip(".")
        )
        if not now.on:
            said = f"{said} {_OFF.get(self.language(), _OFF[''])}"
        self._did.append(said)
        return {"hz_says": said, "done": SAID_FOR_GOOD}

    def said(self) -> list[str]:
        """What hz says above the answer."""
        return list(dict.fromkeys(self._did))


def _with(text: str, add: str, changes: "Sequence[tuple[str, str]]") -> str:
    """The text with a few places replaced, and something at its end.

    Raises:
        HeinzelError: If a place is not there exactly once.
    """
    from heinzel.modules.heinzel._note_change import Change, with_changes, with_more  # noqa: PLC0415 - only to write

    return with_more(with_changes(text, [Change(*each) for each in changes]), add)


__all__ = ["NEWEST", "ProfileTalk", "is_typed", "theirs", "word_for_word"]
