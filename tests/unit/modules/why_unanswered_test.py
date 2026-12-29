"""Why a message got no answer is there for the next one who looks at the chat, not only for the tab that sent it."""

from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import ProcessOutcome
from heinzel.modules.heinzel import _why_unanswered as why
from heinzel.modules.heinzel._turn_operations import register_turn_operations
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from tests.unit.modules.user_chat_test import FixtureConfig, fake_claude, setup_chat

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def nothing_kept(monkeypatch):
    monkeypatch.setattr(why, "_kept", type(why._kept)())


def operations() -> dict:
    """The turn's operations by name, as the module registers them."""
    found = {}

    class Registers:
        def service(self, *_):
            pass

        def operation(self, **_):
            return lambda function: found.setdefault(function.__name__, function)

    register_turn_operations(Registers())  # type: ignore[arg-type]
    return found


def told(desk, request: str) -> tuple[str, str]:
    """How a message stands and why, as any page of the person reads it."""
    state = operations()["chat_turn_state"](desk.chat, desk.crud, desk.session, request)
    return state.status, state.why


def test_another_tab_hears_why_a_message_was_not_answered(tmp_path):
    signed = [False]

    def execute(command, **options):
        if command[1:3] == ["auth", "status"] and not signed[0]:
            return ProcessOutcome(returncode=1, stdout='{"loggedIn": false}', stderr="")
        from heinzel.kernel import run_bounded_process

        return run_bounded_process(command, **options)

    current, turn = CurrentUser(tmp_path / "identity"), operations()
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        config = FixtureConfig(fake_claude(tmp_path))
        chat = UserChatService(crud, current, RunnerSnapshotService(), load=lambda: config, execute=execute)
        room = SimpleNamespace(ahead=lambda _session: None)  # nothing is summed up ahead here
        assert turn["chat_turn_state"](chat, crud, session, "hello").why == ""
        with pytest.raises(HeinzelError, match="not signed in"):
            turn["answer_chat"](chat, crud, room, session, "hello")
        state = turn["chat_turn_state"](chat, crud, session, "hello")
        assert state.status == "pending"
        assert "`claude auth login`" in state.why
        signed[0] = True
        turn["answer_chat"](chat, crud, room, session, "hello")
        state = turn["chat_turn_state"](chat, crud, session, "hello")
    assert (state.status, state.why) == ("completed", "")


def test_a_chat_that_is_busy_is_no_reason():
    class BusyError(HeinzelError):
        busy = True

    with pytest.raises(BusyError), why.why_kept("chat", "r1"):
        raise BusyError
    assert why.why_unanswered("chat", "r1") == ""


def test_only_the_latest_reasons_are_kept_and_only_for_their_own_message():
    for number in range(why.MOST + 1):
        reason = f"reason {number}"
        with pytest.raises(HeinzelError), why.why_kept("chat", f"r{number}"):
            raise HeinzelError(reason)
    assert why.why_unanswered("chat", "r0") == ""
    assert why.why_unanswered("chat", "r1") == "reason 1"
    assert why.why_unanswered("other", "r1") == ""
    with why.why_kept("chat", "r1"):
        pass
    assert why.why_unanswered("chat", "r1") == ""
