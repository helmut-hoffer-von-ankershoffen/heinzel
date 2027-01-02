"""For a rule: what hz itself knows, such as the weather, the light and the clock at any place (ADR 0264).

Weather, degrees, light, sun, clock, weekday and part of the day are asked AT a place: one the person named, `here`,
where they are now, or `workspace`, where this Mac is. Without a place it is here. So “freezing at home or at work” is
two comparisons, each with its own value and its own band.

The weather of a point comes from a plugin that can tell it (`WeatherAt`). It hears one decimal, some ten kilometres,
and no name. The weather here comes from the plugin's own signals where that is all there is.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rule_places",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._senses_so",
    "heinzel.modules.heinzel._sun",
]

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any, ClassVar, Final, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_models import HERE, WORKSPACE, Comparison, minutes_of_day
from heinzel.modules.heinzel._rule_places import the_place
from heinzel.modules.heinzel._rule_sources import Language, Look, Source, Value
from heinzel.modules.heinzel._senses import KINDS, net_is_there, outside_of
from heinzel.modules.heinzel._senses_so import is_so
from heinzel.modules.heinzel._sun import altitude
from heinzel.spec._place import Places, from_outside, zone_of
from heinzel.spec._weather_at import WeatherAt

if TYPE_CHECKING:
    from heinzel import Kernel

_WEEK: Final[tuple[str, ...]] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAYS: Final[dict[str, dict[Language, str]]] = {
    "mon": {"en": "Monday", "de": "Montag"},
    "tue": {"en": "Tuesday", "de": "Dienstag"},
    "wed": {"en": "Wednesday", "de": "Mittwoch"},
    "thu": {"en": "Thursday", "de": "Donnerstag"},
    "fri": {"en": "Friday", "de": "Freitag"},
    "sat": {"en": "Saturday", "de": "Samstag"},
    "sun": {"en": "Sunday", "de": "Sonntag"},
}
_SEVERAL: Final = {
    "weekday": _WEEK[:5],
    "weekdays": _WEEK[:5],
    "workday": _WEEK[:5],
    "weekend": _WEEK[5:],
}
_UP: Final = -0.833
"""The height of the sun's middle, in degrees, when its upper edge is at the horizon."""
_DARK: Final = -6.0
"""The same where the last light ends (`_sun`)."""
_PARTS: Final = (("night", 0, 5), ("morning", 5, 12), ("afternoon", 12, 18), ("evening", 18, 22), ("night", 22, 24))
_LOW: Final = 30
"""Below how many percent the battery counts as low, and hz looks less often."""


@dataclass(frozen=True, slots=True)
class Spot:
    """A place as hz asks about it: a rounded point, and its zone if that is known."""

    latitude: float
    longitude: float
    zone: str = ""


def spot_of(kernel: "Kernel", heinzel: str, at: str | None) -> Spot | None:
    """The point of a place: a named one, here or the workspace; None while hz doesn't know where that is.

    Raises:
        HeinzelError: If the named place is gone.
    """
    if at not in {None, HERE, WORKSPACE}:
        found = by_id(kernel, heinzel).get(at or "")
        if found is None:
            msg = "this place is not named any more"
            raise HeinzelError(msg)
        return Spot(found.latitude, found.longitude, found.zone)
    if not kernel.provides(Places):
        return None
    known = kernel.resolve(Places)
    place = known.workspace() if at == WORKSPACE else known.person()
    return Spot(place.latitude, place.longitude) if place is not None else None


