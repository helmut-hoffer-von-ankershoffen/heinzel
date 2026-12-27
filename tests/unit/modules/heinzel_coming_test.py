"""What all Heinzels do by themselves in the next days, by day and time."""

import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from rich.console import Console

from heinzel.modules.heinzel import _coming
from heinzel.modules.heinzel._coming import ComingDays, coming_days, render_coming
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._own_models import OwnEntry, OwnPause, OwnWhen
from heinzel.modules.heinzel._own_records import Standing
from heinzel.modules.heinzel._own_times import Kept

pytestmark = pytest.mark.unit

PIP, HELGA = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW"
NOW = datetime(2026, 12, 26, 9, 2, tzinfo=UTC)
"""A Saturday, 10:02 in Berlin."""


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def job(title="News from the choir", *, paused=False, until=None, **when):
    one = HeinzelJob(job_id=f"job-{title[:4].lower()}", title=title, task="Look.", when=JobWhen(**when))
    return SimpleNamespace(job=one, paused=paused, until=until)


def entry(what="reminds you of the plan", entry_id="own-1", pause=None, reading=False, **when):
    kept = OwnEntry(
        entry_id=entry_id, what=what, prompt="Remind them.", when=OwnWhen(**when), pause=pause, after_reading=reading
    )
    return Kept(kept, Standing(None, NOW), NOW)


@pytest.fixture
def look(monkeypatch):
    """The days of these Heinzels: each with its name, its jobs and its own entries."""

    def looked(*heinzels, held=None, days=7, **more) -> ComingDays:
        living = [SimpleNamespace(session=who, name=name, jobs=jobs, events=[]) for who, name, jobs, _ in heinzels]
        own = {who: entries for who, _, _, entries in heinzels}
        monkeypatch.setattr(_coming, "Others", lambda *_: SimpleNamespace(living=lambda: living))
        monkeypatch.setattr(_coming, "entries_of", lambda _crud, who, _events, _now: own[who])
        monkeypatch.setattr(_coming, "limit_of", lambda _crud, _who: SimpleNamespace(until=held))
        return coming_days(SimpleNamespace(), days, now=NOW, **more)

    return looked


def clocks(result):
    return [(f"{row.day:%a}", f"{row.first.astimezone():%H:%M}", row.name, row.title, row.state) for row in result.rows]


def test_all_heinzels_stand_in_one_list_by_time_with_jobs_and_own_times(look):
    found = look(
        (PIP, "Pip", [job(times=["12:00"], days=["sat", "mon"])], []),
        (HELGA, "Helga", [], [entry(once=datetime(2026, 12, 26, 10, tzinfo=UTC))]),
    )
    assert clocks(found) == [
        ("Sat", "11:00", "Helga", "Reminds you of the plan", "on"),
        ("Sat", "12:00", "Pip", "News from the choir", "on"),
        ("Mon", "12:00", "Pip", "News from the choir", "on"),
    ]
    assert [row.kind for row in found.rows] == ["own", "job", "job"]
    assert found.zone == "Europe/Berlin"


def test_seven_days_end_with_the_seventh_day(look):
    found = look((PIP, "Pip", [job(times=["23:59"])], []))
    assert [f"{row.day}" for row in found.rows] == [f"2026-12-{day}" for day in (26, 27, 28, 29, 30, 31)] + [
        "2027-01-01"
    ]
    assert [row.day for row in look((PIP, "Pip", [job(times=["23:59"])], []), days=1).rows] == [found.rows[0].day]


def test_what_comes_often_is_one_row_a_day_that_says_from_when_to_when(look):
    rows = look((PIP, "Pip", [job(every_minutes=5)], [])).rows
    assert len(rows) == 7
    today, tomorrow = rows[:2]
    assert (f"{today.first.astimezone():%H:%M}", f"{today.last.astimezone():%H:%M}") == ("10:05", "23:55")
    assert (tomorrow.times, f"{tomorrow.first.astimezone():%H:%M}") == (288, "00:00")


