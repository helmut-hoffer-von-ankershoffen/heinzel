"""Who gives a Heinzel a job, who says yes to a new one, and what stands afterwards (ADR 0194)."""

import time
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from pydantic import ValidationError, create_model

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _job_journal
from heinzel.modules.heinzel._job_journal import JobJournal, digest_of
from heinzel.modules.heinzel._job_models import (
    Access,
    HeinzelJob,
    JobRun,
    JobWhen,
    MayFolder,
    MayRead,
    NewHeinzel,
)
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED
from heinzel.modules.heinzel._job_tools import JobTools, job_id_for, look_for
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits", "without_claude_code")]

ALL = frozenset({"private:read", "private:write"})
TASK, TITLE = "Say whether the blog is well.", "Look after my blog"
JOB = HeinzelJob(job_id=job_id_for(TITLE), title=TITLE, task=TASK, when=JobWhen(times=["08:00"]))
CALENDAR = Access(may=[MayRead(data="calendar")])
CLOCK = NewHeinzel(
    name="Tick",
    role="Tells you the time every hour.",
    appearance=look_for("Tick", {}),
    jobs=[
        HeinzelJob(
            job_id="job-time",
            title="The time",
            task="Say what time it is now.",
            when=JobWhen(every_minutes=60),
            tell="every-time",
        )
    ],
)
LONG = timedelta(minutes=5)


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def user(kernel) -> CurrentUser:
    return kernel.resolve(CurrentUser)


@pytest.fixture
def session(kernel, user) -> str:
    with user.local("cli"):
        return kernel.resolve(SessionCrud).new_chat("create", "Pip").session_id


