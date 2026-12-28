"""The start of the service, the page and a chat in it load what the first answer needs: once, in the background."""

import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.heads.web import _serve
from heinzel.kernel import OperationLet
from heinzel.modules import heinzel
from heinzel.modules.heinzel import _level_operations, _turn_access, _turn_ahead, _user_chat
from heinzel.services.session._first_answer import FirstAnswer
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_runs_test import house

__all__ = ["house"]

pytestmark = pytest.mark.unit


class Chat:
    """A chat service that says whether its AI can answer, and notes what is built."""

    def __init__(self, current, problems=()):
        self.current, self.problems, self.built = current, list(problems), []

    def access_problem(self, _session=None):
        return self.problems.pop(0) if self.problems else None

    def build_ahead(self, session):
        on_the_side = threading.current_thread() is not threading.main_thread()
        self.built.append((session, self.current.context().authentication, on_the_side))


@pytest.fixture
def loads(monkeypatch):
    """Nothing was loaded in this process yet, and loading the engine is only counted."""
    counted = []
    monkeypatch.setattr(_turn_ahead, "_begun", False)
    monkeypatch.setattr(_turn_ahead, "load_engine", lambda: counted.append("engine"))
    return counted


@pytest.fixture
def current(tmp_path):
    user = CurrentUser(tmp_path / "state" / "identity")
    with user.local("cli"):
        yield user


def _done(thread):
    thread.join(scaled(5))
    assert not thread.is_alive()


def test_it_loads_once_on_the_side_as_the_person_who_looks(loads, current):
    chat = Chat(current)
    first = _turn_ahead.load_ahead(chat, "one")
    assert _turn_ahead.load_ahead(chat, "two") is None
    assert first.daemon
    _done(first)
    assert _turn_ahead.load_ahead(chat, "three") is None
    assert (loads, chat.built) == (["engine"], [("one", "cli", True)])


def test_an_ai_that_cannot_answer_loads_nothing_until_it_can(loads, current):
    chat = Chat(current, ["Not signed in"])
    _done(_turn_ahead.load_ahead(chat))
    assert (loads, chat.built) == ([], [])
    _done(_turn_ahead.load_ahead(chat))
    assert (loads, chat.built) == (["engine"], [(None, "cli", True)])


def test_what_fails_is_left_to_the_answer(loads, current, monkeypatch):
    failed = []
    monkeypatch.setattr(threading, "excepthook", failed.append)
    chat = Chat(current)

    def broken(_session):
        msg = "no key"
        raise RuntimeError(msg)

    monkeypatch.setattr(chat, "build_ahead", broken)
    _done(_turn_ahead.load_ahead(chat))
    assert (loads, failed) == (["engine"], [])


@pytest.mark.parametrize(
    ("asks", "there"), [("web-session", True), ("web-device", True), ("api-bearer", True), ("cli", False)]
)
def test_only_a_page_or_an_app_tells_that_a_person_is_there(asks, there):
    assert _turn_ahead.is_in_the_app(SimpleNamespace(context=lambda: SimpleNamespace(authentication=asks))) is there


def test_nobody_in_particular_is_no_person():
    def context():
        msg = "This operation requires an authenticated call"
        raise HeinzelError(msg)

    assert not _turn_ahead.is_in_the_app(SimpleNamespace(context=context))


@pytest.mark.parametrize("app", [True, False])
def test_opening_the_page_and_opening_a_chat_both_load(house, monkeypatch, app):
    begun = []
    for place in (_level_operations, heinzel):
        monkeypatch.setattr(place, "is_in_the_app", lambda _current: app)
        monkeypatch.setattr(place, "load_ahead", lambda chat, session=None: begun.append((chat, session)))
    operations = {let.name: let.func for let in heinzel.module.lets if isinstance(let, OperationLet)}
    kernel = SimpleNamespace(resolve={CurrentUser: None, _user_chat.UserChatService: house.chat}.__getitem__)
    operations["list"](SimpleNamespace(listing=lambda **_filters: None), kernel)
    monkeypatch.setattr(_level_operations, "wake_servers", lambda *_: None)
    operations["level"](house.chat, house.crud, kernel, house.session)
    assert begun == ([(house.chat, None), (house.chat, house.session)] if app else [])


def test_the_model_is_built_as_the_turn_builds_it_and_not_called(house, monkeypatch):
    built = []
    monkeypatch.setattr(_turn_access, "build_model", lambda source, offer: built.append((source.name, offer.id)))
    view = _level_operations.level_view(house.chat, house.crud, house.session)
    house.chat.build_ahead(house.session)
    assert built == [(view.runs_as.provider, view.runs_as.model)]
    assert house.prompts == []


def test_the_service_prepares_for_the_heinzel_somebody_talked_to_last(monkeypatch, tmp_path):
    begun, current = [], CurrentUser(tmp_path / "identity")
    monkeypatch.setattr(
        _turn_ahead, "load_ahead", lambda _chat, session: begun.append((session, current.context().authentication))
    )
    heads = [
        SimpleNamespace(session="never", updated=None, problem=None),
        SimpleNamespace(session="last", updated=datetime(2026, 12, 26, tzinfo=UTC), problem=None),
        SimpleNamespace(session="earlier", updated=datetime(2026, 12, 25, tzinfo=UTC), problem=None),
        SimpleNamespace(session="damaged", updated=datetime(2026, 12, 27, tzinfo=UTC), problem="Its journal differs"),
    ]
    crud = SimpleNamespace(repository=SimpleNamespace(heads=lambda: heads))
    _turn_ahead.FirstAnswerOfTheLastChat(None, crud, current).prepare()
    assert begun == [("last", "daemon")]


def test_without_a_heinzel_nothing_is_loaded(monkeypatch, tmp_path):
    begun = []
    monkeypatch.setattr(_turn_ahead, "load_ahead", lambda *asked: begun.append(asked))
    crud = SimpleNamespace(repository=SimpleNamespace(heads=list))
    _turn_ahead.FirstAnswerOfTheLastChat(None, crud, CurrentUser(tmp_path / "identity")).prepare()
    assert begun == []


@pytest.mark.parametrize("bound", ["bound", "not bound", "broken"])
def test_the_web_service_asks_whoever_answers_and_never_fails_for_it(bound):
    asked = []

    class Bound(FirstAnswer):
        def prepare(self):
            asked.append(bound)
            if bound == "broken":
                msg = "no identity"
                raise HeinzelError(msg)

    there = bound != "not bound"
    kernel = SimpleNamespace(provides=lambda kind: there and kind is FirstAnswer, resolve=lambda _kind: Bound())
    _serve._prepare_first_answer(kernel)
    assert asked == ([bound] if there else [])
