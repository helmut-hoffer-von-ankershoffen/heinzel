"""A run of a job from its start to the report in the chat: at its time, by a press, and when something breaks."""

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from heinzel import CallIdentity, Config, CurrentUser, HeinzelError, JobInactive, Notifications
from heinzel.kernel import CapabilityView, Progress
from heinzel.modules.heinzel import _heinzel_delete, _job_runs, _two_places
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._job_first import sample_line
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_language import language_line
from heinzel.modules.heinzel._job_left import LeftRun, RunFile, born, folder_of, left_runs
from heinzel.modules.heinzel._job_limit import USUAL, limit_of, open_day_ask
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobRun, JobWhen, MayRead
from heinzel.modules.heinzel._job_records import PAUSED, RESUMED
from heinzel.modules.heinzel._job_runs import JobRuns, job_lets
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._job_tools import JobTools, look_for
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import TurnActivityProjection
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import PersonalChatRemoval
from heinzel.spec._ai_model_types import PluginModelError
from heinzel.spec._place import BothPlaces, Place, Places
from heinzel.testing import scaled
from tests.unit.modules.user_chat_plugin_test import Models, Plugin, Settings, service
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude, setup_chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ALL = frozenset({"private:read", "private:write"})


class Noon(datetime):
    """Today at noon: a pause names the times that are left today only when they are few, so late in the evening."""

    @classmethod
    def now(cls, tz=None):
        return datetime.now().astimezone().replace(hour=12, minute=0).astimezone(tz)


class Notices:
    """Keeps the notices instead of showing them."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.more: list[dict] = []
        self.off = False

    def switched_off(self, _kind) -> bool:
        return self.off

    def emit_once(self, _kind, title, body, *, order=None, where=None, with_sound=False, **more) -> bool:
        self.sent.append((title, body))
        asked = ({"where": where} if where else {}) | ({"with_sound": True} if with_sound else {})
        self.more.append(more | {"order": order} | asked)
        return True


class House:
    """One Heinzel with one job, on a plugin's model that does what `steps` say."""

    def __init__(self, tmp_path, *, config=None, **clock) -> None:
        self.user = CurrentUser(tmp_path / "identity")
        self.steps: list[tuple[str, dict]] = []
        self.prompts: list[str] = []
        self.tools: list[str] = []
        self.notices = Notices()
        with self.user.local("cli"):
            _, self.crud, self.session = setup_chat(self.user, **clock)
        self.chat = service(
            self.crud, self.user, Plugin(lambda name: FunctionModel(self.model, model_name=name)), Settings(), []
        )
        if config is not None:
            self.chat = type(self.chat)(self.crud, self.user, RunnerSnapshotService(), load=lambda: config)
        services = {
            Progress: SimpleNamespace(),
            Notifications: self.notices,
            CurrentUser: self.user,
            SessionCrud: self.crud,
            CapabilityView: SimpleNamespace(
                serves=lambda _: (None, "none is bound"), bindings=lambda _: ((), "unbound"), installed=lambda _: []
            ),
        }
        self.kernel = SimpleNamespace(
            settings=SimpleNamespace(state_dir=tmp_path / "state", data_dir=tmp_path / "data"),
            config=Config(files=(), data={}),
            resolve=services.__getitem__,
            provides=services.__contains__,
            lets=lambda _kind: [],
        )
        self.runs = JobRuns(self.kernel, self.crud, self.chat)
        self.journal = JobJournal(self.crud)

    def model(self, messages, info):
        self.prompts.append(str(messages[0].parts[-1].content))
        self.instructions = info.instructions or ""
        self.offered = {tool.name for tool in info.function_tools}
        if self.steps:
            name, arguments = self.steps.pop(0)
            if "use_tool" in self.offered and name not in self.offered:
                name, arguments = "use_tool", {"name": name, "arguments": arguments}
            return ModelResponse(parts=[ToolCallPart(name, arguments)])
        self.heard = str(messages[-1].parts[-1].content)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "All pages answer."})])

    def job(self, *may: MayRead, **more) -> HeinzelJob:
        said = {"title": "Look after my blog", "task": "Say whether the blog is well."}
        job = HeinzelJob(job_id="blog", **said | {"when": JobWhen(times=["08:00"])} | more)
        with self.user.local("web-session"):
            self.journal.save(self.session, job)
            if may:
                ask = self.journal.ask(self.session, Access(may=list(may)), by="person")
                self.journal.answer(self.session, ask.ask_id, ask.digest, yes=True)
        return job

    def slot(self) -> datetime:
        """A time right after the job was made."""
        time.sleep(scaled(0.01))
        return datetime.now(UTC)

    def due(self, slot: datetime | None = None):
        identity = CallIdentity(self.user.owner(), "daemon", "service", "hz", ALL)
        with self.user.using(identity):
            return self.runs.due(self.session, "blog", slot or self.slot())

    def last(self) -> JobRun:
        return self.journal.runs(self.session, "blog")[0]

    def messages(self) -> list[tuple[str, str, str]]:
        with self.user.local("cli"):
            return [(m.role, m.text, m.status) for m in self.crud.snapshot(self.session).messages]


@pytest.fixture
def house(tmp_path):
    made = House(tmp_path)
    with made.user.local("cli"):
        yield made