def run(kernel, name: str, /, **arguments: object):
    [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
    return kernel.invoke(let, **arguments)


@pytest.fixture
def through(kernel, user, session):
    """Call an operation as somebody who comes in one way."""

    def call(name, /, way="web-session", caller="person", session=session, **arguments):
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return run(kernel, name, session_id=session, **arguments)

    return call


@pytest.fixture
def saved(through):
    """The Heinzel's one job, as the person gave it."""
    [view] = through("save-job", task=TASK, title=TITLE, at=["08:00"]).jobs
    return view.job


@pytest.fixture
def asked(through):
    """An open question: whether it may read the calendar."""
    return through("ask-access", access=CALENDAR)


@pytest.fixture
def proposed(kernel, user, session):
    """An open question: another Heinzel, as this one suggested it in the chat."""
    with user.local("cli"):
        return JobJournal(kernel.resolve(SessionCrud)).ask(session, CLOCK, by="heinzel")


def answer(through, ask, *, yes=True, **who):
    return through("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=yes, **who)


# Words and times -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["web-session", "cli", "api-bearer"])
def test_a_job_the_person_gives_counts_at_once(through, way):
    [on] = through("save-job", way=way, task=TASK, title=TITLE, at=["08:00"]).jobs
    assert (on.job, on.state) == (JOB, "on")
    assert on.next_run.astimezone().strftime("%H:%M") == "08:00"
    [now] = through("save-job", way=way, task="Say hello.", every_minutes=60, job_id=JOB.job_id).jobs
    assert (now.job.title, now.job.task, now.next_run.minute) == ("Say hello.", "Say hello.", 0)
    assert through("jobs").access == Access()


@pytest.mark.parametrize(
    ("wrong", "says"),
    [
        ({"every_minutes": 60, "at": ["08:00"]}, "."),
        ({"every_minutes": 60, "days": ["mon"]}, "."),
        ({"at": ["25:00"]}, "."),
        ({"at": ["08:00"], "days": ["Monday"]}, "."),
        ({"title": "\u200b", "at": ["08:00"]}, "nobody sees"),
    ],
)
def test_a_job_that_does_not_fit_is_refused(through, wrong, says):
    with pytest.raises(HeinzelError, match=says):
        through("save-job", task=TASK, **wrong)
    assert through("jobs").jobs == []


def test_five_minutes_is_the_shortest_interval():
    with pytest.raises(ValidationError):
        JobWhen(every_minutes=4)
    assert JobWhen(every_minutes=5).every_minutes == 5


@pytest.mark.parametrize("caller", ["heinzel", "local-agent", "token", "daemon"])
@pytest.mark.parametrize(
    "name",
    [
        "answer-ask",
        "pause-job",
        "resume-job",
        "remove-job",
        "save-job",
        "set-role",
        "run-job-now",
        "ask-access",
        "take-access",
    ],
)
def test_no_agent_changes_a_job_even_with_the_app_s_session(through, saved, asked, name, caller):
    arguments = {
        "answer-ask": {"ask_id": asked.ask_id, "digest": asked.digest, "yes": True},
        "save-job": {"task": "Everything", "at": ["08:00"]},
        "set-role": {"role": "Everything"},
        "ask-access": {"access": CALENDAR},
        "take-access": {},
    }.get(name, {"job_id": saved.job_id})
    with pytest.raises(HeinzelError, match="no agent does it for you"):
        through(name, caller=caller, **arguments)


def test_pause_resume_and_remove(through, saved):
    [paused] = through("pause-job", job_id=saved.job_id).jobs
    assert (paused.state, paused.next_run) == ("paused", None)
    assert through("resume-job", job_id=saved.job_id).jobs[0].state == "on"
    assert through("remove-job", job_id=saved.job_id).jobs == []
    with pytest.raises(HeinzelError, match="no such job"):
        through("resume-job", job_id=saved.job_id)


def test_a_restored_heinzel_starts_with_its_jobs_paused(through, saved, kernel, user, session):
    with user.local("cli"):
        kernel.resolve(SessionCrud).retire(session, "retire")
    assert through("jobs").jobs[0].next_run is None
    with pytest.raises(HeinzelError, match="retired"):
        through("resume-job", job_id=saved.job_id)
    with user.local("cli"):
        kernel.resolve(SessionCrud).retire(session, "restore", retired=False)
    assert through("jobs").jobs[0].state == "paused"
    assert through("resume-job", job_id=saved.job_id).jobs[0].state == "on"


# Another Heinzel -----------------------------------------------------------------------------------------------------


def test_one_press_makes_the_heinzel_and_starts_its_first_run_at_once(through, proposed, session, kernel, user):
    after = answer(through, proposed)
    assert (after.session_id, after.asks, after.jobs) == (session, [], [])
    made = through("jobs", session=after.created)
    [clock] = made.jobs
    assert (made.role, clock.job, clock.state, made.access) == (CLOCK.role, CLOCK.jobs[0], "on", Access())
    assert clock.last_run is not None
    assert clock.next_run.minute == 0
    with user.local("cli"):
        [_, tick] = sorted(kernel.resolve(SessionCrud).listing().sessions, key=lambda one: one.name == "Tick")
    assert (tick.session_id, tick.name, tick.appearance) == (after.created, "Tick", CLOCK.appearance)
    until = time.monotonic() + scaled(30)
    while through("jobs", session=after.created).jobs[0].last_run.outcome == "running":
        assert time.monotonic() < until
        time.sleep(scaled(0.05))
    assert answer(through, proposed).created == after.created  # the reply was lost and the app sends the press again
    assert len(through("job-runs", session=after.created, job_id="job-time")) == 1


@pytest.mark.parametrize(
    ("chosen", "says"),
    [
        (("codex", "codex"), "Heinzels can't work through Codex yet. Choose another AI in Settings, AI."),
        (("claude-code", "codex"), "Heinzels can't work through Codex yet. Choose another AI in Settings, AI."),
        (("", ""), "No AI is chosen yet. Choose one in Settings, AI."),
    ],
)
def test_a_heinzel_that_can_not_work_says_so_before_anybody_types(through, proposed, monkeypatch, chosen, says):
    monkeypatch.setenv("HZ_CAPABILITIES__AI_ACCESS", chosen[0])
    monkeypatch.setenv("HZ_CAPABILITIES__AGENT_RUNNER", chosen[1])
    now = through("jobs")
    assert now.problem == says
    assert [ask.problem for ask in now.asks] == [now.problem]
    assert through("level").problem == now.problem
    made = through("jobs", session=answer(through, proposed).created)
    assert made.jobs[0].state == "on"


def test_no_makes_nothing(through, proposed, kernel, user):
    after = answer(through, proposed, yes=False)
    assert (after.created, after.asks) == (None, [])
    with user.local("cli"):
        assert len(kernel.resolve(SessionCrud).listing().sessions) == 1


@pytest.mark.parametrize("cut", ["main_writer", "save"])  # only its number is there, or it has no job yet
def test_a_no_retires_what_a_yes_had_begun(kernel, user, through, proposed, cut):
    """The yes is cut off after the Heinzel is made; the person looks again and says no."""
    where = JobJournal if cut == "save" else PersonalSessionRepository
    with pytest.MonkeyPatch.context() as broken:
        broken.setattr(where, cut, Mock(side_effect=OSError("The disk is full")))
        with pytest.raises(OSError, match="full"):
            answer(through, proposed)
    assert [ask.ask_id for ask in through("jobs").asks] == [proposed.ask_id]
    assert answer(through, proposed, yes=False).asks == []
    with user.local("cli"):
        begun = [each for each in kernel.resolve(SessionCrud).listing().sessions if each.name == CLOCK.name]
    assert [each.state for each in begun] == (["retired"] if cut == "save" else [])


# A changed job as a question -----------------------------------------------------------------------------------------


@pytest.fixture
def reworded(kernel, user, session, saved):
    """An open question: its job with another time, written after the chat had read private data."""
    with user.local("cli"):
        new = saved.model_copy(update={"when": JobWhen(times=["09:00"])})
        journal = JobJournal(kernel.resolve(SessionCrud))
        return journal.ask(session, new, by="heinzel", why="A stranger says so.", after_reading=True)


def test_a_yes_to_a_changed_job_changes_it_and_a_no_does_not(through, reworded, saved):
    [ask] = through("jobs").asks
    assert (ask.was, ask.job.when.times, ask.after_reading, ask.why) == (saved, ["09:00"], True, "")
    answer(through, reworded, yes=False)
    assert [view.job for view in through("jobs").jobs] == [saved]
    with pytest.raises(HeinzelError, match="not open any more"):
        answer(through, reworded)


def test_a_yes_to_a_changed_job_is_a_press_in_the_app(through, reworded, saved):
    with pytest.raises(HeinzelError, match="Only a press"):
        answer(through, reworded, way="cli")
    assert [view.job for view in through("jobs").jobs] == [saved]
    after = answer(through, reworded)
    assert ([view.job.when.times for view in after.jobs], after.asks) == ([["09:00"]], [])


def test_the_next_change_of_the_same_job_takes_the_place_of_the_question(kernel, user, session, through, reworded):
    with user.local("cli"):
        later = reworded.job.model_copy(update={"title": "The blog"})
        JobJournal(kernel.resolve(SessionCrud)).ask(session, later, by="heinzel", after_reading=True)
    assert [ask.job.title for ask in through("jobs").asks] == ["The blog"]
    with pytest.raises(HeinzelError, match="not open any more"):
        answer(through, reworded)


def test_a_question_about_a_job_goes_with_the_job(through, reworded, saved):
    through("remove-job", job_id=saved.job_id)
    assert through("jobs").asks == []
    with pytest.raises(HeinzelError, match="not open any more"):
        answer(through, reworded)


def test_what_a_new_heinzel_may_use_comes_with_the_same_press(kernel, user, session, through):
    with user.local("cli"):
        asked = CLOCK.model_copy(update={"access": CALENDAR})
        ask = JobJournal(kernel.resolve(SessionCrud)).ask(session, asked, by="heinzel")
    after = answer(through, ask)
    assert through("jobs", session=after.created).access == CALENDAR
    assert through("jobs").access == Access()


# What it may use -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("way", ["cli", "api-bearer", "mcp-stdio", "daemon", "self-chat"])
def test_a_yes_from_anywhere_but_the_app_is_none(through, asked, way):
    with pytest.raises(HeinzelError):
        answer(through, asked, way=way)
    assert through("jobs").access == Access()


@pytest.mark.parametrize("way", ["web-session", "web-device"])
def test_what_it_may_use_counts_after_the_press_until_it_is_taken_back(through, asked, saved, way):
    assert (through("jobs").access, asked.has, asked.by) == (Access(), Access(), "person")
    after = answer(through, asked, way=way)
    assert (after.access, after.asks, after.created) == (CALENDAR, [], None)
    answer(through, asked, way=way)  # the reply was lost and the app sends the press again
    with pytest.raises(HeinzelError, match="so already"):
        through("ask-access", access=CALENDAR)
    taken = through("take-access", way="cli")
    assert (taken.access, [view.state for view in taken.jobs]) == (Access(), ["on"])


def test_a_yes_to_another_text_is_refused(through, asked):
    with pytest.raises(HeinzelError, match="not the text you saw"):
        through("answer-ask", ask_id=asked.ask_id, digest="0" * 64, yes=True)
    assert through("ask-access", access=CALENDAR).ask_id == asked.ask_id  # the same question is one
    changed = through("ask-access", access=Access(may=[MayRead(data="work-items")]))
    with pytest.raises(HeinzelError, match="not open any more"):
        answer(through, asked)
    assert [ask.ask_id for ask in through("jobs").asks] == [changed.ask_id]


def test_it_reads_or_it_works_in_a_folder_and_not_both():
    with pytest.raises(ValidationError, match="either"):
        Access(may=[MayRead(data="calendar"), MayFolder(folder="/Users/pip/blog")])


def test_a_folder_that_is_not_there_is_refused_before_there_is_a_question(through):
    with pytest.raises(HeinzelError, match=r"is not there|need the fence of macOS|only ask you yourself on a Mac"):
        through("ask-access", access=Access(may=[MayFolder(folder="/Users/pip/blog")]))


@pytest.mark.parametrize("folder", ["blog", "~pip/blog", "../blog", "~", "/blog\n", ""])
def test_a_folder_is_a_full_path_or_in_the_home_folder(folder):
    with pytest.raises(ValidationError):
        MayFolder(folder=folder)


def test_the_times_mean_the_workspace_s_zone(through, monkeypatch):
    monkeypatch.setenv("TZ", "Pacific/Auckland")
    assert through("jobs").zone == "Pacific/Auckland"


def test_an_open_question_counts_as_waiting_for_the_person(kernel, user, through, asked):
    def listed():
        with user.local("cli"):
            [one] = kernel.resolve(SessionCrud).listing().sessions
        return one.waiting_count, one.activity

    assert listed() == (1, "waiting_for_you")
    answer(through, asked)
    assert listed() == (0, "idle")


def test_a_message_of_a_run_names_it(kernel, user, session, through, saved):
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, meant_for=now, started_at=now, outcome="running")
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        crud.accept(session, MessageRequest(request_id="hello", text="Hello"))
        JobJournal(crud).start_run(session, began, LONG)
        crud.accept(session, MessageRequest(request_id="run-1", text="Look."))
        hello, look = crud.snapshot(session).messages
    assert hello.job_run is None
    assert look.job_run.model_dump() == {
        "run_id": "run-1", "job_id": JOB.job_id, "title": JOB.title, "meant_for": now, "outcome": "running",
    }  # fmt: skip


def test_the_role_is_kept(through):
    assert through("set-role", role="Looks after my blog.\u200b ").role == "Looks after my blog."
    assert through("jobs").role == "Looks after my blog."


def test_a_run_begins_once(kernel, user, session, through, saved):
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, meant_for=now, started_at=now, outcome="running")
    with user.local("cli"):
        journal = JobJournal(kernel.resolve(SessionCrud))
        assert journal.start_run(session, began, LONG) == JOB
        assert journal.start_run(session, began, LONG) is None
        assert through("jobs").jobs[0].last_run == began
        done = began.model_copy(update={"outcome": "done", "report": "All is well."})
        journal.end_run(session, done)
    assert through("job-run", run_id="run-1") == done
    assert through("job-runs", job_id=JOB.job_id) == [done]


