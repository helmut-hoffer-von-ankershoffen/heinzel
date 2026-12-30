"""The places a Heinzel's triggers use, when it comes to live in another workspace of its person (ADR 0267).

They come as hz keeps them, with a point of two decimals. A place that is here already stays as it is, whatever comes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Final, NamedTuple

from heinzel.spec._named_places import NamedPlace, plain_name, same_words

_UNSEEN: Final = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u180b\u180c\u180d\u3164\uffa0")
"""Signs that show nothing and that Unicode counts as letters or marks; the others are of the kinds Cc and Cf."""
_AROUND: Final = " .,;:!?\"'“”„«»"


def looks(name: str) -> str:
    """A name as somebody sees it: full width is plain, and what can't be seen is left out."""
    seen = "".join(
        each
        for each in unicodedata.normalize("NFKC", name)
        if unicodedata.category(each) not in {"Cc", "Cf"} and each not in _UNSEEN and not "\ufe00" <= each <= "\ufe0f"
    )
    return plain_name(unicodedata.normalize("NFKC", seen).replace("`", " ").strip(_AROUND))


def called(places: Iterable[NamedPlace], name: str, *, words: bool = True) -> NamedPlace | None:
    """The one of `places` that looks as if it had this name; with `words`, also one with a word for the same."""
    wanted, those = looks(name), [(looks(each.name), each) for each in places]
    if not wanted:
        return None
    found = next((each for its, each in those if its == wanted), None)
    if found is None and words:
        found = next((each for its, each in those if its in same_words(wanted)), None)
    return found


class Came(NamedTuple):
    """What became of places that came, by the ids they came with."""

    taken: frozenset[str]
    """Those with a point and a fair name. It says nothing of the list here, not even that it is full."""
    elsewhere: frozenset[str]
    """Of those: this workspace had one already, at another point. Only its own person ever hears of it."""
    points: bool
    """Whether points were taken at all: “Places you name” is on."""


class MovedPlaces:
    """What `system.place` does with places that come along; a module gets it by its type."""

    def can(self) -> bool:
        """Whether this hz takes places and gives them, as its person has set it.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def full(self) -> bool:
        """Whether there are as many places as a person can name.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def take(self, heinzel: str, places: Sequence[NamedPlace], names: Mapping[str, str], used: Collection[str]) -> Came:
        """Name those that are missing here, and note what the triggers of this Heinzel call the places they ask for.

        While `can` is no, only the names are noted. `names`: of places that come without a point, by their ids;
        `used`: the ids its triggers ask for now.

        Raises:
            NotImplementedError: Here; the service does it.
        """
        raise NotImplementedError

    def also(self, heinzel: str) -> dict[str, str]:
        """The ids the triggers of this Heinzel brought along, each with the id of the place it goes by here now.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def names(self, heinzel: str) -> dict[str, str]:
        """What the places were called whose ids it brought along, by these ids.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def left(self, heinzel: str) -> None:
        """Forget what was noted of this Heinzel; the places stay.

        Raises:
            NotImplementedError: Here; the service does it.
        """
        raise NotImplementedError


__all__ = ["Came", "MovedPlaces", "called", "looks"]
