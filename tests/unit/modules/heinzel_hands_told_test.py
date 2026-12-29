"""What a Heinzel did outside hz is told as it is: by its record, on two clocks, as a step (ADR 0248)."""

import json
from datetime import timedelta, timezone

import pytest

from heinzel.modules.heinzel import _calendar_tools
from heinzel.modules.heinzel._own_deeds import DeedsTool
from tests._calendar_world import at
from tests.unit.modules.heinzel_calendar_tools_test import LOOK, free, local, put
from tests.unit.modules.heinzel_file_tools_test import MAKE_ALL, drive, files

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
__all__ = ["drive", "files"]

TAX = "Put in the tax papers, Monday at 16."


def deeds(drive) -> str:
    return DeedsTool(drive.kernel, drive.crud, drive.helmi, talks=True).do({})


def told(drive) -> list[str]:
    """What it did, without the times."""
    return [line[6:] for line in deeds(drive).splitlines() if line[2:3] == ":" and line[5:6] == " "]


# By hz's record (ADR 0259) -------------------------------------------------------------------------------------------


def test_what_was_put_in_and_made_at_once_stands_in_what_it_did(drive):
    drive.do(TAX, put("Tax papers", 0, "16:00"))
    drive.do("Make a folder for my taxes with a checklist and a table.", *MAKE_ALL)
    assert told(drive) == [
        "put an entry into the calendar “Tax papers”",
        "made a file or folder in Drive “Taxes 2026”",
        "made a file or folder in Drive “Tax checklist”",
        "made a file or folder in Drive “What is missing”",
    ]
    assert "In all: 1 change in the calendar, 3 changes in Drive." in deeds(drive)


def test_what_was_taken_back_says_so_and_a_suggestion_is_called_one(drive):
    drive.do(TAX, put("Tax papers", 0, "16:00"))
    drive.do("Suggest a time for tea.", put("Tea", 4, "16:00", only_suggest=True))
    drive.do("Take the tax papers back.", ("take_back", {}))
    assert told(drive) == [
        "put an entry into the calendar “Tax papers”: was taken back since, so it no longer stands",
        "suggested a new entry “Tea”: only suggested, it waits for your person",
    ]
    assert "1 suggestion for the calendar" in deeds(drive)


def test_after_a_strangers_words_no_title_is_told(drive):
    drive.allow()
    drive.do("What is on, and put tea on Friday at 17.", LOOK, put("Tea", 4, "17:00"))
    assert not told(drive), "it waits on a card"
    assert drive.confirm().status == "done"
    assert told(drive) == ["put an entry into the calendar (name left out)"]


def test_a_record_that_cannot_be_read_is_not_told_as_nothing(drive, monkeypatch):
    drive.do(TAX, put("Tax papers", 0, "16:00"))
    monkeypatch.setattr("heinzel.modules.heinzel._hands_journal.HandsJournal.of", lambda *_: [])
    assert "Not all of what you did in the calendar and in Drive can be read now" in deeds(drive)


# On two clocks (ADR 0251) ---------------------------------------------------------------------------------------------


@pytest.fixture
def abroad(drive, monkeypatch):
    """Somebody whose clock is one hour behind their calendar's."""
    drive.allow()
    zone = timezone(at(0, "16:00").utcoffset() - timedelta(hours=1))
    monkeypatch.setattr(_calendar_tools, "person_zone", lambda: zone)
    return drive


def as_shown(drive) -> tuple[dict, str, str]:
    """The first free time hz found, and its start and end as a model writes them, without a zone."""
    drive.do("When am I free for two hours next week?", ("calendar_free", free()))
    first = drive.back[0]["times"][0]
    return first, first["start"][:16], first["end"][:16]


def test_a_free_time_that_is_put_in_as_it_was_told_is_the_free_time(abroad):
    first, start, end = as_shown(abroad)
    assert start == local(0, "15:00")
    assert "15:00 to 17:00 on their clock" in first["says"]
    assert "16:00 to 18:00 in the calendar" in first["says"]
    assert "Europe/Berlin" in abroad.back[0]["clock"]
    abroad.do("Put the tax papers there.", ("calendar_put", {"title": "Tax papers", "start": start, "end": end}))
    [card] = abroad.cards()
    assert "16:00 to 18:00" in card.arguments["when"]
    assert "Mon 15:00 on your clock" in card.arguments["when"]
    assert abroad.confirm().status == "done"
    [made] = abroad.world.titled("Tax papers")
    assert (made.start, made.end) == (at(0, "16:00"), at(0, "18:00"))


@pytest.mark.parametrize(
    ("ask", "both"),
    [
        ("Suggest that for the tax papers, please.", ", 16:00 to 18:00 (Mon "),
        ("Schreib das bitte nur als Vorschlag in meinen Kalender.", ", 16:00 bis 18:00 (Mo "),
    ],
)
def test_a_free_time_that_is_only_suggested_is_said_on_both_clocks(abroad, ask, both):
    _, start, end = as_shown(abroad)
    step = {"title": "Tax papers", "start": start, "end": end, "only_suggest": True}
    said = abroad.do(ask, ("calendar_put", step))
    assert both in said
    assert "15:00 to 17:00 on your clock)." in said or "15:00 bis 17:00 auf deiner Uhr)." in said
    [waiting] = abroad.run("calendar-suggestions").suggestions
    assert waiting.start == at(0, "16:00")


def test_on_one_clock_nothing_is_said_of_a_second(drive):
    drive.allow()
    first, start, _ = as_shown(drive)
    assert start == local(0, "16:00")
    assert "clock" not in json.dumps(drive.back)
    assert first["says"].endswith("16:00 to 18:00")


# As a step of the answer (ADR 0252) --------------------------------------------------------------------------------


def steps(drive) -> dict[str, int]:
    """The steps of the last answer, by kind."""
    with drive.user.local("web-session"):
        answer = [each for each in drive.crud.snapshot(drive.helmi).messages if each.role == "assistant"][-1]
    counted = dict[str, int]()
    for piece in answer.did.pieces:
        for each in piece.steps:
            counted[each.kind] = counted.get(each.kind, 0) + each.count
    return counted


def proposed(drive) -> list[bool]:
    """Of each call that ended in the last turn, whether it only waits."""
    events = drive.events(drive.helmi)
    last = [each.turn for each in events if each.kind == "interactive.tool"][-1]
    ended = [each for each in events if each.turn == last and each.data.get("status") == "completed"]
    return [each.data.get("proposed") is True for each in ended]


def test_an_entry_on_a_card_is_a_question_and_one_done_at_once_is_not(drive):
    drive.do(TAX, put("Tax papers", 0, "16:00"))
    assert (steps(drive), proposed(drive)) == ({"tool": 1}, [False])
    drive.do("Invite Nele to tea on Friday at 5.", put("Tea", 4, "17:00", guests=["nele@example.com"]))
    assert not drive.world.titled("Tea")
    assert (steps(drive), proposed(drive)) == ({"question": 1}, [True])


def test_after_a_card_what_is_only_looked_up_is_no_question(drive):
    drive.allow()
    invited = put("Tea", 4, "17:00", guests=["nele@example.com"])
    drive.do("Invite Nele to tea on Friday at 5.", invited, invited, ("calendar_free", free()))
    assert proposed(drive) == [True, True, False]


def test_three_files_on_one_card_are_three_questions(drive, files):
    drive.allow()
    drive.do("What is on? And make a folder for my taxes with a checklist and a table.", LOOK, *MAKE_ALL)
    assert "make" not in files.calls
    assert len(drive.cards()) == 1
    assert steps(drive) == {"tool": 1, "question": 3}
