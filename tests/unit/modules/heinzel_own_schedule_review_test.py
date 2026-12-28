"""The review of a Heinzel's own schedule (ADR 0206) at a5d823e50, on the schedule as it is now.

The names and the bodies are the reviewer's. `own_schedule` of then is `wake_me` now, and the `house` here turns the old
words into the new ones. Where a test used one date or a last day of a job, which only an entry has now, it uses an
entry. Left out is what is not there: cards for more starts, looks of hz, and jobs with an end.
"""

import contextlib
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _own_tools
from heinzel.modules.heinzel._job_models import JobRun, JobWhen
from heinzel.modules.heinzel._job_records import PAUSED
from heinzel.modules.heinzel._own_models import OwnPause
from heinzel.modules.heinzel._own_view import own_times
from tests.unit.modules.heinzel_own_schedule_test import BEGIN, Schedule, berlin

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
__all__ = ["berlin"]

THREE = {"do": "add", "what": "looks whether the number changed", "note": "It was 7.", "every_minutes": 5, "times": 3}
PARCEL = {"do": "add", "what": "looks for the parcel", "note": "Tell when it is here.", "every_minutes": 60}
LONG = timedelta(minutes=30)
SIX = datetime(2026, 12, 26, 17, 0, tzinfo=UTC)
"""18:00 in Berlin, the time of the job."""
ONCE = PARCEL | {"every_minutes": None}
_WORDS = {"note": "prompt"}


class Reviewed(Schedule):
    """The house of the review: a Heinzel with a job at six, and the words of then."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.entries = SimpleNamespace(
            save=self.its.save_entry, drop=lambda session, ids: [self.its.drop_entry(session, each) for each in ids]
        )

    def says(self, arguments, **more):
        return super().says({_WORDS.get(name, name): value for name, value in arguments.items()}, **more)

    def one(self):
        (kept,) = self.its.kept(self.session)
        return kept.entry


@pytest.fixture
def house(tmp_path, monkeypatch):
    made = Reviewed(tmp_path, monkeypatch)
    with made.user.local("cli"):
        made.job(when=JobWhen(times=["18:00"]))
        made.wait(seconds=30)
        yield made


def by_hand(house, name: str = "run-by-hand") -> JobRun:
    """The person pressed “Try it now”, and that run still goes on."""
    run = JobRun(run_id=name, job_id="blog", started_at=house.now, outcome="running")
    assert house.journal.start_run(house.session, run, LONG) is not None
    return run


def due_at(house, slot: datetime):
    """The background service comes a second after one of the job's own times."""
    house.now = slot + timedelta(seconds=1)
    with house.as_service():
        return house.runs.due(house.session, "blog", slot)


def ends(house, run: JobRun) -> None:
    house.journal.end_run(house.session, run.model_copy(update={"outcome": "done", "report": "All is well."}))


def pauses(house, kept) -> None:
    with house.user.local("web-session"):
        house.entries.save(house.session, kept.model_copy(update={"pause": OwnPause(by="person")}))


# B1: what the person paused starts again ------------------------------------------------------------------------------


@pytest.mark.parametrize("wish", [{"paused_until": "2026-12-26T10:10"}, {"paused": False}])
def test_finding_words_of_a_stranger_do_not_end_the_pause_of_a_job(house, wish):
    with house.user.local("web-session"):
        house.journal.change(house.session, "blog", PAUSED)
    with contextlib.suppress(HeinzelError):
        house.tool(stranger=True).dispatch("job_change", wish)
    house.wait(minutes=20)
    assert house.journal.jobs(house.session)[0].paused


@pytest.mark.parametrize("drops", [False, True])
def test_finding_what_the_person_paused_does_not_come_back_as_a_new_entry(house, drops):
    house.says(PARCEL)
    pauses(house, kept := house.one())
    with contextlib.suppress(HeinzelError):
        if drops:
            house.says({"do": "drop", "entry": kept.entry_id}, run=True)
        house.says(PARCEL, run=True)
    assert house.ticks(120) == 0


def test_finding_a_change_of_the_heinzel_is_not_written_over_a_pause_pressed_meanwhile(house, monkeypatch):
    house.says(PARCEL)
    kept, author = house.one(), _own_tools.OwnTools._author

    def meanwhile(self, said):
        pauses(house, kept)
        return author(self, said)

    monkeypatch.setattr(_own_tools.OwnTools, "_author", meanwhile)  # it looks at nothing any more before it writes
    with contextlib.suppress(HeinzelError):
        house.says({"do": "change", "entry": kept.entry_id, "note": "Look twice."})
    assert house.one().pause is not None


# B2: one date is lost -------------------------------------------------------------------------------------------------


