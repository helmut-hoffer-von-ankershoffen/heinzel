"""A Heinzel in an hz 0.9.99rc74 that has replaced its files and has not restarted: it goes on, and changes nothing."""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from heinzel import HeinzelError
from heinzel.modules.heinzel import _older_in_memory
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_times import by_day, clock_times, crons, runs_a_week, when_in_words
from heinzel.modules.heinzel._said_changes import job_line, would
from heinzel.services.core._restart_first import RESTART_FIRST
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401 - the Heinzel, by its name

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class OlderTimes(BaseModel):
    """When a job runs, as 0.9.99rc74 knows it: no first and no last time of a day."""

    times: list[str] = []
    days: list[str] = []
    every_minutes: int | None = None


class OlderJournal:
    """The jobs of a Heinzel as 0.9.99rc74 keeps them: it saves a whole job and can't change one thing of it."""


@pytest.mark.parametrize("held", [{"JobJournal": OlderJournal}, {"JobWhen": OlderTimes}])
def test_a_heinzel_changes_nothing_by_halves_and_says_what_to_do_first(helga, monkeypatch, held):  # noqa: F811
    """An error of any other kind left the turn open, and nobody could write to this Heinzel any more."""
    tools = helga.tools("turn-1").tools
    for name, older in held.items():
        monkeypatch.setattr(_older_in_memory, name, older)
    changes = tools.names - {"job_list"}
    assert len(changes) > 5
    for name in changes:
        with pytest.raises(HeinzelError) as refused:
            tools.dispatch(name, {})
        assert str(refused.value) == RESTART_FIRST


def test_the_other_heinzels_are_known_in_each_chat_turn_as_before():
    """Every turn hears of them, so whoever had two Heinzels could write to none until hz was restarted."""
    jobs = ["the paper"]
    older = SimpleNamespace(standing=lambda _session: SimpleNamespace(jobs=jobs))
    assert _older_in_memory.jobs_of(older, "anton", []) == jobs


def test_the_newest_hz_refuses_no_change():
    assert hasattr(JobJournal, "update")
    _older_in_memory.refuse_until_restarted()


@pytest.mark.parametrize(
    "said", [{"every_minutes": 60}, {"every_minutes": 45}, {"times": ["07:00", "19:00"], "days": ["mon"]}, {}]
)
def test_the_times_of_a_job_are_read_as_before(said):
    older, now = OlderTimes(**said), JobWhen(**said)
    for reads in (when_in_words, clock_times, crons, runs_a_week, by_day):
        assert reads(older) == reads(now)


def test_a_change_is_confirmed_beside_the_classes_of_an_hz_that_had_talked_before():
    """0.9.99rc84 knew no end of a pause: the change was saved, its line failed, and the turn stayed open for ever."""
    job = HeinzelJob(job_id="blog", title="Look after my blog", task="Look.", when=JobWhen(times=["08:00"]))
    before = SimpleNamespace(job=job, paused=False)
    shorter = SimpleNamespace(job=job.model_copy(update={"task": "Say it in one line."}), paused=False)
    assert "Say it in one line." in job_line("Anton", before, shorter, only=True)
    assert "is paused." in job_line("Anton", before, SimpleNamespace(job=job, paused=True), only=True)
    asked = SimpleNamespace(was=None)
    assert would("Berta", asked, SimpleNamespace(state="pause", job=job)) == "Berta would take a break, with no end set"
