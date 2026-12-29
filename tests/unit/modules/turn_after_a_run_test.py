"""What the person writes while a run of their Heinzel's own is at work is answered after it, once (ADR 0157)."""

import contextlib
import json
import threading
import time
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import CallIdentity, HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _behind_a_run, _job_runs, _next_in_line, _taken_up
from heinzel.modules.heinzel._job_left import folder_of
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._stop_now import run_answer
from heinzel.modules.heinzel._taken_up import TakenUp
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.services.core import _held_work
from heinzel.services.core._private_control import private_write
from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_job_runs_test import ALL, House
from tests.unit.modules.heinzel_message_test import crew  # noqa: F401 - a fixture
from tests.unit.modules.long_turn_test import say

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
TASK = "Say whether the blog is well."
A_RUN = ContextVar("a_run", default=False)
PAGE = Caller("person", "web-session", attended=True)


class Home(House):
    """A Heinzel whose run waits in the middle until `goes_on` is set, or until the person stops it."""

    def __init__(self, tmp_path) -> None:
        super().__init__(tmp_path)
        self.at_work, self.goes_on = threading.Event(), threading.Event()
        self.broken = self.fails = False
        self.asked: list[str] = []
        self.ending = False
        dispatch = self.chat.dispatch

        async def dispatched(*args, **more):
            A_RUN.set(more.get("job") is not None)
            return await dispatch(*args, **more)

        self.chat.dispatch = dispatched
        self.runs._ends = lambda: lambda: self.ending
        self.page("hello").end()  # what the fixture leaves waiting
        self.asked.clear()

    def model(self, messages, info):
        if self.fails:
            raise ModelHTTPError(503, "scripted")
        if not A_RUN.get():
            self.asked.append(str(messages))
            return say(info, f"Answer {len(self.asked)}")
        self.at_work.set()
        self.goes_on.wait(process_hang())
        if self.broken:
            raise ModelHTTPError(503, "scripted")
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "All pages answer."})])

    def begins(self) -> threading.Thread:
        """A run by the background service; it is at work when this returns."""
        self.job()
        run = threading.Thread(target=self.due)
        run.start()
        assert self.at_work.wait(process_hang())
        return run

    def write(self, *requests: str, when_busy="follow_up") -> None:
        with self.user.local("web-session"):
            for request in requests:
                said = MessageRequest(request_id=request, text=f"Say {request}", when_busy=when_busy)
                self.crud.accept(self.session, said)

    def page(self, request: str) -> "Page":
        """A page that asks for the answer to `request` now."""
        page = Page(self, request)
        page.start()
        return page

    def run_id(self) -> str:
        return self.last().run_id

    def answers(self) -> list[str]:
        """Every answer to the person, without the reports."""
        with self.user.local("cli"):
            items = self.crud.snapshot(self.session).messages
        said = [each for each in items if each.role == "assistant" and each.job_run is None and not each.took_in]
        return [each.text for each in said][1:]

    def is_over(self) -> None:
        _held_work.wait()


class Page(threading.Thread):
    def __init__(self, home: Home, request: str) -> None:
        super().__init__(daemon=True)
        self.home, self.request, self.failed, self.answer = home, request, None, None

    def run(self) -> None:
        try:
            with self.home.user.local("web-session"), calling(PAGE):
                self.answer = run_answer(self.home.chat.answer(self.home.session, self.request))
        except Exception as exc:  # noqa: BLE001 - the test looks at it
            self.failed = exc

    def end(self) -> str:
        self.join(process_hang())
        assert self.failed is None, self.failed
        return self.answer.message.text


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(_next_in_line, "PAGE_ASKS", 0.05)
    monkeypatch.setattr(_next_in_line, "WAIT", 0.05)
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 0.05)
    monkeypatch.setattr(_taken_up, "PAGE_COMES", 0.0)
    monkeypatch.setattr(_job_runs, "WAIT", 0.05)
    made = Home(tmp_path)
    with made.user.local("cli"):
        yield made
    made.goes_on.set()
    made.is_over()


