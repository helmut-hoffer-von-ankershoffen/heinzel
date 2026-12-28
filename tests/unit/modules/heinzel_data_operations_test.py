"""Who may answer a Heinzel's question about private data, and what the app hears about it (ADR 0193)."""

from datetime import datetime

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError, Principal
from heinzel.kernel._exposure import exposed
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel._data_journal import ASKED, MISSED, note, note_kept_in, question_id
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TURN = interactive_turn_id("first")
QUESTION = question_id(TURN, "work-items")
ALL = frozenset({"private:read", "private:write"})


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def user(kernel) -> CurrentUser:
    return kernel.resolve(CurrentUser)


@pytest.fixture
def session(kernel, user) -> str:
    """A conversation whose last answer asked about work items."""
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        made = crud.new_chat("create", "Pip").session_id
        crud.accept(made, MessageRequest(request_id="first", text="What are you working on for me?"))
        with crud.repository.control_writer(made) as writer:
            writer.append("interactive.started", key=TURN, turn=TURN, data={"message_id": "first"})
        note(crud.repository, made, TURN, "work-items", ASKED)
        with crud.repository.control_writer(made) as writer:
            writer.append("message.replied", key=TURN, turn=TURN, data={})
        return made


def run(kernel, name: str, /, **arguments: object):
    [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
    return kernel.invoke(let, **arguments)


def at_the_app(user: CurrentUser, authentication: str = "web-session", owner: Principal | None = None) -> CallIdentity:
    return CallIdentity(owner or user.owner(), authentication, "browser", "hz-web", ALL)


def rights(kernel, user, session):
    with user.local("cli"):
        return run(kernel, "data-rights", session_id=session)


@pytest.mark.parametrize("authentication", ["web-session", "web-device"])
def test_a_press_in_the_app_is_kept_and_goes_on(kernel, user, session, authentication):
    assert [(q.id, q.kind) for q in rights(kernel, user, session).questions] == [(QUESTION, "work-items")]
    with user.using(at_the_app(user, authentication)), calling(Caller("person", authentication, attended=True)):
        answered = run(kernel, "answer-data-question", session_id=session, question=QUESTION, answer="always")
    assert answered.message == "Yes, you may always read my work items."
    now = rights(kernel, user, session)
    assert (now.questions, [right.kind for right in now.allowed]) == ([], ["work-items"])
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        said = [event for event in crud.repository.control_read(session).events if event.kind == "message.accepted"]
        last = crud.read_message(session, said[-1])
    assert (last.role, last.text, last.id) == ("user", answered.message, answered.request_id)


@pytest.mark.parametrize("authentication", ["cli", "mcp-stdio", "daemon", "api-bearer", "self-chat"])
def test_a_yes_from_anywhere_but_the_app_is_none(kernel, user, session, authentication):
    with user.using(at_the_app(user, authentication)), pytest.raises(HeinzelError):
        run(kernel, "answer-data-question", session_id=session, question=QUESTION, answer="always")
    assert rights(kernel, user, session).allowed == []


@pytest.mark.parametrize("kind", ["heinzel", "local-agent", "token", "daemon"])
def test_no_agent_answers_or_takes_back_even_with_the_app_s_session(kernel, user, session, kind):
    with user.using(at_the_app(user)), calling(Caller(kind, "someone")):
        with pytest.raises(HeinzelError, match="no agent does it for you"):
            run(kernel, "answer-data-question", session_id=session, question=QUESTION, answer="always")
        with pytest.raises(HeinzelError, match="no agent does it for you"):
            run(kernel, "take-back-data", session_id=session, kind="work-items")
    assert rights(kernel, user, session).allowed == []


def test_another_person_neither_sees_nor_answers(kernel, user, session):
    guest = at_the_app(user, owner=Principal("u-" + "a" * 32))
    with user.using(guest):
        for name, arguments in (
            ("data-rights", {}),
            ("answer-data-question", {"question": QUESTION, "answer": "always"}),
            ("take-back-data", {"kind": "work-items"}),
        ):
            with pytest.raises(HeinzelError):
                run(kernel, name, session_id=session, **arguments)


def test_no_agent_s_head_lists_these_operations(kernel):
    ours = {"data-rights", "answer-data-question", "take-back-data"}
    for head in ("mcp", "mcp-stdio", "mcp-http", "api"):
        assert not ours & {item.operation.name for item in exposed(kernel, head) if item.record.qualname == "heinzel"}
    for head in ("cli", "api-private"):
        shown = {item.operation.name for item in exposed(kernel, head) if item.record.qualname == "heinzel"}
        assert "answer-data-question" not in shown


def test_always_is_taken_back_also_from_the_terminal(kernel, user, session):
    with user.using(at_the_app(user)):
        run(kernel, "answer-data-question", session_id=session, question=QUESTION, answer="always")
    with user.local("cli"):
        run(kernel, "take-back-data", session_id=session, kind="work-items")
        run(kernel, "take-back-data", session_id=session, kind="calendar")  # there was none: nothing happens
    assert rights(kernel, user, session).allowed == []


def test_a_question_left_behind_is_told_as_closed_with_its_answer(kernel, user, session):
    assert rights(kernel, user, session).closed == []
    with user.local("cli"):
        kernel.resolve(SessionCrud).accept(session, MessageRequest(request_id="second", text="Tell me a joke."))
    now = rights(kernel, user, session)
    assert now.questions == []
    assert [(q.id, q.kind, q.turn_id) for q in now.closed] == [(QUESTION, "work-items", TURN)]


def test_what_an_unwatched_turn_went_without_is_told(kernel, user, session):
    with user.local("cli"):
        note(kernel.resolve(SessionCrud).repository, session, "interactive-alone", "calendar", MISSED)
    assert [entry.kind for entry in rights(kernel, user, session).missed] == ["calendar"]


def test_a_step_an_unwatched_turn_left_out_is_told_with_its_time(kernel, user, session):
    assert rights(kernel, user, session).kept_in is None
    with user.local("cli"):
        note_kept_in(kernel.resolve(SessionCrud).repository, session, "interactive-alone")
    assert isinstance(rights(kernel, user, session).kept_in, datetime)
