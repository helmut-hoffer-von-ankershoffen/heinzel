"""What stands fixed for the runs of a job: a Heinzel proposes it, only its person's yes makes it count (ADR 0194)."""

import json
from datetime import UTC, datetime

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _job_runs
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_undo import take_back
from heinzel.modules.heinzel._job_fields import as_stored
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, JobWhen, NewHeinzel
from heinzel.modules.heinzel._job_setup import JobSetup, changed_setup, needs_a_yes, setup_lines, words_for
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from tests.unit.modules.heinzel_change_test import helga
from tests.unit.modules.heinzel_crew_test import NIGHT, WATER, crew
from tests.unit.modules.heinzel_job_operations_test import (
    TASK,
    TITLE,
    answer,
    kernel,
    session,
    through,
    user,
)
from tests.unit.modules.heinzel_job_runs_test import house

__all__ = ["crew", "helga", "house", "kernel", "session", "through", "user"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

REHEARSAL = changed_setup(None, ["REHEARSAL=1", "RUN={run}"], None)
JOB = HeinzelJob(job_id="blog", title="Blog", task="Look after it.", when=JobWhen(times=["08:00"]))


def change(house, **said) -> str:
    from heinzel.modules.heinzel._job_tools import JobTools

    return JobTools(house.crud, house.session, house.kernel, turn="turn-1").dispatch("job_change", said)


def of(crew, name: str) -> HeinzelJob:
    with crew.helga.user.local("cli"):
        return JobJournal(crew.helga.crud).jobs(person(crew, name).session)[0].job


def person(crew, name: str):
    return crew.helga if name == "Helga" else crew.named(name)


def yes(house) -> None:
    [ask] = house.journal.standing(house.session).asks
    with house.user.local("web-session"):
        house.journal.answer(house.session, ask.ask_id, ask.digest, yes=True)


# What fits ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixed", "why"),
    [
        (["PATH=/tmp"], "means something to hz"),
        (["GIT_DIR=x"], "means something to hz"),
        (["DYLD_INSERT_LIBRARIES=x"], "means something to hz"),
        (["BASH_ENV=x"], "means something to hz"),
        (["NODE_OPTIONS=x"], "means something to hz"),
        (["HZ_STATE_DIR=x"], "means something to hz"),
        (["PYTHONSTARTUP=x"], "means something to hz"),
        (["MAKEFLAGS=x"], "means something to hz"),
        (["SITE_TOKEN=x"], "sounds like a secret"),
        (["API_KEY=x"], "sounds like a secret"),
        (["lower=x"], "pattern"),
        (["A=1", "A=2"], "each fixed word once"),
        (["A"], "NAME=value"),
        (["A=1\n2"], "pattern"),
    ],
)
def test_a_word_that_means_something_else_or_is_a_secret_is_refused(fixed, why):
    with pytest.raises(HeinzelError, match=why):
        changed_setup(None, fixed, None)


def test_naming_one_part_leaves_the_other_and_nothing_left_is_nothing():
    both = changed_setup(REHEARSAL, None, "check once")
    assert setup_lines(both) == ["REHEARSAL=1", "RUN={run}", "asks first: check once"]
    assert changed_setup(both, None, "") == REHEARSAL
    assert changed_setup(REHEARSAL, [], None) is None


def test_the_sign_of_the_run_is_another_one_each_time():
    run = JobRun(run_id="run-7", job_id="blog", started_at=datetime.now(UTC), outcome="running")
    assert words_for(JOB.model_copy(update={"setup": REHEARSAL}), run) == {"REHEARSAL": "1", "RUN": "run-7"}
    assert words_for(JOB, run) == {}


def test_a_job_without_any_is_stored_as_before():
    assert "setup" not in as_stored(JOB)