def state(home: Home, request: str):
    with home.user.local("web-session"):
        return home.chat.turn_state(home.session, request)


def test_an_open_page_waits_for_the_run_and_gets_its_answer(home):
    run = home.begins()
    home.write("first")
    page = home.page("first")
    time.sleep(scaled(0.3))
    assert page.is_alive(), page.failed
    assert home.asked == []
    home.goes_on.set()
    assert page.end() == "Answer 1"
    run.join(process_hang())
    home.is_over()
    assert home.answers() == ["Answer 1"]
    assert home.last().outcome == "done"


def test_without_a_page_hz_answers_it_once(home):
    run = home.begins()
    home.write("first")
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert home.answers() == ["Answer 1"]


def test_an_open_page_has_its_moment_to_ask(home, monkeypatch):
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 1.0)
    run = home.begins()
    home.write("first")
    home.goes_on.set()
    run.join(process_hang())
    assert home.page("first").end() == "Answer 1"
    home.is_over()
    assert home.answers() == ["Answer 1"]


@pytest.mark.parametrize("asks", [True, False])
def test_a_run_that_fails_leaves_the_message_its_answer(home, asks):
    run = home.begins()
    home.write("first")
    page = home.page("first") if asks else None
    home.broken = True
    home.goes_on.set()
    run.join(process_hang())
    if page is not None:
        page.end()
    home.is_over()
    assert home.last().outcome == "failed"
    assert home.answers() == ["Answer 1"]


@pytest.mark.parametrize("asks", [True, False])
def test_a_run_that_the_person_stops_lets_their_message_go_on(home, asks):
    run = home.begins()
    home.write("first")
    page = home.page("first") if asks else None
    with home.user.local("web-session"), calling(PAGE):
        assert home.chat.stop(home.session, home.run_id()).stopping
    home.goes_on.set()
    run.join(process_hang())
    if page is not None:
        page.end()
    home.is_over()
    assert home.last().outcome == "failed"
    assert "you stopped it" in home.last().reason.lower() + str(home.messages()).lower()
    assert home.answers() == ["Answer 1"]


def test_the_persons_own_stop_ends_their_message_and_not_the_run(home):
    run = home.begins()
    home.write("first")
    page = home.page("first")
    time.sleep(scaled(0.2))
    with home.user.local("web-session"), calling(PAGE):
        home.chat.stop(home.session, "first")
    assert "stopped" in page.end()
    assert run.is_alive()
    home.goes_on.set()
    run.join(process_hang())
    assert home.last().outcome == "done"
    assert home.asked == []


def test_several_go_into_one_answer_in_their_order(home):
    run = home.begins()
    home.write("first")
    page = home.page("first")
    home.write("second", "third", when_busy="steer")
    home.goes_on.set()
    page.end()
    run.join(process_hang())
    home.is_over()
    assert len(home.asked) == 1
    places = [home.asked[0].index(f"Say {each}") for each in ("first", "second", "third")]
    assert places == sorted(places)
    assert all(state(home, each).status == "completed" for each in ("first", "second", "third"))


def test_without_a_page_several_go_into_one_answer_too(home):
    run = home.begins()
    home.write("first")
    home.write("second", when_busy="steer")
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert len(home.asked) == 1
    assert state(home, "second").status == "completed"


def test_each_that_is_asked_for_gets_its_answer_in_its_turn(home):
    run = home.begins()
    home.write("first", "second")
    second = home.page("second")
    time.sleep(scaled(0.1))
    first = home.page("first")
    time.sleep(scaled(0.1))
    home.goes_on.set()
    assert (first.end(), second.end()) == ("Answer 1", "Answer 2")
    run.join(process_hang())


def test_hz_that_restarts_meanwhile_answers_it_after_its_start(home):
    run = home.begins()
    home.write("first")
    home.ending = True
    home.chat._ends = lambda: lambda: home.ending
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert home.answers() == []
    home.ending = False
    with home.user.using(None):
        TakenUp(home.chat, home.crud, home.user).look().join(process_hang())
    assert home.answers() == ["Answer 1"]


