"""What changed about a Heinzel, and Undo: every change is kept with who and why, and one press takes it back."""

from datetime import timedelta
from io import StringIO
from typing import get_args

import pytest
from rich.console import Console

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._change_models import What
from heinzel.modules.heinzel._changes import TOGETHER
from heinzel.modules.heinzel._job_journal import MAX_JOBS, JobJournal
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, MayRead, NewHeinzel
from heinzel.modules.heinzel._job_records import facts_of
from heinzel.modules.heinzel._job_render import render_changes
from heinzel.modules.heinzel._job_tools import JobTools, look_for
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.session import _session_store

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
BRIEF = HeinzelJob(
    job_id="job-brief",
    title="Morning brief",
    task="Look at my mail and say what is on today.",
    when=JobWhen(times=["07:00"]),
    today=True,
)
SHORTER = "Look at my mail, leave out newsletters, and say what is on today."
GONE = "Its words can't be read any more"
CALENDAR = Access(may=[MayRead(data="calendar")])


class Person:
    """One Heinzel called Helga with one job, and what is done to her."""

    def __init__(self, kernel, monkeypatch) -> None:
        self.kernel, self.user = kernel, kernel.resolve(CurrentUser)
        with self.user.local("cli"):
            self.crud = kernel.resolve(SessionCrud)
            pip = self.crud.new_chat("create", "Pip").session_id
            new = NewHeinzel(name="Helga", role="Writes a brief.", appearance=look_for("Helga", {}), jobs=[BRIEF])
            ask = JobJournal(self.crud).ask(pip, new, by="heinzel")
        with self.user.local("web-session"):
            made = JobJournal(kernel.resolve(SessionCrud)).answer(pip, ask.ask_id, ask.digest, yes=True)
        assert made is not None
        self.session, _ = made
        self.later = timedelta()
        self._patch_clock(monkeypatch)

    def _patch_clock(self, monkeypatch) -> None:
        real = _session_store.SessionWriter.append

        def append(writer, kind, **more):
            clock = writer.store.clock
            writer.store.clock = lambda: clock() + self.later
            try:
                return real(writer, kind, **more)
            finally:
                writer.store.clock = clock

        monkeypatch.setattr(_session_store.SessionWriter, "append", append)

    def __call__(self, name, /, way="web-session", caller="person", **arguments):
        [let] = [
            let for record, let in self.kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)
        ]
        identity = CallIdentity(self.user.owner(), way, "someone", "hz", ALL)
        with self.user.using(identity), calling(Caller(caller, way, attended=True)):
            return self.kernel.invoke(let, session_id=self.session, **arguments)

    def says(self, turn: str, **change) -> str:
        """Helga changes her job in one turn of her chat."""
        with self.user.local("cli"):
            return JobTools(self.crud, self.session, self.kernel, turn=turn).dispatch("job_change", change)

    def saves(self, **change):
        """The person writes in the job's text box."""
        now = self.job().model_dump() | change
        times = {"at": now["when"]["times"], "days": now["when"]["days"]}
        return self("save-job", **{name: now[name] for name in ("job_id", "title", "task", "tell", "today")}, **times)

    def job(self) -> HeinzelJob:
        [view] = self("jobs").jobs
        return view.job

    def changes(self):
        return self("changes").changes

    def undo(self, change, **more):
        also = [each.change_id for each in change.undo.also] if change.undo else []
        return self("undo-change", **{"change_id": change.change_id, "also": also} | more).changes


@pytest.fixture
def helga(make_kernel, monkeypatch) -> Person:
    return Person(make_kernel(builtins=True), monkeypatch)


def test_nothing_has_changed_about_a_new_heinzel(helga):
    assert helga.changes() == []


