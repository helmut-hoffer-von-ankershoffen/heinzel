"""The card and the Undo of a Heinzel's own schedule (ADR 0206)."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_records import open_asks
from heinzel.modules.heinzel._own_ask import MOST, answer_own, open_own_asks
from tests.unit.modules.heinzel_own_schedule_test import WASHING, berlin, house

__all__ = ["berlin", "house"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def asks(house):
    return [ask.wake for ask in open_own_asks(house.crud, house.session)]


def press(house, *, yes: bool = True, at: int = 0) -> None:
    ask = open_own_asks(house.crud, house.session)[at]
    with house.user.local("web-session"):
        assert answer_own(house.crud, house.session, ask.ask_id, ask.digest, yes=yes)


def changes(house):
    return Changes(house.crud, house.session)


def undo(house, at: int = 0) -> None:
    seen = changes(house).seen().changes
    also = [each.change_id for each in seen[at].undo.also]
    with house.user.local("web-session"):
        changes(house).undo(seen[at].change_id, also, newest=seen[0].change_id)


# The card -------------------------------------------------------------------------------------------------------------


def test_after_words_from_outside_a_new_entry_waits_for_the_press(house):
    said = house.says(WASHING, stranger=True)
    assert "Not kept yet: you read something from outside" in said
    assert house.lines() == []
    [wake] = asks(house)
    assert "washing machine is done, every hour until 18:00 today" in wake.line
    assert (wake.prompt, wake.today) == (WASHING["prompt"], None)
    events = house.crud.repository.control_read(house.session).events
    assert open_asks(events) == 1
    assert "waits for your person's yes" in house.says({"do": "list"})
    assert house.ticks(120) == 0
    press(house)
    assert asks(house) == []
    assert (house.entry().after_reading, house.entry().alone) == (True, False)
    assert house.ticks(120) == 2


def test_a_no_keeps_nothing(house):
    house.says(WASHING, stranger=True)
    press(house, yes=False)
    assert (house.lines(), asks(house)) == ([], [])


def test_its_persons_own_message_makes_no_card(house):
    house.says(WASHING, stranger=True, message="Look every hour.")
    assert asks(house) == []
    assert len(house.lines()) == 1


def test_a_pause_and_taking_it_out_need_no_card(house):
    house.says(WASHING)
    house.says({"do": "pause"}, stranger=True)
    assert "paused" in house.lines()[0]
    house.says({"do": "drop"}, stranger=True)
    assert (house.lines(), asks(house)) == ([], [])


def test_other_words_and_times_wait_and_the_card_shows_today_beside_them(house):
    house.says(WASHING)
    house.says({"do": "change", "every_minutes": 120, "prompt": "Ask Ada."}, stranger=True)
    [wake] = asks(house)
    assert (wake.prompt, wake.today.prompt) == ("Ask Ada.", WASHING["prompt"])
    assert "every 2 hours" in wake.line
    assert "every hour" in wake.today.line
    assert house.entry().prompt == WASHING["prompt"]
    press(house)
    assert (house.entry().prompt, house.entry().when.every_minutes) == ("Ask Ada.", 120)


def test_a_press_on_an_older_text_does_not_count(house):
    house.says(WASHING)
    house.says({"do": "change", "prompt": "Ask Ada."}, stranger=True)
    [old] = open_own_asks(house.crud, house.session)
    house.says({"do": "change", "every_minutes": 180}, message="Every three hours.")
    with pytest.raises(HeinzelError, match="not the text you saw"):
        answer_own(house.crud, house.session, old.ask_id, old.digest, yes=True)
    press(house)
    assert (house.entry().prompt, house.entry().when.every_minutes) == ("Ask Ada.", 180)


def test_what_its_person_paused_stays_paused_after_a_yes_to_other_words(house):
    house.says(WASHING)
    house.pauses(house.entry())
    house.says({"do": "change", "prompt": "Ask Ada."}, stranger=True)
    press(house)
    assert house.entry().pause.by == "person"
    assert house.ticks(120) == 0


def test_a_newer_card_takes_the_place_of_the_one_about_the_same(house):
    house.says(WASHING, stranger=True)
    house.says(WASHING, stranger=True)
    house.says(WASHING | {"every_minutes": 120}, stranger=True)
    [wake] = asks(house)
    assert "every 2 hours" in wake.line
    house.says(WASHING | {"what": "looks for the parcel"}, stranger=True)
    assert len(asks(house)) == 2


def test_only_a_few_cards_wait(house):
    for number in range(MOST):
        house.says(WASHING | {"what": f"looks at tree {number}", "every_minutes": 720}, stranger=True)
    with pytest.raises(HeinzelError, match="they answer those first"):
        house.says(WASHING | {"what": "looks at one more", "every_minutes": 720}, stranger=True)


def test_a_card_that_a_yes_could_not_keep_is_not_put(house):
    with pytest.raises(HeinzelError, match="48 is the most"):
        house.says(WASHING | {"every_minutes": 5, "until": None}, stranger=True)
    assert asks(house) == []


def test_dropping_the_entry_closes_its_card_and_the_same_press_twice_is_once(house):
    house.says(WASHING)
    house.says({"do": "change", "prompt": "Ask Ada."}, stranger=True)
    [ask] = open_own_asks(house.crud, house.session)
    for _ in range(2):
        assert answer_own(house.crud, house.session, ask.ask_id, ask.digest, yes=True)
    house.says({"do": "change", "prompt": "Ask Nele."}, stranger=True)
    house.says({"do": "drop"})
    assert asks(house) == []
    assert not answer_own(house.crud, house.session, "ask-of-something-else", ask.digest, yes=True)


def test_a_chat_that_goes_without_private_data_does_not_hear_what_waits(house):
    house.says(WASHING, stranger=True)
    assert "washing" not in house.says({"do": "list"}, hears_all=False)


# Undo -----------------------------------------------------------------------------------------------------------------


def test_undo_takes_a_new_entry_out_and_brings_it_back(house):
    house.says(WASHING)
    [made] = changes(house).seen().changes
    assert (made.kind, made.by, made.job_id, made.entry_id) == ("made", "heinzel", None, house.entry().entry_id)
    assert made.line == "Wakes itself: looks whether the washing machine is done, every hour until 18:00 today"
    assert made.turn_id is not None
    before = house.entry()
    undo(house)
    assert house.lines() == []
    undo(house)
    assert house.entry() == before


def test_undo_of_a_change_a_pause_and_a_drop(house):
    house.says(WASHING)
    first = house.entry()
    house.wait(minutes=5)
    house.says({"do": "change", "every_minutes": 120, "prompt": "Ask Ada."})
    assert "every 2 hours" in changes(house).seen().changes[0].line
    undo(house)
    assert house.entry() == first
    house.wait(minutes=5)
    house.says({"do": "pause"})
    undo(house)
    assert house.entry() == first
    house.wait(minutes=5)
    house.says({"do": "drop"})
    assert changes(house).seen().changes[0].line == "Wakes itself no more: looks whether the washing machine is done"
    undo(house)
    assert house.entry() == first
    assert house.ticks(60) == 1


def test_the_press_of_its_person_can_be_undone_too_and_their_pause_comes_back(house):
    house.says(WASHING)
    house.pauses(house.entry())
    paused = house.entry()
    house.says({"do": "resume"}, message="Go on.")
    undo(house)
    assert house.entry() == paused
    with pytest.raises(HeinzelError, match="Your person paused this"):
        house.says({"do": "resume"}, run=True)


def test_words_written_after_a_read_stay_marked_through_undo(house):
    house.says(WASHING)
    house.says({"do": "change", "prompt": "Ask Ada."}, stranger=True)
    press(house)
    [change] = [each for each in changes(house).seen().changes if each.kind == "changed"]
    assert (change.asked, change.after_reading) == (True, True)
    house.wait(minutes=5)
    house.says({"do": "pause"})
    undo(house)
    assert house.entry().after_reading
    undo(house, at=[each.change_id for each in changes(house).seen().changes].index(change.change_id))
    assert (house.entry().prompt, house.entry().after_reading) == (WASHING["prompt"], False)


def test_undo_tells_the_heinzel_only_what_no_stranger_wrote(house):
    house.says(WASHING)
    house.wait(minutes=5)
    house.says({"do": "change", "every_minutes": 120})
    undo(house)
    [line] = changes(house).taken_back()
    assert "every 2 hours" in line
