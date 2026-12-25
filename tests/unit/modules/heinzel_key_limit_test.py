"""What a Heinzel may cost when a key pays for each answer: one message, a month, its jobs, and how it goes on."""

import asyncio
import contextlib
import os
import threading
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import (
    AgentRunError,
    ModelConnectionError,
    ModelHTTPError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import (
    BinaryContent,
    DocumentUrl,
    ImageUrl,
    ModelRequest,
    ModelResponse,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from heinzel import Config, CurrentUser, HeinzelError, JobInactive, SessionEvent, UsageEntry
from heinzel.kernel import ModelOffer
from heinzel.modules.heinzel import _job_runs, _job_turn, _key_limit, _plugin_turn
from heinzel.modules.heinzel._job_limit import day_limit, keep_use, limit_of, set_limit, tell_if_held, used_by
from heinzel.modules.heinzel._job_records import ENDED
from heinzel.modules.heinzel._key_bills import ASKED, BILLED, billed
from heinzel.modules.heinzel._key_limit import KeyLimit, LimitReachedError, first_of_month, month_used_up
from heinzel.modules.heinzel._key_total import KeyTotal
from heinzel.modules.heinzel._level_operations import level_view
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._plugin_turn import guard
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionCosts
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.modules.heinzel._turn_stop import STOP
from heinzel.spec._ai_model_types import PluginModelError
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.user_chat_plugin_test import Paid, Settings, answer, service

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

DEAR = RequestUsage(input_tokens=200_000, output_tokens=0)
"""Twenty cents on the model of `Paid`."""


class Chat:
    """A Heinzel on a model that costs twenty cents a request and looks for a tool again and again."""

    def __init__(self, tmp_path, user, request="new", **plugin) -> None:
        self.asked, self.usage, self.ends = 0, list[UsageEntry](), False
        self.costs = SessionCosts(session_max_usd=10, message_max_usd=1)
        self.crud = SessionCrud(PersonalSessionRepository(user), lambda: self.costs)
        self.session = self.crud.new_chat(request).session_id
        self.crud.accept(self.session, MessageRequest(request_id="hello", text="Hello"))
        self.plugin = Paid(model_factory=lambda name: FunctionModel(self.model, model_name=name), **plugin)
        self.service = service(self.crud, user, self.plugin, Settings(), self.usage)

    def model(self, messages, info):
        self.asked += 1
        if self.ends:
            return answer(messages, info)
        look = ToolCallPart("use_tool", {"name": f"look-{self.asked}", "arguments": {}})
        return ModelResponse(parts=[look], usage=DEAR, model_name="claude-haiku-4-5")

    def say(self, request, text="Go on"):
        if request != "hello":
            self.crud.accept(self.session, MessageRequest(request_id=request, text=text))
        return asyncio.run(self.service.answer(self.session, request)).message

    def paid(self, usd):
        """As if it had cost this much before."""
        with self.crud.repository.control_writer(self.session) as writer:
            writer.append(BILLED, turn="before", data={"usd": usd})


@pytest.fixture
def chat(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        yield Chat(tmp_path, user)


def test_the_usual_limits():
    usual = HeinzelSettings()
    assert (usual.message_max_usd, usual.jobs_day_max_usd) == (1.0, 1.0)
    assert (usual.session_max_usd, usual.all_month_max_usd) == (10.0, 20.0)


@pytest.mark.parametrize(
    ("kept", "holds"),
    [
        ({}, (20, 10, 1, 1)),
        ({"message_max_usd": 3, "jobs_day_max_usd": 4}, (20, 10, 3, 4)),
        ({"session_max_usd": 0.5}, (20, 0.5, 0.5, 0.5)),
        ({"all_month_max_usd": 0.25}, (0.25, 10, 0.25, 0.25)),
    ],
)
def test_an_answer_and_a_day_never_have_more_than_the_month(monkeypatch, kept, holds):
    """Also when a file or a terminal says so; the dialog doesn't take it."""
    config = Config(files=(), data={"heinzel": kept})
    monkeypatch.setattr(Config, "load", classmethod(lambda _cls, _cwd=None: config))
    now = _key_limit.limits_now()
    assert (now.all_month_max_usd, now.session_max_usd, now.message_max_usd, now.jobs_day_max_usd) == holds


def test_one_message_ends_at_its_limit_and_go_on_carries_on(chat):
    said = chat.say("hello")
    assert chat.asked == 5, "the fifth reaches the dollar, and no sixth is asked for"
    assert (said.ending, said.status, said.limit) == ("tokens", "budget", "heinzel.message_max_usd")
    assert "it reached your limit of $1.00 for one answer" in said.text
    assert 'Say "Go on"' in said.text
    chat.ends = True
    assert chat.say("more").ending is None
    assert chat.crud.snapshot(chat.session).costs.spent_usd == pytest.approx(1.0, abs=0.01)


def test_the_limit_is_read_anew_before_each_request(chat):
    chat.costs = SessionCosts(session_max_usd=10, message_max_usd=0.4)
    assert "$0.40" in chat.say("hello").text
    assert chat.asked == 2
    chat.costs = SessionCosts(session_max_usd=10, message_max_usd=0)
    assert chat.say("more").limit == "heinzel.message_max_usd"
    assert chat.asked == 2


def test_a_month_ends_at_its_limit_until_the_person_raises_it(chat):
    chat.paid(9.7)
    said = chat.say("hello")
    assert chat.asked == 2
    assert said.limit == "heinzel.session_max_usd"
    assert "it reached your limit of $10.00 a month" in said.text
    assert "when you raise the limit" in said.text
    view = level_view(chat.service, chat.crud, chat.session)
    assert view.problem == month_used_up(chat.crud, chat.session)
    assert (view.limit, view.runs_as) == ("heinzel.session_max_usd", None)
    assert chat.say("more").limit == "heinzel.session_max_usd"
    assert chat.asked == 2, "a new message asks for nothing"
    chat.costs = SessionCosts(session_max_usd=20, message_max_usd=1)
    chat.ends = True
    assert chat.say("raised").ending is None
    assert level_view(chat.service, chat.crud, chat.session).limit is None


def test_what_a_plan_covers_is_no_bill(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        chat = Chat(tmp_path, user, billing="plan", prices="anthropic")
        said = chat.say("hello")
        assert said.limit is None
        assert chat.asked > 5
        assert chat.crud.snapshot(chat.session).costs.spent_usd == 0
        chat.paid(99)
        assert chat.service.access_problem(chat.session) is None


@pytest.fixture
def disk(chat, monkeypatch):
    """A disk that can be full: nothing more is written into the Heinzel's journal of what it paid."""
    real, disk = chat.crud.repository.control_writer, SimpleNamespace(full=lambda: False)

    @contextmanager
    def writer(session):
        with real(session) as journal:
            append = journal.append

            def kept(kind, **more):
                if kind in {ASKED, BILLED} and disk.full():
                    msg = "The disk is full"
                    raise OSError(msg)
                return append(kind, **more)

            journal.append = kept
            yield journal

    monkeypatch.setattr(chat.crud.repository, "control_writer", writer)
    return disk


def test_a_request_that_can_not_be_written_down_is_not_sent(chat, disk):
    disk.full = lambda: True
    said = chat.say("hello")
    assert chat.asked == 0
    assert _key_limit.UNCOUNTED in said.text
    assert said.limit is None


def test_a_price_that_can_not_be_kept_leaves_the_most_it_can_be(chat, disk):
    chat.ends, disk.full = True, lambda: chat.asked == 1
    assert chat.say("hello").ending is None
    assert spent(chat) > 0.08, "16,384 tokens of five dollars a million, and what it read"
    assert everyone(chat) == pytest.approx(spent(chat))


def spent(chat) -> float:
    return billed(chat.crud.repository.control_read(chat.session).events)


def everyone(chat) -> float:
    return KeyTotal(chat.crud.repository).spent(first_of_month())


NOW = datetime(2026, 3, 4, 12, tzinfo=UTC)


def record(usd, at=NOW, turn="t") -> SessionEvent:
    return SessionEvent(seq=1, prev="0" * 64, ts=at, kind=BILLED, turn=turn, data={"usd": usd})


def test_a_month_begins_at_midnight_on_this_computer():
    began = first_of_month(NOW)
    assert (began.day, began.hour, began.minute) == (1, 0, 0)
    events = [record(3, began - timedelta(seconds=1)), record(4, began), record(5, turn="other")]
    assert billed(events, since=began) == 9
    assert billed(events, turn="t") == 7
    assert first_of_month(datetime(2026, 12, 31, 23, tzinfo=UTC)).month in {12, 1}


class DearHouse(House):
    """A House whose job costs twenty cents a request and never comes to its end."""

    def __init__(self, tmp_path) -> None:
        super().__init__(tmp_path)
        self.asked = 0
        plugin = Paid(model_factory=lambda name: FunctionModel(self.looks, model_name=name))
        self.usage = list[UsageEntry]()
        self.chat = service(self.crud, self.user, plugin, Settings(), self.usage)
        self.costs = SessionCosts(session_max_usd=0.8, message_max_usd=0.4)
        self.crud.costs = lambda: self.costs
        self.runs = type(self.runs)(self.kernel, self.crud, self.chat)

    def paid(self, **since):
        return billed(self.crud.repository.control_read(self.session).events, **since)

    def looks(self, _messages, _info):
        self.asked += 1
        look = ToolCallPart("use_tool", {"name": f"look-{self.asked}", "arguments": {}})
        return ModelResponse(parts=[look], usage=DEAR, model_name="claude-haiku-4-5")


def test_a_run_of_a_job_is_held_to_the_same_limits(tmp_path):
    house = DearHouse(tmp_path)
    with house.user.local("cli"):
        house.job(tell="every-time")
        assert house.due()["outcome"] == "failed"
        run = house.last()
        assert house.asked == 2
        assert run.reason == "The Heinzel did not finish its report: it reached your limit of $0.40 for one answer."
        assert run.limit == "heinzel.message_max_usd"
        assert house.paid() == pytest.approx(0.4)
        house.runs.now(house.session, "blog", wait=True)
        assert house.asked == 4
        assert house.paid() == pytest.approx(0.8)
        pressed = house.runs.now(house.session, "blog", wait=True)
        assert (pressed.outcome, pressed.limit) == ("failed", "heinzel.session_max_usd")
        assert pressed.reason == month_used_up(house.crud, house.session)
        assert isinstance(house.due(), JobInactive), "said once, then it waits quietly"
        assert house.asked == 4


def test_no_job_starts_by_itself_once_the_day_has_reached_its_limit(tmp_path):
    """The one limit of a day, for a key as for a plan, with the amount from the settings (ADR 0203)."""
    house = DearHouse(tmp_path)
    house.costs = SessionCosts(session_max_usd=10, message_max_usd=0.4, jobs_day_max_usd=0.7)

    def day(**ahead):
        events = house.crud.repository.control_read(house.session).events
        return day_limit(events, datetime.now(UTC) + timedelta(**ahead), usual=0.7)

    with house.user.local("cli"):
        house.job(tell="every-time")
        assert house.due()["outcome"] == house.due()["outcome"] == "failed"
        assert (house.asked, house.last().limit) == (4, "heinzel.message_max_usd"), "a run that has begun is finished"
        assert house.last().cost_usd == pytest.approx(0.4)
        held = limit_of(house.crud, house.session)
        assert (held.usd, held.used_usd, held.until is None) == (0.7, pytest.approx(0.8), False), "each request once"
        assert isinstance(house.due(), JobInactive)
        assert house.asked == 4
        assert house.chat.access_problem(house.session) is None, "its person can still write to it"
        assert day(days=1).until is None, "a new day"
        reached, house.costs = house.costs, house.costs.model_copy(update={"jobs_day_max_usd": 5})
        assert limit_of(house.crud, house.session).until is None, "raised in the settings: they go on at once"
        house.costs = reached
        assert house.runs.now(house.session, "blog", wait=True).limit == "heinzel.message_max_usd"
        assert house.asked == 6, "Try it now is the person's own press"
        set_limit(house.crud, house.session, 5)
        assert (limit_of(house.crud, house.session).usd, house.due()["outcome"]) == (5, "failed"), "this one may more"
        assert house.asked == 8


def test_a_key_and_a_plan_count_for_the_same_day(tmp_path):
    """The Heinzel changed its AI at noon; what broke off counts as the most until its price is known."""
    house = DearHouse(tmp_path)
    with house.user.local("cli"):
        house.job()
        keep_use(house.crud, house.session, "blog", "run-of-the-morning", 0.3)
        key = KeyLimit(house.crud, house.session, "t", job=True, run="run-of-the-afternoon")
        asked = key.ask(0.5)
        assert limit_of(house.crud, house.session, at_most=True).used_usd == pytest.approx(0.8)
        assert limit_of(house.crud, house.session).used_usd == pytest.approx(0.3), "its price is on its way"
        key.paid(asked, 0.1)
        assert limit_of(house.crud, house.session).used_usd == pytest.approx(0.4)
        events = house.crud.repository.control_read(house.session).events
        assert (used_by(events, "run-of-the-morning"), used_by(events, "run-of-the-afternoon")) == (0.3, 0.1)
        assert used_by(events, "another") is None


def test_while_a_run_asks_nobody_hears_that_the_jobs_pause(tmp_path):
    """A request counts as the most it can cost, many times its price: the job beside it lost its time by that."""
    house = DearHouse(tmp_path)
    with house.user.local("cli"):
        house.job(tell="never")
        keep_use(house.crud, house.session, "blog", "run-of-the-morning", 0.3)
        key = KeyLimit(house.crud, house.session, "t", job=True, run="run-now")
        asked = key.ask(0.9)
        assert limit_of(house.crud, house.session).until is None
        assert limit_of(house.crud, house.session, at_most=True).until is not None, "for the one who holds the lock"
        assert tell_if_held(house.crud, house.session, lambda: house.notices).until is None
        assert house.notices.sent == []
        key.paid(asked, 0.02)
        assert limit_of(house.crud, house.session, at_most=True).used_usd == pytest.approx(0.32)


def test_a_request_whose_run_ended_without_its_price_counts_the_most_everywhere(tmp_path):
    house = DearHouse(tmp_path)
    with house.user.local("cli"):
        house.job()
        KeyLimit(house.crud, house.session, "t", job=True, run="run-that-died").ask(1.2)
        assert limit_of(house.crud, house.session).until is None
        with house.crud.repository.control_writer(house.session) as writer:
            writer.append(ENDED, key="run-that-died", data={"job_id": "blog", "outcome": "failed", "cost_usd": 1.2})
        day = limit_of(house.crud, house.session)
        assert (day.used_usd, day.until is None) == (pytest.approx(1.2), False)


def test_what_the_person_wrote_for_counts_to_no_day_of_its_jobs(chat):
    chat.costs = SessionCosts(session_max_usd=10, message_max_usd=0.4, jobs_day_max_usd=0.2)
    assert chat.say("hello").limit == "heinzel.message_max_usd"
    assert (limit_of(chat.crud, chat.session).used_usd, limit_of(chat.crud, chat.session).until) == (0, None)


def test_the_ledger_says_for_which_job_it_was(tmp_path):
    house = DearHouse(tmp_path)
    with house.user.local("cli"):
        house.job()
        house.due()
    entry = house.usage[0]
    assert (entry.session, entry.job, entry.cause) == (house.session, "blog", "scheduled")
    assert entry.job_title
    assert entry.turn


class SlowHouse(DearHouse):
    """A House whose AI is asked, works, and never answers in time."""

    async def looks(self, _messages, _info):
        self.asked += 1
        await asyncio.sleep(30)


def test_requests_that_time_out_reach_a_limit_too(tmp_path, monkeypatch):
    """Each was sent and may be billed: it counts as all it was given to read and all it may write."""
    pace = replace(_job_turn.PACE, request_seconds=0.5, closing_seconds=0.5, seconds=20.0)  # room to be sent at all
    for module in (_job_turn, _job_runs):
        monkeypatch.setattr(module, "PACE", pace)
    house = SlowHouse(tmp_path)
    house.costs = SessionCosts(session_max_usd=10, message_max_usd=1, jobs_day_max_usd=0.2)
    with house.user.local("cli"):
        house.job()
        ended = [house.due() for _ in range(6)]
    assert house.asked == 3, "16,384 tokens of five dollars a million are 8 cents, and it read something"
    assert isinstance(ended[-1], JobInactive)
    assert {entry.cost_usd for entry in house.usage} == {None}, "the ledger says that nobody knows"


def hook_of(chat, *, job=False, model="claude-haiku-4-5"):
    return guard(
        access="acme",
        offer=ModelOffer(id=model),
        effort=None,
        verify=lambda: None,
        record=chat.usage.append,
        cause="scheduled" if job else "chat",
        prices="anthropic",
        billing="api",
        limit=_key_limit.KeyLimit(chat.crud, chat.session, "t", job=job),
    )


REQUEST = SimpleNamespace(messages=["x" * 2_000_000], model_request_parameters="")
READ = 1.25
"""A million tokens at a dollar, kept in the prompt cache for a quarter more."""


async def ends_with(hook, exc):
    async def handler(_request):
        raise exc

    with pytest.raises((HeinzelError, AgentRunError, asyncio.CancelledError)):
        await hook.wrap_model_request(SimpleNamespace(), request_context=REQUEST, handler=handler)


def test_a_request_is_written_down_before_it_is_sent(chat):
    """So one that ends with hz itself, or with the computer, counts too."""
    seen = []

    async def handler(_request):
        seen.append((spent(chat), everyone(chat)))
        return ModelResponse(parts=[], usage=DEAR, model_name="claude-haiku-4-5")

    asyncio.run(hook_of(chat).wrap_model_request(SimpleNamespace(), request_context=REQUEST, handler=handler))
    assert seen == [(pytest.approx(READ + 16384 * 5e-6, rel=0.01),) * 2]
    assert spent(chat) == everyone(chat) == pytest.approx(0.2), "then its price takes that place"


def after(exc, before):
    exc.__context__ = before
    return exc


def in_other_words(exc):
    said = HeinzelError("The plugin says it in its own words")
    said.__context__ = exc  # as `raise ... from None` leaves it
    return said


@pytest.mark.parametrize("job", [False, True])
@pytest.mark.parametrize(
    "exc",
    [
        ModelTimeoutError("m", "read timeout", phase="read"),
        ModelConnectionError("m", "reset", phase="write"),
        ModelConnectionError("m", "closed"),
        ModelHTTPError(408, "m"),
        ModelHTTPError(504, "m"),
        ModelHTTPError(529, "m", in_stream=True),
        pytest.param(after(ModelTimeoutError("m", "again", phase="read"), ModelHTTPError(529, "m")), id="again"),
        UnexpectedModelBehavior("half an answer"),
        RuntimeError("anything else"),
        asyncio.CancelledError(),
    ],
    ids=lambda exc: f"{type(exc).__name__}-{getattr(exc, 'phase', getattr(exc, 'status_code', ''))}",
)
def test_a_request_without_an_answer_counts_as_the_most_it_can_have_cost(chat, exc, job):
    asyncio.run(ends_with(hook_of(chat, job=job), exc))
    assert spent(chat) == everyone(chat) == pytest.approx(READ + 16384 * 5e-6, rel=0.01)
    assert [entry.cost_usd for entry in chat.usage] == [None]


@pytest.mark.parametrize(("job", "over", "written"), [(False, False, 0), (False, True, 16384), (True, False, 16384)])
def test_only_a_stop_by_the_person_ends_the_work_of_the_provider_too(chat, job, over, written):
    """Not one that is over, and not at a job: whatever else cuts a line, the provider may work on to the end."""
    with chat.crud.repository.control_writer(chat.session) as writer:
        writer.append(STOP, turn="another", key="another", data={})
        writer.append(STOP, turn="t", key="t", data={"over": True} if over else {})
    asyncio.run(ends_with(hook_of(chat, job=job), asyncio.CancelledError()))
    assert spent(chat) == everyone(chat) == pytest.approx(READ + written * 5e-6, rel=0.01)


def reads(*parts, window=None):
    """The tokens counted for a request with these parts and a hundred thousand of text."""
    messages = [ModelRequest(parts=[UserPromptPart("x" * 200_000)]), SimpleNamespace(parts=parts)]
    return _plugin_turn.reads(SimpleNamespace(messages=messages, model_request_parameters=""), window)


def test_a_picture_counts_as_what_a_model_reads_of_it_and_not_by_its_bytes():
    """A megabyte of a browser tab is a cent or less, not dollars, wherever it stands and each time it is sent."""
    tab, other = (BinaryContent(data=os.urandom(1_000_000), media_type="image/png") for _ in range(2))
    alone = reads()
    assert alone == pytest.approx(100_000, rel=0.01)
    several = [UserPromptPart(["Two tabs", tab, other]), ToolReturnPart("look", {"tabs": [tab]}, tool_call_id="c")]
    several.append(ToolReturnPart("look", tab, tool_call_id="d"))
    assert reads(*several) - alone == pytest.approx(20_000, abs=1000)
    assert reads(UserPromptPart([ImageUrl("https://example.com/a.png")])) - alone == pytest.approx(5000, abs=500)


def test_what_is_no_text_is_never_counted_too_low():
    alone, data = reads(), os.urandom(100_000)
    assert reads(UserPromptPart([BinaryContent(data=data, media_type="application/pdf")])) - alone > 100_000
    assert reads(ThinkingPart("why" * 1000, signature="s" * 9000)) - alone >= 6000
    behind = UserPromptPart([DocumentUrl("https://example.com/a.pdf")])
    assert reads(behind, window=1_000_000) == 1_000_000, "nobody knows how long it is"


def test_no_request_counts_for_more_than_the_model_can_read(chat):
    """What doesn't fit into its window is refused, and then nobody is billed."""
    assert reads(window=30_000) == 30_000
    large = SimpleNamespace(messages=["x" * 9_000_000], model_request_parameters="")
    hook = hook_of(chat)
    without = hook._most(large)
    hook.offer = hook.offer.model_copy(update={"context_window": 200_000})
    assert hook._most(large) == pytest.approx(0.25 + 16384 * 5e-6, rel=0.01)
    assert without > 5
    large.model = SimpleNamespace(context_window=400_000)
    assert hook._most(large) == pytest.approx(0.5 + 16384 * 5e-6, rel=0.01), "the larger one, if two are named"


def test_a_turn_that_ends_before_its_request_is_sent_costs_nothing(chat, monkeypatch):
    real, began, ended, sent = _key_limit.KeyLimit._keep, threading.Event(), threading.Event(), []

    def slow(self, kind, asked, usd):
        real(self, kind, asked, usd)
        began.set()
        ended.wait(scaled(20))

    async def handler(_request):
        sent.append(1)

    async def ends():
        hook = hook_of(chat)
        task = asyncio.create_task(hook.wrap_model_request(None, request_context=REQUEST, handler=handler))
        await asyncio.to_thread(began.wait, scaled(20))
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        ended.set()

    monkeypatch.setattr(_key_limit.KeyLimit, "_keep", slow)
    asyncio.run(ends())
    assert not sent
    assert spent(chat) == everyone(chat) == 0


@pytest.mark.parametrize(
    "exc",
    [
        ModelConnectionError("m", "no network", phase="connect"),
        ModelHTTPError(401, "m"),
        ModelHTTPError(429, "m"),
        ModelHTTPError(529, "m"),
        in_other_words(ModelHTTPError(402, "m")),
        UsageLimitExceeded("too many requests"),
    ],
    ids=lambda exc: f"{type(exc).__name__}-{getattr(exc, 'phase', getattr(exc, 'status_code', ''))}",
)
def test_a_request_nobody_is_billed_for_costs_nothing(chat, exc):
    asyncio.run(ends_with(hook_of(chat), exc))
    assert spent(chat) == everyone(chat) == 0
    assert chat.usage == []


def test_a_stop_counts_what_a_model_writes_in_that_time(chat):
    """Twenty seconds of work are no full answer."""
    hook = hook_of(chat)
    assert hook._most(REQUEST, 20) == pytest.approx(READ + 6000 * 5e-6, rel=0.01)
    assert hook._most(REQUEST, 600) == hook._most(REQUEST) == pytest.approx(READ + 16384 * 5e-6, rel=0.01)


def test_all_heinzels_together_end_at_their_limit(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        first, second = Chat(tmp_path, user), Chat(tmp_path, user, "another")
        assert first.session != second.session
        limits = SessionCosts(session_max_usd=10, message_max_usd=0.4, all_month_max_usd=0.7)
        first.costs = second.costs = limits
        assert first.say("hello").limit == "heinzel.message_max_usd"
        said = second.say("hello")
        assert (first.asked, second.asked) == (2, 2)
        assert said.limit == "heinzel.all_month_max_usd"
        assert "all Heinzels together reached your limit of $0.70 a month" in said.text
        for chat in (first, second):
            view = level_view(chat.service, chat.crud, chat.session)
            assert (view.limit, view.runs_as) == ("heinzel.all_month_max_usd", None)
            assert view.problem == (
                "All Heinzels together have reached your limit of $0.70 a month. "
                "They go on next month, or when you raise it."
            )
            assert chat.say("more").limit == "heinzel.all_month_max_usd"
        assert (first.asked, second.asked) == (2, 2)
        first.costs = second.costs = limits.model_copy(update={"all_month_max_usd": 5})
        first.ends = second.ends = True
        assert first.say("raised").ending is None
        assert level_view(second.service, second.crud, second.session).limit is None


def test_a_request_that_is_under_way_counts_for_the_others(tmp_path):
    """Two Heinzels that work at the same moment pass the limit by one request together, not by one each."""
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        first, second = Chat(tmp_path, user), Chat(tmp_path, user, "another")
        first.costs = second.costs = SessionCosts(session_max_usd=10, message_max_usd=1, all_month_max_usd=0.3)
        asked = _key_limit.KeyLimit(first.crud, first.session, "t").ask(0.35)
        with pytest.raises(LimitReachedError, match="all Heinzels together"):
            _key_limit.KeyLimit(second.crud, second.session, "t").ask(0.01)
        _key_limit.KeyLimit(first.crud, first.session, "t").paid(asked, 0.02)
        _key_limit.KeyLimit(second.crud, second.session, "t").ask(0.01)


def test_the_second_of_two_that_passed_the_check_together_is_still_held(chat):
    """The sum is asked once more under its own lock, in the same step that writes the request down."""
    total, month = KeyTotal(chat.crud.repository), first_of_month()
    assert total.ask(month, "first", 0.3, 0.3, {})
    assert not total.ask(month, "second", 0.1, 0.3, {})
    assert total.spent(month) == pytest.approx(0.3), "and nothing of it is written down"


def test_the_sum_begins_anew_with_the_month_and_outlives_its_index(chat, monkeypatch):
    limit = _key_limit.KeyLimit(chat.crud, chat.session, "t")
    asked = limit.ask(0.5)
    now = first_of_month()
    monkeypatch.setattr(_key_limit, "first_of_month", lambda *_: now + timedelta(days=32))
    limit.paid(asked, 0.3)
    total = KeyTotal(chat.crud.repository)
    assert (total.spent(now), total.spent(now + timedelta(days=32))) == (pytest.approx(0.3), 0)
    root = total._store().root
    (root / "index.sqlite").unlink()
    assert total.spent(now) == pytest.approx(0.3)


def test_a_sum_that_can_not_be_read_sends_nothing(chat):
    _key_limit.KeyLimit(chat.crud, chat.session, "t").ask(0.5)
    store = KeyTotal(chat.crud.repository)._store()
    journal = next(store.root.glob("month-*/session.jsonl"))
    journal.write_bytes(journal.read_bytes().replace(b"0.5", b"0.0"))
    assert "needs repair" in chat.service.access_problem(chat.session)
    with pytest.raises(LimitReachedError, match="could not keep"):
        _key_limit.KeyLimit(chat.crud, chat.session, "t").ask(0.5)


def test_a_job_waits_too_when_all_heinzels_have_reached_their_limit(tmp_path):
    house = DearHouse(tmp_path)
    house.costs = SessionCosts(session_max_usd=10, message_max_usd=1, all_month_max_usd=0.3)
    with house.user.local("cli"):
        house.job(tell="every-time")
        assert house.due()["outcome"] == "failed"
        assert (house.asked, house.last().limit) == (2, "heinzel.all_month_max_usd")
        assert house.due()["outcome"] == "failed"
        assert house.last().reason.startswith("All Heinzels together have reached your limit of $0.30 a month.")
        assert isinstance(house.due(), JobInactive), "said once, then it waits quietly"
        assert house.runs.now(house.session, "blog", wait=True).limit == "heinzel.all_month_max_usd"
        assert house.asked == 2


def test_an_answer_under_a_name_without_a_price_costs_what_the_model_asked_for_does(chat):
    real = chat.model
    chat.model = lambda messages, info: replace(real(messages, info), model_name="claude-haiku-9")
    assert chat.say("hello").limit == "heinzel.message_max_usd"
    assert chat.asked == 5


def test_a_model_without_a_price_is_not_asked(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        chat = Chat(tmp_path, user, prices="acme")
        why = chat.service.access_problem(chat.session)
        assert why == (
            "hz doesn't know what claude-haiku-4-5 costs, so your limits in US dollars can't hold. "
            "Choose another model in Settings, AI."
        )
        with pytest.raises(HeinzelError, match="doesn't know what claude-haiku-4-5 costs"):
            chat.say("hello")
        with pytest.raises(PluginModelError, match="doesn't know what claude-haiku-9 costs"):
            hook_of(chat, model="claude-haiku-9")._ask(REQUEST)
        assert (chat.asked, spent(chat)) == (0, 0)