def test_a_paused_one_stands_where_it_would_come_until_its_pause_ends(look):
    monday = datetime(2026, 12, 28, tzinfo=UTC)
    forever = look((PIP, "Pip", [job(times=["12:00"], paused=True)], []))
    assert {row.state for row in forever.rows} == {"paused"}
    till = look(
        (PIP, "Pip", [job(times=["12:00"], paused=True, until=monday)], []),
        (HELGA, "Helga", [], [entry(times=["12:00"], pause=OwnPause(by="person", until=monday))]),
    )
    assert [row.state for row in till.rows][:6] == ["paused"] * 4 + ["on"] * 2


def test_what_reached_its_limit_or_has_no_ai_waits(look):
    tomorrow = datetime(2026, 12, 26, 23, tzinfo=UTC)
    held = look((PIP, "Pip", [job(times=["12:00"])], []), held=tomorrow)
    assert [row.state for row in held.rows][:2] == ["waits", "on"]
    stuck = look((PIP, "Pip", [job(times=["12:00"])], []), stuck=lambda who: who == PIP)
    assert {row.state for row in stuck.rows} == {"waits"}


def test_an_entry_comes_only_as_often_as_it_may_and_not_after_its_end(look):
    end = datetime(2026, 12, 27, 12, tzinfo=UTC)
    found = look(
        (PIP, "Pip", [], [entry(times=["09:00"], count=2), entry("waters", "own-2", every_minutes=60, until=end)])
    )
    assert [row.id for row in found.rows].count("own-1") == 2
    assert f"{[row for row in found.rows if row.id == 'own-2'][-1].last.astimezone():%a %H:%M}" == "Sun 13:00"


def test_what_waits_for_something_has_no_time_and_stands_beside_the_days_in_words(look):
    rain = {"every_minutes": 5, "it_is": "rain"}
    found = look(
        (PIP, "Pip", [], [entry("tells you to take in the washing", first="08:00", last="22:00", **rain)]),
        (HELGA, "Helga", [], [entry("asks about the walk", reading=True, pause=OwnPause(by="person"), **rain)]),
        hears_all=False,
    )
    assert found.rows == []
    helga, pip = found.watching
    assert (pip.title, pip.when, pip.paused) == (
        "Tells you to take in the washing",
        "when it rains, from 08:00 to 22:00",
        False,
    )
    assert helga.paused
    assert "walk" not in helga.title
    console = Console(width=200)
    with console.capture() as said:
        console.print(render_coming(found))
    assert "At no fixed time\n" in said.get()
    assert "  Pip: Tells you to take in the washing, when it rains, from 08:00 to 22:00\n" in said.get()


def test_what_waits_for_something_is_gone_after_its_end(look):
    end = datetime(2026, 12, 26, 9, tzinfo=UTC)
    assert look((PIP, "Pip", [], [entry(every_minutes=5, it_is="rain", until=end)])).watching == []


def test_words_from_a_read_are_left_out_for_whoever_may_not_hear_them(look):
    one = (PIP, "Pip", [], [entry("asks about the offer", reading=True, times=["12:00"])])
    assert look(one).rows[0].title == "Asks about the offer"
    assert "offer" not in look(one, hears_all=False).rows[0].title


def test_the_terminal_shows_the_days_and_what_is_paused(look):
    console = Console(width=200)
    found = look(
        (PIP, "Pip", [job(every_minutes=60, first="12:00", last="14:00", paused=True)], []), service=False, days=1
    )
    with console.capture() as said:
        console.print(render_coming(found))
        console.print(render_coming(look()))
    text = said.get()
    assert "Saturday, 26 December\n  12:00 to 14:00, 3 times  Pip: News from the choir (paused)" in text
    assert "Nothing starts: the service is off." in text
    assert "Your Heinzels do nothing by themselves in these days." in text