# Who may say it -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("author", "counts"),
    [
        (Author(), True),
        (Author("heinzel", asked=True), True),
        (Author(birth=True, born_in=("s", "ask")), True),
        (Author(birth=True), False),
        (Author("heinzel"), False),
        (Author(turn="turn-1"), False),
        (Author(said_to=("s", "turn-1")), False),
    ],
)
def test_the_journal_itself_lets_nobody_but_the_person_write_it(author, counts):
    new = JOB.model_copy(update={"setup": REHEARSAL})
    needs_a_yes(new, new, author, "web-session")
    if counts:
        needs_a_yes(JOB, new, author, "web-session")
        return
    for before, after in ((JOB, new), (new, JOB), (None, new)):
        with pytest.raises(HeinzelError, match="only by your person's yes"):
            needs_a_yes(before, after, author, "web-session")


@pytest.mark.parametrize(("way", "counts"), [("web-session", True), ("web-device", True), ("cli", False)])
def test_the_journal_itself_knows_a_terminal_from_a_press(house, way, counts):
    house.job()
    with house.user.local(way):
        if counts:
            house.journal.update(house.session, "blog", {"setup": REHEARSAL}, Author())
        else:
            with pytest.raises(HeinzelError, match="only by your person's yes"):
                house.journal.update(house.session, "blog", {"setup": REHEARSAL}, Author())
        house.journal.update(house.session, "blog", {"task": "Say it shorter."}, Author())
    assert house.journal.jobs(house.session)[0].job.setup == (REHEARSAL if counts else None)


def test_a_heinzel_proposes_it_for_its_own_job_and_each_other_value_is_a_new_yes(house):
    house.job()
    heard = change(house, fixed=["REHEARSAL=1"], why="It is only a trial.")
    assert "only by your person's press" in heard
    assert house.journal.jobs(house.session)[0].job.setup is None
    [ask] = house.journal.standing(house.session).asks
    assert (ask.why, ask.after_reading, setup_lines(ask.job.setup)) == ("It is only a trial.", False, ["REHEARSAL=1"])
    yes(house)
    assert setup_lines(house.journal.jobs(house.session)[0].job.setup) == ["REHEARSAL=1"]
    change(house, fixed=["REHEARSAL=0"])
    assert setup_lines(house.journal.jobs(house.session)[0].job.setup) == ["REHEARSAL=1"]
    yes(house)
    assert setup_lines(house.journal.jobs(house.session)[0].job.setup) == ["REHEARSAL=0"]


def test_other_words_for_the_task_count_at_once_and_leave_it(house):
    house.job(setup=REHEARSAL)
    assert "it counts at once" in change(house, task="Say it shorter.")
    [job] = house.journal.jobs(house.session)
    assert (job.job.task, job.job.setup) == ("Say it shorter.", REHEARSAL)


def test_a_new_heinzel_with_it_waits_on_its_card(crew):
    pia = WATER | {"fixed": ["REHEARSAL=1"], "ask_first": "check once"}
    assert "Nothing of it happens before the person presses" in crew.tools()("heinzel_make", heinzels=[pia])
    assert "Pia" not in crew.everybody()
    with crew.helga.user.local("cli"):
        journal = JobJournal(crew.helga.crud)
        [ask] = journal.standing(crew.helga.session).asks
        assert setup_lines(ask.heinzel.jobs[0].setup) == ["REHEARSAL=1", "asks first: check once"]
    with crew.helga.user.local("web-session"):
        made = journal.answer(crew.helga.session, ask.ask_id, ask.digest, yes=True).made
        assert journal.jobs(made)[0].job.setup == ask.heinzel.jobs[0].setup


def test_for_another_heinzel_it_waits_on_a_card_and_the_rest_counts_at_once(crew):
    before = of(crew, "Anton")
    assert "card" in crew.tools()("heinzel_change", name="Anton", fixed=["REHEARSAL=1"])
    assert of(crew, "Anton") == before
    assert "it counts at once" in crew.tools()("heinzel_change", name="Anton", every_minutes=120)


def test_one_more_job_with_it_waits_on_a_card(crew):
    wish = {"title": "Tea", "task": "Say that it is tea time.", "at": ["16:00"], "fixed": ["REHEARSAL=1"]}
    assert "card" in crew.tools()("heinzel_change", name="Anton", job_is="new", **wish)
    with crew.helga.user.local("web-session"):
        journal = JobJournal(crew.helga.crud)
        [ask] = journal.standing(crew.helga.session).asks
        journal.answer(crew.helga.session, ask.ask_id, ask.digest, yes=True)
        jobs = journal.jobs(crew.named("Anton").session)
    assert [setup_lines(each.job.setup) for each in jobs] == [[], ["REHEARSAL=1"]]


