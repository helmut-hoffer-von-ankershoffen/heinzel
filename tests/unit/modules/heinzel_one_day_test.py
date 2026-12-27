"""One day is different and all the rest stays: what comes, what doesn't, and what the person reads (ADR 0206).

The case it began with: tablets every day at six, and “tomorrow I'm at the theatre, remind me at eight, only tomorrow”.
The Heinzel paused itself until the day after, and that evening's tablets were gone without a word.
"""

from datetime import UTC, date, datetime, timedelta
from time import monotonic

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _own_tools, _said_changes
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_fields import as_read
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_records import SAVED
from heinzel.modules.heinzel._job_runs import job_lets
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._next_run import next_run
from heinzel.modules.heinzel._one_day import SaidDay
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_times import next_own
from tests.unit.modules.heinzel_change_test import helga
from tests.unit.modules.heinzel_crew_test import crew
from tests.unit.modules.heinzel_own_schedule_test import GRATEFUL, Schedule, berlin

__all__ = ["berlin", "crew", "helga"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

MONDAY = datetime(2026, 12, 28, 8, tzinfo=UTC)
"""Nine in the morning in Berlin."""
SIX = JobWhen(times=["18:00"])
MANY = 50


class Days(Schedule):
    """A job at its times, begun by the lets that the background service would read."""

    def says_of_the_job(self, **said) -> str:
        return self.tool().dispatch("job_change", said)

    def comes(self, days: int) -> list[str]:
        """When the job ran in the next days; the service reads the lets again every quarter hour."""
        end, before = self.now + timedelta(days=days), len(self.journal.runs(self.session, "blog", MANY))
        while True:
            lets = job_lets(self.kernel, self.crud, self.runs)
            found = [(slot, let) for let in lets if (slot := next_run(let.schedule, self.now)) and slot <= end]
            if not found:
                break
            slot = min(slot for slot, _ in found)
            self.now = slot + timedelta(seconds=2)
            for at, let in found:
                if at == slot:
                    with self.as_service():
                        let.run_for_slot(at)
        self.now = end
        runs = self.journal.runs(self.session, "blog", MANY)
        new = runs[: len(runs) - before]
        return [f"{run.meant_for.astimezone():%a %H:%M}" for run in reversed(new)]


@pytest.fixture
def pip(tmp_path, monkeypatch):
    made = Days(tmp_path, monkeypatch)
    made.now = MONDAY
    clock = vars(_said_changes)["datetime"]
    assert clock is datetime
    outer = made

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return outer.now.astimezone(tz)

    monkeypatch.setattr(_said_changes, "datetime", Clock)
    with made.user.local("cli"):
        made.job(title="Tablets", task="Remind them of their tablets.", when=SIX, tell="every-time")
        made.wait(minutes=1)
        yield made


@pytest.mark.parametrize(
    ("day", "comes"),
    [
        ({"day": "tomorrow", "at": ["20:00"]}, ["Mon 18:00", "Tue 20:00", "Wed 18:00"]),
        ({"day": "tomorrow", "at": []}, ["Mon 18:00", "Wed 18:00"]),
        ({"day": "today", "at": ["19:00"]}, ["Mon 19:00", "Tue 18:00", "Wed 18:00"]),
        ({"day": "tomorrow", "at": ["18:00", "20:00"]}, ["Mon 18:00", "Tue 18:00", "Tue 20:00", "Wed 18:00"]),
        ({"day": "wednesday", "at": ["08:00"]}, ["Mon 18:00", "Tue 18:00", "Wed 08:00"]),
    ],
)
def test_one_day_is_different_and_every_other_time_comes(pip, day, comes):
    said = pip.says_of_the_job(one_day=[day])
    assert "but" in said
    assert pip.comes(3) == comes
    assert pip.comes(1) == ["Thu 18:00"]


def test_its_line_says_the_day_and_what_comes_next(pip):
    said = pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00"]}])
    assert "runs every day at 18:00, but tomorrow at 20:00 now." in said
    assert "Next: 18:00." in said


def test_undo_takes_the_day_back_and_a_change_of_the_times_leaves_it(pip):
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00"]}])
    pip.wait(minutes=1)
    pip.says_of_the_job(at=["17:00"])
    assert when_in_words(pip.journal.jobs(pip.session)[0].job.when) == "every day at 17:00, but tomorrow at 20:00"
    changes = Changes(pip.crud, pip.session)
    first = changes.seen().changes[1]
    with pip.user.local("web-session"):
        changes.undo(first.change_id, [first.undo.also[0].change_id] if first.undo and first.undo.also else [])
    assert when_in_words(pip.journal.jobs(pip.session)[0].job.when) == "every day at 18:00"


def test_a_day_that_is_as_usual_again_is_no_exception_any_more(pip):
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": []}])
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["18:00"]}])
    assert pip.journal.jobs(pip.session)[0].job.when == SIX