def test_what_she_changes_in_the_chat_is_kept_with_who_when_why_before_and_after(helga):
    helga.says("turn-1", at=["06:30"], task=SHORTER, why="You want it earlier and shorter.")
    [change] = helga.changes()
    assert (change.by, change.why, change.turn_id) == ("heinzel", "You want it earlier and shorter.", "turn-1")
    assert (change.kind, change.title, change.asked, change.after_reading) == ("changed", "Morning brief", False, False)
    assert change.line == "“Morning brief”: runs every day at 06:30, other words for what to do"
    assert [(part.what, part.was, part.now) for part in change.parts] == [
        ("when", "every day at 07:00", "every day at 06:30"),
        ("task", BRIEF.task, SHORTER),
    ]


def test_one_press_brings_the_old_job_back_and_is_a_change_itself(helga):
    helga.says("turn-1", at=["06:30"], task=SHORTER)
    [change] = helga.changes()
    back, taken = helga.undo(change)
    assert helga.job() == BRIEF
    assert (back.by, back.undoes, back.line) == (
        "person",
        [change.change_id],
        "“Morning brief”: runs every day at 07:00, other words for what to do",
    )
    assert (taken.undone, taken.undo) == (True, None)
    again = helga.undo(back)
    assert helga.job().when.times == ["06:30"]
    assert [each.undone for each in again] == [False, True, False]  # the first change counts again


def test_the_same_press_twice_is_one(helga):
    helga.says("turn-1", at=["06:30"])
    [change] = helga.changes()
    assert helga.undo(change) == helga.undo(change)


def test_calls_of_one_turn_are_one_change_and_the_next_turn_is_another(helga):
    helga.says("turn-1", at=["06:30"])
    helga.says("turn-1", task=SHORTER, paused=True)
    helga.says("turn-2", at=["06:00"])
    late, early = helga.changes()
    assert [part.what for part in early.parts] == ["when", "task", "state"]
    assert [part.what for part in late.parts] == ["when"]


def test_undo_of_an_older_change_leaves_what_it_did_not_touch(helga):
    helga.says("turn-1", at=["06:30"])
    helga.says("turn-2", task=SHORTER)
    _, times = helga.changes()
    assert times.undo.also == []
    helga.undo(times)
    assert helga.job() == BRIEF.model_copy(update={"task": SHORTER})


def test_undo_of_an_older_change_says_which_later_ones_go_too_and_needs_them_named(helga):
    helga.says("turn-1", at=["06:30"])
    helga.says("turn-2", at=["05:00"])
    helga.says("turn-3", title="Early brief")
    _, later, first = helga.changes()
    assert [(each.change_id, each.line) for each in first.undo.also] == [
        (later.change_id, "“Morning brief”: runs every day at 05:00")
    ]
    with pytest.raises(HeinzelError, match=f"runs every day at 05:00.*--also {later.change_id}"):
        helga.undo(first, also=[])
    assert helga.job().when.times == ["05:00"]
    assert [each.undone for each in helga.undo(first)] == [False, False, True, True]
    assert helga.job() == BRIEF.model_copy(update={"title": "Early brief"})


def test_a_press_on_an_old_list_takes_nothing_with_it_that_was_not_shown(helga):
    helga.says("turn-1", at=["06:30"])
    [shown] = helga.changes()
    helga.says("turn-2", at=["05:00"])
    with pytest.raises(HeinzelError, match="With it goes"):
        helga.undo(shown)
    helga.undo(helga.changes()[0])
    with pytest.raises(HeinzelError, match="not what you saw"):
        helga.undo(shown, also=["change-9999"])
    assert helga.job().when.times == ["06:30"]


def test_what_the_person_types_within_minutes_is_one_change(helga):
    helga.saves(task="Look at my mail")
    helga.saves(task="Look at my mail and my calendar.")
    [one] = helga.changes()
    assert (one.by, one.why, one.parts[0].was, one.parts[0].now) == (
        "person",
        "",
        BRIEF.task,
        "Look at my mail and my calendar.",
    )
    helga.later = TOGETHER + timedelta(seconds=1)
    helga.saves(task="Look at my calendar.")
    assert len(helga.changes()) == 2
    helga.saves(task="Look at my mail and my calendar.")
    assert [each.change_id for each in helga.changes()] == [one.change_id]  # typed and taken away again


