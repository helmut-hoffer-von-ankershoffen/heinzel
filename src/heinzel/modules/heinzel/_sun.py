"""First light, sunrise, sunset and last light at a point, and how a Heinzel hears of them (ADR 0251).

The usual solar formulas (NOAA's, after Meeus), worked out here: hz asks nobody where the sun is. Good to about two
minutes away from the poles.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final

_HORIZON: Final = -0.833
"""The altitude of the sun's middle, in degrees, when its upper edge is at the horizon."""
_CIVIL: Final = -6.0
"""The same at civil dawn and dusk, where first light begins and last light ends."""


@dataclass(frozen=True, slots=True)
class SunTimes:
    """The sun of one day at one point. A moment is None where the sun doesn't cross that height on that day."""

    first_light: datetime | None
    sunrise: datetime | None
    sunset: datetime | None
    last_light: datetime | None
    noon_altitude: float


def _sun(at: datetime) -> tuple[float, float]:
    """The sun's declination in radians, and the equation of time in minutes."""
    century = (at.timestamp() / 86400 + 2440587.5 - 2451545) / 36525
    longitude = math.radians((280.46646 + century * (36000.76983 + century * 0.0003032)) % 360)
    anomaly = math.radians(357.52911 + century * (35999.05029 - 0.0001537 * century))
    eccentricity = 0.016708634 - century * (0.000042037 + 0.0000001267 * century)
    centre = (
        math.sin(anomaly) * (1.914602 - century * (0.004817 + 0.000014 * century))
        + math.sin(2 * anomaly) * (0.019993 - 0.000101 * century)
        + math.sin(3 * anomaly) * 0.000289
    )
    node = math.radians(125.04 - 1934.136 * century)
    apparent = longitude + math.radians(centre - 0.00569 - 0.00478 * math.sin(node))
    mean = 23 + (26 + (21.448 - century * (46.815 + century * (0.00059 - century * 0.001813))) / 60) / 60
    obliquity = math.radians(mean + 0.00256 * math.cos(node))
    half = math.tan(obliquity / 2) ** 2
    equation = (
        half * math.sin(2 * longitude)
        - 2 * eccentricity * math.sin(anomaly)
        + 4 * eccentricity * half * math.sin(anomaly) * math.cos(2 * longitude)
        - 0.5 * half**2 * math.sin(4 * longitude)
        - 1.25 * eccentricity**2 * math.sin(2 * anomaly)
    )
    return math.asin(math.sin(obliquity) * math.sin(apparent)), 4 * math.degrees(equation)


def _hour_angle(at: datetime, longitude: float) -> float:
    """Degrees since the sun stood highest there, from -180 to 180."""
    utc = at.astimezone(UTC)
    minutes = utc.hour * 60 + utc.minute + utc.second / 60
    return ((minutes + _sun(utc)[1] + 4 * longitude) / 4) % 360 - 180


def altitude(latitude: float, longitude: float, at: datetime) -> float:
    """How high the sun's middle is at a point and a moment, in degrees."""
    here, sun = math.radians(latitude), _sun(at)[0]
    turned = math.cos(math.radians(_hour_angle(at, longitude)))
    height = math.sin(here) * math.sin(sun) + math.cos(here) * math.cos(sun) * turned
    return math.degrees(math.asin(max(-1.0, min(1.0, height))))


def _crossing(latitude: float, longitude: float, noon: datetime, height: float, side: int) -> datetime | None:
    """When the sun passes `height` before (`side` -1) or after (`side` 1) its highest point."""
    here, at = math.radians(latitude), noon
    for _ in range(4):  # the sun moves on meanwhile: look again from where it got to
        sun = _sun(at)[0]
        cosine = (math.sin(math.radians(height)) - math.sin(here) * math.sin(sun)) / (math.cos(here) * math.cos(sun))
        if not -1 <= cosine <= 1:
            return None
        ahead = side * math.degrees(math.acos(cosine)) - _hour_angle(at, longitude)
        at += timedelta(minutes=4 * ((ahead + 180) % 360 - 180))
    return at


def sun_times(latitude: float, longitude: float, day: datetime) -> SunTimes:
    """The sun around the noon of `day`'s date on `day`'s own clock; the moments are on that clock too."""
    noon = datetime.combine(day.date(), time(12), day.tzinfo).astimezone(UTC)
    for _ in range(2):
        noon -= timedelta(minutes=4 * _hour_angle(noon, longitude))
    first, rise, down, last = (
        found.astimezone(day.tzinfo) if found is not None else None
        for found in (
            _crossing(latitude, longitude, noon, height, side)
            for height, side in ((_CIVIL, -1), (_HORIZON, -1), (_HORIZON, 1), (_CIVIL, 1))
        )
    )
    return SunTimes(first, rise, down, last, altitude(latitude, longitude, noon))


def _phase(latitude: float, longitude: float, now: datetime) -> str:
    """Night, dawn, day or dusk, by where the sun is now: right also where it sets after midnight."""
    height = altitude(latitude, longitude, now)
    if height > _HORIZON:
        return "day"
    if height <= _CIVIL:
        return "night"
    return "dawn" if _hour_angle(now, longitude) < 0 else "dusk"


def _clock(at: datetime, today: date) -> str:
    """“00:04”, with the day where that isn't `today`: a sun that sets after midnight has not set yet."""
    said = at + timedelta(seconds=30)
    return f"{said:%H:%M}" if said.date() == today else f"{said:%H:%M} on {said:%A}"


def _still_ahead(latitude: float, longitude: float, now: datetime) -> list[tuple[str, datetime]]:
    """What of yesterday's evening comes only after `now`: a sunset or a last light after midnight."""
    before = sun_times(latitude, longitude, now - timedelta(days=1))
    evening = (("sunset", before.sunset), ("last light", before.last_light))
    return [(name, at) for name, at in evening if at is not None and at > now]


def sun_words(latitude: float, longitude: float, now: datetime) -> str:
    """“day now; first light 07:24, sunrise 07:54, …”: today's on the clock of `now`, which is that place's."""
    sun = sun_times(latitude, longitude, now)
    said = [f"{_phase(latitude, longitude, now)} now"]
    words: list[str] = []
    if sun.sunrise is None and sun.sunset is None:
        words.append(f"the sun does not {'set' if sun.noon_altitude > _HORIZON else 'rise'} today")
    named = (
        ("first light", sun.first_light),
        ("sunrise", sun.sunrise),
        ("sunset", sun.sunset),
        ("last light", sun.last_light),
    )
    ahead = _still_ahead(latitude, longitude, now)
    words += [f"{name} {_clock(at, now.date())}" for name, at in (*ahead, *named) if at is not None]
    if sun.first_light is None and sun.last_light is None and sun.noon_altitude > _CIVIL and sun.sunset is not None:
        words.append("it does not get dark")
    return "; ".join([*said, ", ".join(words)])


__all__ = ["SunTimes", "altitude", "sun_times", "sun_words"]
