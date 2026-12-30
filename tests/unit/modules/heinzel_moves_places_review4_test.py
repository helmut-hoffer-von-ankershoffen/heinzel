"""A Heinzel that is retired at its new home before its places have gone there (ADR 0267)."""

import pytest

from tests.unit.modules.heinzel_between_support import two  # noqa: F401
from tests.unit.modules.heinzel_moves_places_later_test import HOME, STAYED, Waits, waits  # noqa: F401
from tests.unit.modules.heinzel_moves_places_test import helmi, named  # noqa: F401
from tests.unit.modules.made_up_devices import LISBON

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
DAY = 86_400


def retire(waits: Waits, *, on: bool = True) -> None:  # noqa: F811
    with waits.birch.user.local("web-session"):
        waits.birch.sessions.retire(waits.helmi.helmi, ("a" if on else "b") * 32, retired=on)


def nobody_there(waits: Waits) -> None:  # noqa: F811
    with waits.larch.between.as_owner(waits.larch.connection.id):
        waits.helmi.moves["larch"].silent(waits.larch.connection)


def test_retired_and_restored_within_the_day_it_gets_them(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.rounds()
    assert waits.helmi.handed == []
    retire(waits, on=False)
    waits.two.rounds()
    assert named(waits.birch) == {"home": LISBON}


def test_retired_for_longer_it_is_said_that_they_stayed_once_it_is_back(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.clock.later(DAY)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == HOME, "it may be deleted there, too: then nothing is missing"
    retire(waits, on=False)
    waits.two.rounds()
    assert waits.helmi.handed == []
    assert waits.helmi.says(waits.larch) == STAYED


def test_the_same_when_the_other_one_was_away_at_the_end_of_the_day(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.rounds()
    waits.two.clock.later(DAY)
    nobody_there(waits)
    assert waits.helmi.says(waits.larch) == HOME
    retire(waits, on=False)
    waits.two.rounds()
    assert waits.helmi.says(waits.larch) == STAYED


@pytest.mark.parametrize("away", [False, True])
def test_nobody_is_asked_to_hurry_after_the_day(waits: Waits, monkeypatch, away):  # noqa: F811
    with monkeypatch.context() as patch:
        patch.setattr("heinzel.modules.heinzel._move_offers.POINTS", "nothing")
        patch.setattr("heinzel.modules.heinzel._move_offers.NAMES", "nothing")
        waits.two.rounds()
    assert "within a day" in waits.helmi.says(waits.larch)
    retire(waits)
    waits.two.rounds()
    waits.two.clock.later(DAY)
    if away:
        nobody_there(waits)
    else:
        waits.two.rounds()
    assert waits.helmi.says(waits.larch) == HOME


def test_after_a_week_nothing_waits_for_it(waits: Waits):  # noqa: F811
    retire(waits)
    waits.two.clock.later(7 * DAY)
    waits.two.rounds()
    assert not waits.helmi.moves["larch"].places_wait(waits.larch.connection.id)
    assert waits.helmi.handed == []
