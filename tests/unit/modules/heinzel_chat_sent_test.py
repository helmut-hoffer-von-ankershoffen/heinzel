"""A message sent from the terminal says how to get its answer, and an answered one is no longer called pending."""

import asyncio

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.testing.transports import CliHarness
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude, setup_chat

pytestmark = pytest.mark.unit


def test_the_terminal_names_the_command_that_gets_the_answer(make_kernel):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        session = kernel.resolve(SessionCrud).new_chat("new").session_id
    sent = CliHarness(kernel).invoke(["heinzel", "chat", session, "question-1", "Hello"])
    assert sent.exit_code == 0, sent.output
    assert f"hz heinzel answer-chat {session} question-1" in " ".join(sent.output.split())


def test_an_answered_message_is_no_longer_pending(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        service = UserChatService(
            crud, current, RunnerSnapshotService(), load=lambda: FixtureConfig(fake_claude(tmp_path))
        )
        assert [each.status for each in crud.snapshot(session).messages] == ["pending"]
        asyncio.run(service.answer(session, "hello"))
        crud.accept(session, MessageRequest(request_id="next", text="And now?"))
        said = [(each.role, each.status) for each in crud.snapshot(session).messages]
    assert said == [("user", "completed"), ("assistant", "completed"), ("user", "pending")]
