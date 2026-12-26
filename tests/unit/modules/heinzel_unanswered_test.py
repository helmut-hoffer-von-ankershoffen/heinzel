"""A message from an outside agent is refused where nobody would answer it, and an old one holds up nothing."""

import asyncio

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _session_crud
from heinzel.modules.heinzel._session_models import MessageRequest
from tests.unit.modules.user_chat_plugin_test import REPLY, Plugin, Settings, service, setup_chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def desk(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
    return current, crud, session


def test_a_message_from_an_outside_agent_is_refused_and_nothing_is_kept(desk):
    current, crud, session = desk
    with current.local("mcp-stdio"):
        before = [each.id for each in crud.snapshot(session).messages]
        with pytest.raises(HeinzelError, match="Nothing was sent"):
            crud.accept(session, MessageRequest(request_id="outside", text="Say hello"))
        assert [each.id for each in crud.snapshot(session).messages] == before


def test_an_agent_that_repeats_the_persons_own_message_gets_its_receipt(desk):
    current, crud, session = desk
    message = MessageRequest(request_id="again", text="Say hello")
    with current.local("cli"):
        first = crud.accept(session, message)
    with current.local("mcp-stdio"):
        assert crud.accept(session, message) == first


@pytest.fixture
def stuck(desk, monkeypatch):
    """A chat of an earlier hz: an agent's message, and the person's own one waiting behind it."""
    current, crud, session = desk
    chat = service(crud, current, Plugin(), Settings(), [])
    with current.local("cli"):
        asyncio.run(chat.answer(session, "hello"))
    with monkeypatch.context() as earlier, current.local("mcp-stdio"):
        earlier.setattr(_session_crud, "require_somebody_answers", lambda _origin: None)
        crud.accept(session, MessageRequest(request_id="outside", text="Say hello"))
    with current.local("cli"):
        crud.accept(session, MessageRequest(request_id="mine", text="And me?"))
    return current, crud, session, chat


def test_the_persons_message_behind_one_of_an_agent_is_the_next_to_be_answered(stuck):
    current, crud, session, chat = stuck
    with current.local("cli"):
        now = crud.snapshot(session)
        assert now.queue_head.id == "mine"
        assert now.set_aside == ["outside"]
        assert asyncio.run(chat.answer(session, "mine")).message.text == REPLY
        assert crud.snapshot(session).queue_head is None


def test_the_person_leaves_a_message_of_an_agent_by_hand_and_no_agent_can(stuck):
    current, crud, session, chat = stuck
    with current.local("mcp-stdio"), pytest.raises(HeinzelError, match="authenticated user request"):
        chat.abandon(session, "outside", expected_status="pending")
    with current.local("cli"):
        assert chat.abandon(session, "outside", expected_status="pending").status == "abandoned"
        assert chat.abandon(session, "outside", expected_status="pending").status == "abandoned"
        assert chat.turn_state(session, "outside").status == "abandoned"
        assert crud.snapshot(session).set_aside == ["outside"]
        assert asyncio.run(chat.answer(session, "mine")).message.text == REPLY
