"""For a rule: whether the person is at a place they named, and how far away they are (ADR 0264).

The place is one of `NamedPlaces`; the person's own device says when they crossed a line around it. hz asks for a line
at each number a rule names, at the value itself and where it ends again (`lines`), so a crossing is exact there while
the distance beside it comes from rounded points.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_models",
]

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar, Final, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_models import HERE, WORKSPACE, Comparison
from heinzel.modules.heinzel._rule_sources import Language, Look, Source, Told, Value
from heinzel.spec._named_places import NamedPlace, NamedPlaces, Standing
from heinzel.spec._place import CURRENT, from_outside, kilometres

if TYPE_CHECKING:
    from heinzel import Kernel

NOBODY: Final = "The person has named no place yet; they do it by telling you where they are, like “I'm at home now”"
_LEAST_KM: Final = 0.2
_MOST_KM: Final = 20_000
_BACK: Final = 0.1
"""How much nearer or farther a distance has to be before it ends, where no `back` was named."""
_BY_A_LINE: Final = 0.001
"""How far beyond a line somebody is who has just crossed it, in kilometres: enough to be on that side of it."""


def places_of(kernel: "Kernel") -> NamedPlaces | None:
    """The person's own places, where this hz has them."""
    return kernel.resolve(NamedPlaces) if kernel.provides(NamedPlaces) else None


def the_place(kernel: "Kernel", heinzel: str, said: str) -> NamedPlace:
    """The place somebody means, by its name or its id.

    Raises:
        HeinzelError: If there is none, or whoever asks leads this from outside.
    """
    if from_outside():
        msg = "Where your person is stays between them and you: from outside no rule asks for it"
        raise HeinzelError(msg)
    places = places_of(kernel)
    known = places.all() if places is not None else []
    found = (by_id(kernel, heinzel).get(said) or places.one(said)) if places is not None else None
    if found is not None:
        return found
    names = ", ".join(f"“{each.name}”" for each in known)
    msg = f"There is no place “{said[:60]}”. " + (f"There are {names}, here and workspace" if known else NOBODY)
    raise HeinzelError(msg)


def touch(one: NamedPlace, other: NamedPlace) -> bool:
    """Whether somebody can be at both places at once."""
    return kilometres((one.latitude, one.longitude), (other.latitude, other.longitude)) < one.km + other.km


def lines(each: Comparison, place: NamedPlace) -> list[float]:
    """The distances in kilometres around `place` at which this comparison needs to hear of a crossing."""
    if each.of == "near":
        return [place.km]
    named = {float(said) for said in (each.value, each.back) if isinstance(said, int | float)}
    return sorted(named)


class _ByPlace(Source):
    every = timedelta(seconds=30)  # a look into what the devices told; nobody is asked for it
    least = timedelta(seconds=30)
    place = "must"
    frugal = False
    private = True

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        return replace(each, at=_named(look, each).id)

    @staticmethod
    def _where(look: Look, each: Comparison) -> tuple[NamedPlaces, NamedPlace]:
        places = places_of(look.kernel)
        if places is None:
            raise HeinzelError(NOBODY)
        found = by_id(look.kernel, look.session).get(each.at or "")
        if found is None:
            msg = "this place is not named any more"
            raise HeinzelError(msg)
        return places, found

    not_of: ClassVar[str]
    """The crossings that are for the other source: a place has a band of its own, a distance names its lines."""

    def _crossed(self, look: Look, each: Comparison, after: datetime) -> list[tuple[Told, bool, float]]:
        places, place = self._where(look, each)
        wanted = lines(each, place)
        return [
            (Told(f"{each.at} {one.id}", one.at, Value(None), late=one.late), one.inside, one.km)
            for one in places.crossed(place.id, after)
            if one.of != self.not_of and any(abs(one.km - line) < _BY_A_LINE for line in wanted)
        ]