@pytest.mark.parametrize(
    ("day", "why"),
    [({"day": "2026-12-27", "at": []}, "has passed"), ({"day": "today", "at": ["08:00"]}, "has passed today")],
)
def test_a_day_or_a_time_that_has_passed_is_refused(pip, day, why):
    with pytest.raises(HeinzelError, match=why):
        pip.says_of_the_job(one_day=[day])


@pytest.mark.parametrize("clock", ["8 pm", "24:00", "20", "8:0"])
def test_what_is_no_time_is_said_to_the_model_and_ends_no_answer(pip, clock):
    day = {"one_day": [{"day": "tomorrow", "at": [clock]}]}
    with pytest.raises(HeinzelError, match=r"This does not fit: one_day\.0\.at\.0"):  # the text the model reads
        pip.says_of_the_job(**day)
    pip.says(GRATEFUL)
    with pytest.raises(HeinzelError, match=r"one_day\.0\.at\.0"):
        pip.says({"do": "change", **day})
    assert pip.journal.jobs(pip.session)[0].job.when == SIX


def test_a_short_time_is_understood_and_times_keep_their_room(pip):
    assert "but tomorrow at 08:00" in pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["8:00"]}])
    with pytest.raises(HeinzelError, match="at least 5 minutes"):
        pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00", "20:01"]}])


def test_a_change_of_another_day_just_after_the_hour_leaves_that_run(pip):
    [usual] = [let for let in job_lets(pip.kernel, pip.crud, pip.runs) if let.schedule == "0 18 * * *"]
    slot = datetime(2026, 12, 28, 17, tzinfo=UTC)
    pip.now = slot + timedelta(seconds=3)
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00"]}])
    with pip.as_service():
        usual.run_for_slot(slot)
    assert [run.meant_for for run in pip.journal.runs(pip.session, "blog", MANY)] == [slot]


def test_a_time_that_had_passed_when_the_day_was_named_is_not_made_up_for(pip):
    pip.says_of_the_job(one_day=[{"day": "today", "at": ["08:30", "20:00"]}])
    [early] = [let for let in job_lets(pip.kernel, pip.crud, pip.runs) if let.schedule == "30 8 28 12 *"]
    with pip.as_service():
        early.run_for_slot(datetime(2026, 12, 28, 7, 30, tzinfo=UTC))
    assert pip.journal.runs(pip.session, "blog", MANY) == []


def test_it_says_when_nothing_comes_today_any_more(pip):
    pip.says_of_the_job(one_day=[{"day": "today", "at": ["21:00"]}])
    pip.now = MONDAY + timedelta(hours=10, minutes=30)  # half past seven in the evening
    changes = Changes(pip.crud, pip.session)
    before = pip.journal.jobs(pip.session)[0]
    with pip.user.local("web-session"):
        changes.undo(changes.seen().changes[0].change_id, [])
    said = _said_changes.job_line("Pip", before, pip.journal.jobs(pip.session)[0], only=True)
    assert "Nothing comes today any more. Next: tomorrow" in said


def test_a_pause_says_that_this_evening_is_gone_too(pip):
    until = datetime(2026, 12, 29, 23, tzinfo=UTC).isoformat()
    said = pip.says_of_the_job(paused=True, until=until)
    assert "is paused until Wednesday. So not at 18:00 today either." in said
    pip.says_of_the_job(paused=False)
    pip.now = MONDAY + timedelta(hours=11)
    assert "today either" not in pip.says_of_the_job(paused=True, until=until)


