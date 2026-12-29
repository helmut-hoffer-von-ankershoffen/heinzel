"""What an app says of its device and the named places, and what hz answers (ADR 0264).

The app keeps the exact middle of each place. It hears of circles around it, by an id and never by a name, and tells on
which side it is and when it crossed one. Every crossing has an id, so one that is told twice counts once; it counts at
its own time, also when it comes hours later.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.place._who_tells",
]

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.modules.system.place._named_kept import Everything, Heard, May, Side, Teller
from heinzel.modules.system.place._who_tells import IPHONE, MAC
from heinzel.spec._model import BaseModel
from heinzel.spec._named_places import Crossed, NamedPlace
from heinzel.spec._place import Fix, kilometres, zone_of

A_CALL: Final = 20
"""So many crossings an app tells at once; with as many there may be more to come."""
MOST_CIRCLES: Final = 100
_LEAST_M: Final = 100
_MOST_M: Final = 20_000_000
"""An app takes a list only whole: one circle beyond these, and it would watch none (`PlacesAnswer` there)."""
_BAND: Final = 0.9
"""Where the person is at a place again, as a part of the distance at which they had left it."""


class _Heard(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SaidCircle(_Heard):
    """How the device stands to one circle."""

    id: str = Field(max_length=64)
    point: str = Field(max_length=64)
    inside: bool | None = None
    at: AwareDatetime | None = None


class SaidCrossing(_Heard):
    """That the device crossed one circle."""

    id: str = Field(min_length=1, max_length=64)
    circle: str = Field(max_length=64)
    point: str = Field(max_length=64)
    inside: bool
    at: AwareDatetime
    late: bool = False


class SaidPlace(_Heard):
    """How exactly the device holds the middle of a place, never where that is."""

    id: str = Field(max_length=64)
    point: str = Field(max_length=64)
    centre: Literal["exact", "rough"] = "rough"


class Said(_Heard):
    """One request of an app."""

    v: Literal[1]
    own: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    screen: Literal["iphone-app", "ipad-app", "mac-app"]
    zone: str = Field(default="", max_length=60)
    may: May
    know: int = 0
    portable: bool = False
    touched: AwareDatetime | None = None
    fix: Fix | None = None
    places: list[SaidPlace] = Field(default_factory=list[SaidPlace], max_length=200)
    circles: list[SaidCircle] = Field(default_factory=list[SaidCircle], max_length=200)
    cannot: list[str] = Field(default_factory=list[str], max_length=200)
    crossings: list[SaidCrossing] = Field(default_factory=list[SaidCrossing], max_length=100)

    def about(self, its: Teller, now: datetime) -> None:
        """Note what it says of the device itself."""
        its.screen, its.may, its.heard, its.knows = self.screen, self.may, now, self.know
        its.zone = self.zone if zone_of(self.zone) is not None else ""
        its.portable, its.cannot = self.portable, self.cannot
        its.holds = [each.point for each in self.places if each.centre == "exact"]
        its.touched = min(self.touched, now) if self.touched is not None else its.touched
        if self.fix is not None and (its.fix is None or self.fix.at >= its.fix.at):
            its.fix = self.fix.model_copy(update={"at": min(self.fix.at, now), "zone": its.zone})
        if self.may not in {"always", "open"}:  # nothing it said before is kept up to date any more
            its.fix, its.sides, its.near = None, {}, {}


@dataclass(frozen=True, slots=True)
class Circle:
    """One circle around a place."""

    place: str
    metres: int
    needed: bool
    """Whether a rule needs it, so that the system shall watch it."""

    @property
    def id(self) -> str:
        """What the app calls it."""
        return f"{self.place}-{self.metres}"

    @property
    def km(self) -> float:
        """Its radius in kilometres."""
        return self.metres / 1000

    @staticmethod
    def name(place: str, km: float) -> str:
        """The id of the circle so many kilometres around a place."""
        return f"{place}-{round(km * 1000)}"

    @staticmethod
    def place_of(circle: str) -> str:
        """The place in the id of a circle."""
        return circle.rpartition("-")[0]


def pair_of(place: NamedPlace) -> tuple[int, int]:
    """The two circles of a place's own distance, in metres: at the outer one they leave, at the inner one they come."""
    outer = max(_LEAST_M * 2, round(place.km * 1000))
    return outer, max(_LEAST_M, min(round(outer * _BAND), outer - _LEAST_M))


def circles_of(kept: Everything, person: tuple[float, float] | None) -> list[Circle]:
    """All circles: those of the rules first, the nearest to where the person is before the others, then the rest."""
    found = list[tuple[float, Circle]]()
    for each in kept.places:
        place = each.place
        far = kilometres(person, (place.latitude, place.longitude)) if person is not None else 0.0
        pair = pair_of(place)
        needed = {min(max(_LEAST_M, round(km * 1000)), _MOST_M) for km in kept.lines.get(place.id, [])}
        needed |= set(pair) if pair[0] in needed else set()
        found += [
            (abs(far - metres / 1000), Circle(place.id, metres, metres in needed)) for metres in needed | set(pair)
        ]
    return [each for _, each in sorted(found, key=lambda one: (not one[1].needed, one[0], one[1].metres))]