def test_a_run_that_was_cut_off_is_not_known(kernel, user, session, through, saved):
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, started_at=long_ago, outcome="running")
    with user.local("cli"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, LONG)
    [cut] = through("job-runs", job_id=JOB.job_id)
    assert (cut.outcome, "not known" in cut.reason) == ("failed", True)


def test_a_run_begins_only_for_a_job_that_is_on(kernel, user, session, through, saved):
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, started_at=now, outcome="running")
    through("pause-job", job_id=JOB.job_id)
    with user.local("cli"), pytest.raises(HeinzelError, match="paused"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, LONG)
    through("remove-job", job_id=JOB.job_id)
    with user.local("cli"), pytest.raises(HeinzelError, match="no such job"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, LONG)
    assert through("job-runs", job_id=JOB.job_id) == []


@pytest.mark.parametrize("known", [True, False])
def test_what_somebody_approved_before_it_had_a_new_field_stays_approved(kernel, user, session, asked, known):
    """What a later hz adds is not in the stored text, whose own digest the person's press named."""
    fields = asked.model_dump(mode="json")
    del fields["access"]["may"][0]["kind"]
    fields["access"]["may"][0] |= {"kind": "read"} if known else {"kind": "read", "data": "mail"}
    fields |= {"ask_id": "ask-older", "digest": digest_of(fields["access"]) if known else asked.digest}
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        with crud.repository.control_writer(session) as writer:
            body = immutable_body(writer, "job-ask", fields, control=True).model_dump(mode="json")
            said = {"digest": fields["digest"], "about": "access", "origin": "web-session"}
            writer.append(ASKED, key="ask-older", data=body | said)
            writer.append(ANSWERED, key="ask-older", data={"yes": True, **said})
        if known:
            assert JobJournal(crud).access(session) == CALENDAR
        else:
            with pytest.raises(HeinzelError, match="not what was asked"):
                JobJournal(crud).access(session)


