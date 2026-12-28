"""Three lives a job must fit, each from its time to the report, with made-up data (ADR 0194).

A: the time, once an hour, which reads nothing. B: a private life, with the calendar. C: leading a team, with what
changed in the issue tracker. None of them may depend on which AI thinks.
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Annotated

import pytest
from pydantic import PlainValidator, WithJsonSchema
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from heinzel import CallIdentity, CurrentUser, HeinzelError, Module, Notifications
from heinzel.kernel import Progress
from heinzel.modules.ai.dummy import DummyModels
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, MayRead
from heinzel.modules.heinzel._job_reads import readable, refuse_unable
from heinzel.modules.heinzel._job_runs import JobRuns, job_lets
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from tests.unit.modules.heinzel_job_runs_test import Notices
from tests.unit.modules.user_chat_plugin_test import Models, Plugin, Settings
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})
WORKDAYS = ("mon", "tue", "wed", "thu", "fri")
DINNER = "Dinner with Ada at 19:00. Bring the book."
CHANGED = ["Bo closed 'Payroll export'", "Kim opened 'New front page'"]


def life() -> Module:
    """What hz and its plugins could read of a made-up person."""
    module = Module("life", "Test-only operations over a made-up person's data.")

    @module.operation(private=True, data="calendar", contained=True)
    def day() -> str:
        """Read the day's meetings."""
        return DINNER

    @module.operation(private=True, data="work-items", contained=True)
    def week() -> list[str]:
        """List what changed in the tracker this week."""
        return CHANGED

    @module.operation(private=True, data="documents")
    def find(words: str) -> str:
        """Search the documents of a connected service, which hears the words."""
        return words

    return module


class Life:
    """One Heinzel on the whole kernel, thought for by whatever AI the test names."""

    def __init__(self, kernel) -> None:
        self.kernel, self.user, self.crud = kernel, kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
        self.session = self.crud.new_chat("create", "Pip").session_id
        self.journal, self.notices = JobJournal(self.crud), Notices()
        self.steps: list[tuple[str, dict]] = []
        self.said, self.offered = list[str](), set[str]()
        self.report = "Nothing needs you."

    def model(self, messages, info):
        self.said.append(str(messages[-1].parts[-1].content))
        self.offered |= {tool.name for tool in info.function_tools}
        if self.steps:
            return ModelResponse(parts=[ToolCallPart(*self.steps.pop(0))])
        answer = {"report": "Done", "summary": self.report}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, answer)])

    def run(self, job: HeinzelJob, *reads: str, plugin: object = None, config: object = None):
        """Give the job, say yes to what it reads, and let the service run it at its time."""
        access = Access(may=[MayRead(data=kind) for kind in reads])
        refuse_unable(self.kernel, access)
        with self.user.local("web-session"):
            self.journal.save(self.session, job)
            if reads:
                ask = self.journal.ask(self.session, access, by="person")
                self.journal.answer(self.session, ask.ask_id, ask.digest, yes=True)
        thinks = plugin or Plugin(lambda name: FunctionModel(self.model, model_name=name))
        chat = UserChatService(
            self.crud,
            self.user,
            RunnerSnapshotService(),
            load=lambda: config or Settings(),
            models=Models(thinks) if config is None else None,
            tools_kernel=self.kernel,
        )
        kernel = SimpleNamespace(
            settings=self.kernel.settings,
            lets=self.kernel.lets,
            provides=self.kernel.provides,
            call=self.kernel.call,
            resolve=lambda wanted: (
                self.notices
                if wanted is Notifications
                else SimpleNamespace()
                if wanted is Progress
                else self.kernel.resolve(wanted)
            ),
        )
        runs = JobRuns(kernel, self.crud, chat)
        lets = job_lets(kernel, self.crud, runs)
        with self.user.using(CallIdentity(self.user.owner(), "daemon", "service", "hz", ALL)):
            runs.due(self.session, job.job_id, datetime.now(UTC))
        return lets, self.journal.runs(self.session, job.job_id)[0]


@pytest.fixture
def pip(make_kernel):
    kernel = make_kernel(builtins=True, life=life())
    with kernel.resolve(CurrentUser).local("cli"):
        yield Life(kernel)


HOURLY = HeinzelJob(
    job_id="the-time",
    title="The time",
    task="Say what time it is now.",
    when=JobWhen(every_minutes=60),
    tell="every-time",
)
MORNING = HeinzelJob(
    job_id="my-morning",
    title="My morning",
    task="Look at my day, write what I could answer Ada, and remind me of one thing.",
    when=JobWhen(days=list(WORKDAYS), times=["07:00"]),
)
MONDAY = HeinzelJob(
    job_id="one-to-ones",
    title="Prepare the one-to-ones",
    task="Collect what changed for each person and prepare the week's talks.",
    when=JobWhen(days=["mon"], times=["06:30"]),
)