def test_a_moved_time_is_no_time_of_a_paused_or_changed_job(pip):
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00"]}])
    lets = job_lets(pip.kernel, pip.crud, pip.runs)
    [once] = [let for let in lets if let.schedule == "0 20 29 12 *"]
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["21:00"]}])
    moved = datetime(2026, 12, 29, 19, tzinfo=UTC)
    pip.now = moved + timedelta(seconds=2)
    with pip.as_service():
        once.run_for_slot(moved)  # the service had read the list before
        once.run_for_slot(moved - timedelta(days=365))
    assert pip.journal.runs(pip.session, "blog") == []


def test_an_older_hz_reads_the_job_without_the_day(pip):
    pip.says_of_the_job(one_day=[{"day": "tomorrow", "at": ["20:00"]}])
    [*_, saved] = [e for e in pip.crud.repository.control_read(pip.session).events if e.kind == SAVED]
    stored = pip.crud.read_body(pip.session, saved)
    assert "but" not in stored["when"]
    assert as_read(HeinzelJob, stored, saved.data)["when"]["but"] == [{"day": "2026-12-29", "at": ["20:00"]}]


def test_a_day_is_named_in_words_or_as_a_date(pip):
    named = [SaidDay(day=said).day for said in ("today", "Tomorrow", "mon", "Wednesday", "2027-01-04")]
    today = pip.now.astimezone().date()
    assert named[:2] == [today, today + timedelta(days=1)]
    assert [named[2].weekday(), named[3].weekday(), named[4]] == [0, 2, date(2027, 1, 4)]
    assert today < named[2] <= today + timedelta(days=7)


def test_an_interval_keeps_its_grid_around_the_day():
    when = JobWhen.model_validate({"every_minutes": 60, "but": [{"day": "2026-12-29", "at": ["12:30"]}]})
    assert next_time(when, datetime(2026, 12, 28, 22, 30, tzinfo=UTC)) == datetime(2026, 12, 29, 11, 30, tzinfo=UTC)
    assert next_time(when, datetime(2026, 12, 29, 11, 30, tzinfo=UTC)) == datetime(2026, 12, 29, 23, tzinfo=UTC)


def test_an_entry_of_its_own_schedule_has_one_other_day_too(pip):
    pip.says(GRATEFUL)
    said = pip.says({"do": "change", "one_day": [{"day": "tomorrow", "at": ["09:00"]}]})
    assert "every day at 07:00, but tomorrow at 09:00" in said
    pip.now = datetime(2026, 12, 29, 5, 58, tzinfo=UTC)
    assert pip.ticks(60) == 0
    pip.now = datetime(2026, 12, 29, 7, 58, tzinfo=UTC)
    assert pip.ticks(10) == 1
    pip.now = datetime(2026, 12, 30, 5, 58, tzinfo=UTC)
    assert pip.ticks(10) == 1


@pytest.mark.parametrize(
    "alone",
    [
        {"once": "2026-12-29T09:00"},
        {"at": ["09:00"], "times": 1},
        {"at": ["09:00"], "starts": "2026-12-29", "until": "2026-12-29"},
    ],
    ids=["once", "one time", "one day"],
)
def test_what_comes_every_day_becomes_a_single_time_only_when_it_is_said_twice(pip, alone, monkeypatch):
    pip.says(GRATEFUL)
    daily = pip.lines()
    turn = pip.tool()
    call = {"do": "change", **alone}
    with pytest.raises(HeinzelError, match="Nothing has changed yet") as asked:
        turn.dispatch("wake_me", call)
    assert '[{"day": "2026-12-29", "at": ["09:00"]}]' in str(asked.value)
    with pytest.raises(HeinzelError, match="Nothing has changed yet"):  # the same step said it twice
        turn.dispatch("wake_me", call)
    assert pip.lines() == daily
    _has_read(monkeypatch)
    turn.dispatch("wake_me", call)
    assert pip.lines() != daily


def _has_read(monkeypatch) -> None:
    """Some seconds have gone by since hz asked."""
    later = monotonic() + 5
    monkeypatch.setattr(_own_tools, "monotonic", lambda: later)


