"""Time zone names are checked against one listing of the computer's zones, not one per check."""

import pytest

from heinzel.kernel import LiveClock
from heinzel.modules.org._models import timezone_problem
from heinzel.spec import _contributions, _timezones

pytestmark = pytest.mark.unit


def test_known_zones_take_one_listing_and_an_unknown_name_a_new_one():
    listed: list[int] = []
    zones = {"Europe/Berlin", "America/New_York"}

    def listing() -> set[str]:
        listed.append(1)
        return set(zones)

    assert all(_timezones.is_timezone(name, listing) for name in [*zones] * 20)
    assert len(listed) == 1
    assert not _timezones.is_timezone("Mars/Olympus", listing)
    zones.add("Mars/Olympus")  # installed by a system update while the server runs
    assert _timezones.is_timezone("Mars/Olympus", listing)
    assert len(listed) == 3


def test_forty_clocks_list_the_zones_once(monkeypatch):
    listed: list[int] = []

    def listing() -> set[str]:
        listed.append(1)
        return {"Europe/Berlin"}

    monkeypatch.setattr(_contributions, "available_timezones", listing)
    for _ in range(40):
        LiveClock(zone="Europe/Berlin")
    assert len(listed) == 1
    with pytest.raises(ValueError, match="IANA time zone"):
        LiveClock(zone="Europe/Atlantis")


@pytest.mark.parametrize("name", ["", "posixrules", "../etc/passwd", "europe/berlin", "Europe", "Mars/Olympus"])
def test_names_that_are_no_zone_stay_refused(name):
    assert timezone_problem("Europe/Berlin") is None
    assert timezone_problem(name)
