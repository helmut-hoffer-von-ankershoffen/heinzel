"""A Heinzel is woken when something turns so, and hz watches without any AI (ADR 0206)."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _own_looks, _own_tools
from heinzel.modules.heinzel._own_ask import open_own_asks
from tests.unit.modules.heinzel_own_schedule_test import berlin, house

__all__ = ["berlin", "house"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
RAIN = {
    "do": "add",
    "what": "says that it rains",
    "prompt": "It rains now. Tell your person to take the washing in.",
    "it_is": "rain",
    "tell": "every-time",
}


@pytest.fixture
def sky(monkeypatch):
    """What hz sees; None: it can't tell."""
    seen = {"so": False, "asked": 0}

    def is_so(_kernel, _condition):
        seen["asked"] += 1
        return seen["so"]

    monkeypatch.setattr(_own_looks, "is_so", is_so)
    monkeypatch.setattr(_own_tools, "cannot_tell", lambda _kernel, _condition: "")
    return seen


def test_it_wakes_when_it_turns_so_and_again_only_after_it_was_not(house, sky):
    said = house.says(RAIN)
    assert "when it rains" in said
    assert "It comes next" not in said
    assert house.lines() == ["Says that it rains, when it rains"]
    assert house.ticks(60) == 0
    sky["so"] = True
    assert house.ticks(60) == 1
    assert "hz watched for you and woke you because of this: it rains." in house.prompts[-1]
    assert "missed" not in house.prompts[-1]
    sky["so"] = False
    assert house.ticks(30) == 0
    sky["so"] = True
    assert house.ticks(30) == 1


def test_what_is_so_at_the_first_look_wakes_nobody_and_not_known_changes_nothing(house, sky):
    sky["so"] = True
    house.says(RAIN)
    assert house.ticks(60) == 0
    sky["so"] = None
    assert house.ticks(60) == 0
    sky["so"] = True
    assert house.ticks(60) == 0
    sky["so"] = False
    house.ticks(10)
    sky["so"] = None
    house.ticks(10)
    sky["so"] = True
    assert house.ticks(10) == 1


def test_only_the_first_time_and_only_between_two_hours(house, sky):
    house.says(RAIN | {"times": 1, "from": "12:00", "to": "20:00"})
    assert house.lines() == ["Says that it rains, when it rains, from 12:00 to 20:00, once"]
    house.ticks(15)
    sky["so"] = True
    house.now = datetime(2026, 12, 26, 10, 48, tzinfo=UTC)
    assert house.ticks(30) == 1  # it rained before twelve already, but only then hz began to watch
    assert house.lines() == []


def test_rain_that_goes_on_is_news_again_when_its_hours_begin_and_not_when_it_is_set_within_them(house, sky):
    sky["so"] = True
    house.says(RAIN | {"from": "08:00", "to": "20:00"})
    assert house.ticks(30) == 0
    house.now = datetime(2026, 12, 27, 6, 48, tzinfo=UTC)  # 07:48 of the next day in Berlin
    assert house.ticks(10) == 0
    assert house.ticks(30) == 1


def test_it_ends_and_rests_like_any_other(house, sky):
    house.says(RAIN | {"until": "18:00"})
    house.ticks(10)
    house.says({"do": "pause"})
    sky["so"] = True
    assert house.ticks(60) == 0
    house.says({"do": "resume"})
    assert house.ticks(60) == 0  # it rained already when it went on
    house.wait(hours=12)
    house.tick()
    assert house.lines() == []


def test_a_day_holds_four_of_them_and_tomorrow_the_old_rain_is_no_news(house, sky):
    house.says(RAIN)
    woke = 0
    for _ in range(6):
        sky["so"] = False
        woke += house.ticks(10)
        sky["so"] = True
        woke += house.ticks(10)
    assert woke == 4


def test_while_it_does_something_else_it_comes_after_that_and_only_if_it_is_still_so(house, sky, monkeypatch):
    house.says(RAIN)
    house.ticks(10)
    sky["so"] = True
    monkeypatch.setattr(house.own, "_answers_now", lambda _session: True)
    assert house.ticks(10) == 0
    sky["so"] = False
    monkeypatch.setattr(house.own, "_answers_now", lambda _session: False)
    assert house.ticks(10) == 0
    sky["so"] = True
    assert house.ticks(10) == 1


def test_a_broken_file_of_what_it_saw_is_a_first_look(house, sky):
    house.says(RAIN)
    house.ticks(10)
    file = house.kernel.settings.state_dir / "own-looks" / f"{house.session}.json"
    file.write_text('{"own-1": {"at": "never"}, "x": 3}', encoding="utf-8")
    sky["so"] = True
    assert house.ticks(30) == 0


