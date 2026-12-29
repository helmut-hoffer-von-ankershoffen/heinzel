"""First light, sunrise, sunset and last light against published values (ADR 0251)."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel.modules.heinzel._sun import sun_times, sun_words

pytestmark = pytest.mark.unit

LISBON, PORTO, TROMSO = (38.72, -9.14), (41.15, -8.61), (69.65, 18.96)
CLOSE = timedelta(minutes=2)


@pytest.mark.parametrize(
    ("point", "day", "published"),
    [  # in UTC, from api.sunrise-sunset.org
        (LISBON, "2026-12-28", ("07:23:58", "07:53:41", "17:22:31", "17:52:13")),
        (PORTO, "2027-06-21", ("04:28:10", "05:01:51", "20:10:34", "20:44:16")),
        (TROMSO, "2026-12-28", ("08:30:54", None, None, "13:00:25")),
    ],
)
def test_the_four_times_are_the_published_ones(
    point: tuple[float, float], day: str, published: tuple[str | None, ...]
) -> None:
    sun = sun_times(*point, datetime.fromisoformat(f"{day}T03:00+00:00"))
    for found, said in zip((sun.first_light, sun.sunrise, sun.sunset, sun.last_light), published, strict=True):
        if said is None:
            assert found is None
        else:
            assert found is not None
            assert abs(found - datetime.fromisoformat(f"{day}T{said}+00:00")) < CLOSE


@pytest.mark.parametrize(
    ("point", "at", "words"),
    [
        (TROMSO, "2027-06-21T12:00", "day now; the sun does not set today"),
        (TROMSO, "2027-06-21T23:00", "day now; the sun does not set today"),
        (TROMSO, "2026-12-28T11:00", "dusk now; the sun does not rise today, first light 08:31, last light 13:01"),
        ((80.0, 19.0), "2026-12-28T11:00", "night now; the sun does not rise today"),
        ((63.4, 10.4), "2027-06-21T12:00", "day now; sunrise 01:03, sunset 21:37, it does not get dark"),
    ],
)
def test_far_north(point: tuple[float, float], at: str, words: str) -> None:
    assert sun_words(*point, datetime.fromisoformat(at).replace(tzinfo=UTC)) == words


def test_a_clock_far_from_the_sun_still_has_that_days_sun() -> None:
    there = datetime(2026, 12, 28, 0, 30, tzinfo=ZoneInfo("Pacific/Apia"))  # 13 hours ahead, at 172 degrees west
    sun = sun_times(-13.83, -171.77, there)
    assert sun.sunrise is not None
    assert sun.sunset is not None
    assert sun.sunrise.date() == sun.sunset.date() == there.date()


def test_the_times_are_on_the_clock_that_was_asked() -> None:
    sun = sun_times(*LISBON, datetime(2027, 6, 21, 12, tzinfo=ZoneInfo("Europe/Lisbon")))
    assert sun.sunrise is not None
    assert str(sun.sunrise.tzinfo) == "Europe/Lisbon"
    assert abs(sun.sunrise.replace(tzinfo=None) - datetime.fromisoformat("2027-06-21T06:12")) < CLOSE


REYKJAVIK = (64.15, -21.94)


@pytest.mark.parametrize(
    ("at", "words"),
    [
        (  # monday noon: the sun sets on tuesday, not four minutes into monday
            "2027-06-21T12:00",
            "day now; sunrise 02:55, sunset 00:04 on Tuesday, it does not get dark",
        ),
        (  # monday evening's sunset is still ahead
            "2027-06-22T00:02",
            "day now; sunset 00:04, sunrise 02:55, sunset 00:04 on Wednesday, it does not get dark",
        ),
    ],
)
def test_a_time_on_another_day_names_it(at: str, words: str) -> None:
    assert sun_words(*REYKJAVIK, datetime.fromisoformat(at).replace(tzinfo=ZoneInfo("Atlantic/Reykjavik"))) == words
