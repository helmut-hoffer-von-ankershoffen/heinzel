"""What a run may end in a Heinzel's own schedule: only what its person named an end for (ADR 0206).

The case it began with: “Tell the choir every Friday what is planned.” The first run posted it, found that “the job is
done” and dropped the entry. The next Friday nothing came, and nobody was told.
"""

import asyncio
from datetime import UTC, datetime

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.heinzel_own_schedule_test import GRATEFUL, WASHING, Schedule, berlin, house

__all__ = ["berlin", "house"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FRIDAY = {
    "do": "add",
    "what": "tells the choir what is planned",
    "prompt": "Tell the choir what the note Choir plan says.",
    "at": ["10:00"],
    "days": ["fri"],
}
PARCEL = {
    "do": "add",
    "what": "looks whether the parcel is there",
    "prompt": "Look whether the parcel is there.",
    "every_minutes": 60,
}
WAITS = PARCEL | {"ends_when": "until the parcel is there"}


def writes(house: Schedule, text: str) -> None:
    """The person writes this, and the Heinzel answers."""
    if not answers(house):  # the first word of every house waits for its answer
        asyncio.run(house.chat.answer(house.session, "hello"))
    house.wait(minutes=1)
    request = f"said-{house.now:%d%H%M}"
    house.crud.accept(house.session, MessageRequest(request_id=request, text=text))
    asyncio.run(house.chat.answer(house.session, request))


def friday(house: Schedule, *steps) -> int:
    """What comes around ten on the next Friday."""
    house.steps = list(steps)
    house.now = datetime(2027, 1, 1 if house.now < datetime(2027, 1, 1, tzinfo=UTC) else 8, 8, 58, tzinfo=UTC)
    return house.ticks(10)


def answers(house: Schedule) -> list[str]:
    return [each.text for each in house.crud.snapshot(house.session).messages if each.role == "assistant"]


@pytest.mark.parametrize(
    "ends",
    [
        {"do": "drop"},
        {"do": "pause"},
        {"do": "pause", "paused_until": "2027-06-01"},
        {"do": "change", "until": "2027-01-02"},
        {"do": "change", "times": 1},
        {"do": "change", "once": "2027-01-02T10:00"},
        {"do": "change", "starts": "2027-06-01"},
        {"do": "change", "not_on": ["2027-01-08", "2027-01-15"]},
        {"do": "change", "one_day": [{"day": "2027-01-08", "at": []}]},
        {"do": "change", "every_weeks": 8},
        {"do": "change", "of_month": ["31"]},
        {"do": "change", "days": ["sat"]},
        {"do": "change", "it_is": "rain"},
        {"do": "change", "tell": "never"},
    ],
)
def test_a_run_that_is_done_does_not_end_what_goes_on(house, ends):
    writes(house, "Tell the choir every Friday at 10 what is planned.")
    house.says(FRIDAY)
    stood = house.entry()
    assert friday(house, ("wake_me", ends), ("wake_me", ends)) == 1  # asked twice it stays, too
    assert "Nothing has changed: it comes Fri at 10:00, next on 8 January at 10:00." in house.heard
    assert "say so in your report" in house.heard
    assert house.entry() == stood
    assert "also when this time is done" in house.prompts[-1]
    assert friday(house) == 1


def test_a_run_does_not_make_every_hour_once_a_day(house):
    house.says(PARCEL)
    with pytest.raises(HeinzelError, match="Nothing has changed"):
        house.says({"do": "change", "at": ["10:00"]}, run=True)


def test_a_run_may_move_the_time_and_tell_more_loudly(house):
    house.says(FRIDAY)
    house.says({"do": "change", "at": ["12:00"], "tell": "every-time"}, run=True)
    assert (house.entry().when.times, house.entry().tell) == (["12:00"], "every-time")


def test_a_run_may_say_it_differently_and_come_more_often(house):
    house.says(FRIDAY)
    friday(house, ("wake_me", {"do": "change", "prompt": "Say it kindly.", "days": ["fri", "sat"]}))
    assert house.entry().prompt == "Say it kindly."
    assert "Fri, Sat" in house.lines()[0]


def test_a_run_ends_it_when_the_end_its_person_named_has_come(house):
    writes(house, "Look every hour whether the parcel is there, until the parcel is there.")
    house.says(WAITS)
    assert house.lines() == ["Looks whether the parcel is there, every hour, “until the parcel is there”"]
    assert house.ticks(60) == 1
    assert "only if that is so now, drop it" in house.prompts[-1]
    assert len(house.lines()) == 1
    house.steps = [("wake_me", {"do": "drop", "why": "it came"})]
    assert house.ticks(60) == 1
    assert house.lines() == []
    said = "This has ended and does not come again: looks whether the parcel is there, every hour. You said: "
    assert answers(house)[-1].startswith(f"{said}“until the parcel is there”.\n\n")
    assert len(house.notices.sent) == 1
    assert said in str(house.notices.sent[-1])
    assert house.ticks(180) == 0


def test_what_the_run_tells_itself_is_the_one_notice(house):
    writes(house, "Look every hour until the parcel is there.")
    house.says(WAITS)
    house.steps = [("wake_me", {"do": "drop"}), ("job_tell", {"text": "The parcel is there."})]
    house.ticks(60)
    assert house.last().outcome == "done"
    assert [("The parcel is there." in str(each)) for each in house.notices.sent] == [True]
    assert answers(house)[-1].startswith("This has ended")


def test_undo_brings_it_back_with_the_end_its_person_named(house):
    writes(house, "Look every hour until the parcel is there.")
    house.says(WAITS)
    house.steps = [("wake_me", {"do": "drop"})]
    house.ticks(60)
    answer = next(each for each in reversed(house.crud.snapshot(house.session).messages) if each.role == "assistant")
    changes = Changes(house.crud, house.session)
    gone = changes.seen().changes[0]
    assert (gone.kind, gone.turn_id) == ("removed", answer.turn_id)
    changes.undo(gone.change_id, [])
    assert house.entry().ends_when == "until the parcel is there"
    assert house.ticks(60) == 1


def test_its_person_reads_it_in_their_language(house):
    writes(house, "Schau jede Stunde nach, bis das Paket da ist.")
    house.says(PARCEL | {"what": "schaut nach dem Paket", "ends_when": "bis das Paket da ist"})
    house.steps = [("wake_me", {"do": "drop"})]
    house.ticks(60)
    said = "Das ist zu Ende und kommt nicht wieder: schaut nach dem Paket, jede Stunde. Du hattest gesagt: „bis das"
    assert answers(house)[-1].startswith(said)


def test_a_run_that_fails_ends_nothing(house, monkeypatch):
    writes(house, "Look every hour until the parcel is there.")
    house.says(WAITS)
    house.steps = [("wake_me", {"do": "drop"})]
    model = house.model

    def breaks(messages, info):
        if not house.steps:
            msg = "the AI is away"
            raise HeinzelError(msg)
        return model(messages, info)

    monkeypatch.setattr(house, "model", breaks)
    house.ticks(60)
    assert house.last().outcome == "failed"
    assert len(house.lines()) == 1


def test_a_run_that_is_cut_off_after_its_drop_ends_nothing(house):
    writes(house, "Look every hour until the parcel is there.")
    house.says(WAITS)
    house.steps = [("wake_me", {"do": "drop"}), *[("wake_me", {"do": "list"})] * 40]
    house.ticks(60)
    assert house.last().outcome == "failed"
    assert len(house.lines()) == 1
    assert "has ended" not in answers(house)[-1]


@pytest.mark.parametrize("words", ["ein bisschen mehr bitte", "bislang nur freitags geschickt", "tilled the bed"])
def test_a_word_that_only_begins_like_an_end_is_none(house, words):
    writes(house, f"Every Friday, {words}.")
    with pytest.raises(HeinzelError, match="name no end"):
        house.says(PARCEL | {"ends_when": words})


@pytest.mark.parametrize(
    ("typed", "ends_when", "why"),
    [
        ("Tell the choir every Friday.", "until the choir knows", "the very words they typed"),
        ("Tell the choir every Friday what is planned.", "every Friday what is planned", "name no end"),
        ("Look every hour whether it is done, until six.", "until six", "is a time"),
        ("Look until Friday at 10 am.", "until Friday at 10 am", "is a time"),
        ("Schau von 8 bis 22 Uhr nach.", "von 8 bis 22 Uhr", "is a time"),
        ("Bis morgen Abend jede Stunde.", "Bis morgen Abend", "is a time"),
        (
            "Tell me when parcel.txt turns up, but only once for each time it turns up, don't repeat yourself.",
            "only once for each time it turns up, don't repeat yourself",
            "name no end",
        ),
        ("Bis Ende nächster Woche bitte.", "Bis Ende nächster Woche", "is a time"),
        ("Every hour, until further notice.", "until further notice", "name no end"),
        ("Jede Stunde, bis auf weiteres.", "bis auf weiteres", "name no end"),
        ("Look until then.", "until then", "name no end"),
    ],
)
def test_only_an_end_its_person_named_is_kept(house, typed, ends_when, why):
    writes(house, typed)
    with pytest.raises(HeinzelError, match=why):
        house.says(PARCEL | {"ends_when": ends_when})
    assert house.lines() == []


@pytest.mark.parametrize(
    "named",
    [
        "until the parcel is there",
        "Bis das Paket da ist",
        "as long as it\u2019s raining",
        "stop when Ada has answered",
        "until six parcels are there",
        "jusqu\u2019à ce que le colis soit là",
    ],
)
def test_an_end_in_the_words_of_its_person_is_kept(house, named):
    writes(house, f"Every hour, please. {named}!")
    house.says(PARCEL | {"ends_when": f"“{named}”"})
    assert house.entry().ends_when == named


def test_a_run_names_no_end_itself(house):
    writes(house, "Look every hour, not until the parcel is there but always.")
    house.says(PARCEL)
    house.steps = [
        ("wake_me", {"do": "change", "prompt": "Look.", "ends_when": "until the parcel is there"}),
        ("wake_me", {"do": "drop"}),
    ]
    house.ticks(60)
    assert house.entry().ends_when is None


def test_an_end_that_is_a_time_comes_by_itself_and_no_sooner(house):
    house.says(WASHING)
    with pytest.raises(HeinzelError, match="Nothing has changed"):
        house.says({"do": "drop"}, run=True)
    assert len(house.lines()) == 1


def test_the_person_ends_it_with_one_word(house):
    house.says(GRATEFUL)
    assert house.says({"do": "drop"}) == "Dropped; it does not come again."
    assert house.lines() == []


def test_what_a_run_set_itself_for_one_moment_a_run_may_take_out(house):
    house.says(GRATEFUL | {"at": None, "once": "2026-12-28T09:00"}, run=True, entry="own-x")
    assert "ends with this run" in house.says({"do": "drop"}, run=True)


def test_an_entry_without_a_named_end_is_written_as_before(house):
    house.says(GRATEFUL)
    saved = [each for each in house.crud.repository.control_read(house.session).events if each.kind == "own.saved"]
    assert "ends_when" not in house.crud.read_body(house.session, saved[-1])


def test_a_run_never_moves_the_notification_away_from_the_phone(house):
    house.says(FRIDAY | {"where": "phone"})
    with pytest.raises(HeinzelError, match="Say what changes"):
        house.says({"do": "change", "where": "here"}, run=True)
    house.says({"do": "change", "prompt": "Look again.", "where": "here"}, run=True)
    assert house.entry().where == "phone"
    house.says({"do": "change", "where": "here"})
    assert house.entry().where == "here"
