"""The turn hz runs ahead for nobody: it asks no AI, writes nothing, calls no tool, and is never in anybody's way."""

import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.models.function import FunctionModel

from heinzel import Config, Kernel, SessionEvent, Settings
from heinzel.kernel import discover
from heinzel.modules.heinzel import _rehearsal, _turn_access, _turn_ahead
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.session import _chat_policy, _tool_schemas
from heinzel.testing import ISOLATED

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def home(tmp_path_factory):
    return tmp_path_factory.mktemp("rehearsal")


@pytest.fixture(scope="module")
def built_ins(home):
    with pytest.MonkeyPatch.context() as env:
        for name in ISOLATED:
            env.delenv(name, raising=False)
        folders = {name: home / name for name in ("state_dir", "data_dir", "cache_dir", "log_dir")}
        return Kernel(Settings(**folders), discover(plugins=False)[0], config=Config.empty())


class Prepared(FunctionModel):
    """A model that prepares its requests and must never send one."""

    def __init__(self):
        self.tools = []
        super().__init__(lambda *_: pytest.fail("a rehearsal asks no AI"))

    def prepare_request(self, model_settings, model_request_parameters):
        self.tools.append([tool.name for tool in model_request_parameters.function_tools])
        return super().prepare_request(model_settings, model_request_parameters)


def test_it_builds_every_tool_and_writes_nothing_and_calls_none(built_ins, home, monkeypatch):
    monkeypatch.setattr(_chat_policy.ChatTool, "call", lambda *_: pytest.fail("a rehearsal calls no tool"))
    model = Prepared()
    assert _rehearsal.rehearse(built_ins, model, threading.Event())
    [tools] = model.tools
    assert len(tools) > 80
    assert "mcp__hz__system_doctor" in tools
    assert [path for path in home.rglob("*") if path.is_file()] == []
    monkeypatch.setattr(_tool_schemas, "_Built", lambda *_: pytest.fail("the first turn would build it again"))
    for item in _rehearsal.exposed(built_ins, _rehearsal.HEAD):
        assert _chat_policy.ChatTool(built_ins, item, "hz-1", attended=True).schema()


def test_without_tools_or_a_model_of_a_plugin_it_runs_too():
    assert _rehearsal.rehearse(None, None, threading.Event())


def test_a_question_before_it_leaves_nothing_of_it(monkeypatch):
    asked = threading.Event()
    asked.set()
    monkeypatch.setattr(_rehearsal, "exposed", lambda *_: pytest.fail("somebody asks something"))
    monkeypatch.setattr(_rehearsal, "run_turn", lambda *_args, **_more: pytest.fail("somebody asks something"))
    assert not _rehearsal.rehearse(object(), Prepared(), asked)


def test_a_question_while_it_builds_the_tools_ends_it_before_the_next_one(built_ins, monkeypatch):
    asked, built, real = threading.Event(), [], _rehearsal.pydantic_ai_tools

    def counted(tools, **options):
        built.append(tools)
        if len(built) == 3:
            asked.set()
        return real(tools, **options)

    monkeypatch.setattr(_rehearsal, "pydantic_ai_tools", counted)
    monkeypatch.setattr(_rehearsal, "run_turn", lambda *_args, **_more: pytest.fail("somebody asks something"))
    assert not _rehearsal.rehearse(built_ins, Prepared(), asked)
    assert len(built) == 3


def test_a_question_while_its_turn_runs_ends_that_at_once(monkeypatch):
    asked, model, ended = threading.Event(), Prepared(), []

    async def long(*_args, **_more):
        asked.set()
        try:
            await _rehearsal.asyncio.sleep(30)
        finally:
            ended.append(True)

    monkeypatch.setattr(_rehearsal, "run_turn", long)
    begun = time.monotonic()
    assert not _rehearsal.rehearse(None, model, asked)
    assert time.monotonic() - begun < 2
    assert (ended, model.tools) == ([True], [])


def _event(kind, key, ago):
    return SessionEvent(seq=1, ts=datetime.now(UTC) - timedelta(seconds=ago), prev=None, kind=kind, key=key, data={})


class Journals:
    """Heinzels whose journals change between two looks; no lock of theirs is ever tried."""

    def __init__(self, *looks):
        self.looks, self.seen = list(looks), 0

    def heads(self):
        self.seen += 1
        self.now = self.looks.pop(0) if len(self.looks) > 1 else self.looks[0]
        broken = SimpleNamespace(session="broken", problem="Its journal differs")
        return [broken, *(SimpleNamespace(session=name, problem=None) for name in self.now)]

    def control_read(self, session):
        return SimpleNamespace(events=self.now[session])


REST = {"one": [], "two": [_event("interactive.started", "t", 9), _event("message.replied", "t", 5)]}
WORKS = {"one": [], "two": [_event("interactive.started", "t", 9)]}


def test_it_waits_while_a_heinzel_works_in_whatever_process(monkeypatch):
    monkeypatch.setattr(_rehearsal, "PAUSES", (0.001,) * 5)
    journals = Journals(WORKS, WORKS, REST)
    assert _rehearsal.nobody_works(journals, threading.Event())
    assert journals.seen == 3
    assert not _rehearsal.nobody_works(Journals(WORKS), threading.Event()), "one that works on and on: no rehearsal"


def test_a_question_ends_the_waiting(monkeypatch):
    monkeypatch.setattr(_rehearsal, "PAUSES", (30,))
    asked = threading.Event()
    threading.Timer(0.05, asked.set).start()
    begun = time.monotonic()
    assert not _rehearsal.nobody_works(Journals(WORKS), asked)
    assert time.monotonic() - begun < 5
    assert not _rehearsal.nobody_works(Journals(REST), asked)


@pytest.fixture
def chat(monkeypatch):
    """A chat service of which only the preparation is used."""
    service = object.__new__(UserChatService)
    service._tools_kernel, service._crud = None, SimpleNamespace(repository=Journals(REST))
    monkeypatch.setattr(service, "plugin_selected", lambda *_asked: None, raising=False)
    monkeypatch.setattr(service, "wanted", lambda _session: None)
    monkeypatch.setattr(_turn_ahead, "ASKED", threading.Event())
    monkeypatch.setattr(_turn_access, "ASKED", _turn_ahead.ASKED)
    return service


def test_a_turn_that_begins_is_what_ends_it(chat, monkeypatch):
    seen = []
    monkeypatch.setattr(_rehearsal, "rehearse", lambda _kernel, _model, asked: seen.append(asked.is_set()))
    chat.build_ahead("hz-1")
    _turn_ahead.turn_begins()
    chat.build_ahead("hz-1")
    assert seen == [False], "after a turn there is none"


def test_one_that_fails_is_said_in_the_log_and_the_answer_is_prepared_all_the_same(chat, monkeypatch, caplog):
    def broken(*_asked):
        msg = "private words"
        raise RuntimeError(msg)

    monkeypatch.setattr(_rehearsal, "rehearse", broken)
    with caplog.at_level(logging.INFO, logger=_turn_access.__name__):
        chat.build_ahead("hz-1")
    assert ["rehearsal" in record.getMessage() for record in caplog.records] == [True]
    assert "private words" not in caplog.text