class _Placed(Source):
    """A property that is asked at a place, and at the person's own without one."""

    place = "may"

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With the id of the place that was named; from outside, never where the person is.

        Raises:
            HeinzelError: If there is no such place, or whoever asks may not hear of it.
        """
        if from_outside() and each.at in {None, HERE}:
            if each.at == HERE:
                msg = "Where your person is stays between them and you: from outside no rule asks for it"
                raise HeinzelError(msg)
            return replace(each, at=WORKSPACE)
        if each.at is None or each.at in {HERE, WORKSPACE}:
            return replace(each, at=each.at or HERE)
        return replace(each, at=the_place(look.kernel, look.session, each.at).id)


def _one_of(each: Comparison, known: dict[str, dict[Language, str]], what: str) -> Comparison:
    """The comparison with words that are known.

    Raises:
        HeinzelError: If one is not, or it compares with more or less.
    """
    said = each.value if isinstance(each.value, tuple) else (each.value,)
    words = tuple(str(one).strip().casefold() for one in said)
    if each.way not in {"is", "is_not"} or any(one not in known for one in words):
        msg = f"{what} is one of {', '.join(known)}, or several of them, with is or is_not"
        raise HeinzelError(msg)
    return replace(each, value=words if len(words) != 1 else words[0])


def _listed(words: list[str], language: Language) -> str:
    joint = {"en": " or ", "de": " oder "}[language]
    return ", ".join(words[:-1]) + (joint if len(words) > 1 else "") + words[-1]


# The weather ----------------------------------------------------------------------------------------------------------

_ONE_PLACE: Final = (
    "the weather plugin on this Mac tells the weather of one place only; with its next version it tells it for each"
)
_NO_WEATHER: Final = "nothing in this app tells the weather right now; a plugin for it would"
_KINDS: Final[dict[str, dict[Language, str]]] = {
    "dry": {"en": "it is dry", "de": "trocken ist"},
    "rain": {"en": "it rains", "de": "regnet"},
    "snow": {"en": "it snows", "de": "schneit"},
    "storm": {"en": "there is a thunderstorm", "de": "gewittert"},
}
_CALLED: Final = {"wet": "rain"}


def _weather(look: Look, at: str | None, what: str) -> Any:  # noqa: ANN401 - the kind of weather, or degrees; None when unknown
    """`weather` or `temperature` at a place, asked for the point rounded to one decimal.

    Raises:
        HeinzelError: If this hz can't tell it there; it says why.
    """
    kernel = look.kernel
    spot = spot_of(kernel, look.session, at)
    if spot is not None and kernel.provides(WeatherAt):
        point = round(spot.latitude, 1), round(spot.longitude, 1)
        key = f"\0weather {point}"
        there = look.weather.get(key)
        if there is None or not timedelta(0) <= look.now - there[0] < _WEATHER_HOLDS:
            there = look.weather[key] = (look.now, kernel.resolve(WeatherAt).at(*point))
        return getattr(there[1], what)
    if at not in {None, HERE}:
        raise HeinzelError(_ONE_PLACE if outside_of(kernel).get("weather") is not None else _NO_WEATHER)
    return outside_of(kernel).get({"weather": "weather", "temperature": "degrees"}[what])


_WEATHER_HOLDS: Final = timedelta(minutes=14)


class WeatherKind(_Placed):
    """Dry, rain, snow or storm at a place."""

    every = least = timedelta(minutes=15)
    values = ("dry", "rain", "snow", "storm")
    ways = frozenset({"is", "is_not", "changes"})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        return super().agreed(look, each if each.way == "changes" else _one_of(each, _KINDS, "weather"))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        found = _weather(look, each.at, "weather")
        if found is None:
            return Value(None, why=_NO_WEATHER)
        kind = KINDS.get(str(found), "dry")
        return Value(_CALLED.get(kind, kind))

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the weather {place}", "de": f"das Wetter {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        if each.way == "changes":
            return f"sich das Wetter {place} ändert" if language == "de" else f"the weather {place} changes"
        words = [_KINDS[one][language] for one in _texts(each)]
        if each.way == "is_not":
            return {
                "en": f"it is not so {place} that {_listed(words, language)}",
                "de": f"es nicht so ist, dass es {place} {_listed(words, language)}",
            }[language]
        if language == "de":
            return f"es {place} {_listed(words, language)}"
        return f"{_listed(words, language)} {place}"


class Degrees(_Placed):
    """The degrees outside at a place, in Celsius."""

    every = least = timedelta(minutes=15)
    ways = frozenset({"more", "less"})
    BAND: ClassVar[float] = 1

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        if isinstance(each.value, str | bool | tuple) or each.unit.replace(" ", "") not in {"", "°C", "C", "celsius"}:
            msg = "degrees is a number of degrees Celsius with more or less; for Fahrenheit work it out in Celsius"
            raise HeinzelError(msg)
        back = each.back if each.back is not None else each.value + (-self.BAND if each.way == "more" else self.BAND)
        return super().agreed(look, replace(each, unit="", back=back))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        found = _weather(look, each.at, "temperature")
        return Value(None, why=_NO_WEATHER) if found is None else Value(found, shown=f"{found:g} °C")

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the temperature {place}", "de": f"die Temperatur {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        more = each.way == "more"
        number, back = _number(each.value), _number(each.back)
        if language == "de":
            return f"es {place} {'über' if more else 'unter'} {number} °C {_until(back, 'de', more=more)}ist"
        return f"it is {'above' if more else 'below'} {number} °C {place}{_until(back, 'en', more=more)}"


def _until(back: str, language: Language, *, more: bool) -> str:
    if not back:
        return ""
    if language == "de":
        return f"(bis {'unter' if more else 'über'} {back} °C) "
    return f" (until {'below' if more else 'above'} {back} °C)"


def _number(said: object) -> str:
    return f"{said:g}" if isinstance(said, int | float) and not isinstance(said, bool) else str(said or "")


def _texts(each: Comparison) -> list[str]:
    return [str(one) for one in (each.value if isinstance(each.value, tuple) else (each.value,))]


# The sun --------------------------------------------------------------------------------------------------------------


class _BySun(_Placed):
    every = least = timedelta(minutes=1)
    by_time = True
    ways = frozenset({"is", "is_not"})

    @staticmethod
    def _heights(look: Look, each: Comparison) -> tuple[float, float]:
        """How high the sun is there now, and a minute later.

        Raises:
            HeinzelError: If hz doesn't know where that is.
        """
        spot = spot_of(look.kernel, look.session, each.at)
        if spot is None:
            msg = f"hz does not know where {'this Mac is' if each.at == WORKSPACE else 'you are'} now"
            raise HeinzelError(msg)
        now, later = (altitude(spot.latitude, spot.longitude, at) for at in (look.now, look.now + timedelta(minutes=1)))
        return now, later


class Light(_BySun):
    """Whether the sun is up at a place: yes from sunrise to sunset."""

    values = (True, False)

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        if not isinstance(each.value, bool):
            msg = 'light is yes or no: "is": false when the sun is down. For dawn and dusk take sun'
            raise HeinzelError(msg)
        return super().agreed(look, replace(each, way="is", value=each.value is (each.way == "is")))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        return Value(self._heights(look, each)[0] > _UP)

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"daylight {place}", "de": f"Tageslicht {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        up = each.value is (each.way == "is")
        if language == "de":
            return f"{place} die Sonne {'auf' if up else 'unter'}gegangen ist"
        return f"the sun is {'up' if up else 'down'} {place}"


_SUN: Final[dict[str, dict[Language, str]]] = {
    "dawn": {"en": "dawn", "de": "Morgendämmerung"},
    "day": {"en": "day", "de": "Tag"},
    "dusk": {"en": "dusk", "de": "Abenddämmerung"},
    "night": {"en": "night", "de": "Nacht"},
}


class Sun(_BySun):
    """Dawn, day, dusk or night at a place: day begins at sunrise, dusk at sunset."""

    values = ("dawn", "day", "dusk", "night")

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        return super().agreed(look, _one_of(each, _SUN, "sun"))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        height, later = self._heights(look, each)
        if height > _UP:
            return Value("day")
        if height <= _DARK:
            return Value("night")
        return Value("dawn" if later > height else "dusk")

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the sun {place}", "de": f"der Stand der Sonne {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        words = _listed([_SUN[one][language] for one in _texts(each)], language)
        no = each.way == "is_not"
        if language == "de":
            return f"{place} {'nicht ' if no else ''}{words} ist"
        return f"it is {'not ' if no else ''}{words} {place}"


# The clock ------------------------------------------------------------------------------------------------------------


class _ByClock(_Placed):
    every = least = timedelta(0)
    by_time = True
    frugal = False

    @staticmethod
    def _there(look: Look, each: Comparison) -> datetime:
        """Now on the clock of that place.

        Raises:
            HeinzelError: If hz doesn't know the clock there.
        """
        return look.now.astimezone(_zone(look.kernel, look.session, each.at))

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        each = super().agreed(look, each)
        _zone(look.kernel, look.session, each.at)  # a place whose clock nobody knows is refused when the rule is set
        return each


def _zone(kernel: "Kernel", heinzel: str, at: str | None) -> tzinfo | None:
    """The clock of a place; None for this Mac's own, where hz knows of no places.

    Raises:
        HeinzelError: If hz doesn't know the clock there.
    """
    if at not in {None, HERE, WORKSPACE}:
        spot = spot_of(kernel, heinzel, at)
        if spot is None or (zone := zone_of(spot.zone)) is None:
            msg = "hz does not know the time zone of that place; say the place once more while you are there"
            raise HeinzelError(msg)
        return zone
    if not kernel.provides(Places):
        return None
    places = kernel.resolve(Places)
    return places.workspace_clock() if at == WORKSPACE else places.person_clock()


class Clock(_ByClock):
    """The time of day at a place; more 20:00 is from eight in the evening until midnight."""

    ways = frozenset({"more", "less"})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        if not isinstance(each.value, str) or each.way not in self.ways:
            msg = 'clock takes a time like "more": "20:00", which is from eight in the evening until midnight'
            raise HeinzelError(msg)
        if minutes_of_day(each.value) == 0:
            msg = "clock is always from 00:00 on and never before it: name another time"
            raise HeinzelError(msg)
        return super().agreed(look, replace(each, back=None))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        there = self._there(look, each)
        minutes = there.hour * 60 + there.minute
        if there.fold:  # in autumn an hour comes twice; the second time what it brought stays, and nothing turns again
            minutes = minutes // 60 * 60 + 59
        return Value(minutes, shown=f"{there:%H:%M}")

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the time {place}", "de": f"die Uhrzeit {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        beside = "" if each.at in {None, HERE} else f" {place}"
        if language == "de":
            return f"es{beside} {'ab' if each.way == 'more' else 'vor'} {each.value} Uhr ist"
        return f"it is {f'from {each.value} on' if each.way == 'more' else f'before {each.value}'}{beside}"


class Weekday(_ByClock):
    """The day of the week at a place."""

    values = _WEEK
    ways = frozenset({"is", "is_not"})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        """`weekday` and `weekend` are the days they mean, and so is a whole name.

        Raises:
            HeinzelError: If it names no day, or all of them.
        """
        named = [one.strip().casefold() for one in _texts(each)]
        days = {day for one in named for day in _SEVERAL.get(one, (one[:3] if one[:3] in _WEEK else one,))}
        ordered = tuple(day for day in _WEEK if day in days)
        if len(ordered) == len(_WEEK):
            msg = "All days of the week are always so; leave weekday out"
            raise HeinzelError(msg)
        value = tuple(sorted(days, key=lambda day: _WEEK.index(day) if day in _WEEK else 9))
        return super().agreed(look, _one_of(replace(each, value=value), _DAYS, "weekday"))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        return Value(_WEEK[self._there(look, each).weekday()])

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the day {place}", "de": f"der Wochentag {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        days = tuple(_texts(each))
        named = _listed([_DAYS[day][language] for day in days], language)
        if days == _WEEK[:5]:
            named = {"en": "a weekday (Monday to Friday)", "de": "ein Werktag (Montag bis Freitag)"}[language]
        elif days == _WEEK[5:]:
            named = {"en": "the weekend", "de": "Wochenende"}[language]
        no = each.way == "is_not"
        beside = "" if each.at in {None, HERE} else f" {place}"
        if language == "de":
            return f"es{beside} {'nicht ' if no else ''}{named} ist"
        return f"it is {'not ' if no else ''}{named}{beside}"


_PART_WORDS: Final[dict[str, dict[Language, str]]] = {
    "morning": {"en": "morning", "de": "Morgen"},
    "afternoon": {"en": "afternoon", "de": "Nachmittag"},
    "evening": {"en": "evening", "de": "Abend"},
    "night": {"en": "night", "de": "Nacht"},
}


class PartOfDay(_ByClock):
    """Morning from 5, afternoon from 12, evening from 18 and night from 22, by the clock at a place."""

    values = ("morning", "afternoon", "evening", "night")
    ways = frozenset({"is", "is_not"})

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        return super().agreed(look, _one_of(each, _PART_WORDS, "part_of_day"))

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        hour = self._there(look, each).hour
        return Value(next(name for name, begins, ends in _PARTS if begins <= hour < ends))

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": f"the part of the day {place}", "de": f"die Tageszeit {place}"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        words = _listed([_PART_WORDS[one][language] for one in _texts(each)], language)
        no = each.way == "is_not"
        beside = "" if each.at in {None, HERE} else f" {place}"
        if language == "de":
            return f"es{beside} {'nicht ' if no else ''}{words} ist"
        return f"it is {'not ' if no else ''}{words}{beside}"


# This Mac -------------------------------------------------------------------------------------------------------------


class _YesOrNo(Source):
    """Something about this Mac that is so or not."""

    every = least = timedelta(minutes=1)
    values = (True, False)
    ways = frozenset({"is", "is_not"})
    WORDS: ClassVar[dict[Language, tuple[str, str]]]
    """What is said when it is so and when it is not."""

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        if not isinstance(each.value, bool) or each.at not in {None, WORKSPACE}:
            msg = f"{each.of} is yes or no, about this Mac, without a place"
            raise HeinzelError(msg)
        return replace(each, way="is", value=each.value is (each.way == "is"), at=None)

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return self.WORDS[language][0]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        return self.WORDS[language][0 if each.value is (each.way == "is") else 1]


class MacBusy(_YesOrNo):
    """Whether this Mac has much to do."""

    WORDS: ClassVar = {
        "en": ("your Mac is busy", "your Mac is calm"),
        "de": ("dein Mac viel zu tun hat", "dein Mac Ruhe hat"),
    }

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        return _known(is_so(look.kernel, "mac busy"), "it is between busy and calm")


class Network(_YesOrNo):
    """Whether this Mac has a network."""

    WORDS: ClassVar = {
        "en": ("your Mac has a network", "your Mac has no network"),
        "de": ("dein Mac ein Netz hat", "dein Mac kein Netz hat"),
    }

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        return Value(net_is_there())


class OnBattery(_YesOrNo):
    """Whether this Mac runs on its battery."""

    frugal = False
    WORDS: ClassVar = {
        "en": ("your Mac is on battery", "your Mac is plugged in"),
        "de": ("dein Mac auf Akku läuft", "dein Mac am Strom hängt"),
    }

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        return _known(is_so(look.kernel, "on battery"), "this Mac has no battery")


def _known(so: bool | None, why: str) -> Value:
    return Value(None, why=why) if so is None else Value(so)


class Battery(Source):
    """How full the battery of this Mac is, in percent."""

    every = least = timedelta(minutes=1)
    frugal = False
    ways = frozenset({"more", "less"})
    BAND: ClassVar[float] = 5

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        if isinstance(each.value, str | bool | tuple) or not 0 < each.value < 100:  # noqa: PLR2004 - percent
            msg = "battery is a number of percent between 0 and 100, with more or less"
            raise HeinzelError(msg)
        if each.at not in {None, WORKSPACE} or each.unit not in {"", "%", "percent"}:
            msg = "battery is about this Mac, in percent, without a place"
            raise HeinzelError(msg)
        back = each.back if each.back is not None else each.value + (-self.BAND if each.way == "more" else self.BAND)
        return replace(each, at=None, unit="", back=back)

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        percent = battery_percent()
        return Value(None, why="this Mac has no battery") if percent is None else Value(percent, shown=f"{percent:g} %")

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        return {"en": "the battery of your Mac", "de": "der Akku deines Mac"}[language]

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        more, number, back = each.way == "more", _number(each.value), _number(each.back)
        if language == "de":
            until = f"(bis {'unter' if more else 'über'} {back} %)"
            return f"der Akku deines Mac {'über' if more else 'unter'} {number} % ist {until}"
        return (
            f"the battery of your Mac is {'above' if more else 'below'} {number} % "
            f"(until {'below' if more else 'above'} {back} %)"
        )


def battery_percent() -> float | None:
    """How full the battery is; None without one."""
    import psutil  # noqa: PLC0415 - only for a rule that asks for it

    battery = psutil.sensors_battery()
    return None if battery is None else round(float(battery.percent))


def runs_low() -> bool:
    """Whether this Mac runs on a battery that is nearly empty: then hz looks less often."""
    import psutil  # noqa: PLC0415 - as above

    try:
        battery = psutil.sensors_battery()
    except (AttributeError, OSError, RuntimeError):
        return False
    return battery is not None and battery.power_plugged is False and battery.percent < _LOW


__all__ = [
    "Battery",
    "Clock",
    "Degrees",
    "Light",
    "MacBusy",
    "Network",
    "OnBattery",
    "PartOfDay",
    "Spot",
    "Sun",
    "WeatherKind",
    "Weekday",
    "battery_percent",
    "runs_low",
    "spot_of",
]