@pytest.mark.parametrize("job", ["blog", "messages"])
def test_a_run_whose_process_is_gone_holds_nothing_up(home, job):
    """hz was killed in the middle of a run: of a job, or of one that a message had begun, which no job stands for."""
    home.job()
    run, turn = "run-killed", interactive_turn_id("run-killed")
    started = {"job_id": job, "title": "Blog", "meant_for": None, "started_at": datetime.now(UTC).isoformat()}
    with home.crud.repository.control_writer(home.session) as writer:
        writer.append(STARTED, key=run, data=started | {"until": "2126-12-26T12:00:00+00:00"})
    home.write(run)
    with home.crud.repository.control_writer(home.session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": run})
    left = {"pid": 1, "born": "long ago", "session": home.session, "run": run}
    private_write(folder_of(home.kernel.settings.state_dir) / f"{run}.json", json.dumps(left))
    home.write("first")
    assert state(home, "first").waits_for is None  # nobody works on that run any more
    with home.user.using(CallIdentity(home.user.owner(), "daemon", "service", "hz", ALL)):
        assert home.runs.tidy() == 1
    home.is_over()
    assert home.answers() == ["Answer 1"]


def test_the_page_is_told_what_it_waits_for(home):
    run = home.begins()
    home.write("first")
    waits = state(home, "first")
    assert (waits.status, waits.waits_for) == ("pending", home.run_id())
    assert waits.seconds is not None
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert state(home, "first").waits_for is None


def test_the_window_that_waits_hears_of_the_run_and_of_its_end(home):
    heard = []
    home.chat._emitter = lambda: (
        (lambda name, data: heard.append((name, data))) if isinstance(threading.current_thread(), Page) else None
    )
    run = home.begins()
    home.write("first")
    page = home.page("first")
    time.sleep(scaled(0.3))
    assert [name for name, _ in heard] == ["waits"]
    assert heard[0][1]["request_id"] == home.run_id()
    home.goes_on.set()
    page.end()
    run.join(process_hang())
    names = [name for name, _ in heard]
    assert heard[1] == ("waits", {"request_id": None, "seconds": 0})
    assert names.index("turn") > 1


def test_a_run_lets_the_person_go_first(home):
    """Runs that follow each other do not keep the person waiting behind all of them."""
    run = home.begins()
    home.write("first")
    page = home.page("first")
    then = threading.Thread(target=home.due, args=(datetime.now(UTC) + timedelta(seconds=1),))
    then.start()
    home.goes_on.set()
    page.end()
    run.join(process_hang())
    then.join(process_hang())
    turns = [each for each in home.messages() if each[0] == "assistant"]
    assert [text for _, text, _ in turns][2] == "Answer 1"


def several(home: Home, *names: str) -> list[threading.Thread]:
    """One run of each of these jobs, all begun at the same time by the background service."""
    with home.user.local("web-session"):
        for name in names:
            job = HeinzelJob(job_id=name, title=name, task=TASK, when=JobWhen(times=["08:00"]))
            home.journal.save(home.session, job)
    slot = home.slot()

    def due(name: str) -> None:
        with home.user.using(CallIdentity(home.user.owner(), "daemon", "service", "hz", ALL)):
            home.runs.due(home.session, name, slot)

    runs = [threading.Thread(target=due, args=(name,)) for name in names]
    for run in runs:
        run.start()
    return runs


def ended(home: Home, *names: str) -> list[str]:
    return [home.journal.runs(home.session, name)[0].outcome for name in names]


def test_of_runs_in_a_row_the_rest_comes_after_the_person_and_none_is_lost(home):
    first = home.begins()
    home.write("first")
    page = home.page("first")
    later = several(home, "letters", "bills", "plants")
    time.sleep(scaled(0.3))
    home.goes_on.set()
    page.end()
    for run in [first, *later]:
        run.join(process_hang())
    assert ended(home, "blog", "letters", "bills", "plants") == ["done"] * 4
    said = [text for role, text, _ in home.messages() if role == "assistant"]
    assert said[2] == "Answer 1"  # behind the fixture's message and the run that was at work
    assert len(said) == 6


def test_a_message_that_gets_no_answer_holds_runs_up_only_for_that_time(home, monkeypatch):
    monkeypatch.setattr(_job_runs, "PERSON_FIRST", scaled(0.5))

    async def refuses(*_args, **_more):
        msg = "Your AI is signed out"
        raise HeinzelError(msg)

    monkeypatch.setattr(TakenUp, "_answer", refuses)
    home.goes_on.set()
    home.write("first")
    began = time.monotonic()
    for run in several(home, "letters", "bills", "plants"):
        run.join(process_hang())
    assert time.monotonic() - began >= scaled(0.5)
    assert ended(home, "letters", "bills", "plants") == ["done"] * 3
    assert home.answers() == []
    assert state(home, "first").status == "pending"


@pytest.mark.parametrize("ending", ["stopped", "failed", "whole"])
def test_however_a_check_in_ends_the_message_goes_on(home, ending):
    """A check-in has no run in the record, only a line of the background service."""
    service = CallIdentity(home.user.owner(), "daemon", "service", "hz", ALL)
    with home.user.using(service):
        home.crud.accept(home.session, MessageRequest(request_id="check-in", text="Look at the blog"))
    home.write("first")
    if ending == "stopped":
        with home.user.local("web-session"), calling(PAGE):
            assert home.chat.stop(home.session, "check-in").stopping
    else:
        home.fails = ending == "failed"
        with home.user.using(service):
            answer = home.chat.dispatch(
                home.session, "check-in", lambda: None, 5, 30.0, user_proposals=False, reads_data=True
            )
            with contextlib.suppress(HeinzelError):
                run_answer(answer)
        home.fails = False
    with home.user.using(service):
        TakenUp(home.chat, home.crud, home.user).after_a_run(home.session).join(process_hang())
    assert state(home, "first").status == "completed"


def test_the_longest_wait_ends_with_the_reason(home, monkeypatch):
    monkeypatch.setattr(_behind_a_run, "AT_MOST", 0.2)
    monkeypatch.setattr(_behind_a_run, "LETS_GO", 0.2)
    run = home.begins()
    home.write("first")
    page = home.page("first")
    page.join(process_hang())
    assert "Another message here is still being answered" in str(page.failed)
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert home.answers() == ["Answer 1"]


def test_a_message_from_a_terminal_or_a_yes_for_once_begins_nothing(home):
    run = home.begins()
    home.write("data-answer-a", "first")
    home.goes_on.set()
    run.join(process_hang())
    home.is_over()
    assert home.answers() == []


def test_one_that_messages_wake_again_and_again_answers_its_person_in_between(crew, monkeypatch):  # noqa: F811
    """Two others write to Nele, one after the other, and her person writes while she reads the first."""
    monkeypatch.setattr(_taken_up, "PAGE_ASKS", 0.05)
    monkeypatch.setattr(_job_runs, "WAIT", 0.05)
    nele = crew.make("Nele")
    crew.make("Bruno")
    reads, goes_on = threading.Event(), threading.Event()

    def mind(_heard) -> str:
        reads.set()
        goes_on.wait(process_hang())
        return "Read."

    crew.minds = {"Nele": mind, "Helmi": mind}
    crew.write("Helmi", "Nele", "The first")
    crew.wakes.look([nele])
    assert reads.wait(process_hang())
    crew.crud.accept(nele, MessageRequest(request_id="hello", text="Say hello"))
    crew.write("Bruno", "Nele", "The second")
    goes_on.set()
    crew.settle()
    _held_work.wait()
    shown = crew.crud.snapshot(nele).messages
    assert [each.job_run is None for each in shown if each.role == "assistant"] == [False, True, False]
    assert {each.status for each in shown if each.role == "assistant"} == {"completed"}
    assert crew.chat.turn_state(nele, "hello").status == "completed"
    assert {each.state for message in crew.all() for each in message.reached} == {"read"}
