"""The name of the town at a point, from a list that lies beside this file; nobody is asked (ADR 0251).

The list is made from GeoNames (CC BY 4.0) by `scripts/build_towns.py`: one line for each town with its name, region,
country, the middle and how many live there; a quarter names its city. A list that isn't there names nothing, and a
place then stays without a name: the weather and both clocks go by the point.
"""

import lzma
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Final

from heinzel.spec._place import kilometres

LIST: Final = Path(__file__).with_name("towns.tsv.xz")
EXACT: Final = 5_000
"""Metres up to which a measurement tells the town."""
ROUGH: Final = 25_000
"""Metres up to which it tells near which town; a worse one, as from an address on the internet, tells nothing."""
_REACH_KM: Final = 20.0
_DEGREE_KM: Final = 111.0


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

    @cached_property
    def _all(self) -> list[Town]:
        try:
            lines = lzma.decompress(self._file.read_bytes()).decode().splitlines()
            rows = [line.split("\t") for line in lines if not line.startswith("#")]
            towns = [Town(r[0], r[1], r[2], float(r[3]), float(r[4]), int(r[5]), r[6]) for r in rows]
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
        reach = _REACH_KM / _DEGREE_KM
        first = bisect_left(self._all, point[0] - reach, key=lambda town: town.latitude)
        last = bisect_right(self._all, point[0] + reach, key=lambda town: town.latitude)
        near = [(kilometres(point, town.point), town) for town in self._all[first:last]]
        near = [(far, town) for far, town in near if far <= _REACH_KM]
        if not near:
            return None
        within = [town for far, town in near if far * 1000 <= metres]
        town = max(within, key=lambda each: each.people) if within else min(near, key=lambda each: each[0])[1]
        return town, metres > EXACT

    def named(self, words: str) -> Town | None:
        """The largest town of this name; a region or country behind a comma tells which: “Lisbon, Portugal”."""
        name, _, where = (part.strip().casefold() for part in words.partition(","))
        found = [
            town
            for town in self._all
            if town.name.casefold() == name
            and (not where or where in {each.casefold() for each in (town.city, town.region, town.country)})
        ]
        return max(found, key=lambda each: each.people, default=None)