def test_finding_one_date_comes_late_when_another_run_of_the_job_goes_on(house):
    house.says(ONCE | {"once": "2026-12-26T10:30"})
    house.now = datetime(2026, 12, 26, 9, 29, tzinfo=UTC)
    run = by_hand(house)
    with house.crud.repository.main_writer(house.session):  # that run is in its turn
        house.now = datetime(2026, 12, 26, 9, 30, 1, tzinfo=UTC)
        house.tick()
    assert house.prompts == []
    house.wait(minutes=2)
    ends(house, run)
    for _ in range(10):
        house.wait(minutes=1)
        house.tick()
    assert len(house.prompts) == 1


def test_finding_a_run_it_set_itself_does_not_take_the_time_of_the_job(house):
    house.says(THREE | {"every_minutes": None, "times": None, "at": ["17:55"]})
    model, waits = house.model, []

    def long(messages, info):
        if not house.prompts:  # the answer takes five minutes, and the job's own time comes
            waits.append(threading.Thread(target=due_at, args=(house, SIX)))
            waits[0].start()
        return model(messages, info)

    house.model = long
    house.now = SIX - timedelta(minutes=5) + timedelta(seconds=1)
    house.tick()
    waits[0].join()
    assert [run.outcome for run in house.journal.runs(house.session, "blog", 5)] == ["done"]
    assert len(house.prompts) == 2


def test_finding_one_moment_of_its_own_comes_late_when_the_run_of_the_job_was_skipped(house):
    house.says(ONCE | {"once": "2026-12-26T18:00"})
    house.now = datetime(2026, 12, 26, 16, 59, tzinfo=UTC)
    run = by_hand(house)
    due_at(house, SIX)
    house.wait(minutes=2)
    ends(house, run)
    assert house.ticks(60) == 1


# B3: longer than its end ----------------------------------------------------------------------------------------------


def test_finding_after_its_last_day_it_starts_itself_no_more(house):
    house.says(PARCEL | {"every_minutes": 360, "until": "2026-12-28"})
    house.now = datetime(2027, 3, 1, 9, 2, tzinfo=UTC)
    assert house.ticks(24 * 60) == 0


# S: the rest ----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("gone", [False, True])
def test_finding_a_run_ends_when_the_person_stops_its_entry(house, gone):
    house.says(THREE)
    model, kept = house.model, house.one()

    def meanwhile(messages, info):
        if not house.prompts:
            if gone:
                with house.user.local("web-session"):
                    house.entries.drop(house.session, [kept.entry_id])
            else:
                pauses(house, kept)
        return model(messages, info)

    house.model = meanwhile
    house.steps = [("job_tell", {"text": "It is here."})]
    house.ticks(5)
    assert house.notices.sent == []


def test_finding_a_moment_of_its_own_that_is_given_up_is_said(house):
    house.says(ONCE | {"once": "2026-12-26T15:30"})
    house.now = datetime(2027, 1, 3, 9, 0, tzinfo=UTC)
    house.tick()
    assert len(own_times(house.crud, house.session).entries) == 1


# What holds -----------------------------------------------------------------------------------------------------------


def test_many_small_entries_and_new_ones_for_old_ones_never_get_over_the_limit(house, monkeypatch):
    monkeypatch.setattr("heinzel.modules.heinzel._own_journal.A_DAY", 2)
    began = 0
    for _ in range(25):  # two hours
        for each in house.its.kept(house.session):
            house.says({"do": "drop", "entry": each.entry.entry_id})
        with contextlib.suppress(HeinzelError):
            house.says(THREE | {"times": 1})
        began += house.ticks(5)
    assert began == 2


@pytest.mark.parametrize(
    ("begin", "wall"),
    [(datetime(2027, 3, 27, 23, 2, tzinfo=UTC), "02:30"), (datetime(2027, 10, 30, 22, 2, tzinfo=UTC), "02:30")],
)
def test_the_change_of_the_summer_time_neither_loses_nor_doubles_a_time(house, begin, wall):
    house.says(PARCEL | {"every_minutes": None, "at": [wall]})
    house.now = begin
    house.tick()
    late = len(house.prompts)
    assert house.ticks(6 * 60) == 1
    assert late <= 1


def test_a_clock_set_back_brings_one_date_no_second_time(house):
    house.says(ONCE | {"once": "2026-12-26T10:30"})
    house.now = datetime(2026, 12, 26, 9, 30, 1, tzinfo=UTC)
    house.tick()
    assert house.last().outcome == "done"
    house.now = BEGIN + timedelta(minutes=1)
    for _ in range(60):
        house.wait(minutes=1)
        house.tick()
    assert len(house.prompts) == 1


def test_a_run_that_was_cut_off_is_not_begun_again(house):
    house.says(ONCE | {"once": "2026-12-26T10:30"})
    house.now = datetime(2026, 12, 26, 9, 30, 1, tzinfo=UTC)
    house.own._carry_out = lambda *_a, **_k: (_ for _ in ()).throw(KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        house.tick()
    del house.own._carry_out
    for _ in range(40):
        house.wait(minutes=1)
        house.tick()
    assert house.prompts == []
    assert house.last().outcome == "failed"
    assert "cut off" in house.last().reason
