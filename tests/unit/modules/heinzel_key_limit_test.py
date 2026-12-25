"""What a Heinzel may cost when a key pays for each answer: one message, a month, its jobs, and how it goes on."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from heinzel import CurrentUser, JobInactive, SessionEvent, UsageEntry
from heinzel.modules.heinzel import _key_limit
from heinzel.modules.heinzel._key_limit import BILLED, billed, first_of_month, month_used_up
from heinzel.modules.heinzel._level_operations import level_view
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._session_models import MessageRequest, SessionCosts
from tests.unit.modules.heinzel_job_runs_test import House
from tests.unit.modules.user_chat_plugin_test import Paid, Settings, answer, service
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

DEAR = RequestUsage(input_tokens=200_000, output_tokens=0)
"""Twenty cents on the model of `Paid`."""


class Chat:
    """A Heinzel on a model that costs twenty cents a request and looks for a tool again and again."""

    def __init__(self, tmp_path, user, **plugin) -> None:
        self.asked, self.usage, self.ends = 0, list[UsageEntry](), False
        _, self.crud, self.session = setup_chat(user)
        self.costs = SessionCosts(session_max_usd=10, message_max_usd=1)
        self.crud.costs = lambda: self.costs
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

    def paid(self, usd, at=None):
        """As if it had cost this much before."""
        with self.crud.repository.control_writer(self.session) as writer:
            writer.append(BILLED, turn="before", data={"usd": usd}, **({"ts": at} if at else {}))


@pytest.fixture
def chat(tmp_path):
    user = CurrentUser(tmp_path / "identity")
    with user.local("cli"):
        yield Chat(tmp_path, user)


def test_the_usual_limits():
    usual = HeinzelSettings()
    assert (usual.message_max_usd, usual.session_max_usd) == (1.0, 10.0)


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


def test_an_answer_that_can_not_be_counted_is_the_last_one(chat, monkeypatch):
    real = chat.crud.repository.control_writer

    def writer(session):
        if chat.asked and not chat.ends:
            chat.ends = True
            msg = "The disk is full"
            raise OSError(msg)
        return real(session)

    monkeypatch.setattr(chat.crud.repository, "control_writer", writer)
    said = chat.say("hello")
    assert chat.asked == 1
    assert _key_limit.UNCOUNTED in said.text
    assert said.limit is None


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
        self.chat = service(self.crud, self.user, plugin, Settings(), [])
        self.crud.costs = lambda: SessionCosts(session_max_usd=0.8, message_max_usd=0.4)
        self.runs = type(self.runs)(self.kernel, self.crud, self.chat)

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
        assert (run.limit, run.cost_usd) == ("heinzel.message_max_usd", pytest.approx(0.4))
        assert house.runs.now(house.session, "blog", wait=True).cost_usd == pytest.approx(0.4)
        assert house.asked == 4
        pressed = house.runs.now(house.session, "blog", wait=True)
        assert (pressed.outcome, pressed.limit) == ("failed", "heinzel.session_max_usd")
        assert pressed.reason == month_used_up(house.crud, house.session)
        assert isinstance(house.due(), JobInactive), "said once, then it waits quietly"
        assert house.asked == 4
