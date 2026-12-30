"""The places a Heinzel's triggers use, when it comes to live in another workspace of its person (ADR 0267).

They come as hz keeps them, with a point of two decimals. A place that is here already stays as it is, whatever comes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Sequence
from typing import Literal

from heinzel.spec._named_places import NamedPlace

type Fate = Literal["new", "same", "own", "no"]
"""`new`: it is named here now. `same`: it was here, with the same point. `own`: this workspace has one of this name, or
the same one, at another point, and that one counts. `no`: it could not be taken."""


class MovedPlaces:
    """What `system.place` does with places that come along; a module gets it by its type."""

    def can(self) -> bool:
        """Whether this hz takes places and gives them, as its person has set it.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError

    def take(self, places: Sequence[NamedPlace]) -> dict[str, Fate]:
        """Name those that are missing here; what became of each, by the id it came with. Again, it changes nothing.

        Raises:
            NotImplementedError: Here; the service does it.
        """
        raise NotImplementedError

    def also(self) -> dict[str, str]:
        """The ids that triggers brought along for places that were here before, each with the id of that place.

        Raises:
            NotImplementedError: Here; the service says it.
        """
        raise NotImplementedError


__all__ = ["Fate", "MovedPlaces"]