def test_a_heinzel_reads_what_stands_fixed(crew):
    with crew.helga.user.local("web-session"):
        job = of(crew, "Anton").model_copy(update={"setup": REHEARSAL})
        JobJournal(crew.helga.crud).save(crew.named("Anton").session, job)
    [job] = json.loads(crew.tools()("heinzel_read", name="Anton"))["jobs"]
    assert job["fixed_for_each_run"] == ["REHEARSAL=1", "RUN={run}"]


def test_a_terminal_asks_and_a_press_in_the_app_counts(through):
    [first] = through("save-job", way="cli", task=TASK, title=TITLE, at=["08:00"]).jobs
    this = {"task": TASK, "title": TITLE, "at": ["08:00"], "job_id": first.job.job_id}
    now = through("save-job", way="cli", **this, fixed=["REHEARSAL=1"])
    assert now.jobs[0].job.setup is None
    [ask] = now.asks
    assert (ask.by, setup_lines(ask.job.setup)) == ("person", ["REHEARSAL=1"])
    assert setup_lines(answer(through, ask).jobs[0].job.setup) == ["REHEARSAL=1"]
    [kept] = through("save-job", way="cli", **this | {"task": "Say hello."}).jobs  # a form that does not know it
    assert (kept.job.task, setup_lines(kept.job.setup)) == ("Say hello.", ["REHEARSAL=1"])
    [gone] = through("save-job", **this, fixed=["none"]).jobs
    assert gone.job.setup is None


def test_a_terminal_makes_no_new_job_that_would_run_without_it(through):
    with pytest.raises(HeinzelError, match="Save the job first"):
        through("save-job", way="cli", task=TASK, at=["08:00"], fixed=["REHEARSAL=1"])
    assert through("jobs").jobs == []


# Undo -----------------------------------------------------------------------------------------------------------------


def press(crew, name: str, fixed: list[str] | None) -> HeinzelJob:
    """Its person saves these fixed words for its one job in the app."""
    job = of(crew, name).model_copy(update={"setup": changed_setup(None, fixed, None) if fixed else None})
    with crew.helga.user.local("web-session"):
        return JobJournal(crew.helga.crud).save(crew.named(name).session, job)


@pytest.mark.parametrize("name", ["Helga", "Anton"])
@pytest.mark.parametrize("by_id", [False, True])
def test_undo_in_the_chat_leaves_what_stands_fixed_and_names_the_button(crew, name, by_id):
    """An undo in words took the rehearsal away at once, so the next run would have been a real one."""
    wish = {"fixed": ["REHEARSAL=1"]} | ({} if name == "Helga" else {"name": name})
    crew.tools()("heinzel_change", **wish)
    [ask] = crew.helga("jobs").asks
    crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    one = person(crew, name)
    [change] = one.changes()
    undo = {"undo": change.change_id if by_id else "last"} | ({} if name == "Helga" else {"name": name})
    with pytest.raises(HeinzelError, match="The Undo button is with this change"):
        crew.tools("undo that please")("heinzel_change", **undo)
    assert setup_lines(of(crew, name).setup) == ["REHEARSAL=1"]
    assert len(one.changes()) == 1
    one.undo(change)
    assert of(crew, name).setup is None


@pytest.mark.parametrize("by", [Author(), Author(turn="turn-9"), Author(said_to=("s", "turn-9"))])
def test_an_undo_said_in_a_chat_of_the_app_is_no_press(crew, by):
    press(crew, "Anton", ["REHEARSAL=1"])
    anton = crew.named("Anton")
    [change] = anton.changes()
    with crew.helga.user.local("web-session"), pytest.raises(HeinzelError, match="Undo button"):
        take_back(None, crew.helga.crud, anton.session, change.change_id, [], by)
    assert setup_lines(of(crew, "Anton").setup) == ["REHEARSAL=1"]