@pytest.mark.usefixtures("without_commands")
def test_the_time_goes_out_once_an_hour_and_the_run_is_offered_no_tool_but_the_web(pip):
    pip.report = "It is 13:00."
    [let], run = pip.run(HOURLY)
    assert (let.schedule, run.outcome, run.report) == ("0 * * * *", "done", pip.report)
    assert pip.notices.sent == [("The time", "It is 13:00.")]
    assert pip.offered == {"web_fetch"}  # which opens nothing once the run has read something private (ADR 0241)


def test_a_private_morning_needs_no_folder_and_no_press(pip):
    pip.steps = [("mcp__hz__life_day", {}), ("job_tell", {"text": "Take the book for Ada."})]
    pip.report = "Dinner at 19:00. You could answer Ada: “I'll be there, with the book.”"
    [let], run = pip.run(MORNING, "calendar")
    assert (let.schedule, run.outcome, run.report) == ("0 7 * * MON,TUE,WED,THU,FRI", "done", pip.report)
    assert DINNER in pip.said[1]
    assert pip.notices.sent == [("Pip", "Something may need you. Read it in the chat.")]


def test_a_team_s_monday_reads_the_tracker_and_nothing_nobody_approved(pip):
    pip.steps = [("mcp__hz__life_week", {}), ("mcp__hz__life_day", {})]
    pip.report = "Bo: closed the payroll export. Kim: opened the new front page."
    [let], run = pip.run(MONDAY, "work-items")
    assert (let.schedule, run.outcome, run.report) == ("30 6 * * MON", "done", pip.report)
    assert CHANGED[0] in pip.said[1]
    assert "Unknown tool name: 'mcp__hz__life_day'" in pip.said[2]  # what was approved is the list of its tools
    assert not {"mcp__hz__life_day", "mcp__hz__system_bookmark_add"} & pip.offered
    assert DINNER not in str(pip.said)


def test_what_a_heinzel_can_not_read_yet_is_said_when_it_is_asked_for(pip):
    assert {"calendar", "mail", "work-items"} == readable(pip.kernel)
    with pytest.raises(HeinzelError, match="can't read your documents by itself yet"):
        pip.run(MORNING, "calendar", "documents")
    assert pip.journal.standing(pip.session).asks == []


@pytest.mark.parametrize("case", ["hourly", "morning", "monday"])
@pytest.mark.parametrize("access", ["dummy", "claude-code"])
def test_no_case_depends_on_which_ai_thinks(pip, tmp_path, case, access):
    job, *reads = {"hourly": [HOURLY], "morning": [MORNING, "calendar"], "monday": [MONDAY, "work-items"]}[case]
    if access == "dummy":
        _, run = pip.run(job, *reads, plugin=DummyModels())
        report = "42"
    else:
        tells = {"tool": "job_tell", "arguments": {"text": "Look at this."}} if job.tell == "needs-you" else {}
        _, run = pip.run(job, *reads, config=FixtureConfig(fake_claude(tmp_path, **tells)))
        report = "A real recorded reply"
        assert job.task in json.dumps(json.loads((tmp_path / "prompt-input").read_text(encoding="utf-8")))
        assert len(pip.notices.sent) == 1
    # This AI answers at once, without a look at the calendar or the issues it may read, and the run says so.
    assert (run.outcome, run.report) == ("partly" if reads else "done", report)


class Shelf:
    """A kind of argument of an operation's own, which no JSON writer knows."""

    def __init__(self, name: str) -> None:
        self.name = name


def test_a_run_reads_with_an_argument_that_json_does_not_know(make_kernel):
    """The call is written down to say later what could not be read; that must not stop the read itself."""
    module = Module("library", "Test-only operations over a made-up person's documents.")

    @module.operation(private=True, data="documents", contained=True)
    def books(
        shelf: Annotated[
            Shelf,
            PlainValidator(lambda given: given if isinstance(given, Shelf) else Shelf(given)),
            WithJsonSchema({"type": "string"}),
        ],
    ) -> str:
        """List the books of one shelf."""
        return f"Three books on {shelf.name}"

    kernel = make_kernel(builtins=True, library=module)
    with kernel.resolve(CurrentUser).local("cli"):
        reader = Life(kernel)
        reader.steps = [("mcp__hz__library_books", {"shelf": "the left one"})]
        _, run = reader.run(MORNING, "documents")
    assert (run.outcome, run.unread) == ("done", [])
    assert "Three books on the left one" in reader.said[1]