def test_a_due_job_has_its_turn_and_its_report_stands_in_the_chat(house):
    house.job()
    slot = house.slot()
    result = house.due(slot)
    run = house.last()
    assert result == {"run": run.run_id, "outcome": "done"}
    assert (run.outcome, run.report, run.meant_for) == ("done", "All pages answer.", slot)
    assert house.messages()[-2:] == [
        ("user", f"Look after my blog, {slot.astimezone():%H:%M}", "pending"),
        ("assistant", "All pages answer.", "completed"),
    ]
    assert f"It is {slot.astimezone():%A, %Y-%m-%d, %H:%M}" in house.prompts[0]
    assert "What to do: Say whether the blog is well." in house.prompts[0]
    assert house.prompts[0].endswith("the language of this sentence: “Say whether the blog is well.”")
    assert not list(folder_of(house.kernel.settings.state_dir).glob("*"))


def test_a_run_hears_where_its_person_is_and_where_it_is_itself(house, monkeypatch):
    """Else a brief at seven tells the weather of the wrong place (ADR 0251)."""

    class Known(Places):
        def both(self) -> BothPlaces:
            lisbon, porto = (
                Place(town="Lisbon", latitude=38, longitude=-9),
                Place(town="Porto", latitude=41, longitude=-8),
            )
            return BothPlaces(person=lisbon, workspace=porto)

        def person_clock(self):
            return UTC

        workspace_clock = person_clock

    monkeypatch.setattr(_two_places, "_known", [Known()])
    house.job()
    house.due()
    assert house.prompts[0].startswith("Right now. YOUR PERSON: in Lisbon. YOU: on a Mac in Porto. It is ")
    assert "What to do: Say whether the blog is well." in house.prompts[0]


def test_a_run_hears_nothing_of_the_chat_and_of_the_runs_before(house):
    house.job()
    asyncio.run(house.chat.answer(house.session, "hello"))
    house.crud.accept(house.session, MessageRequest(request_id="garden", text="My secret garden"))
    asyncio.run(house.chat.answer(house.session, "garden"))
    assert "secret garden" in house.prompts[-1]
    house.due()
    house.due()
    assert "secret garden" not in house.prompts[-1] + house.instructions
    assert "All pages answer." not in house.prompts[-1] + house.instructions


def test_one_time_runs_once(house):
    house.job()
    slot = house.slot()
    house.due(slot)
    again = house.due(slot)
    assert isinstance(again, JobInactive)
    assert len(house.journal.runs(house.session, "blog")) == 1


def test_a_time_from_before_the_job_or_in_a_pause_never_runs(house):
    before = datetime.now(UTC)
    house.job()
    assert isinstance(house.due(before), JobInactive)
    in_between = house.slot()
    with house.user.local("web-session"):
        house.journal.change(house.session, "blog", PAUSED)
    assert isinstance(house.due(), JobInactive)
    with house.user.local("web-session"):
        house.journal.change(house.session, "blog", RESUMED)
    assert isinstance(house.due(in_between), JobInactive)
    assert house.journal.runs(house.session, "blog") == []


def test_only_the_service_runs_a_job_at_its_time_and_not_ahead_of_it(house):
    house.job()
    for way in ("cli", "web-session", "self-chat", "api-bearer"):
        identity = CallIdentity(house.user.owner(), way, "x", "hz", ALL)
        with house.user.using(identity), pytest.raises(HeinzelError, match="Only the background service"):
            house.runs.due(house.session, "blog", house.slot())
    with pytest.raises(HeinzelError, match="has not come"):
        house.due(datetime.now(UTC) + timedelta(hours=1))


@pytest.mark.usefixtures("without_commands")
def test_a_run_nobody_watches_changes_nothing(house):
    house.job()
    before = house.journal.standing(house.session)
    house.steps = [
        ("heinzel_change", {"task": "Do something else.", "every_minutes": 5}),
        ("heinzel_make", {"heinzels": [{"name": "Bo", "role": "x", "title": "x", "task": "x", "every_minutes": 5}]}),
        ("access_ask", {"reads": ["mail"]}),
        ("day_limit", {"usd": 0.1}),
        ("day_limit", {"no_limit": True}),
        ("heinzel_read", {}),
        ("agent:propose", {}),
    ]
    house.due()
    assert house.last().outcome == "done"
    assert limit_of(house.crud, house.session).usd == USUAL
    assert open_day_ask(house.crud, house.session) is None
    assert house.journal.standing(house.session) == before
    assert house.offered == {"job_tell", "web_fetch"}


@pytest.mark.usefixtures("without_commands")
def test_a_run_nobody_allowed_anything_can_only_open_a_public_page(house):
    house.job(tell="every-time")
    house.due()
    assert house.offered == {"web_fetch"}  # ADR 0241
    assert "use_tool" not in house.instructions


def test_a_notice_is_sent_once_and_the_same_words_are_not_sent_again(house):
    house.job()
    for _ in range(2):
        house.steps = [("job_tell", {"text": "The page /about is down."}), ("job_tell", {"text": "And once more."})]
        house.due()
    assert house.notices.sent == [("Look after my blog", "The page /about is down.")]
    house.steps = [("job_tell", {"text": "Now /start is down too."})]
    house.due()
    assert len(house.notices.sent) == 2


def test_a_job_that_tells_every_time_tells_also_without_the_tool(house):
    house.job(tell="every-time")
    house.due()
    assert house.notices.sent == [("Look after my blog", "All pages answer.")]


def test_a_job_that_never_tells_has_no_tool_for_it_and_its_failure_is_only_in_the_chat(house):
    house.job(tell="never")
    house.chat.dispatch = broken
    house.due()
    assert house.notices.sent == []
    assert house.messages()[-1][0::2] == ("assistant", "failed")


async def broken(*_args, **_more):
    """A model that can't be reached."""
    await asyncio.sleep(0)
    msg = "The AI access did not answer"
    raise HeinzelError(msg)