def test_undo_at_a_terminal_leaves_what_stands_fixed_and_a_press_brings_it_back(crew):
    for way in ("REHEARSAL=0", "REHEARSAL=1"):
        wish = {"name": "Anton", "fixed": [way]}
        crew.tools()("heinzel_change", **wish)
        [ask] = crew.helga("jobs").asks
        crew.helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    anton = crew.named("Anton")
    change = anton.changes()[0]
    with pytest.raises(HeinzelError, match="Undo button"):
        anton.undo(change, way="cli")
    assert setup_lines(of(crew, "Anton").setup) == ["REHEARSAL=1"]
    anton.undo(change, way="web-device")
    assert setup_lines(of(crew, "Anton").setup) == ["REHEARSAL=0"]


def test_undo_of_anything_else_counts_at_once_and_leaves_what_stands_fixed(crew):
    press(crew, "Anton", ["REHEARSAL=1"])
    before = of(crew, "Anton")
    crew.tools()("heinzel_change", name="Anton", every_minutes=120)
    assert of(crew, "Anton") != before
    crew.tools("undo")("heinzel_change", undo="last")
    assert of(crew, "Anton") == before


def test_a_removed_job_comes_back_in_the_chat_with_what_stood_fixed(crew):
    press(crew, "Anton", ["REHEARSAL=1"])
    before = of(crew, "Anton")
    crew.tools()("heinzel_change", name="Anton", job_is="gone")
    crew.tools("undo")("heinzel_change", undo="last")
    assert of(crew, "Anton") == before


def test_the_first_fixed_words_of_a_job_made_later_have_an_undo(crew):
    """Its first record said nothing of them, so hz took them for what was always there."""
    session = crew.helga.session
    with crew.helga.user.local("web-session"):
        journal = JobJournal(crew.helga.crud)
        journal.save(session, JOB)
        journal.update(session, "blog", {"setup": REHEARSAL, "thinking": "quick"}, Author("heinzel", asked=True))
        change = Changes(crew.helga.crud, session).seen().changes[0]
        assert change.no_undo == ""
        Changes(crew.helga.crud, session).undo(change.change_id, [])
        assert next(each.job for each in journal.jobs(session) if each.job.job_id == "blog") == JOB


def test_a_heinzel_made_without_a_card_gets_no_fixed_words_in_any_of_its_jobs(crew):
    jobs = [JOB, JOB.model_copy(update={"job_id": "two", "title": "Two", "setup": REHEARSAL})]
    new = NewHeinzel(name="Nele", role=NIGHT["role"], appearance=HeinzelAppearance(), jobs=jobs)
    with crew.helga.user.local("web-session"), pytest.raises(HeinzelError, match="only by your person's yes"):
        JobJournal(crew.helga.crud).make("said-1", new, after_reading=False)


# In a run -------------------------------------------------------------------------------------------------------------


def test_a_run_hears_that_hz_has_set_them(house):
    house.job(setup=REHEARSAL)
    house.due()
    assert "hz has set these for every command of this run" in house.prompts[0]
    assert "REHEARSAL=1, RUN={run}" in house.prompts[0]


def test_where_no_command_can_be_asked_the_run_is_left_out(house, monkeypatch):
    monkeypatch.setattr(_job_runs.Commands, "able", staticmethod(lambda *_: False))
    house.job(setup=JobSetup(ask_first="check once"), tell="every-time")
    assert house.due()["outcome"] == "skipped"
    assert "commands are off on this computer" in house.last().reason
    assert house.prompts == []
    said, sent = house.messages(), house.notices.sent[:]
    assert (said[-1][1], len(sent)) == (house.last().reason, 1)
    assert house.due()["outcome"] == "skipped"  # said once, not each time
    assert (house.messages(), house.notices.sent) == (said, sent)
    house.runs.now(house.session, "blog", wait=True)  # who presses hears it every time
    assert house.messages()[-1][1] == house.last().reason
    assert len(house.messages()) == len(said) + 2
