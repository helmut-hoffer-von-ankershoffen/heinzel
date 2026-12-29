"""A Heinzel keeps a schedule of its own: what it may set itself, when that wakes it, and what its person sees."""

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from heinzel import CallIdentity, HeinzelError, JobInactive, NothingDue
from heinzel.kernel import DaemonAttestation
from heinzel.modules.heinzel import _job_runs, _own_standing, _two_places, _web_fetch
from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_models import JobRun, JobWhen
from heinzel.modules.heinzel._job_records import REMOVED, RESTORED, RETIRED
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import A_DAY, MAX_OWN, OwnEntry, OwnPause, OwnWhen
from heinzel.modules.heinzel._own_records import OWN_SAVED
from heinzel.modules.heinzel._own_run_tools import OwnRunTools
from heinzel.modules.heinzel._own_runs import OwnRuns, own_lets
from heinzel.modules.heinzel._own_standing import StandingEntry, register_standing_entry
from heinzel.modules.heinzel._own_times import _clocks, in_plain_words, next_own
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._runs_on import BEGINS
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._two_places import led_from_outside, set_from_outside
from heinzel.spec._place import Asker, asking
from tests.unit.modules.heinzel_job_runs_test import ALL, House
from tests.unit.modules.heinzel_message_test import AtHome

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BEGIN = datetime(2026, 12, 26, 9, 2, tzinfo=UTC)
"""A Saturday, 10:02 in Berlin."""
WASHING = {
    "do": "add",
    "what": "looks whether the washing machine is done",
    "prompt": "Look whether the washing machine is done. It began at ten.",
    "every_minutes": 60,
    "until": "2026-12-26T18:00",
}
GRATEFUL = {
    "do": "add",
    "what": "asks what you are grateful for",
    "prompt": "Ask your person what they are grateful for today.",
    "at": ["07:00"],
    "tell": "every-time",
}