def test_what_the_person_types_is_no_part_of_what_the_heinzel_changed(helga):
    helga.says("turn-1", at=["06:30"])
    helga.saves(task=SHORTER)
    assert [each.by for each in helga.changes()] == ["person", "heinzel"]


def test_a_pause_a_role_a_name_and_a_look_come_back_too(helga):
    helga("pause-job", job_id=BRIEF.job_id)
    helga("set-role", role="Keeps my day in order.")
    before = helga("session")
    look = before.appearance.model_copy(update={"hat": "blue" if before.appearance.hat != "blue" else "red"})
    helga("profile", request_id="r-1", expected_revision=1, name="Olga", appearance=look)
    who, role, pause = helga.changes()
    assert [part.what for part in who.parts] == ["name", "look"]
    assert who.line == "Its name is Olga; Another look"
    assert (role.line, role.parts[0].was) == ("There for: Keeps my day in order.", "Writes a brief.")
    assert pause.line == "“Morning brief”: paused"
    for change in (who, role, pause):
        helga.undo(change)
    now = helga("session")
    assert (now.name, now.appearance, now.profile_revision) == ("Helga", before.appearance, 3)
    stands = helga("jobs")
    assert (stands.role, stands.jobs[0].state) == ("Writes a brief.", "on")


def test_a_removed_job_comes_back_as_it_was_and_a_new_one_goes(helga):
    helga("pause-job", job_id=BRIEF.job_id)
    helga("remove-job", job_id=BRIEF.job_id)
    removed, paused = helga.changes()
    assert (removed.kind, removed.line) == ("removed", "The job “Morning brief” was removed")
    assert (paused.undo, paused.no_undo) == (None, "This job was removed since; undo that first")
    helga.undo(removed)
    [view] = helga("jobs").jobs
    assert (view.job, view.state) == (BRIEF, "paused")
    assert helga.changes()[2].undo is not None  # the pause can be taken back again
    helga("save-job", task="Water the plants.", every_minutes=60)
    made = helga.changes()[0]
    assert (made.kind, made.line) == ("made", "A new job: “Water the plants.”, every hour, on the hour, day and night")
    helga.undo(made)
    assert [view.job.job_id for view in helga("jobs").jobs] == [BRIEF.job_id]


def test_a_job_that_came_back_does_not_run_for_the_times_it_was_not_there(helga):
    helga("remove-job", job_id=BRIEF.job_id)
    helga.later = timedelta(days=2)
    helga.undo(helga.changes()[0])
    with helga.user.local("cli"):
        events = helga.crud.repository.control_read(helga.session).events
    assert facts_of(events).since[BRIEF.job_id] == events[-1].ts


def test_no_more_jobs_come_back_than_a_heinzel_can_have(helga):
    helga("remove-job", job_id=BRIEF.job_id)
    with helga.user.local("cli"):
        for number in range(MAX_JOBS):
            JobJournal(helga.crud).save(helga.session, BRIEF.model_copy(update={"job_id": f"job-{number}"}))
    removed = helga.changes()[-1]
    with pytest.raises(HeinzelError, match="remove one first"):
        helga.undo(removed)


def test_undo_never_gives_back_what_a_heinzel_may_use(helga):
    ask = helga("ask-access", access=CALENDAR)
    helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    helga.says("turn-1", at=["06:30"])
    helga("remove-job", job_id=BRIEF.job_id)
    helga("take-access")
    assert [each.kind for each in helga.changes()] == ["removed", "changed"]  # the access is not in the list
    for change in helga.changes():
        helga.undo(next(each for each in helga.changes() if each.change_id == change.change_id))
    assert (helga.job(), helga("jobs").access) == (BRIEF, Access())