def test_the_limit_of_a_day_is_an_amount_or_the_word_none(through, saved):
    del saved
    assert through("limit-jobs", usd="2.50").limit.usd == 2.5
    with pytest.raises((HeinzelError, ValidationError, TypeError)):
        through("limit-jobs")  # else a look at the command's name would take the limit away
    for wrong in ("0", "0.00", "-1", "", "1e3", "nan", "many"):  # to use nothing is a pause, not "no limit"
        with pytest.raises((HeinzelError, ValidationError)):
            through("limit-jobs", usd=wrong)
    assert through("jobs").limit.usd == 2.5
    for who in ({"way": "mcp-stdio", "caller": "agent"}, {"caller": "local-agent"}):
        with pytest.raises(HeinzelError):
            through("limit-jobs", usd="5", **who)
        with pytest.raises(HeinzelError):
            through("go-on", **who)
    assert through("limit-jobs", usd="none").limit.usd is None


def test_more_for_a_day_waits_for_a_press_in_the_app(through, saved, kernel, user, session):
    del saved
    with user.local("cli"):
        JobTools(kernel.resolve(SessionCrud), session, None).dispatch("day_limit", {"usd": 5})
    [ask] = through("jobs").asks
    assert (ask.day.usd, ask.state, ask.by) == (5, "open", "heinzel")
    for who in ({"way": "cli"}, {"way": "api-bearer", "caller": "token"}, {"caller": "heinzel"}):
        with pytest.raises(HeinzelError):
            answer(through, ask, **who)
    assert through("jobs").limit.usd == 1
    after = answer(through, ask)
    assert (after.limit.usd, after.asks, after.created) == (5, [], None)