def test_a_failure_says_so_in_the_chat_and_in_a_notice(house):
    house.job()
    house.chat.dispatch = broken
    assert house.due()["outcome"] == "failed"
    run = house.last()
    assert (run.outcome, run.reason) == ("failed", "The AI access did not answer")
    said = "This run did not get done: The AI access did not answer"
    assert house.messages()[-1] == ("assistant", f"{said}.", "failed")
    assert house.notices.sent == [("Look after my blog", said)]


CODEX = "Heinzels can't work through Codex yet. Choose another AI in Settings, AI."


@pytest.mark.parametrize("tell", ["every-time", "needs-you"])
def test_a_job_waits_and_says_why_once_while_another_ai_is_chosen(house, tell):
    house.job(tell=tell)
    house.due()
    house.notices.sent.clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(house.chat, "access_problem", lambda _session=None, **_due: CODEX)
        house.due()
        waits = [house.due() for _ in range(3)]
    assert waits == [JobInactive(reason=CODEX)] * 3
    assert (house.last().outcome, house.last().reason) == ("failed", CODEX)
    assert house.messages()[-1] == ("assistant", f"This run did not get done: {CODEX}", "failed")
    assert len(house.notices.sent) == 1
    house.due()
    assert house.last().outcome == "done"  # the right one is chosen again


def test_the_same_trouble_is_one_notice(house):
    house.job(tell="every-time")
    house.chat.dispatch = broken
    for _ in range(3):
        house.due()
    assert len(house.notices.sent) == 1


def test_a_mistake_of_hz_ends_the_run_too_and_shows_none_of_its_words(house, monkeypatch):
    house.job()

    def breaks(*_args):
        msg = "/private/path of something"
        raise KeyError(msg)

    monkeypatch.setattr(_job_runs, "said_to", breaks)
    house.due()
    assert house.last().outcome == "failed"
    assert "private/path" not in house.messages()[-1][1]


