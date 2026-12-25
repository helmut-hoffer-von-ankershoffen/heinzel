"""Who gives a Heinzel a job, who says yes to it, and what stands afterwards (ADR 0194)."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel import Prompter
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._job_journal import JobJournal, digest_of
from heinzel.modules.heinzel._job_models import (
    CommandAnswer,
    HeinzelJob,
    JobCommand,
    JobRun,
    JobWhen,
    MayCommands,
    MayRead,
    Move,
)
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
LOOK = JobCommand(
    says="Whether the pages answer",
    argv=["blog", "status", "--all pages", "{today}"],
    reading="200 is good.",
    codes=[0, 1],
    keep=["stale", "due.items"],
)
JOB = HeinzelJob(
    job_id="look-after-my-blog",
    title="Look after my blog",
    task="Say whether the blog is well.",
    when=JobWhen(times=["08:00"]),
    may=[MayCommands(folder="/Users/pip/blog", commands=[LOOK])],
)


def FIVE(_job):  # noqa: N802 - a constant that happens to be asked
    """How long the job may take."""
    return timedelta(minutes=5)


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

    def call(name, /, way="web-session", caller="person", **arguments):
        identity = CallIdentity(user.owner(), way, "someone", "hz", ALL)
        with user.using(identity), calling(Caller(caller, way, attended=True)):
            return run(kernel, name, session_id=session, **arguments)

    return call


@pytest.fixture
def asked(through):
    return through("ask-job", job=JOB, why="It was down on Monday.")


def answer(through, ask, *, yes=True, **who):
    return through("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=yes, **who)


def test_a_job_waits_until_the_person_says_yes(through, asked):
    [waiting] = through("jobs").jobs
    assert (waiting.state, waiting.next_run, waiting.open_ask, asked.by) == ("waiting", None, asked, "person")
    assert asked.approved is None
    after = answer(through, asked)
    [on] = after.jobs
    assert (on.job, on.state, on.open_ask, after.asks) == (JOB, "on", None, [])
    assert on.next_run is not None
    assert on.next_run.astimezone().strftime("%H:%M") == "08:00"


@pytest.mark.parametrize("way", ["api-bearer", "mcp-stdio", "daemon", "self-chat", "cli"])
def test_a_yes_from_anywhere_but_the_app_or_a_terminal_is_none(through, asked, way):
    with pytest.raises(HeinzelError):
        answer(through, asked, way=way)
    assert [job.state for job in through("jobs").jobs] == ["waiting"]


@pytest.mark.parametrize("caller", ["heinzel", "local-agent", "token", "daemon"])
@pytest.mark.parametrize("name", ["answer-ask", "pause-job", "remove-job", "ask-job", "set-role", "run-job-now"])
def test_no_agent_changes_a_job_even_with_the_app_s_session(through, asked, name, caller):
    arguments = {
        "answer-ask": {"ask_id": asked.ask_id, "digest": asked.digest, "yes": True},
        "ask-job": {"job": JOB},
        "set-role": {"role": "Everything"},
    }.get(name, {"job_id": JOB.job_id})
    with pytest.raises(HeinzelError, match="no agent does it for you"):
        through(name, caller=caller, **arguments)


class _Terminal(Prompter):
    interactive = True

    def __init__(self, said: str) -> None:
        self.said, self.shown = said, []

    def read(self, prompt, *, secret=False):
        return self.said

    def show(self, renderable):
        self.shown.append(str(renderable))


@pytest.mark.parametrize(("said", "state"), [("y", "on"), ("n", "waiting"), ("", "waiting")])
def test_a_person_at_a_terminal_sees_every_word_and_confirms(kernel, through, asked, said, state):
    terminal = _Terminal(said)
    kernel.bind(Prompter, terminal)
    if state == "on":
        answer(through, asked, way="cli")
    else:
        with pytest.raises(HeinzelError, match="Nothing was approved"):
            answer(through, asked, way="cli")
    assert [job.state for job in through("jobs").jobs] == [state]
    command = "blog status '--all pages' '{today}'"
    for word in (JOB.task, "/Users/pip/blog", command, "0, 1", "stale, due.items", LOOK.reading, asked.why):
        assert word in terminal.shown[0]


def test_a_yes_to_another_text_is_refused(through, asked):
    with pytest.raises(HeinzelError, match="not the text you saw"):
        through("answer-ask", ask_id=asked.ask_id, digest="0" * 64, yes=True)
    changed = through("ask-job", job=JOB.model_copy(update={"task": "Say hello."}))
    with pytest.raises(HeinzelError, match="not open any more"):
        answer(through, asked)
    assert [ask.ask_id for ask in through("jobs").asks] == [changed.ask_id]


def test_the_approved_job_goes_on_until_its_change_is_approved(through, asked):
    answer(through, asked)
    more = JOB.model_copy(update={"may": [*JOB.may, *JOB.may]})
    ask = through("ask-job", job=more)
    [job] = through("jobs").jobs
    assert (job.job, job.state, ask.approved, job.open_ask) == (JOB, "on", JOB, ask)
    assert answer(through, ask, yes=False).jobs[0].job == JOB
    assert answer(through, through("ask-job", job=more)).jobs[0].job == more


def test_the_same_question_twice_is_one_and_an_approved_job_is_not_asked_again(through, asked):
    assert through("ask-job", job=JOB, why="It was down on Monday.").ask_id == asked.ask_id
    answer(through, asked)
    answer(through, asked)  # the reply was lost and the app sends the press again
    with pytest.raises(HeinzelError, match="approved just like this"):
        through("ask-job", job=JOB)


def test_no_ends_the_question_and_leaves_no_job(through, asked):
    after = answer(through, asked, yes=False)
    assert (after.jobs, after.asks) == ([], [])


def test_pause_resume_and_remove(through, asked):
    answer(through, asked)
    [paused] = through("pause-job", way="api-bearer", job_id=JOB.job_id).jobs
    assert (paused.state, paused.next_run) == ("paused", None)
    with pytest.raises(HeinzelError, match="Only a press"):
        through("resume-job", way="api-bearer", job_id=JOB.job_id)
    assert through("resume-job", job_id=JOB.job_id).jobs[0].state == "on"
    assert through("remove-job", way="api-bearer", job_id=JOB.job_id).jobs == []
    with pytest.raises(HeinzelError, match="no such job"):
        through("resume-job", job_id=JOB.job_id)


def test_a_restored_heinzel_starts_with_its_jobs_paused(through, asked, kernel, user, session):
    answer(through, asked)
    with user.local("cli"):
        kernel.resolve(SessionCrud).retire(session, "retire")
    [job] = through("jobs").jobs
    assert (job.next_run, job.problem) == (None, "This Heinzel is retired.")
    with pytest.raises(HeinzelError, match="retired"):
        through("resume-job", job_id=JOB.job_id)
    with user.local("cli"):
        kernel.resolve(SessionCrud).retire(session, "restore", retired=False)
    assert through("jobs").jobs[0].state == "paused"
    assert through("resume-job", job_id=JOB.job_id).jobs[0].state == "on"


@pytest.mark.parametrize(
    "may",
    [
        MayCommands(folder="/Users/pip/blog\u202e", commands=[LOOK]),
        MayCommands(folder="/Users/pip/blog", commands=[LOOK.model_copy(update={"argv": ["blog", "a\u200bb"]})]),
    ],
)
def test_a_command_with_a_character_nobody_sees_is_refused(through, may):
    with pytest.raises(HeinzelError, match="nobody sees"):
        through("ask-job", job=JOB.model_copy(update={"may": [may]}))


def test_a_folder_in_the_home_folder_is_kept_as_its_real_path(through, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "sites" / "blog").mkdir(parents=True)
    (tmp_path / "blog").symlink_to(tmp_path / "sites" / "blog")
    ask = through("ask-job", job=JOB.model_copy(update={"may": [MayCommands(folder="~/blog", commands=[LOOK])]}))
    real = str((tmp_path / "sites" / "blog").resolve())
    assert [may.folder for may in ask.job.may] == [real]
    assert ask.digest == digest_of(ask.job)
    now = answer(through, ask)
    assert ([may.folder for may in now.jobs[0].job.may], now.home) == ([real], str(tmp_path))


@pytest.mark.parametrize("folder", ["blog", "~pip/blog", "../blog", "~", "/blog\n", ""])
def test_a_folder_is_a_full_path_or_in_the_home_folder(folder):
    with pytest.raises(ValidationError):
        MayCommands(folder=folder, commands=[LOOK])


@pytest.mark.parametrize(
    "wrong",
    [{"codes": []}, {"codes": [256]}, {"codes": [True]}, {"keep": ["due..items"]}, {"keep": [""]}, {"argv": []}],
)
def test_a_command_says_exactly_what_counts_as_its_answer(wrong):
    with pytest.raises(ValidationError):
        JobCommand.model_validate({**LOOK.model_dump(), **wrong})
    assert (JobCommand(says="x", argv=["x"]).codes, JobCommand(says="x", argv=["x"]).keep) == ([0], [])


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


def test_a_message_of_a_run_names_it(kernel, user, session, through, asked):
    answer(through, asked)
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, meant_for=now, started_at=now, outcome="running")
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        crud.accept(session, MessageRequest(request_id="hello", text="Hello"))
        JobJournal(crud).start_run(session, began, FIVE)
        crud.accept(session, MessageRequest(request_id="run-1", text="Look."))
        hello, look = crud.snapshot(session).messages
    assert hello.job_run is None
    assert look.job_run.model_dump() == {
        "run_id": "run-1", "job_id": JOB.job_id, "title": JOB.title, "meant_for": now, "outcome": "running",
    }  # fmt: skip


def test_the_role_is_kept(through):
    assert through("set-role", role="Looks after my blog.\u200b ").role == "Looks after my blog."
    assert through("jobs").role == "Looks after my blog."


def test_a_move_is_stored_and_shown_but_not_done_yet(kernel, user, session, through):
    with user.local("cli"):
        ask = JobJournal(kernel.resolve(SessionCrud)).ask(session, Move(workspace="Studio"), by="heinzel")
    assert through("jobs").asks == [ask]
    with pytest.raises(HeinzelError, match="can't do this yet"):
        answer(through, ask)
    assert answer(through, ask, yes=False).asks == []


def test_a_run_begins_once_and_keeps_its_raw_answers(kernel, user, session, through, asked):
    answer(through, asked)
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, meant_for=now, started_at=now, outcome="running")
    many = '"\u20ac' * 60_000
    said = CommandAnswer(says=LOOK.says, command="blog status", outcome="answered", exit_code=0, output=many)
    with user.local("cli"):
        journal = JobJournal(kernel.resolve(SessionCrud))
        assert journal.start_run(session, began, FIVE) == JOB
        assert journal.start_run(session, began, FIVE) is None
        assert through("jobs").jobs[0].last_run == began
        done = began.model_copy(update={"outcome": "done", "report": "All is well.", "answers": [said]})
        journal.end_run(session, done)
    assert through("job-run", run_id="run-1") == done
    assert through("job-runs", job_id=JOB.job_id) == [done.model_copy(update={"answers": []})]


def test_a_run_that_was_cut_off_is_not_known(kernel, user, session, through, asked):
    answer(through, asked)
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, started_at=long_ago, outcome="running")
    with user.local("cli"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, FIVE)
    [cut] = through("job-runs", job_id=JOB.job_id)
    assert (cut.outcome, "not known" in cut.reason) == ("failed", True)


def test_a_run_begins_only_with_a_yes_that_still_stands(kernel, user, session, through, asked):
    now = datetime.now(UTC)
    began = JobRun(run_id="run-1", job_id=JOB.job_id, started_at=now, outcome="running")
    with user.local("cli"), pytest.raises(HeinzelError, match="Nobody has said yes"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, FIVE)
    answer(through, asked)
    through("pause-job", job_id=JOB.job_id)
    with user.local("cli"), pytest.raises(HeinzelError, match="paused"):
        JobJournal(kernel.resolve(SessionCrud)).start_run(session, began, FIVE)
    assert through("job-runs", job_id=JOB.job_id) == []


@pytest.mark.parametrize("known", [True, False])
def test_a_job_somebody_approved_before_it_had_a_new_field_stays_approved(kernel, user, session, asked, known):
    """What a later hz adds is not in the stored text, whose own digest the person's press named."""
    fields = asked.model_dump(mode="json")
    del fields["job"]["minutes"]
    fields |= {"ask_id": "ask-older", "digest": digest_of(fields["job"]) if known else asked.digest}
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        with crud.repository.control_writer(session) as writer:
            body = immutable_body(writer, "job-ask", fields, control=True).model_dump(mode="json")
            said = {"digest": fields["digest"], "job_id": JOB.job_id, "origin": "web-session"}
            writer.append(ASKED, key="ask-older", data=body | said)
            writer.append(ANSWERED, key="ask-older", data={"yes": True, **said})
        if known:
            assert JobJournal(crud).approved(session, JOB.job_id) == JOB
        else:
            with pytest.raises(HeinzelError, match="not what was asked"):
                JobJournal(crud).approved(session, JOB.job_id)


def test_a_program_with_a_folder_is_refused_when_it_is_asked(through):
    command = LOOK.model_copy(update={"argv": ["/usr/local/bin/blog", "status"]})
    job = JOB.model_copy(update={"may": [MayCommands(folder="/Users/pip/blog", commands=[command])]})
    with pytest.raises(HeinzelError, match="without a folder"):
        through("ask-job", job=job)


def test_a_job_with_commands_and_your_data_is_refused_for_its_run_could_not_read_them(through):
    job = JOB.model_copy(update={"may": [*JOB.may, MayRead(data="work-items")]})
    with pytest.raises(HeinzelError, match="two jobs"):
        through("ask-job", job=job)