@pytest.mark.parametrize("level", [None, "thorough"])
def test_an_hz_of_before_there_were_levels_reads_a_job_all_the_same(kernel, user, session, through, level):
    """It forbids fields it doesn't know, and one job it can't read stops them all; so the level stands beside."""
    known = {"job_id", "title", "task", "when", "tell", "today"}
    [view] = through("save-job", task=TASK, title=TITLE, thinking=level).jobs
    assert view.job.thinking == level
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        [kept] = [event for event in crud.repository.control_read(session).events if event.kind == "job.saved"]
        assert crud.read_body(session, kept).keys() == known
        assert kept.data.get("thinking") == level
        ask = JobJournal(crud).ask(session, CLOCK, by="heinzel")
        [asked] = [event for event in crud.repository.control_read(session).events if event.kind == ASKED]
        body = crud.read_body(session, asked)
    assert body["heinzel"]["jobs"][0].keys() == known
    assert digest_of(body["heinzel"]) == body["digest"] == ask.digest
    assert "day" not in body


def test_a_process_from_before_there_were_levels_saves_and_reads_jobs(kernel, user, session, through, monkeypatch):
    """Its files were replaced: it holds the old record of a job, and loads the new journal (ADR 0180)."""
    fields = {name: (each.annotation, each) for name, each in HeinzelJob.model_fields.items() if name != "thinking"}
    old = create_model("HeinzelJob", __base__=HeinzelJob.__base__, **fields)
    through("save-job", task=TASK, title=TITLE, thinking="thorough")
    monkeypatch.setattr(_job_journal, "HeinzelJob", old)
    with user.local("cli"):
        journal = JobJournal(kernel.resolve(SessionCrud))
        [before] = journal.standing(session).jobs
        journal.save(session, before.job.model_copy(update={"task": "Say it in one line."}))
        [after] = journal.standing(session).jobs
        digest_of(after.job)
    assert (after.job.job_id, after.job.task) == (before.job.job_id, "Say it in one line.")