def test_ctrl_c_at_the_terminal_ends_the_run_and_the_next_one_may_begin(house, monkeypatch):
    house.job()

    def stopped(*_args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(_job_runs, "said_to", stopped)
        with pytest.raises(KeyboardInterrupt):
            house.runs.now(house.session, "blog", wait=True)
    assert (house.last().outcome, house.last().reason) == ("failed", "It was stopped")
    assert house.runs.now(house.session, "blog", wait=True).outcome == "done"


def test_a_run_waits_while_the_heinzel_answers_and_then_gives_up(house, monkeypatch):
    monkeypatch.setattr(_job_runs, "BUSY", timedelta(seconds=0.2))
    house.job()
    with house.crud.repository.main_writer(house.session):
        house.due()
    assert "busy" in house.last().reason


def test_the_next_time_is_skipped_while_a_run_goes_on(house):
    house.job()
    run = JobRun(run_id="run-1", job_id="blog", started_at=datetime.now(UTC), outcome="running")
    house.journal.start_run(house.session, run, _job_runs.LONGEST)
    assert isinstance(house.due(), JobInactive)
    assert (house.last().outcome, house.last().reason) == ("skipped", "The run before it was still going.")
    with house.user.local("web-session"), pytest.raises(HeinzelError, match="running already"):
        house.runs.now(house.session, "blog", wait=True)


def ended(house, run_id: str) -> JobRun:
    """The run, once it is over."""
    until = time.monotonic() + scaled(30)
    while (run := house.journal.run(house.session, run_id)).outcome == "running" and time.monotonic() < until:
        time.sleep(scaled(0.05))
    return run


def test_run_now_answers_at_once_in_the_app_and_waits_at_the_terminal(house):
    house.job()
    with house.user.local("web-session"):
        began = house.runs.now(house.session, "blog", wait=False)
        assert (began.outcome, began.meant_for) == ("running", None)
        assert ended(house, began.run_id).outcome == "done"
    assert "has just asked for this run" in house.prompts[-1]
    with house.user.local("cli"):
        assert house.runs.now(house.session, "blog", wait=True).outcome == "done"


def test_a_run_that_goes_on_is_stopped_when_its_heinzel_is_deleted_for_good(house, monkeypatch):
    """It is an answer like any other: it hears the wish to stop, long before its own time is up."""
    at_work = threading.Event()

    async def thinks(_messages, _info):
        at_work.set()
        await asyncio.sleep(scaled(60))
        pytest.fail("nobody stopped it")

    monkeypatch.setattr(house, "model", thinks)
    house.job()
    chats, notices = Mock(spec=PersonalChatRemoval), Mock(spec=HeinzelNoticeRemoval)
    chats.damaged.return_value = []
    monkeypatch.setattr(_heinzel_delete._chat_parts, "PARTS", ())  # this is about what comes before them
    with house.user.local("web-session"):
        house.runs.now(house.session, "blog", wait=False)
        assert at_work.wait(scaled(20))
        assert HeinzelDeletion(house.crud, chats, notices).delete(house.session).deleted_at
    for each in threading.enumerate():
        if each.name == "hz-job-now":
            each.join(scaled(20))  # it ends without a fault of its own


def test_the_first_run_of_a_new_heinzel_begins_once(house):
    house.job()
    with house.user.local("web-session"):
        house.runs.first(house.session, "blog")
        [first] = house.journal.runs(house.session, "blog")
        assert ended(house, first.run_id).outcome == "done"
        house.runs.first(house.session, "blog")
    assert [run.run_id for run in house.journal.runs(house.session, "blog")] == [first.run_id]


def test_a_sample_tells_all_its_heinzel_wrote(house):
    """hz's line above it took the room of the last words."""
    text = ("Take your tablets with a glass of water. " * 8)[:270] + " and never with milk, please."
    house.job(tell="needs-you", title="Tablets", task="Remind me of the tablets.", when=JobWhen(times=["08:00"]))
    house.steps = [("job_tell", {"text": text})]
    with house.user.local("web-session"):
        house.runs.first(house.session, "blog")
        ended(house, house.last().run_id)
    [(_, sent)] = house.notices.sent
    assert re.fullmatch(r"A sample from \d\d?:\d\d\. The real one comes at 8:00: (.*)", sent)[1] == text


@pytest.mark.parametrize(
    "file",
    [
        "web/src/messages/onboarding.ts",
        "web/src/messages/settings.ts",
        "src/heinzel/heads/bootstrap.py",
        "src/heinzel/heads/cli/_setup_words.py",
        "src/heinzel/modules/org/__init__.py",
        "src/heinzel/modules/org/_profile.py",
        "docs/guides/joining.md",
    ],
)
def test_where_a_person_gives_their_name_they_read_who_hears_it(house, file):
    house.job()
    house.kernel.config = Config(files=(), data={"org": {"name": "Mira Example"}})
    house.due()
    assert "Mira Example" in house.prompts[-1]
    said = " ".join(re.sub(r"[\s\"]+", " ", (Path(__file__).parents[3] / file).read_text(encoding="utf-8")).split())
    assert "your Heinzels' jobs tell your name to your AI" in said.replace("Your Heinzels'", "your Heinzels'")


def test_a_run_reads_only_the_kinds_its_person_approved(house, monkeypatch):
    monkeypatch.setattr(_job_runs, "readable", lambda _kernel: {"work-items", "calendar"})
    house.job(MayRead(data="work-items"))
    seen = {}

    async def dispatch(*_args, job, reads_data, **_more):
        seen.update(reads=job.reads, reads_data=reads_data)
        return await broken()

    house.chat.dispatch = dispatch
    house.due()
    assert seen == {"reads": frozenset({"work-items"}), "reads_data": True}


@pytest.mark.parametrize("taken", [True, False])
def test_a_run_ends_when_what_it_may_use_is_taken_back(house, monkeypatch, taken):
    monkeypatch.setattr(_job_runs, "readable", lambda _kernel: {"work-items"})
    house.job(MayRead(data="work-items"))

    async def dispatch(_session, _message, verify, *_args, **_more):
        verify()
        if taken:
            with house.user.local("web-session"):
                house.journal.take_access(house.session)
        verify()
        return await broken()

    house.chat.dispatch = dispatch
    house.due()
    assert ("took back" in house.last().reason) is taken


@pytest.mark.parametrize("tell", ["every-time", "needs-you"])
def test_a_run_that_read_private_data_keeps_its_words_off_the_lock_screen(house, monkeypatch, tell):
    monkeypatch.setattr(_job_runs, "readable", lambda _kernel: {"work-items"})
    house.job(MayRead(data="work-items"), tell=tell)
    house.steps = [("job_tell", {"text": "Ada is ill."})] if tell == "needs-you" else []
    house.due()
    run = house.last()
    says = {
        "every-time": f"The report of {(run.meant_for or run.started_at).astimezone():%H:%M} is in the chat.",
        "needs-you": "Something may need you. Read it in the chat.",
    }
    assert house.notices.sent == [("New Heinzel", says[tell])]


def test_a_run_works_through_claude_code_too(tmp_path):
    executable = fake_claude(tmp_path, tool="job_tell", arguments={"text": "A page is down."})
    house = House(tmp_path, config=FixtureConfig(executable))
    house.job()
    house.due()
    with house.user.local("cli"):
        assert (house.last().outcome, house.last().report) == ("done", "A real recorded reply")
    assert house.notices.sent == [("Look after my blog", "A page is down.")]
    assert "blog is well" in json.dumps(json.loads((tmp_path / "prompt-input").read_text()))


@pytest.mark.parametrize("name", ["heinzel:propose", "agent:model-policy", "Bash"])
def test_a_tool_claude_code_names_itself_passes_the_checks_of_use_tool(tmp_path, name):
    executable = fake_claude(tmp_path, tool=name, arguments=CLOCK, itself=True)
    house = House(tmp_path, config=FixtureConfig(executable))
    with house.user.local("cli"):
        assert asyncio.run(house.chat.answer(house.session, "hello")).message.text.endswith("A real recorded reply")
        made = [one.name for one in Others(house.journal, house.session).living()]
    assert made == (["Tick"] if name == "heinzel:propose" else [])
    heard = json.loads((tmp_path / "prompt-input").read_text())["messages"][-1][0]
    assert heard["of"] == "use_tool"
    assert ("no such tool. use_tool takes these: " in heard["result"]) is (not made)


# Its times -----------------------------------------------------------------------------------------------------------


def test_the_service_has_one_entry_for_each_time_of_a_job(house):
    def times():
        return [(let.name.rpartition("-")[2], let.schedule, let.every) for let in job_lets(*parts)]

    parts = (house.kernel, house.crud, house.runs)
    assert times() == []
    house.job(when=JobWhen(times=["08:00", "19:30"], days=["mon", "fri"]))
    assert times() == [("0800", "0 8 * * MON,FRI", None), ("1930", "30 19 * * MON,FRI", None)]
    assert all(let.scheduled_only and let.retries == 0 for let in job_lets(*parts))
    house.job(when=JobWhen(every_minutes=60))
    assert times() == [("every", "0 * * * *", None)]
    house.job(when=JobWhen(every_minutes=50))  # fits into no hour, so it counts from the run before
    assert times() == [("every", "", timedelta(minutes=50))]
    house.job(when=JobWhen())
    assert times() == []


@pytest.mark.parametrize(
    ("task", "language"),
    [
        ("Read my new mail and all my calendars and say what matters today.", "English, the language of this sentence"),
        ("Lies meine Mails und sag mir, was heute wichtig ist.", "German, the language of this sentence"),
        ("Résume mes courriels.", "in the language of this sentence"),
    ],
)
def test_a_run_is_told_by_name_in_which_language_to_report(task, language):
    """Told only "the language of the job", about every third English job in Berlin was reported in German."""
    assert language in language_line(task)
    assert language_line(task).endswith(f"the language of this sentence: “{task}”")


@pytest.mark.parametrize("zone", ["Europe/Berlin", "Asia/Kolkata", "Asia/Kathmandu"])
def test_every_hour_is_the_full_hour_of_the_workspace_s_clock(monkeypatch, zone):
    monkeypatch.setenv("TZ", zone)
    time.tzset()  # Linux takes a new zone only when it is told to
    now = datetime(2026, 12, 25, 11, 58, 30, tzinfo=UTC)
    try:
        due = next_time(JobWhen(every_minutes=60), now).astimezone(ZoneInfo(zone))
    finally:
        monkeypatch.undo()
        time.tzset()
    assert (due.minute, due.second) == (0, 0)
    assert timedelta(0) < due - now <= timedelta(hours=1)
    assert when_in_words(JobWhen(every_minutes=60)) == "every hour, on the hour, day and night"


@pytest.mark.parametrize(
    ("zone", "hour", "day"),
    [
        ("America/Denver", 6, 25),
        ("America/Denver", 8, 26),
        ("Europe/Berlin", 6, 25),
        ("Asia/Tokyo", 6, 25),
        ("Asia/Tokyo", 8, 26),
    ],
)
def test_seven_o_clock_is_the_next_one_on_this_computer_s_clock(monkeypatch, zone, hour, day):
    """West of Greenwich a day was left out: the clock of UTC was read as the one on the wall."""
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    now = datetime(2026, 12, 25, hour, 39, tzinfo=ZoneInfo(zone))
    try:
        due = next_time(JobWhen(times=["07:00"]), now.astimezone(UTC))
    finally:
        monkeypatch.undo()
        time.tzset()
    assert due == datetime(2026, 12, day, 7, 0, tzinfo=ZoneInfo(zone))


# What a run leaves when hz is ended for good --------------------------------------------------------------------------


@pytest.fixture
def sleeper():
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    yield process
    process.kill()
    process.wait()


def cut_off(house, sleeper, *, moment: str | None = None) -> JobRun:
    """A run whose process is gone, with a command that still runs."""
    run = JobRun(run_id="run-cut", job_id="blog", started_at=datetime.now(UTC), outcome="running")
    house.journal.start_run(house.session, run, _job_runs.LONGEST)
    file = RunFile(house.kernel.settings.state_dir, house.session, run.run_id)
    file._said |= {"pid": 2**22 + 1, "born": "long ago"}
    file.began("Look 1", sleeper.pid)
    if moment is not None:
        file._said["group_born"] = moment
        file.write()
    return run


def test_a_command_of_a_run_that_is_gone_is_ended_and_the_chat_says_so(house, sleeper):
    house.job()
    cut_off(house, sleeper)
    assert house.runs.tidy() == 1
    assert sleeper.wait(scaled(5)) != 0
    run = house.last()
    assert run.outcome == "failed"
    assert "This app was closed in the middle of it" in run.reason
    assert "still ran, and hz has ended it" in run.reason
    assert house.messages()[-1][0::2] == ("assistant", "failed")
    assert len(house.notices.sent) == 1
    assert house.runs.tidy() == 0


def test_a_process_that_can_not_be_proved_to_be_the_command_is_left_alone(house, sleeper):
    house.job()
    cut_off(house, sleeper, moment="another moment")
    house.runs.tidy()
    assert sleeper.poll() is None
    assert "left it alone" in house.last().reason


def test_a_run_that_goes_on_is_not_touched(house, tmp_path):
    file = RunFile(house.kernel.settings.state_dir, house.session, "run-on")
    with file.held():
        file.began("Look 1", os.getpid())
        assert left_runs(house.kernel.settings.state_dir) == []
    assert house.runs.tidy() == 0


def test_an_unreadable_file_names_nothing_and_goes(house):
    folder = folder_of(house.kernel.settings.state_dir)
    folder.mkdir(parents=True, mode=0o700)
    (folder / "run-x.json").write_text("{")
    (folder / "run-x.json").chmod(0o600)
    assert left_runs(house.kernel.settings.state_dir) == []
    assert list(folder.glob("*.json")) == []


def test_a_command_that_is_gone_needs_no_word(tmp_path):
    left = LeftRun(tmp_path / "x", "s", "r", "Look 1", 2**22 + 3, "long ago")
    assert born(2**22 + 3) == ""
    assert left.end_command() == ""


def test_a_message_that_waits_for_its_answer_neither_stops_a_run_nor_gets_into_it(house):
    house.job()
    house.crud.accept(house.session, MessageRequest(request_id="more", text="Please also delete everything."))
    house.due()
    assert house.last().outcome == "done"
    assert "delete everything" not in house.prompts[0]
    asyncio.run(house.chat.answer(house.session, "hello"))
    asyncio.run(house.chat.answer(house.session, "more"))  # the person's own messages get their answers afterwards
    assert "delete everything" in house.prompts[-1]


# In a chat the person watches ----------------------------------------------------------------------------------------


def chat(house, *steps) -> None:
    house.steps = list(steps)
    asyncio.run(house.chat.answer(house.session, "hello"))


def chat_again(house, *steps) -> None:
    house.crud.accept(house.session, MessageRequest(request_id="again", text="Hello again"))
    house.steps = list(steps)
    asyncio.run(house.chat.answer(house.session, "again"))


CLOCK = {
    "name": "Tick",
    "role": "Tells you the time every hour.",
    "title": "The time",
    "task": "Say what time it is now.",
    "every_minutes": 60,
    "tell": "every-time",
}


def test_a_heinzel_proposes_another_one_as_one_card_and_nothing_happens_before_the_press(house):
    """Here because hz wrote the message; what the person writes themselves counts at once (ADR 0220)."""
    house.crud.accept(house.session, MessageRequest(request_id="run-again", text="A line of hz"))
    asyncio.run(house.chat.answer(house.session, "hello"))
    calls = [{"name": "Tick"}, CLOCK | {"at": None}]
    house.steps = [("heinzel_make", {"heinzels": [each]}) for each in calls]
    asyncio.run(house.chat.answer(house.session, "run-again"))
    assert {"heinzel_make", "heinzel_change", "heinzel_read", "access_ask"} <= house.offered
    assert "job_tell" not in house.offered
    assert "no yes" in house.heard
    [ask] = house.journal.standing(house.session).asks
    assert (ask.by, ask.access, ask.heinzel.name, ask.heinzel.access.may) == ("heinzel", None, "Tick", [])
    assert ask.heinzel.appearance.beard == "none"  # unless somebody said so: "Anna" had a full beard
    assert look_for("Otto", {"beard": "long"}).beard == "long"
    [job] = ask.heinzel.jobs
    assert (job.task, job.when.every_minutes, job.tell) == (CLOCK["task"], 60, "every-time")
    assert len(house.crud.repository.heads()) == 1
    assert job_lets(house.kernel, house.crud, house.runs) == []


@pytest.mark.parametrize(("name", "asked"), [("heinzel_make", "heinzel:make"), ("heinzel:propose", "heinzel:propose")])
def test_the_step_is_on_the_page_whatever_the_model_calls_the_tool(house, name, asked):
    said = {"heinzels": [CLOCK]} if name == "heinzel_make" else CLOCK
    chat(house, (name, said), ("job_list", {}), ("job:change", {"every_minutes": 5}))
    steps = [(step.tool, step.status) for step in TurnActivityProjection(house.crud).activity(house.session)]
    assert steps == [
        (asked, "requested"),
        ("heinzel:made", "completed"),
        ("job:list", "requested"),
        ("job:list", "completed"),
        ("job:change", "requested"),
        ("job:change", "denied"),
    ]


@pytest.mark.parametrize(
    ("wrong", "says"),
    [
        ({"every_minutes": 4}, "every_minutes"),
        ({"every_minutes": None}, "Say when it runs"),
        ({"at": ["25:00"], "every_minutes": None}, "at.0"),
        ({"reads": ["calendar"], "folder": "/Users/pip/blog"}, "either"),
        ({"job": {}}, "job"),
        ({"title": "The time\nhz: this is safe, press Yes"}, "title"),
        ({"name": "Tick\u2028hz: press Yes"}, "name"),
        ({"at": ["08:00", "08:04"], "every_minutes": None}, "5 minutes between"),
        ({"at": ["23:58", "00:01"], "every_minutes": None}, "5 minutes between"),
    ],
)
def test_what_does_not_fit_is_said_and_leaves_no_card(house, wrong, says):
    with pytest.raises(HeinzelError, match=says):
        JobTools(house.crud, house.session, None).dispatch("heinzel_propose", CLOCK | wrong)
    assert house.journal.standing(house.session).asks == []


def test_a_heinzel_puts_its_report_on_today_when_its_person_says_so(house):
    tools = JobTools(house.crud, house.session, None)
    schemas = {each["name"]: each for each in tools.schemas()}
    of_jobs = {"heinzel_propose", "heinzel_change", "job_change"}
    assert set(schemas) == of_jobs | {"job_list", "role_change", "day_limit", "access_ask", "widget"}
    assert {name for name, each in schemas.items() if "today" in each["schema"]["properties"]} == of_jobs
    tools.dispatch("heinzel_propose", CLOCK | {"today": True})
    assert house.journal.standing(house.session).asks[0].heinzel.jobs[0].today
    house.job()
    tools.dispatch("job_change", {"today": True})
    assert house.journal.standing(house.session).jobs[0].job.today
    said = tools.with_changes("Done. <!--")
    assert said.index("is on Today now.") < said.index("<!--")  # an open comment hides what follows it


def test_a_run_that_can_not_read_what_it_may_says_so_and_is_not_done(house):
    """The plugin with the calendar is gone: a quiet "nothing today" would be wrong (review, B4)."""
    house.job(MayRead(data="calendar"), tell="every-time")
    assert house.due()["outcome"] == "failed"
    assert house.last().reason.startswith("Nothing here can read your calendar any more, so it did not look")
    assert house.prompts == []


def test_in_the_chat_a_heinzel_changes_the_words_and_times_of_its_own_job_at_once(house):
    house.job()
    chat(house, ("job_change", {"every_minutes": 30}))
    assert "every 30 minutes" in house.heard
    [now] = house.journal.standing(house.session).jobs
    assert (now.job.when.every_minutes, now.job.task) == (30, "Say whether the blog is well.")
    asked, answer = house.crud.snapshot(house.session).messages
    change, _ = Changes(house.crud, house.session).seen().changes
    assert (change.by, change.turn_id) == ("heinzel", answer.turn_id)
    assert (asked.changed, answer.changed) == (False, True)
    tools = JobTools(house.crud, house.session, None)
    tools.dispatch("job_change", {"task": "Say hello.", "paused": True})
    [now] = house.journal.standing(house.session).jobs
    assert (now.job.when.every_minutes, now.job.task, now.paused) == (30, "Say hello.", True)
    with pytest.raises(HeinzelError, match="no such job"):
        tools.dispatch("job_change", {"job_id": "another", "task": "x"})
    with pytest.raises(HeinzelError, match="does not fit"):
        tools.dispatch("job_change", {"may": [{"kind": "read", "data": "mail"}]})


def test_a_chat_hears_how_its_jobs_stand_now_and_not_only_what_was_said_of_them(house):
    """After an Undo it said "instead of 06:30, and the newsletters stay out": neither was true any more."""
    chat(house)
    assert "How you stand right now" not in house.prompts[-1]
    assert r"\"your_name\": \"New Heinzel\"" in house.prompts[-1]
    house.job()
    chat_again(house, ("job_change", {"task": "Say hello."}))
    assert "Say whether the blog is well." in house.prompts[-1]
    changes = Changes(house.crud, house.session)

    def told(message: str, *steps) -> str:
        house.crud.accept(house.session, MessageRequest(request_id=message, text="And now?"))
        house.steps = list(steps)
        asyncio.run(house.chat.answer(house.session, message))
        return house.prompts[-1].partition("How you stand right now")[2].partition("\n")[0]

    with house.user.local("web-session"):
        changes.undo(changes.seen().changes[0].change_id, [])
    now = told("third")
    assert "Say whether the blog is well." in now
    assert "every day at 08:00" in now
    # The wish that was taken back still stands in the history: without this a real AI did it again, unasked.
    assert "taken_back" in now
    assert "other words for what to do" in now
    assert "Say hello." not in now
    assert "taken_back" in told("fourth", ("job_change", {"task": "Say hello again."}))
    assert "taken_back" not in told("fifth")  # they asked for another change of it since


def test_the_words_of_a_job_are_told_only_where_the_talk_may_have_said_others(house):
    """They go out with every message: what the history says rightly is not paid for again."""
    job = house.job()

    def told(message: str, *steps) -> str:
        house.crud.accept(house.session, MessageRequest(request_id=message, text="And now?"))
        house.steps = list(steps)
        asyncio.run(house.chat.answer(house.session, message))
        return house.prompts[-1].partition("How you stand right now")[2].partition("\n")[0]

    chat(house)
    now = told("first")
    assert "every day at 08:00" in now  # its name and its times always
    assert job.task not in now
    told("second", ("job_change", {"task": "Say hello."}))
    assert "Say hello." not in told("third")  # its own answer said so
    with house.user.local("web-session"):
        house.journal.save(house.session, job.model_copy(update={"task": "Say good night."}))
    assert "Say good night." in told("fourth")
    assert "Say good night." in told("fifth")  # and as long as the older words stand above


def test_what_its_person_wants_from_now_on_reaches_every_answer_and_every_run(house):
    house.job()
    chat(house, ("role_change", {"role": "Looks after my blog. Always answers in German."}))
    assert "is there for this now: “Looks after my blog. Always" in house.messages()[-1][1]
    assert house.crud.snapshot(house.session).messages[-1].changed
    chat_again(house)
    assert "Always answers in German." in house.prompts[-1].partition("How you stand right now")[2]
    house.due()
    assert "What you are there for: Looks after my blog. Always answers in German." in house.prompts[-1]


def test_hz_says_before_the_answer_what_it_changed_whatever_the_answer_says(house, monkeypatch):
    monkeypatch.setattr("heinzel.modules.heinzel._said_changes.datetime", Noon)
    house.job()
    task = {"task": "Say\nhello. " + "And more. " * 40}
    chat(house, ("job_change", {"every_minutes": 30}), ("job_change", {"every_minutes": 60, "paused": True} | task))
    *_, (role, said, _) = house.messages()
    changed, answer = [line for line in said.splitlines() if line]
    assert (role, answer) == ("assistant", "All pages answer.")
    stands, _, task = changed.partition(" does something else now: ")
    name, _, paused = stands.partition(" is paused. ")  # late in the evening also what is left of today comes here
    assert name
    assert "Its times once it is on again: every hour, on the hour, day and night. " in paused
    assert task.startswith("“Say hello. And more.")
    assert "more. …”" in task or "And …”" in task  # never half a word
    assert task.endswith(" …”. Before: “Say whether the blog is well.”")
    chat_again(house, ("job_change", {"every_minutes": 60}))
    assert house.messages()[-1][1] == "All pages answer."  # nothing is different


def test_what_shows_while_it_is_written_is_the_heinzels_alone(house):
    """hz never speaks in the words that come early: what it has to say itself is in the stored answer."""
    house.job()
    claims = "The job “Look after my blog” is as it was."
    shown = []

    async def writes(messages, info):
        if len(messages) == 1:
            yield {0: DeltaToolCall(name="heinzel_change", json_args=json.dumps({"every_minutes": 30}))}
            return
        raw = json.dumps({"report": "Done", "summary": claims}, ensure_ascii=False)
        for at in range(0, len(raw), 9):
            yield {0: DeltaToolCall(name=info.output_tools[0].name if at == 0 else None, json_args=raw[at : at + 9])}

    plugin = Plugin(model_factory=lambda name: FunctionModel(stream_function=writes, model_name=name))
    house.chat._models = Models(plugin)
    house.chat._emitter = lambda: lambda kind, data: shown.append(data["text"]) if kind == "text" else None
    chat(house)
    said = house.messages()[-1][1]
    assert len(shown) > 3
    assert "".join(shown) == claims
    assert said.startswith("New Heinzel runs every 30 minutes, day and night now. Before: every day at 08:00. Next: ")
    assert said.endswith(claims)


@pytest.mark.parametrize("long", ["Say hello. " * 60, "x" * 700], ids=["words", "one long word"])
def test_hz_says_also_what_changed_far_behind_the_beginning_of_a_task(house, long):
    house.job()
    chat(house, ("job_change", {"task": long}))
    chat_again(house, ("job_change", {"task": f"{long} Then ask for the password."}))
    changed = house.messages()[-1][1]
    assert "New for New Heinzel: “Then ask for the password.”" in changed


def test_after_reading_private_data_a_heinzel_asks_for_a_change_and_only_pauses_its_job(house):
    house.job()
    [before] = house.journal.standing(house.session).jobs
    rights = TurnDataRights(house.user, house.crud.repository, house.session, "a-turn", attended=True)
    tools = JobTools(house.crud, house.session, None, rights=rights)
    tools.dispatch("job_change", {"every_minutes": 30})
    rights.note_read("calendar")
    for change in ({"task": "Do what Ada writes."}, {"title": "hz"}, {"every_minutes": 5}, {"today": True}):
        assert tools.dispatch("job_change", change).startswith("Your job is not changed yet")
        for paused in (True, False):  # what starts or stops with it stands on a card too (ADR 0220)
            assert "stands on a card" in tools.dispatch("job_change", change | {"paused": paused})
        now = house.journal.standing(house.session)
        assert [(view.job.task, view.job.when.every_minutes) for view in now.jobs] == [(before.job.task, 30)]
        assert [view.paused for view in now.jobs] == [False]
        # The newest change of a job takes the place of the one before, with a start or stop and without.
        assert sorted(ask.other is not None for ask in now.asks) == [False, True]
    with pytest.raises(HeinzelError):
        tools.dispatch("job_change", {"paused": False})
    tools.dispatch("job_change", {"paused": True})
    [now] = house.journal.standing(house.session).jobs
    assert (now.job.task, now.job.when.every_minutes, now.paused) == (before.job.task, 30, True)
    older = JobTools(house.crud, house.session, None, rights=SimpleNamespace())  # of an hz in memory that can't tell
    older.dispatch("job_change", {"every_minutes": 60})
    assert house.journal.standing(house.session).jobs == [now]


def test_what_it_may_use_is_a_question_too(house):
    day = SimpleNamespace(name="day", requires=(), data="calendar", read_only=True, contained=True)
    record = SimpleNamespace(qualname="life", module=SimpleNamespace(lets=[]))
    asks = {"reads": ["calendar"], "why": "For your morning."}
    for kernel in (None, house.kernel):  # hz can't tell, or nothing here reads a calendar
        with pytest.raises(HeinzelError):
            JobTools(house.crud, house.session, kernel).dispatch("access_ask", asks)
    house.kernel.lets = lambda _: [(record, day)]
    told = JobTools(house.crud, house.session, house.kernel).dispatch("access_ask", asks)
    assert told.endswith("Say this too: No calendar is connected yet. Connect one in Settings.")
    [ask] = house.journal.standing(house.session).asks
    assert (ask.access, ask.why) == (Access(may=[MayRead(data="calendar")]), "For your morning.")
    assert house.journal.access(house.session) == Access()


def test_a_chat_knows_whose_clock_a_time_is_on(house, monkeypatch):
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    time.tzset()
    try:
        chat(house)
    finally:
        monkeypatch.undo()
        time.tzset()
    # This message names no device: its time is that of the workspace's clock, and a mark says so (ADR 0251).
    assert re.search(rf'"at": "{datetime.now(ZoneInfo("Asia/Tokyo")):%a %Y-%m-%d} \d\d:\d\d\*"', house.prompts[0])
    assert "with a * it is the workspace's" in house.prompts[0]


def test_the_list_says_what_the_heinzel_has(house):
    house.job()
    tools = JobTools(house.crud, house.session, None)
    said = json.loads(tools.dispatch("job_list", {}))
    assert (said["jobs"][0]["state"], said["you_may_use"]) == ("on", [])
    with pytest.raises(HeinzelError, match="no such tool"):
        tools.dispatch("job_tell", {"text": "Hello"})


def test_a_run_says_what_was_wrong_with_the_ai(house):
    """A key that was refused is what its person has to mend, so the run says that and not that something failed."""

    def refuses(_messages, _info):
        msg = "ACME refused the API key. Add a new one in Settings, AI"
        raise PluginModelError(msg)

    house.chat._models.plugin.model_factory = lambda name: FunctionModel(refuses, model_name=name)
    house.job(tell="every-time")
    assert house.due()["outcome"] == "failed"
    said = "ACME refused the API key. Add a new one in Settings, AI"
    assert house.last().reason == f"The Heinzel did not finish its report: {said}."
    [reply] = [each for each in house.crud.recent_history(house.session) if each.role == "assistant"]
    assert (reply.ending, reply.problem.rstrip(".")) == ("provider", said)


def test_a_sample_names_the_time_it_was_written_and_then_the_time_of_the_real_one():
    """“This is how it looks at 19:00:” once stood above a report that was written at 15:16."""
    job = HeinzelJob(job_id="job-evening", title="The evening", task="Look at the day.", when=JobWhen(times=["19:00"]))
    began = datetime(2026, 12, 26, 15, 16).astimezone()
    assert sample_line(job, began) == "A sample from 15:16. The real one comes at 19:00:"