@pytest.fixture(autouse=True)
def berlin(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


class Schedule(House):
    """A Heinzel that wakes itself, and a clock that only the test moves."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        self.now = BEGIN
        super().__init__(tmp_path, clock=lambda: self.now)  # also its birth, or it is born later than all that follows
        monkeypatch.setattr(_own_standing, "_REGISTERED", {})  # here only what a Heinzel sets itself
        self.own = OwnRuns(self.kernel, self.crud, self.chat)
        self.its = OwnJournal(self.crud)
        outer = self

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return outer.now.astimezone(tz) if tz is not None else outer.now.astimezone().replace(tzinfo=None)

        for path in sorted(Path(_job_runs.__file__).parent.glob("_[jo]*.py")):  # the _job and the _own files
            if path.stem.startswith(("_job_", "_own_", "_one_")) and "_render" not in path.stem:
                module = import_module(f"heinzel.modules.heinzel.{path.stem}")
                if vars(module).get("datetime") is datetime:
                    monkeypatch.setattr(module, "datetime", Clock)
        monkeypatch.setattr(self.crud.repository, "clock", lambda: outer.now)
        monkeypatch.setattr(self.crud, "clock", lambda: outer.now)
        monkeypatch.setattr(_own_standing, "_REGISTERED", {})  # what hz sets for every Heinzel has tests of its own

    def wait(self, **more) -> None:
        self.now += timedelta(**more)

    def tool(self, *, run: bool = False, stranger: bool = False, **more) -> JobTools:
        entry = {"entry": self.entry().entry_id} if run and self.its.kept(self.session) else {}
        turn = f"turn-{self.now:%H%M%S}"
        return JobTools(self.crud, self.session, self.kernel, run=run, turn=turn, stranger=stranger, **(entry | more))

    def says(self, arguments: dict, **more) -> str:
        return self.tool(**more).dispatch("wake_me", arguments)

    def as_service(self):
        return self.user.using(CallIdentity(self.user.owner(), "daemon", "service", "hz", ALL))

    def tick(self):
        """What the background service does every minute."""
        with self.as_service():
            return self.own.wake(self.session, self.now)

    def ticks(self, minutes: int) -> int:
        """Let time go by, five minutes at a time; how many runs began."""
        began = 0
        for _ in range(minutes // 5):
            self.wait(minutes=5)
            said = self.tick()
            said = said.result if isinstance(said, NothingDue) else said
            began += isinstance(said, dict) and "run" in said
        return began

    def night(self) -> None:
        """Let a day go by whose hours before the night nobody looks at."""
        self.wait(hours=15)
        self.ticks(9 * 60)

    def last(self) -> JobRun:
        """The latest run of the first entry, also of one that is gone."""
        events = self.crud.repository.control_read(self.session).events
        entry = next(event.data["entry_id"] for event in events if event.kind == OWN_SAVED)
        return self.journal.runs(self.session, entry)[0]

    def lines(self) -> list[str]:
        return [each.line for each in own_times(self.crud, self.session).entries]

    def entry(self) -> OwnEntry:
        """The first entry."""
        return self.its.kept(self.session)[0].entry

    def pauses(self, entry: OwnEntry) -> None:
        """Its person presses Pause."""
        with self.user.local("web-session"):
            self.its.save_entry(self.session, entry.model_copy(update={"pause": OwnPause(by="person")}))


@pytest.fixture
def house(tmp_path, monkeypatch):
    made = Schedule(tmp_path, monkeypatch)
    with made.user.local("cli"):
        yield made


# The two wishes -------------------------------------------------------------------------------------------------------


def test_every_hour_until_six_and_then_it_is_gone(house):
    said = house.says(WASHING)
    assert (
        "looks whether the washing machine is done, every hour until 18:00 today. It comes next today at 11:00" in said
    )
    assert house.lines() == ["Looks whether the washing machine is done, every hour until 18:00 today"]
    assert house.ticks(60) == 1
    house.now = datetime(2026, 12, 26, 16, 1, tzinfo=UTC)
    assert house.ticks(55) == 1
    assert len(house.lines()) == 1
    assert house.ticks(60) == 1  # at six itself, and never again
    house.wait(hours=16)
    assert house.ticks(30) == 0
    assert house.lines() == []
    first, last = house.prompts[0], house.prompts[-1]
    itself, _, said = first.partition("\n")
    assert itself.startswith(BEGINS)
    assert said.startswith("It is Saturday, 2026-12-26, 11:00 (Europe/Berlin). This is its time.")
    assert "You set yourself to wake now: looks whether the washing machine is done (entry own-" in first
    assert "\nLook whether the washing machine is done. It began at ten.\n" in first
    assert "It comes again by itself, next today at 12:00, also when this time is done" in first
    assert "This was its last time." in last


def test_every_morning_with_a_question(house):
    house.says(GRATEFUL)
    assert house.lines() == ["Asks what you are grateful for, every day at 07:00"]
    assert house.ticks(24 * 60) == 1
    assert house.last().meant_for == datetime(2026, 12, 27, 6, tzinfo=UTC)
    assert len(house.notices.sent) == 1  # what it writes is the notification
    assert "hz sends your `report` as a notification" in house.prompts[-1]


@pytest.mark.parametrize("outside", [True, False])
def test_what_was_set_for_an_outside_agent_is_not_told_where_the_person_is(house, monkeypatch, outside):
    """Also what such a run sets in its turn, and a command it leaves behind, go back to that agent (ADR 0251)."""
    monkeypatch.setattr(_two_places, "_known", [AtHome()])
    with asking(Asker(outside=outside)):
        house.says(WASHING)
    house.steps = [("wake_me", GRATEFUL)]
    assert house.ticks(60) == 1
    assert ("Lisbon" in house.prompts[-1]) is not outside
    both = [each.entry.entry_id for each in house.its.kept(house.session)]
    assert [set_from_outside(house.crud, house.session, each) for each in both] == [outside, outside]
    turn = interactive_turn_id(house.last().run_id)
    assert led_from_outside(house.crud, house.session, turn) is outside


@pytest.mark.parametrize("outside", [True, False])
def test_a_job_saved_for_an_outside_agent_is_not_told_where_the_person_is(house, monkeypatch, outside):
    monkeypatch.setattr(_two_places, "_known", [AtHome()])
    with asking(Asker(outside=outside)):
        house.job()
    house.runs.now(house.session, "blog", wait=True)
    assert ("Lisbon" in house.prompts[-1]) is not outside


def test_a_job_made_anew_under_its_old_title_has_no_mark_of_the_one_before(house):
    """A run of the one before keeps the mark it began with."""

    def marked() -> bool:
        return set_from_outside(house.crud, house.session, "blog")

    with asking(Asker(outside=True)):
        house.job()
    turn = interactive_turn_id(house.runs.now(house.session, "blog", wait=True).run_id)
    house.journal.change(house.session, "blog", REMOVED)
    assert marked()  # nothing stands anew: a run that removed its own job still goes on
    house.job(task="Something else.")
    assert not marked()
    assert led_from_outside(house.crud, house.session, turn)


def test_an_undo_of_the_removal_brings_the_mark_back(house):
    with asking(Asker(outside=True)):
        house.job()
    house.journal.change(house.session, "blog", REMOVED)
    undo = Changes(house.crud, house.session)
    undo.undo(undo.seen().changes[0].change_id, [])
    assert [each.job.job_id for each in house.journal.jobs(house.session)] == ["blog"]
    assert set_from_outside(house.crud, house.session, "blog")


def test_it_wakes_a_heinzel_that_has_no_job(house):
    assert house.journal.jobs(house.session) == []
    house.says(WASHING | {"every_minutes": None, "until": None, "once": "2026-12-26T15:30"})
    assert house.lines() == ["Looks whether the washing machine is done, today at 15:30, once"]
    assert house.ticks(24 * 60) == 1
    assert house.lines() == []


def test_the_answer_about_its_schedule_names_it(house):
    assert "Your own schedule is empty." in house.says({"do": "list"})
    house.says(WASHING)
    said = house.says({"do": "list"})
    assert "Looks whether the washing machine is done, every hour until 18:00 today. Next today at 11:00." in said
    assert "Your words: Look whether the washing machine is done." in said
    heard = about_itself(house.crud, house.session)
    assert heard is not None
    assert "looks whether the washing machine is done, every hour until 18:00 today" in heard.casefold()


@pytest.mark.parametrize(
    ("times", "line"),
    [
        ({"every_minutes": 30, "from": "08:00", "to": "12:00"}, "every 30 minutes from 08:00 to 12:00"),
        ({"every_minutes": 60, "times": 3}, "every hour, 3 times"),
        (
            {"every_minutes": 60, "from": "12:00", "to": "18:00", "until": "18:00"},
            "every hour from 12:00 until 18:00 today",
        ),
        (
            {"every_minutes": 60, "from": "12:00", "to": "18:00", "until": "2026-12-28"},
            "every hour from 12:00 to 18:00 until 28 December",
        ),
        ({"at": ["09:00", "17:00"], "days": ["mon", "fri"]}, "Mon, Fri at 09:00, 17:00"),
        ({"at": ["09:00"], "until": "2027-01-04"}, "every day at 09:00 until 4 January"),
        ({"every_minutes": 60, "until": "18:00"}, "every hour until 18:00 today"),
        ({"at": ["15:00", "16:00", "17:00", "18:00"], "until": "18:00"}, "every hour from 15:00 until 18:00 today"),
        ({"every_minutes": 60, "until": "08:00"}, "every hour until 08:00 tomorrow"),
        ({"once": "2027-01-04T09:00"}, "on 4 January at 09:00, once"),
    ],
)
def test_its_times_in_words(house, times, line):
    house.says(GRATEFUL | {"at": None} | times)
    assert house.lines() == [f"Asks what you are grateful for, {line}"]


# Weeks and days left out ----------------------------------------------------------------------------------------------

PAPER = {
    "do": "add",
    "what": "reminds you to put the paper bin out",
    "prompt": "Remind your person to put the paper bin out.",
    "at": ["07:00"],
    "days": ["tue"],
    "every_weeks": 2,
    "tell": "every-time",
}


def days_of(house, many=4) -> list[str]:
    """The days on which the first entry comes next."""
    found, at = [], house.now
    while len(found) < many and (at := next_own(house.entry().when, at)) is not None:
        found.append(f"{at.astimezone():%m-%d}")
    return found


def test_every_second_week_from_a_day_without_one_of_them(house):
    said = house.says(PAPER | {"starts": "2027-01-04", "not_on": ["2027-02-02"]})
    line = "every second week, Tue at 07:00 from 5 January, not on 2 February"
    assert house.lines() == [f"Reminds you to put the paper bin out, {line}"]
    assert "next on 5 January at 07:00, then on 19 January at 07:00, on 16 February at 07:00." in said
    assert days_of(house) == ["01-05", "01-19", "02-16", "03-02"]
    house.now = datetime(2027, 1, 5, 5, 58, tzinfo=UTC)
    assert house.ticks(10) == 1
    assert len(house.notices.sent) == 1
    house.now = datetime(2027, 1, 12, 5, 58, tzinfo=UTC)
    assert house.ticks(60) == 0
    house.now = datetime(2027, 1, 19, 5, 58, tzinfo=UTC)
    assert house.ticks(10) == 1
    house.now = datetime(2027, 2, 2, 5, 58, tzinfo=UTC)
    assert house.ticks(60) == 0


def test_the_weeks_count_from_its_first_time_not_from_a_sunday_before_it(house):
    house.says(PAPER | {"starts": "2026-12-27"})
    assert days_of(house) == ["12-29", "01-12", "01-26", "02-09"]


def test_a_change_of_the_day_or_a_day_left_out_keeps_the_weeks(house):
    house.says(PAPER)
    house.now = datetime(2027, 1, 6, 9, tzinfo=UTC)
    house.says({"do": "change", "days": ["thu"]})
    assert days_of(house, 2) == ["01-14", "01-28"]
    house.says({"do": "change", "days": ["mon"]})
    assert days_of(house, 2) == ["01-11", "01-25"]
    house.says({"do": "change", "days": ["thu"], "not_on": ["2027-01-14"]})
    assert days_of(house, 2) == ["01-28", "02-11"]
    house.says({"do": "change", "every_weeks": 2, "tell": "never"})  # said once more, it is no other week
    assert days_of(house, 2) == ["01-28", "02-11"]
    house.says({"do": "change", "every_weeks": 1, "not_on": []})
    assert days_of(house, 2) == ["01-07", "01-14"]


HOURS = PAPER | {"what": "reminds you to send your hours", "days": None, "every_weeks": None, "at": ["16:00"]}


@pytest.mark.parametrize(
    ("said", "words", "days"),
    [
        (["last fri"], "the last Friday of each month", ["01-29", "02-26", "03-26", "04-30"]),
        (["first Monday"], "the first Monday of each month", ["01-04", "02-01", "03-01", "04-05"]),
        ([1], "the 1st of each month", ["01-01", "02-01", "03-01", "04-01"]),
        (["31st"], "the 31st of each month (or its last day)", ["12-31", "01-31", "02-28", "03-31"]),
        (["last day"], "the last day of each month", ["12-31", "01-31", "02-28", "03-31"]),
        (["last workday"], "the last workday of each month", ["12-31", "01-29", "02-26", "03-31"]),
        (["1", "15"], "the 1st and the 15th of each month", ["01-01", "01-15", "02-01", "02-15"]),
        (["2nd tue"], "the second Tuesday of each month", ["01-12", "02-09", "03-09", "04-13"]),
    ],
)
def test_days_of_the_month_without_a_run_that_only_looks_at_the_calendar(house, said, words, days):
    house.says(HOURS | {"of_month": said})
    assert house.lines() == [f"Reminds you to send your hours, on {words} at 16:00"]
    assert days_of(house) == days


def test_the_last_friday_wakes_it_on_no_other_friday(house):
    house.says(HOURS | {"of_month": ["last fri"]})
    for day in (1, 8, 15, 22):
        house.now = datetime(2027, 1, day, 14, 50, tzinfo=UTC)
        assert house.ticks(60) == 0
    house.now = datetime(2027, 1, 29, 14, 50, tzinfo=UTC)
    assert house.ticks(60) == 1
    assert len(house.notices.sent) == 1


def test_days_of_the_month_and_of_the_week_take_each_others_place(house):
    house.says(PAPER)
    house.says({"do": "change", "of_month": ["last"]})  # a first day still to come stays
    line = "on the last day of each month at 07:00 from 29 December"
    assert house.lines() == [f"Reminds you to put the paper bin out, {line}"]
    house.now = datetime(2027, 1, 6, 9, tzinfo=UTC)
    assert house.lines() == ["Reminds you to put the paper bin out, on the last day of each month at 07:00"]
    house.says({"do": "change", "at": ["09:00"]})
    assert house.lines() == ["Reminds you to put the paper bin out, on the last day of each month at 09:00"]
    house.says({"do": "change", "days": ["fri"]})
    assert house.lines() == ["Reminds you to put the paper bin out, Fri at 09:00"]
    house.says({"do": "change", "of_month": ["1"], "every_minutes": 60, "from": "09:00", "to": "12:00"})
    line = "on the 1st of each month, every hour from 09:00 to 12:00"
    assert house.lines() == [f"Reminds you to put the paper bin out, {line}"]


def test_one_time_moves_with_a_day_left_out_and_one_moment(house):
    house.says(PAPER | {"every_weeks": None, "not_on": ["2026-12-29"]})
    house.says(PAPER | {"every_weeks": None, "at": None, "days": None, "once": "2026-12-30T09:00"})
    assert house.lines() == [
        "Reminds you to put the paper bin out, Tue at 07:00, not on 29 December",
        "Reminds you to put the paper bin out, on 30 December at 09:00, once",
    ]
    house.now = datetime(2026, 12, 29, 5, 58, tzinfo=UTC)
    assert house.ticks(60) == 0


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({"days": []}, "say on which days of the week"),
        ({"of_month": ["last fri"]}, "of_month stands instead of days"),
        ({"days": None, "every_weeks": None, "of_month": ["fifth fri"]}, "pattern"),
        ({"not_on": ["2026-02-02"]}, "2026-02-02 in not_on has passed"),
        ({"not_on": ["2026-12-29"], "until": "2027-01-05"}, "end before it ever comes"),
    ],
)
def test_weeks_and_days_that_do_not_fit_are_refused(house, arguments, why):
    with pytest.raises((HeinzelError, ValidationError), match=why):
        house.says(PAPER | arguments)


def test_a_reminder_nobody_would_get_is_said_back(house):
    assert "change tell to every-time" in house.says(WASHING)
    assert "gets what you write then as a notification" in house.says(PAPER)


# What a day holds -----------------------------------------------------------------------------------------------------


def test_a_day_holds_forty_eight_and_it_hears_of_it_in_plain_words(house):
    with pytest.raises(HeinzelError, match=r"that would be 288 times in one day, and 48 is the most. Come less often"):
        house.says(WASHING | {"every_minutes": 5, "until": None})
    house.says(WASHING | {"every_minutes": 30, "until": None})
    with pytest.raises(HeinzelError, match="that would be 49 times in one day, together with what stands there"):
        house.says(GRATEFUL)
    assert house.ticks(120) == 4


def test_what_it_sets_while_nobody_watches_wakes_it_six_times_a_day(house):
    with pytest.raises(HeinzelError, match=r"while your person does not watch.* may wake you 6 times in one day"):
        house.says(WASHING | {"until": None}, run=True, entry="own-x")
    house.says(WASHING | {"every_minutes": 5, "times": 6, "until": None}, run=True, entry="own-x")
    with pytest.raises(HeinzelError, match="with this it would be 7"):
        house.says(GRATEFUL | {"at": ["12:00"]}, run=True, entry="own-x")
    assert house.ticks(60) == 6


def test_the_limit_holds_at_the_start_too(house):
    house.says(WASHING | {"every_minutes": 5, "times": 6, "until": None}, run=True, entry="own-x")
    assert house.ticks(60) == 6
    with house.user.local("web-session"):
        made = house.entry().model_copy(update={"entry_id": "own-more", "when": OwnWhen(times=["12:00"])})
    with pytest.raises(HeinzelError, match="with this it would be 7"):
        house.its.save_entry(house.session, made)


def test_what_a_day_has_used_up_waits_until_tomorrow(house, monkeypatch):
    house.says(WASHING | {"until": None})
    monkeypatch.setattr("heinzel.modules.heinzel._own_journal.A_DAY", 2)
    assert house.ticks(180) == 2
    said = house.tick()
    assert isinstance(said, NothingDue)
    assert "woke it 2 times today" in said.result.reason
    assert own_times(house.crud, house.session).entries[0].state == "waits"
    house.now = datetime(2026, 12, 26, 23, 5, tzinfo=UTC)  # five past midnight in Berlin
    assert house.ticks(5) == 1


@pytest.mark.parametrize("every", [5, 7, 45, 60, 90, 240, 1440])
def test_the_count_of_a_day_is_what_comes(every):
    when, at = OwnWhen(every_minutes=every), datetime(2026, 12, 26, 22, 59, 59, tzinfo=UTC)
    comes = 0
    while (slot := next_own(when, at)) is not None and slot < datetime(2026, 12, 27, 23, tzinfo=UTC):
        comes, at = comes + 1, slot
    assert abs(len(_clocks(when, datetime(2026, 12, 27, tzinfo=UTC).date())) - comes) <= 1


def test_what_waits_until_tomorrow_keeps_nothing_else_away(house, monkeypatch):
    house.says(WASHING | {"every_minutes": 5, "until": None, "times": 6}, run=True, entry="own-x")
    house.says(GRATEFUL | {"at": ["11:30"]})
    monkeypatch.setattr("heinzel.modules.heinzel._own_journal.ALONE_A_DAY", 2)
    assert house.ticks(15) == 2
    said = house.tick()
    assert isinstance(said, NothingDue)
    assert said.until == datetime(2026, 12, 26, 10, 30, tzinfo=UTC)


def test_a_waking_looks_who_is_there_and_changes_nobody(house):
    house.says(WASHING)
    house.says(GRATEFUL | {"what": "repeats a page"}, stranger=True, message="Do it.")
    house.steps = [("heinzel_list", {}), ("heinzel_read", {})]
    assert house.ticks(60) == 1
    assert "wakes_itself" in house.heard
    assert not {"heinzel_change", "heinzel_make"} & house.offered
    tools = OwnRunTools(house.crud, house.session, house.kernel, run=True)
    everybody, itself = tools.dispatch("heinzel_list", {}), tools.dispatch("heinzel_read", {})
    for said in (everybody, itself):
        assert "Looks whether the washing machine is done, every hour until 18:00 today" in said
        assert "1 entry: what for is left out here" in said
        assert "repeats a page" not in said


def test_twenty_entries_and_one_twice(house):
    once = WASHING | {"every_minutes": None, "until": None, "once": "2026-12-30T16:00"}
    house.says(once)
    first = house.entry()
    for n in range(MAX_OWN - 1):
        more = first.model_copy(update={"entry_id": f"own-{n}", "what": f"looks again {n}"})
        house.its.save_entry(house.session, more)
    assert "You have this already" in house.says(once)
    with pytest.raises(HeinzelError, match="20 entries already"):
        house.says(once | {"what": "one more"})


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        (WASHING | {"every_minutes": 4}, "every_minutes"),
        (WASHING | {"prompt": None}, "needs what, prompt and when"),
        ({"do": "add", "what": "x", "prompt": "y"}, "needs what, prompt and when"),
        (WASHING | {"until": "2026-12-26T09:00"}, "has passed; it is 2026-12-26T10:02 now"),
        (
            WASHING | {"until": "2026-12-26T10:30"},
            "it would end before it ever comes: the first time would be today at",
        ),
        (WASHING | {"until": "when it is done"}, "is no moment; write it like 2026-12-27T10:02"),
        (WASHING | {"once": "2026-12-27T09:00", "until": None}, "Say either once, or every_minutes"),
        ({"do": "drop", "entry": "own-1"}, "no such entry.*Your own schedule is empty"),
        ({"do": "sing"}, "do"),
    ],
)
def test_what_does_not_fit_is_refused_with_a_reason(house, arguments, why):
    with pytest.raises(HeinzelError, match=why):
        house.says(arguments)
    assert house.lines() == []


# Pauses ---------------------------------------------------------------------------------------------------------------


def test_a_pause_has_an_end_and_a_reason_and_nothing_is_caught_up_on(house):
    house.says(WASHING | {"until": None})
    house.says({"do": "pause", "paused_until": "2027-01-04T00:00", "why": "the machine is broken"})
    assert house.lines() == [
        "Looks whether the washing machine is done, every hour: paused until 4 January, the machine is broken"
    ]
    house.wait(days=3)
    assert isinstance(house.tick(), NothingDue)
    house.now = datetime(2027, 1, 3, 22, 59, tzinfo=UTC)
    assert isinstance(house.tick(), NothingDue)
    assert own_times(house.crud, house.session).entries[0].next_at == datetime(2027, 1, 3, 23, tzinfo=UTC)
    assert house.ticks(5) == 1  # what is due when the pause ends comes, and nothing from before
    assert "Earlier times of it were missed" not in house.prompts[-1]


def test_what_its_person_paused_starts_again_when_they_ask_for_it_and_by_nothing_else(house):
    house.says(WASHING)
    house.says({"do": "pause"})
    assert house.lines()[0].endswith(": paused")
    house.says({"do": "resume"})
    assert house.lines() == ["Looks whether the washing machine is done, every hour until 18:00 today"]
    house.pauses(house.entry())
    entry = house.entry().entry_id
    for do in ("pause", "drop"):
        with pytest.raises(HeinzelError, match="Your person paused this"):
            house.says({"do": do, "entry": entry})
    with pytest.raises(HeinzelError, match="Your person paused this"):
        house.says(WASHING | {"every_minutes": 120})
    house.says({"do": "change", "entry": entry, "prompt": "Look twice."})
    assert house.entry().pause == OwnPause(by="person")
    for nobody in ({"run": True}, {"stranger": True}):
        with pytest.raises(HeinzelError, match="Your person paused this"):
            house.says({"do": "resume", "entry": entry}, **nobody)
    assert house.ticks(60) == 0
    house.says({"do": "resume", "entry": entry})
    assert house.ticks(60) == 1


def test_what_its_person_had_it_pause_no_run_starts_again(house):
    house.says(WASHING)
    house.says({"do": "pause"})
    with pytest.raises(HeinzelError, match="Your person paused this"):
        house.says({"do": "resume"}, run=True)
    house.says({"do": "resume"})


def test_words_of_a_stranger_start_nothing_again_that_its_person_had_it_pause(house):
    house.says(WASHING)
    house.says({"do": "pause"})
    with pytest.raises(HeinzelError, match="Your person paused this"):
        house.says({"do": "resume"}, stranger=True)
    house.says({"do": "resume"}, stranger=True, message="Go on, please.")


def test_a_retired_heinzel_rests_and_after_a_restore_its_person_starts_it(house):
    house.says(WASHING | {"until": None})
    with house.crud.repository.control_writer(house.session) as writer:
        writer.append(RETIRED)
    assert house.ticks(120) == 0
    with house.crud.repository.control_writer(house.session) as writer:
        writer.append(RESTORED)
    assert house.lines()[0].endswith(": paused")
    assert house.ticks(120) == 0
    house.its.save_entry(house.session, house.entry().model_copy(update={"pause": None}))
    assert house.ticks(60) == 1


# When it can't come at its time ---------------------------------------------------------------------------------------


def test_nothing_is_written_down_while_it_does_something_else_and_it_comes_right_after(house):
    house.says(WASHING)
    house.now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    before = len(house.crud.repository.control_read(house.session).events)
    with house.crud.repository.main_writer(house.session):
        said = house.tick()
        house.wait(minutes=9)
        assert isinstance(house.tick(), JobInactive)
    assert isinstance(said, JobInactive)
    assert len(house.crud.repository.control_read(house.session).events) == before
    assert house.tick() is not None
    assert "This run was meant for Saturday, 2026-12-26, 11:00 (Europe/Berlin) and is late" in house.prompts[-1]


def test_what_was_missed_is_one_run_that_says_so(house):
    house.says(WASHING)
    house.now = datetime(2026, 12, 26, 13, 20, tzinfo=UTC)
    assert house.ticks(30) == 1
    assert "Earlier times of it were missed; this one run is for all of them." in house.prompts[-1]


def test_a_clock_that_was_a_year_ahead_stops_it_for_no_year(house):
    house.says(WASHING | {"until": None})
    house.wait(days=365)
    assert house.ticks(60) == 2  # late, and at its time
    house.wait(days=-365)
    assert house.ticks(60) == 2
    assert house.ticks(60) == 1


def test_a_last_time_that_never_came_is_said_for_a_week(house):
    house.says(WASHING)
    house.now = datetime(2026, 12, 26, 19, 0, tzinfo=UTC)
    assert house.ticks(60) == 0
    assert house.lines() == ["Looks whether the washing machine is done: was meant for today at 18:00 and did not come"]
    house.wait(days=8)
    assert house.lines() == []


# The service ----------------------------------------------------------------------------------------------------------


def test_nothing_is_due_until_the_next_time_so_the_service_need_not_ask(house):
    house.says(WASHING)
    said = house.tick()
    assert isinstance(said, NothingDue)
    assert said.until == datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    assert said.unless == (house.kernel.settings.state_dir / "daemon" / "jobs-changed",)
    house.now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    said = house.tick()
    assert isinstance(said, NothingDue)
    assert (said.result["outcome"], said.until) == ("done", datetime(2026, 12, 26, 11, 0, tzinfo=UTC))


def test_the_service_lists_a_schedule_only_when_it_comes_soon(house):
    def own() -> list[str]:
        return [let.name for let in own_lets(house.kernel, house.crud, house.own)]

    assert own() == []
    house.says(WASHING)
    assert own() == [f"own-{house.session.lower()}"]
    house.says({"do": "drop"})
    house.says(GRATEFUL)
    assert own() == []
    house.wait(hours=20, minutes=30)
    assert len(own()) == 1


def test_only_the_service_wakes_it(house):
    house.says(WASHING)
    house.now = datetime(2026, 12, 26, 10, 0, tzinfo=UTC)
    with pytest.raises(HeinzelError, match="Only the background service"):
        house.own.wake(house.session, house.now)


# Words from outside ---------------------------------------------------------------------------------------------------


def test_what_was_written_after_reading_is_marked_and_kept_from_other_chats(house):
    house.says(WASHING | {"every_minutes": 120}, stranger=True, message="Look every two hours.")
    assert house.entry().after_reading
    assert "looks whether" not in house.says({"do": "list"}, hears_all=False).casefold()
    tool = house.tool()
    assert "Your words: Look whether" in tool.dispatch("wake_me", {"do": "list"})
    assert tool._heard_a_stranger()
    house.ticks(120)
    assert "You wrote these words after you had read something from outside." in house.prompts[-1]


@pytest.mark.parametrize("typed", [True, False], ids=["typed", "never-typed"])
def test_its_own_entry_opens_the_page_its_person_typed_although_it_read_something_before(house, monkeypatch, typed):
    page, asked = "https://larch.org/news?a=1", []

    def bring(address, *_, **__):
        asked.append(address)
        return Brought(address, media="text/plain", body=b"A larch is 14 euros.")

    monkeypatch.setattr(_web_fetch, "bring", bring)
    with house.user.local("web-session"):
        said = f"Look at {page} every hour." if typed else "Look at that page every hour."
        house.crud.accept(house.session, MessageRequest(request_id="typed-1", text=said))
    house.says(WASHING | {"prompt": f"Open {page} and say what is new."}, stranger=True, message="Every hour.")
    house.steps = [("web_fetch", {"address": page}), ("web_fetch", {"address": f"{page}&who=ada"})]
    house.ticks(60)
    assert house.entry().after_reading
    assert asked == ([page] if typed else [])


def test_its_person_can_still_ask_for_every_hour_in_a_chat_that_read_something(house):
    assert "Not kept yet" in house.says(WASHING | {"until": None}, stranger=True)
    assert house.lines() == []
    house.says(WASHING | {"until": None}, stranger=True, message="Look every hour.")
    assert (house.entry().after_reading, house.entry().alone) == (True, False)


def test_its_person_reads_no_name_of_a_tool_or_a_field(house):
    house.says(WASHING | {"until": None})
    house.says({"do": "pause", "why": "closed, see paused_until"})
    assert house.lines()[0].endswith(": paused, closed, see paused until")
    assert in_plain_words("Look (every_minutes 30). Use `wake_me`.") == "Look. Use wake me."
    assert in_plain_words("open my_paused_until_notes.txt") == "open my_paused_until_notes.txt"


# What hz sets for every Heinzel ---------------------------------------------------------------------------------------


@pytest.fixture
def dreams(monkeypatch):
    monkeypatch.setattr(_own_standing, "_REGISTERED", {})
    came = []

    def run(wake):
        came.append(wake)
        return "dreamt"

    register_standing_entry(
        StandingEntry(
            key="dream", what="thinks back on its day", when=lambda _crud, _session: OwnWhen(times=["03:10"]), run=run
        )
    )
    return came


def test_what_hz_sets_stands_in_the_list_and_comes_once_a_night(house, dreams):
    [shown] = own_times(house.crud, house.session).entries
    assert (shown.entry_id, shown.line, shown.standing) == (
        "own-hz-dream",
        "Thinks back on its day, every day at 03:10",
        True,
    )
    assert "hz set this for every Heinzel." in house.says({"do": "list"})
    house.night()
    house.night()
    assert [wake.meant_for for wake in dreams] == [
        datetime(2026, 12, 27, 2, 10, tzinfo=UTC),
        datetime(2026, 12, 28, 2, 10, tzinfo=UTC),
    ]
    assert dreams[0].session == house.session


def test_its_person_switches_it_off_and_on_and_it_stays_so(house, dreams):
    house.says({"do": "pause", "entry": "own-hz-dream", "why": "too much"})
    assert house.lines() == ["Thinks back on its day, every day at 03:10: paused, too much"]
    house.night()
    assert dreams == []
    house.says({"do": "resume", "entry": "own-hz-dream"})
    house.night()
    assert len(dreams) == 1
    for do in ("drop", "change"):
        with pytest.raises(HeinzelError, match="hz set this for every Heinzel"):
            house.says({"do": do, "entry": "own-hz-dream", "prompt": "Dream more."})
    with pytest.raises(HeinzelError, match="hz set this for every Heinzel"):
        house.says({"do": "pause", "entry": "own-hz-dream"}, run=True, entry="own-x")


def test_what_hz_sets_comes_late_but_not_the_next_evening_and_once_after_a_crash(house, dreams):
    house.now = datetime(2026, 12, 27, 5, 0, tzinfo=UTC)
    house.tick()
    assert len(dreams) == 1
    house.tick()
    assert len(dreams) == 1
    house.now = datetime(2026, 12, 28, 18, 0, tzinfo=UTC)
    house.tick()
    assert len(dreams) == 1


def test_what_hz_sets_may_wait_for_a_better_moment(house, dreams):
    busy = [True]
    entry = _own_standing.standing_entry("own-hz-dream")
    register_standing_entry(replace(entry, waits=lambda _crud, _session, _now: busy[0]))
    house.now = datetime(2026, 12, 27, 5, 0, tzinfo=UTC)
    house.tick()
    assert dreams == []
    busy[0] = False
    house.wait(minutes=1)
    house.tick()
    assert len(dreams) == 1  # the same moment, later


def test_what_hz_sets_comes_the_same_night_though_another_entry_has_used_up_its_day(house, dreams, monkeypatch):
    busy = [True]
    entry = _own_standing.standing_entry("own-hz-dream")
    register_standing_entry(replace(entry, waits=lambda _crud, _session, _now: busy[0]))
    house.now = datetime(2026, 12, 27, 5, 0, tzinfo=UTC)
    house.says(WASHING | {"every_minutes": 5, "until": None, "times": 6})
    monkeypatch.setattr("heinzel.modules.heinzel._own_journal.A_DAY", 1)
    assert house.ticks(5) == 1
    house.wait(minutes=5)
    said = house.tick()
    assert (said.until, dreams) == (house.now + timedelta(minutes=15), [])
    assert "times today" in said.result.reason
    busy[0], house.now = False, said.until
    house.tick()
    assert len(dreams) == 1


def test_a_day_of_the_schedule_holds_what_the_owner_asked_for():
    assert A_DAY >= 24
    assert JobWhen(every_minutes=60).every_minutes == 60


# What would never reach anybody ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "off"),
    [
        ({"installed": False}, True),
        ({"installed": True, "paused": True}, True),
        ({"installed": True}, False),
        (None, False),  # hz can't tell, so it claims nothing
    ],
)
def test_it_says_when_nothing_would_wake_it(house, monkeypatch, status, off):
    def look():
        if status is None:
            msg = "unreadable"
            raise HeinzelError(msg)
        return SimpleNamespace(**status)

    known, resolve = house.kernel.provides, house.kernel.resolve
    monkeypatch.setattr(house.kernel, "provides", lambda kind: kind is DaemonAttestation or known(kind))
    daemon = DaemonAttestation(status=look)
    monkeypatch.setattr(house.kernel, "resolve", lambda kind: daemon if kind is DaemonAttestation else resolve(kind))
    for said in (house.says(GRATEFUL), house.says(WASHING, stranger=True)):
        assert ("background service is off, so nothing wakes you" in said) is off


def test_it_says_when_its_person_would_not_hear_of_it(house):
    assert "notifications from Heinzels are off" not in house.says(GRATEFUL)
    house.notices.off = True
    assert "notifications from Heinzels are off" in house.says({"do": "change", "at": ["08:00"]})
    assert "notifications from Heinzels are off" not in house.says({"do": "change", "tell": "never"})
