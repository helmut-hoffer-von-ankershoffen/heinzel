"""What people wrote in chats, the kind `messages` (ADR 0193), through the heads: the person's Heinzel reads it after
their yes and sends as a card they press; a program connected over MCP gets no word of it and sends nothing."""

import anyio
import pytest
from mcp import Client

from heinzel import Config, Module
from heinzel.heads import mcp as heads
from heinzel.kernel import ChatToolError, CurrentUser
from heinzel.modules.heinzel._job_reads import readable
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.spec._own_turns import OWN_TURN
from tests.integration.work_items_test import Turns

pytestmark = pytest.mark.integration

SAID = "Larch ships on Friday"


class Larch:
    """A made-up chat, and what was asked of it."""

    def __init__(self) -> None:
        self.read: list[str] = []
        self.sent: list[tuple[str, str]] = []


@pytest.fixture
def larch() -> Larch:
    return Larch()


@pytest.fixture
def kernel(make_kernel, larch):
    """hz with a chat plugin that declares its operations as heinzel-slack does."""
    module = Module("larch", "A chat for tests.")

    @module.operation(private=True, data="messages", heads={"cli", "web", OWN_TURN})
    def read(conversation: str) -> list[str]:
        """Read a conversation the person is in."""
        larch.read.append(conversation)
        return [SAID]

    @module.operation(private=True, data="messages", read_only=False, agents="approve")
    def send(to: str, text: str) -> str:
        """Send a message as the person."""
        larch.sent.append((to, text))
        return "sent"

    return make_kernel(builtins=True, config=Config(files=(), data={}), larch=module)


def test_a_heinzel_reads_chats_only_after_the_yes_and_sends_only_what_the_person_presses(kernel, larch):
    with kernel.resolve(CurrentUser).local("cli"):
        turns = Turns(kernel)
        first = turns.tools("first")
        with pytest.raises(ChatToolError) as asked:
            first["larch_read"].call({"conversation": "#general"})
        assert SAID not in str(asked.value)
        assert larch.read == [], "without an answer nothing is read"
        then = turns.tools(turns.press("once"), say=False)
        assert SAID in then["larch_read"].call({"conversation": "#general"})
        assert then["larch_send"].call({"to": "#general", "text": "On it"}).startswith("Not run")
        assert larch.sent == []
        chats = kernel.resolve(ChatService)
        [card] = chats._store.load(turns.actions).actions
        assert {"#general", "On it"} <= {value.value for value in card.values}
        done = chats.confirm(turns.actions, "a1").actions[-1]
        assert done.status == "done", done.result
    assert larch.sent == [("#general", "On it")]


def test_a_connected_program_reads_no_chat_and_sends_nothing(kernel, larch):
    async def scenario():
        async with Client(heads.build(kernel, transport="stdio")) as program:
            names = {tool.name for tool in (await program.list_tools()).tools}
            return names, await program.call_tool("larch_send", {"to": "#general", "text": "By itself"})

    names, answer = anyio.run(scenario)
    assert "larch_read" not in names
    assert answer.is_error
    assert "hz larch send" in answer.content[0].text, "it names the command that is the person's"
    assert larch.sent == []


def test_no_job_reads_chats_so_the_page_of_a_heinzel_does_not_offer_it(kernel):
    """`web/src/heinzel/jobs/AccessSection.tsx` relies on it: Settings would not help."""
    assert "messages" not in readable(kernel)