def mark_of(credential: str) -> str:
    """What stands for a pairing in the file; never the credential."""
    return hashlib.sha256(f"named\n{credential}".encode()).hexdigest()[:16]


def take(kept: Everything, key: str, said: Said, now: datetime) -> list[str]:
    """Let what the device `key` says of the circles count; the crossings it may forget now."""
    its, circles = kept.tellers[key], {each.id: each for each in circles_of(kept, None)}
    its.sides = {circle: side for circle, side in its.sides.items() if circle in circles}
    if said.may not in {"always", "open"}:
        kept.drop_crossings_of({key})
        return [each.id for each in said.crossings]
    points = {each.place.id: each.place for each in kept.places}
    for crossing in sorted(said.crossings, key=lambda one: one.at):
        circle = circles.get(crossing.circle)
        if its.knows_crossing(crossing.id) or circle is None or points[circle.place].point != crossing.point:
            continue
        _crossing(kept, key, circle, points[circle.place], crossing, now)
    if len(said.crossings) < A_CALL:  # else some are on their way that came before what is so now
        for each in said.circles:
            circle = circles.get(each.id)
            if circle is None or each.inside is None or points[circle.place].point != each.point:
                continue
            side, at = its.sides.setdefault(circle.id, Side()), min(each.at or now, now)
            if side.at is None or at >= side.at:
                side.turn(inside=each.inside, at=at, now=now, crossed=False)
                _at_the_place(its, points[circle.place], at, now, crossed=False)
    return [each.id for each in said.crossings]


def _crossing(  # noqa: PLR0913, PLR0917 - one crossing, and what it is about
    kept: Everything, key: str, circle: Circle, place: NamedPlace, said: SaidCrossing, now: datetime
) -> None:
    its, at = kept.tellers[key], min(said.at, now)
    side = its.sides.setdefault(circle.id, Side())
    if (side.at is not None and at < side.at) or side.inside is said.inside:
        return
    side.turn(inside=said.inside, at=at, now=now, crossed=True)
    came = _at_the_place(its, place, at, now, crossed=True)
    if key != kept.leads or not circle.needed:
        return
    kept.crossings.append(_heard(key, place, said, circle.km, at, now, "line", inside=said.inside))
    if came is not None and pair_of(place)[0] in {round(km * 1000) for km in kept.lines.get(place.id, [])}:
        kept.crossings.append(_heard(key, place, said, place.km, at, now, "place", inside=came))


def _heard(  # noqa: PLR0913, PLR0917 - as above
    key: str,
    place: NamedPlace,
    said: SaidCrossing,
    km: float,
    at: datetime,
    now: datetime,
    of: Literal["line", "place"],
    *,
    inside: bool,
) -> Heard:
    crossed = Crossed(id=f"{said.id} {of}", km=km, inside=inside, at=at, late=said.late, of=of)
    return Heard(place=place.id, crossed=crossed, heard=now, device=key)


def _at_the_place(its: Teller, place: NamedPlace, at: datetime, now: datetime, *, crossed: bool) -> bool | None:
    """Whether they came to the place or left it with this; None when neither. Between both circles it stays so."""
    outer, inner = (its.sides.get(f"{place.id}-{metres}", Side()).inside for metres in pair_of(place))
    near = its.near.get(place.id, Side())
    if inner or (outer and near.inside is None and inner is False):
        there = True
    elif outer is False:
        there = False
    else:
        return None
    turned = near.inside is not there
    near.turn(inside=there, at=at, now=now, crossed=crossed)
    its.near[place.id] = near
    return there if turned else None


def answer(kept: Everything, key: str, taken: list[str], person: tuple[float, float] | None) -> dict[str, object]:
    """What the device hears: its list of places and circles, always whole."""
    its, leader = kept.tellers[key], kept.tellers.get(kept.leads)
    circles = circles_of(kept, person)[:MOST_CIRCLES]
    # One that may have to take over goes on looking; another iPhone or an iPad would only cost its battery.
    waits = key != kept.leads and its.screen != MAC and leader is not None and leader.screen == IPHONE
    return {
        "v": 1,
        "revision": kept.revision,
        "watch": bool(circles) and not waits,
        "taken": taken,
        "places": [
            {
                "id": each.place.id,
                "point": each.place.point,
                "latitude": each.place.latitude,
                "longitude": each.place.longitude,
                **({"asked": f"{each.asked.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"} if each.asked is not None else {}),
            }
            for each in kept.places
        ],
        "circles": [
            {"id": each.id, "place": each.place, "radius": each.metres, **({} if each.needed else {"look": True})}
            for each in circles
        ],
    }


__all__ = ["A_CALL", "Circle", "Said", "answer", "circles_of", "mark_of", "pair_of", "take"]
