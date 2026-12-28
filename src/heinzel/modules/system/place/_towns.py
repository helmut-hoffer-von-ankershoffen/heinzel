"""The name of the town at a point, from a list that lies beside this file (ADR 0251).

The list is made from GeoNames (CC BY 4.0) by `scripts/build_towns.py`: one line for each town with its name, region,
country, the middle and how many live there. A quarter names its city, and a larger town has its other names, already as
`plain` makes them. A list that isn't there names nothing, and a place then stays without a name: the weather and both
clocks go by the point.
"""

import lzma
import unicodedata
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from sys import intern
from typing import Final

from heinzel.spec._place import kilometres

LIST: Final = Path(__file__).with_name("towns.tsv.xz")
EXACT: Final = 5_000
"""Metres up to which a measurement tells the town."""
ROUGH: Final = 25_000
"""Metres up to which it tells near which town; a worse one, as from an address on the internet, tells nothing."""
REACH_KM: Final = 20.0
"""How far a town may be from a point to give it its name."""
_DEGREE_KM: Final = 111.0
_MORE_KNOWN: Final = 5
"""How many times the people a town needs to be meant by a name that is another one's own: “Cologne” is no village."""
_KEPT: Final = 50
"""How many asked names are remembered."""


def plain(name: str) -> str:
    """A name without accents and capitals, as people type it: “Zurich” for Zürich. The list was made with the same."""
    parts = unicodedata.normalize("NFKD", name.casefold())
    return "".join(sign for sign in parts if not unicodedata.combining(sign))


@dataclass(frozen=True, slots=True)
class Town:
    """One town, or a quarter with its city."""

    name: str
    region: str
    country: str
    latitude: float
    longitude: float
    people: int
    city: str = ""
    others: str = ""
    """Its names in other languages, without accents and capitals, with | between them."""

    @property
    def said(self) -> str:
        """Its name; a quarter's with its city: “Vallecas, Madrid”."""
        return f"{self.name}, {self.city}" if self.city else self.name

    @property
    def point(self) -> tuple[float, float]:
        """Its middle."""
        return self.latitude, self.longitude


class Towns:
    """The list, read once when the first place is named."""

    def __init__(self, file: Path = LIST) -> None:
        """Read `file` when it is needed."""
        self._file = file
        self._asked: dict[str, Town | None] = {}

    @cached_property
    def _all(self) -> list[Town]:
        try:
            lines = lzma.decompress(self._file.read_bytes()).decode().splitlines()
            rows = [line.split("\t") for line in lines if not line.startswith("#")]
            towns = [Town(r[0], intern(r[1]), intern(r[2]), float(r[3]), float(r[4]), int(r[5]), *r[6:8]) for r in rows]
        except (OSError, lzma.LZMAError, ValueError, IndexError):
            return []
        return sorted(towns, key=lambda town: town.latitude)

    @property
    def there(self) -> bool:
        """Whether there is a list at all."""
        return bool(self._all)

    def at(self, point: tuple[float, float], metres: float) -> tuple[Town, bool] | None:
        """The town at a point measured to so many metres, and whether it is only near it; None when hz can't tell."""
        if metres > ROUGH:
            return None
        reach = REACH_KM / _DEGREE_KM
        first = bisect_left(self._all, point[0] - reach, key=lambda town: town.latitude)
        last = bisect_right(self._all, point[0] + reach, key=lambda town: town.latitude)
        near = [(kilometres(point, town.point), town) for town in self._all[first:last]]
        near = [(far, town) for far, town in near if far <= REACH_KM]
        if not near:
            return None
        within = [town for far, town in near if far * 1000 <= metres]
        town = max(within, key=lambda each: each.people) if within else min(near, key=lambda each: each[0])[1]
        return town, metres > EXACT

    def named(self, words: str) -> Town | None:
        """The largest town of this name; a region or country behind a comma tells which: “Lisbon, Portugal”.

        Accents may be missing, and a larger town is found by its names in other languages, too: “Lissabon”. The last
        names are remembered, for hz asks for the same one at each turn.
        """
        known = dict(self._asked)  # another thread may be here too
        if words not in known:
            known = known if len(known) < _KEPT else {}
            known[words] = self._named(words)
            self._asked = known
        return known[words]

    def lies_in(self, where: str) -> bool:
        """Whether a town of the list lies in a region or country of this name."""
        words = plain(where)
        return bool(words) and any(words in {plain(town.region), plain(town.country)} for town in self._all)

    def _named(self, words: str) -> Town | None:
        name, _, where = (plain(part.strip()) for part in words.partition(","))
        there = [
            town
            for town in self._all
            if not where or where in {plain(each) for each in (town.city, town.region, town.country)}
        ]
        own = max((town for town in there if plain(town.name) == name), key=lambda town: town.people, default=None)
        also = max(
            (town for town in there if town.others and name in town.others.split("|")),
            key=lambda town: town.people,
            default=None,
        )
        if own is None or also is None:
            return own or also
        return also if also.people >= own.people * _MORE_KNOWN else own