def _note(entry: str) -> SimpleNamespace:
    since = SimpleNamespace(since=datetime(2026, 12, 26, tzinfo=UTC))
    return SimpleNamespace(entry=SimpleNamespace(entry_id=entry, pause=None), standing=since)


def test_a_heinzel_that_notes_between_the_read_and_the_write_of_another_one_loses_nothing(house, monkeypatch):
    now = datetime(2026, 12, 26, 12, tzinfo=UTC)
    ada, nele = (
        _own_looks.Looks(house.kernel, name, there=lambda: True) for name in ("hz-ada", "hz-nele")
    )  # each in its own process
    read = ada._read

    def read_and_be_overtaken():
        seen = read()
        nele.woke(_note("own-2"), now)
        return seen

    monkeypatch.setattr(ada, "_read", read_and_be_overtaken)
    ada.woke(_note("own-1"), now)
    assert (list(read()), list(nele._read())) == (["own-1"], ["own-2"])


@pytest.mark.parametrize("gone_after", [0, 1], ids=["before the write", "during it"])
def test_nothing_of_it_comes_back_while_the_heinzel_is_deleted(house, sky, monkeypatch, gone_after):
    house.says(RAIN)
    house.ticks(10)
    folder = house.kernel.settings.state_dir / "own-looks"
    [file] = folder.iterdir()
    looks = house.own._looks(house.session)
    file.unlink()  # the deletion has taken it away
    asked = []

    def deleted(_session):
        asked.append(1)
        if len(asked) > gone_after:
            msg = "There is no such chat"
            raise HeinzelError(msg)

    monkeypatch.setattr(house.own._crud.repository, "control_read", deleted)
    looks.woke(_note("own-1"), datetime(2026, 12, 26, 12, tzinfo=UTC))
    assert list(folder.iterdir()) == []


def test_rain_over_midnight_is_no_news_where_only_days_were_named(house, sky):
    house.says(RAIN | {"days": ["sat", "sun"]})
    house.ticks(10)
    sky["so"] = True
    assert house.ticks(10) == 1
    house.now = datetime(2026, 12, 26, 22, 58, tzinfo=UTC)
    assert house.ticks(30) == 0


def test_what_this_hz_can_never_see_is_refused_in_words(house, sky, monkeypatch):
    monkeypatch.setattr(_own_tools, "cannot_tell", lambda _kernel, _condition: "this Mac has no battery")
    with pytest.raises(HeinzelError, match="Not kept: this Mac has no battery"):
        house.says(RAIN | {"it_is": "on battery"})
    with pytest.raises(HeinzelError, match="either it_is, or every_minutes"):
        house.says(RAIN | {"every_minutes": 5})


def test_without_a_network_nobody_could_wake_it_so_that_is_refused(house, sky):
    with pytest.raises(HeinzelError, match="net back"):
        house.says(RAIN | {"it_is": "net away"})
    [tool] = [each for each in house.tool().schemas() if each["name"] == "wake_me"]
    assert "net away" not in tool["schema"]["properties"]["it_is"]["enum"]
    house.says(RAIN | {"it_is": "net back"})
    assert house.lines() == ["Says that it rains, when your Mac has a network"]


def test_times_and_a_condition_take_each_others_place(house, sky):
    house.says(RAIN | {"days": ["sat"]})
    assert house.lines() == ["Says that it rains, when it rains, Sat"]
    house.says({"do": "change", "from": "09:00", "to": "12:00"})
    assert house.lines() == ["Says that it rains, when it rains, Sat, from 09:00 to 12:00"]
    house.says({"do": "change", "at": ["09:00"], "days": []})
    assert house.lines() == ["Says that it rains, every day at 09:00"]
    house.says({"do": "change", "it_is": "storm"})
    assert house.lines() == ["Says that it rains, when there is a thunderstorm"]


@pytest.mark.parametrize("more", [RAIN, RAIN | {"it_is": None, "once": "2026-12-28T09:00"}], ids=["it_is", "once"])
def test_one_day_that_is_different_goes_with_times_alone(house, sky, more):
    more = {name: value for name, value in more.items() if value is not None}
    with pytest.raises(HeinzelError, match="one_day goes with"):
        house.says(more | {"one_day": [{"day": "tomorrow", "at": ["20:00"]}]})
    assert house.lines() == []


def test_only_the_first_time_is_no_end_of_a_daily_one(house, sky):
    house.says(RAIN)
    house.says({"do": "change", "times": 1})  # no question first: it still waits for the rain
    assert house.lines() == ["Says that it rains, when it rains, once"]


def test_after_words_from_outside_it_waits_on_a_card(house, sky):
    house.says(RAIN, stranger=True)
    [ask] = open_own_asks(house.crud, house.session)
    assert ask.wake.line == "Says that it rains, when it rains"