class Near(_ByPlace):
    """Whether the person is at a place."""

    values = (True, False)
    ways = frozenset({"is", "is_not"})
    not_of = "line"

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        """With the id of the place, and a plain yes or no.

        Raises:
            HeinzelError: If it is no yes or no, or there is no such place.
        """
        if not isinstance(each.value, bool):
            msg = 'near is yes or no: "is": true or false. For kilometres take distance with more or less'
            raise HeinzelError(msg)
        yes = each.value is (each.way == "is")
        return replace(self.selected(look, each), way="is", value=yes)

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        places, place = self._where(look, each)
        stands = places.standing(place.id)
        if stands.inside is None:
            return Value(None, why=stands.why or "no device has told it yet", anew=_learned(stands))
        return Value(stands.inside, anew=_learned(stands))

    @override
    def told(self, look: Look, each: Comparison, after: datetime) -> Sequence[Told]:
        return [replace(one, value=Value(inside)) for one, inside, _ in self._crossed(look, each, after)]

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"being {place}", "de": f"{place} sein"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        there = each.value is (each.way == "is")
        if each.within is None:
            return {
                "en": f"you are {'' if there else 'not '}{place}",
                "de": f"du {'' if there else 'nicht '}{place} bist",
            }[language]
        return {
            "en": f"you have just {'arrived' if there else 'left, having been'} {place} "
            f"(in the last {each.within} minutes)",
            "de": f"du gerade erst {'' if there else 'nicht mehr '}{place} bist (seit höchstens {each.within} Minuten)",
        }[language]


class Distance(_ByPlace):
    """How far the person is from a place, in kilometres."""

    ways = frozenset({"more", "less"})
    not_of = "place"

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        """With the id of the place, in kilometres, with a band.

        Raises:
            HeinzelError: If it is no such number, or there is no such place.
        """
        if isinstance(each.value, str | bool | tuple) or each.unit not in {"", "km"}:
            msg = "distance is a number of kilometres with more or less, like 5 or 0.5"
            raise HeinzelError(msg)
        if not _LEAST_KM <= each.value <= _MOST_KM:
            msg = f"distance goes from {_LEAST_KM} km on: nearer than that no phone tells surely"
            raise HeinzelError(msg)
        band = max(_BACK, each.value * _BACK) * (-1 if each.way == "more" else 1)
        back = each.back if isinstance(each.back, int | float) else each.value + band
        back = round(min(max(_BACK, back), _MOST_KM), 2)  # an app takes no line nearer or farther than that
        return replace(self.selected(look, each), unit="", back=back)

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        places, place = self._where(look, each)
        if not isinstance(each.value, int | float):  # a fact has no trigger threshold
            measurement = places.measured_distance(place.id)
            if measurement is None:
                return Value(None, why="no device has supplied a position fix for this distance")
            km, at = measurement
            if not timedelta(0) <= look.now - at <= CURRENT:
                return Value(None, why=f"no current position fix; the last measurement was at {at.isoformat()}")
            return Value(km, shown=f"about {km:.1f} km")
        stands = places.standing(place.id, float(each.value))
        if stands.km is None:
            return Value(None, why=stands.why or "no device has told it yet", anew=_learned(stands))
        km = stands.km
        limit = each.value
        if stands.inside is not None and stands.inside is not (km <= limit):
            km = _beyond(float(limit), inside=stands.inside)  # the line is exact, the rounded points are not
        return Value(km, shown=f"{km:.1f} km", anew=_learned(stands))

    @override
    def told(self, look: Look, each: Comparison, after: datetime) -> Sequence[Told]:
        return [
            replace(one, value=Value(_beyond(km, inside=inside), shown=f"{km:g} km"))
            for one, inside, km in self._crossed(look, each, after)
        ]

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"your distance from {_from(place)}", "de": f"deine Entfernung {_from(place)}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        far = each.way == "more"
        until = f"{each.back:g} km" if isinstance(each.back, int | float) else ""
        number = f"{each.value:g} km" if isinstance(each.value, int | float) else ""
        return {
            "en": f"you are {'more' if far else 'less'} than {number} from {_from(place)} "
            f"(until {'under' if far else 'over'} {until})",
            "de": f"du {'mehr' if far else 'weniger'} als {number} {_from(place)} weg bist "
            f"(bis {'unter' if far else 'über'} {until})",
        }[language]


def _learned(stands: Standing) -> str:
    return stands.anew.isoformat() if stands.anew is not None else ""


def _from(place: str) -> str:
    """“home” of “at home”; “von zuhause” and “von der Arbeit” of “zuhause” and “bei der Arbeit”."""
    if place.startswith("at "):
        return place.removeprefix("at ")
    return place.replace("bei ", "von ", 1) if place.startswith("bei ") else f"von {place}"


def _beyond(line: float, *, inside: bool) -> float:
    return line - _BY_A_LINE if inside else line + _BY_A_LINE


def _named(look: Look, each: Comparison) -> NamedPlace:
    if each.at is None or each.at in {HERE, WORKSPACE}:
        msg = f'“{each.of}” needs a place the person named: "at": "home", or whatever they call it'
        raise HeinzelError(msg)
    return the_place(look.kernel, look.session, each.at)


__all__ = ["Distance", "Near", "lines", "places_of", "the_place", "touch"]
