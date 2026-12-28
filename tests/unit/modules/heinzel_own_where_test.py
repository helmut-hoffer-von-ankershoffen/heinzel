"""“Remind me on my phone”: where the notification of a Heinzel's own entry comes (ADR 0206)."""

import pytest

from tests.unit.modules.heinzel_own_ask_test import asks, changes, press, undo
from tests.unit.modules.heinzel_own_schedule_test import WASHING, berlin, house

__all__ = ["berlin", "house"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TAX = {
    "do": "add",
    "what": "reminds you of the tax papers",
    "prompt": "Remind your person that the tax papers are on the table tomorrow.",
    "once": "2026-12-26T19:00",
    "tell": "every-time",
    "where": "phone",
}


def reaches(house, *, answer) -> None:
    house.notices.reaches_a_phone = lambda: answer


@pytest.mark.parametrize("where", ["phone", "here", "both"])
def test_its_notification_comes_where_its_person_wants_it(house, where):
    house.says(TAX | {"where": where})
    assert house.ticks(12 * 60) == 1
    assert [each["where"] for each in house.notices.more] == [where]


def test_without_a_word_hz_decides_and_the_entry_is_as_an_older_hz_wrote_it(house):
    house.says(WASHING | {"tell": "every-time"})
    assert "where" not in house.entry().model_dump(mode="json")
    assert house.ticks(60) == 1
    assert "where" not in house.notices.more[0]


def test_what_it_tells_by_itself_goes_there_too(house):
    house.says(TAX | {"tell": "needs-you"})
    house.steps = [("job_tell", {"text": "The tax papers are on the table."})]
    assert house.ticks(12 * 60) == 1
    assert [each["where"] for each in house.notices.more] == ["phone"]


def test_the_line_names_the_place_and_a_change_of_it_alone_keeps_the_rest(house):
    assert "on your phone" in house.says(TAX)
    assert house.lines() == ["Reminds you of the tax papers, today at 19:00, once, on your phone"]
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "both"})
    assert house.lines() == ["Reminds you of the tax papers, today at 19:00, once, here and on your phone"]
    house.says({"do": "change", "entry": house.entry().entry_id, "what": "reminds you of the tax"})
    assert house.entry().where == "both"
    house.says({"do": "change", "entry": house.entry().entry_id, "tell": "never"})
    assert house.lines() == ["Reminds you of the tax, today at 19:00, once"]


def test_undo_brings_the_place_back(house):
    house.says(TAX)
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "here"})
    assert any("on your phone" in str(each) for each in changes(house).seen().changes)
    undo(house)
    assert (house.entry().where, house.entry().tell) == ("phone", "every-time")


def test_a_card_shows_the_place_and_a_yes_keeps_it(house):
    house.says(TAX, stranger=True)
    assert asks(house)[0].line.endswith("on your phone")
    press(house)
    assert house.entry().where == "phone"
    house.says({"do": "change", "entry": house.entry().entry_id, "where": "here"}, stranger=True)
    assert house.entry().where == "phone"
    press(house)
    assert house.entry().where == "here"


@pytest.mark.parametrize(("answer", "where", "warned"), [
    (False, "phone", True),
    (False, "both", True),
    (False, "here", False),
    (True, "phone", False),
    (None, "phone", False),
])  # fmt: skip
def test_no_phone_is_promised_that_hz_does_not_reach(house, answer, where, warned):
    reaches(house, answer=answer)
    assert ("reaches no phone" in house.says(TAX | {"where": where})) == warned


def test_notices_that_are_off_are_said_before_the_phone(house):
    reaches(house, answer=False)
    house.notices.off = True
    said = house.says(TAX)
    assert "notifications from Heinzels are off" in said
    assert "reaches no phone" not in said