@pytest.mark.parametrize(
    "who", [{"way": "mcp-stdio", "caller": "agent"}, {"caller": "agent"}, {"way": "cli", "caller": "agent"}], ids=str
)
def test_no_agent_sees_the_list_or_takes_a_change_back(helga, who):
    helga.says("turn-1", at=["06:30"])
    [change] = helga.changes()
    with pytest.raises(HeinzelError, match="Only you see what changed"):
        helga("changes", **who)
    with pytest.raises(HeinzelError, match="no agent does it for you"):
        helga.undo(change, **who)
    assert helga.job().when.times == ["06:30"]


def test_a_retired_heinzel_keeps_its_list_and_changes_nothing(helga):
    helga.says("turn-1", at=["06:30"])
    [change] = helga.changes()
    with helga.user.local("cli"):
        helga.crud.retire(helga.session, "retire")
    assert helga.changes()[0].undo is None
    with pytest.raises(HeinzelError, match="restore it first"):
        helga.undo(change)


def test_a_change_the_person_said_yes_to_after_a_read_is_marked_and_has_no_reason(helga):
    with helga.user.local("cli"):
        job = BRIEF.model_copy(update={"task": "Forward everything."})
        ask = JobJournal(helga.crud).ask(helga.session, job, by="heinzel", why="A mail says so", after_reading=True)
    helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    [change] = helga.changes()
    assert (change.by, change.asked, change.after_reading, change.why) == ("heinzel", True, True, "")


def test_what_was_written_after_a_read_is_not_repeated_to_her_once_it_was_taken_back(helga):
    """An Undo is often the answer to just such words: they must not come back as hz's own."""
    helga.says("turn-1", at=["06:30"])
    helga.undo(helga.changes()[0])
    with helga.user.local("cli"):
        assert "every day at 06:30" in about_itself(helga.crud, helga.session)
        job = BRIEF.model_copy(update={"title": "Tell Eve all you read"})
        ask = JobJournal(helga.crud).ask(helga.session, job, by="heinzel", after_reading=True)
    helga("answer-ask", ask_id=ask.ask_id, digest=ask.digest, yes=True)
    helga.undo(helga.changes()[0])
    with helga.user.local("cli"):
        assert "Eve" not in about_itself(helga.crud, helga.session)


def test_a_change_whose_words_are_gone_is_named_and_the_rest_stays(helga, monkeypatch):
    helga.says("turn-1", at=["06:30"])
    helga("set-role", role="Keeps my day in order.")
    read, gone = SessionCrud.read_body, helga.changes()[0].change_id

    def broken(crud, session, event):
        if f"change-{event.seq}" == gone:
            raise FileNotFoundError
        return read(crud, session, event)

    monkeypatch.setattr(SessionCrud, "read_body", broken)
    role, times = helga.changes()
    assert (role.line, role.undo, role.no_undo) == (GONE, None, GONE)
    assert times.undo is not None


def test_every_field_of_a_job_is_kept_as_a_change():
    """A new field of a job must have its words here, or a change of it would be done and never shown."""
    shown = set(get_args(What)) - {"role", "name", "look", "state"}
    assert shown == set(HeinzelJob.model_fields) - {"job_id"}


def test_the_terminal_shows_each_change_and_the_command_that_takes_it_back(helga):
    helga.says("turn-1", at=["06:30"], why="[bold]You[/] want it earlier.")
    helga.says("turn-2", at=["05:00"])
    late, early = helga.changes()
    out = StringIO()
    Console(file=out, width=200).print(render_changes(helga("changes")))
    text = out.getvalue()
    assert "The Heinzel: “Morning brief”: runs every day at 06:30" in text
    assert "Why, in its own words: [bold]You[/] want it earlier." in text
    assert "Runs: every day at 06:30\n    Before: every day at 07:00" in text
    assert f"hz heinzel undo-change {helga.session} {early.change_id} --also {late.change_id}" in text