def test_a_single_time_in_the_place_of_a_dropped_daily_one_is_asked_about(pip, monkeypatch):
    pip.says(GRATEFUL)
    turn = pip.tool()
    turn.dispatch("wake_me", {"do": "drop"})
    single = {name: value for name, value in GRATEFUL.items() if name != "at"} | {"once": "2026-12-29T09:00"}
    with pytest.raises(HeinzelError, match=r"just dropped this: .*every day at 07:00"):
        turn.dispatch("wake_me", single)
    assert pip.lines() == []
    _has_read(monkeypatch)
    turn.dispatch("wake_me", single)
    assert len(pip.lines()) == 1


def test_an_entry_whose_last_time_is_near_may_move_without_a_question(pip):
    pip.says(GRATEFUL | {"until": "2026-12-29"})
    assert "at 09:00" in pip.says({"do": "change", "at": ["09:00"]})


def test_what_comes_once_may_move_without_a_question(pip):
    pip.says(GRATEFUL | {"at": [], "once": "2026-12-29T09:00"})
    assert "10:00" in pip.says({"do": "change", "once": "2026-12-29T10:00"})


def test_every_tool_that_changes_times_says_that_a_reason_for_one_day_moves_that_day_alone(pip, crew):
    takes = {each["name"]: each["schema"]["properties"] for each in [*pip.tool().schemas(), *crew.tools().schemas]}
    said = {name: each["one_day"]["description"] for name, each in takes.items() if "one_day" in each}
    assert {"job_change", "wake_me", "heinzel_change"} <= set(said)
    assert all("A reason that holds for one day" in each for each in said.values())


def test_a_day_with_times_of_its_own_comes_before_the_rest_begins():
    when = OwnWhen.model_validate(
        {"times": ["07:00"], "starts": "2027-01-05", "but": [{"day": "2026-12-29", "at": ["09:00"]}]}
    )
    first = next_own(when, MONDAY)
    assert first == datetime(2026, 12, 29, 8, tzinfo=UTC)
    assert next_own(when, first) == datetime(2027, 1, 5, 6, tzinfo=UTC)


def test_the_chat_changes_one_day_of_itself_and_of_another_one(crew):
    tools = crew.tools("Anton shall not come tomorrow.")
    said = tools("heinzel_change", name="Anton", one_day=[{"day": "tomorrow", "at": []}])
    assert "but not tomorrow" in said
    [job] = crew.of(crew.anton)("jobs").jobs
    assert (job.state, [each.at for each in job.job.when.but]) == ("on", [[]])
    assert "one_day" in crew.tools()("heinzel_change", name="Anton", pause_until="Monday")


@pytest.mark.parametrize(
    "words",
    ["Just tomorrow at 8 pm instead of 6.", "Only today, please.", "Nur morgen um 20 Uhr.", "Um 20 statt um 18 Uhr."],
)
def test_a_wish_about_one_day_is_never_a_pause_that_eats_today(crew, words):
    """The critic's Heinzel paused until the day after, and today's six o'clock was gone."""
    tools = crew.tools(words)
    with pytest.raises(HeinzelError, match="one_day"):
        tools("heinzel_change", name="Anton", state="pause", pause_until="tomorrow 23:00")
    [job] = crew.of(crew.anton)("jobs").jobs
    assert job.state == "on"


@pytest.mark.parametrize("words", ["Pause until tomorrow.", "Only until tomorrow, take a break.", "Only today: quiet."])
def test_a_pause_that_was_asked_for_stays_a_pause(crew, words):
    assert crew.tools(words)("heinzel_change", name="Anton", state="pause", pause_until="tomorrow 23:00")


def test_its_own_entry_is_not_paused_for_one_day_either(pip):
    pip.says(GRATEFUL)
    daily = pip.lines()
    with pytest.raises(HeinzelError, match="one_day"):
        pip.tool(message="Just tomorrow at 8 instead of 7.").dispatch(
            "wake_me", {"do": "pause", "entry": pip.entry().entry_id, "paused_until": "2026-12-29T23:00"}
        )
    assert pip.lines() == daily
