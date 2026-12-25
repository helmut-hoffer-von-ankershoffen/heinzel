"""Three lives a job must fit, each from the yes to the report, with made-up data (ADR 0194).

A: a watch over a project, with commands. B: a private life, with the calendar and no command. C: leading a team, with
what changed in the issue tracker. None of them may depend on which AI thinks.
"""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from heinzel import CallIdentity, CurrentUser, HeinzelError, Module, Notifications
from heinzel.kernel import Progress
from heinzel.modules.ai.dummy import DummyModels
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobCommand, JobWhen, MayCommands, MayRead
from heinzel.modules.heinzel._job_reads import readable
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

    def run(self, job: HeinzelJob, *, plugin: object = None, config: object = None):
        """Ask through the operation's own check, say yes, and let the service run it at its time."""
        from heinzel.modules.heinzel._job_reads import refuse_unreadable

        refuse_unreadable(self.kernel, job)
        with self.user.local("web-session"):
            ask = self.journal.ask(self.session, job, by="person")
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


def watch(folder) -> HeinzelJob:
    look = [
        JobCommand(
            says="Whether the shop answers", argv=["python3", "-c", "print('shop: 200')"], reading="200 is good."
        ),
        JobCommand(
            says="Orders that wait", argv=["python3", "-c", "print('orders waiting: 12')"], reading="Over 10 is bad."
        ),
    ]
    return HeinzelJob(
        job_id="watch-the-shop",
        title="Watch the shop",
        task="Judge the answers. Report only what is wrong.",
        when=JobWhen(times=["07:25"]),
        may=[MayCommands(folder=str(folder), commands=look)],
        minutes=1,
    )


MORNING = HeinzelJob(
    job_id="my-morning",
    title="My morning",
    task="Look at my day, write what I could answer Ada, and remind me of one thing.",
    when=JobWhen(days=list(WORKDAYS), times=["07:00"]),
    may=[MayRead(data="calendar")],
    minutes=1,
)
MONDAY = HeinzelJob(
    job_id="one-to-ones",
    title="Prepare the one-to-ones",
    task="Collect what changed for each person and prepare the week's talks.",
    when=JobWhen(days=["mon"], times=["06:30"]),
    may=[MayRead(data="work-items")],
    minutes=1,
)


@pytest.fixture
def shop(tmp_path):
    folder = tmp_path / "shop"
    folder.mkdir()
    return folder


def test_a_watch_over_a_project_judges_fixed_commands_and_tells_what_is_wrong(pip, shop):
    pip.steps = [("use_tool", {"name": "job:tell", "arguments": {"text": "12 orders wait in the shop."}})]
    pip.report = "12 orders wait. The shop answers."
    [let], run = pip.run(watch(shop))
    assert (let.schedule, run.outcome, run.report) == ("25 7 * * *", "done", pip.report)
    assert "orders waiting: 12" in pip.said[0]
    assert pip.notices.sent == [("Watch the shop", "12 orders wait in the shop.")]
    assert not any("life" in name for name in pip.offered), "a run with commands reads none of the person's data"


def test_a_private_morning_needs_no_command_no_folder_and_no_press(pip):
    pip.steps = [
        ("mcp__hz__life_day", {}),
        ("use_tool", {"name": "job:tell", "arguments": {"text": "Take the book for Ada."}}),
    ]
    pip.report = "Dinner at 19:00. You could answer Ada: “I'll be there, with the book.”"
    [let], run = pip.run(MORNING)
    assert (let.schedule, run.outcome, run.report) == ("0 7 * * MON,TUE,WED,THU,FRI", "done", pip.report)
    assert DINNER in pip.said[1]
    assert pip.notices.sent == [("My morning", "Take the book for Ada.")]


def test_a_team_s_monday_reads_the_tracker_and_nothing_the_job_does_not_name(pip):
    pip.steps = [("mcp__hz__life_week", {}), ("mcp__hz__life_day", {})]
    pip.report = "Bo: closed the payroll export. Kim: opened the new front page."
    [let], run = pip.run(MONDAY)
    assert (let.schedule, run.outcome, run.report) == ("30 6 * * MON", "done", pip.report)
    assert CHANGED[0] in pip.said[1]
    assert "Unknown tool name: 'mcp__hz__life_day'" in pip.said[2]  # the card is the list of its tools
    assert not {"mcp__hz__life_day", "mcp__hz__system_bookmark_add"} & pip.offered
    assert DINNER not in str(pip.said)


@pytest.mark.parametrize("kind", ["mail", "documents"])
def test_what_a_job_can_not_read_yet_is_said_when_it_is_asked_for(pip, kind):
    assert {"calendar", "work-items"} <= readable(pip.kernel)
    with pytest.raises(HeinzelError, match=f"can't read your {kind} yet"):
        pip.run(MORNING.model_copy(update={"may": [MayRead(data="calendar"), MayRead(data=kind)]}))
    assert pip.journal.standing(pip.session).asks == []


@pytest.mark.parametrize("case", ["watch", "morning", "monday"])
@pytest.mark.parametrize("access", ["dummy", "claude-code"])
def test_no_case_depends_on_which_ai_thinks(pip, shop, tmp_path, case, access):
    job = {"watch": watch(shop), "morning": MORNING, "monday": MONDAY}[case]
    if access == "dummy":
        _, run = pip.run(job, plugin=DummyModels())
        report = "42"
    else:
        executable = fake_claude(tmp_path, tool="job:tell", arguments={"text": "Look at this."})
        _, run = pip.run(job, config=FixtureConfig(executable))
        report = "A real recorded reply"
        assert pip.notices.sent == [(job.title, "Look at this.")]
        assert job.task in json.dumps(json.loads((tmp_path / "prompt-input").read_text(encoding="utf-8")))
    assert (run.outcome, run.report) == ("done", report)
