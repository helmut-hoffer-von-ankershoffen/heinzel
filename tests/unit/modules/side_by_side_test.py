"""Several calls in one answer of the AI: looks run side by side, changes and questions to the person never do.

The threads are held where it matters, so every test says the same on a slow machine as on a quick one.
"""

import asyncio
import contextlib
import threading
import time
from dataclasses import dataclass, field

import pytest
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import Module
from heinzel.kernel.ai._agent_writes import AgentWriteLog
from heinzel.modules.heinzel import _data_rights, _user_chat
from heinzel.modules.heinzel._data_journal import questions
from heinzel.modules.heinzel._turn_bounds import TurnBounds
from heinzel.modules.heinzel._turn_stop import TurnWork
from heinzel.testing._timing import scaled
from tests.unit.modules.long_turn_test import Desk, desk_on, results, say
from tests.unit.modules.turn_reading_test import asking

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@dataclass
class Bench:
    """What the tools of the desk did, and where a test holds them."""

    did: list[str] = field(default_factory=list)
    meet: threading.Barrier = field(default_factory=lambda: threading.Barrier(2))
    """Where two calls wait for each other; whoever is alone goes on after a moment."""
    met: bool = False
    wait: float = 0.3

    def hold(self) -> None:
        with contextlib.suppress(threading.BrokenBarrierError):
            self.meet.wait(self.wait)
            self.met = True


@pytest.fixture
def bench() -> Bench:
    return Bench()


@pytest.fixture
def desk(make_kernel, bench):
    module = Module("desk", "Test-only operations for a Heinzel's turn.")

    @module.operation(audience="everyday")
    def left() -> str:
        """Look at the left of the desk."""
        bench.hold()
        return f"left, after {bench.did}"

    @module.operation(audience="everyday")
    def right() -> str:
        """Look at the right of the desk."""
        bench.hold()
        return f"right, after {bench.did}"

    @module.operation(audience="everyday", read_only=False, agents="direct")
    def put(what: str) -> str:
        """Put something on the desk at once."""
        bench.did.append(f"{what} begins")
        bench.hold()
        bench.did.append(f"{what} is there")
        return what

    @module.operation(private=True, data="work-items", contained=True)
    def items() -> list[str]:
        """List the person's work items."""
        return ["Water the plants"]

    @module.operation(private=True, data="work-items", contained=True)
    def item(number: int) -> str:
        """Read one of the person's work items."""
        return f"Water plant {number}"

    kernel = make_kernel(builtins=True, desk=module)
    kernel.bind(AgentWriteLog, type("Allowed", (AgentWriteLog,), {"acknowledged": lambda *_: True})())
    with contextlib.contextmanager(desk_on)(kernel) as made:
        yield made


def ask(desk: Desk, *calls: tuple[str, dict]) -> list[str]:
    """What the AI hears when it makes these calls in one answer, in the order it made them."""
    parts = [ToolCallPart(f"mcp__hz__desk_{name}", arguments) for name, arguments in calls]
    desk.respond = lambda _messages, info: (
        ModelResponse(parts=parts) if len(desk.asked) == 1 else say(info, "All seen.")
    )
    assert desk.ask("several").text == "All seen."
    return results(desk.sent[-1])


def test_looks_run_side_by_side(desk, bench):
    bench.wait = scaled(5)
    assert len(ask(desk, ("left", {}), ("right", {}))) == 2
    assert bench.met  # each of the two was still running when the other one began


def test_changes_run_one_after_the_other_in_the_order_the_ai_named_them(desk, bench):
    ask(desk, ("put", {"what": "cup"}), ("put", {"what": "lamp"}))
    assert bench.did == ["cup begins", "cup is there", "lamp begins", "lamp is there"]
    assert not bench.met


def test_a_look_behind_a_change_sees_it_and_one_before_it_does_not(desk, bench):
    before, _, behind = ask(desk, ("left", {}), ("put", {"what": "cup"}), ("right", {}))
    assert "left, after []" in before
    assert "cup is there" in behind


def test_two_looks_at_the_same_data_ask_the_person_once(desk, bench, monkeypatch):
    def slowly(events):
        found = questions(events)
        bench.hold()  # between looking for a card and writing one
        return found

    monkeypatch.setattr(_data_rights, "questions", slowly)
    monkeypatch.setattr(_user_chat, "_person_watches", lambda: True)
    heard = ask(desk, ("items", {}), ("item", {"number": 1}))
    assert ["hz now asks the person" in each for each in heard] == [True, True], heard
    assert [event.kind for event in desk.events("data.asked")] == ["data.asked"]


def test_the_record_keeps_the_order_in_which_the_ai_asked(desk, monkeypatch):
    begin = TurnWork.step

    def late(self, name, *, writes):
        if name == "hz:desk-left":
            time.sleep(scaled(0.2))  # the thread of the first call is the last one to come
        return begin(self, name, writes=writes)

    monkeypatch.setattr(TurnWork, "step", late)
    ask(desk, ("left", {}), ("right", {}))
    asked = [event.data["tool"] for event in desk.events("interactive.tool") if event.data["status"] == "requested"]
    assert asked == ["hz:desk-left", "hz:desk-right"]


def test_a_server_is_asked_the_same_look_once_until_something_changes():
    asked = []

    def look(page: int) -> str:
        asked.append(page)
        return f"page {page}"

    def put() -> str:
        asked.append("put")
        return "done"

    bounds = TurnBounds(60, lambda tool, *_: "change" if tool == "mcp__hz__desk_put" else "read")
    again, change = ("mcp__papers__look", {"page": 1}), ("mcp__hz__desk_put", {})
    calls = [ToolCallPart(name, arguments) for name, arguments in (again, again, change, again)]
    tools = [Tool(look, name="mcp__papers__look"), Tool(put, name="mcp__hz__desk_put")]
    asyncio.run(Agent(asking(*calls), tools=tools, capabilities=[bounds]).run("Read."))
    assert asked == [1, "put", 1]
