"""Which calls run beside which, and how looks share one answer of a server."""

import asyncio
import contextlib
import threading
from collections.abc import Callable
from types import SimpleNamespace

import pytest
from pydantic_ai import Agent, Tool
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from heinzel.modules.heinzel._call_groups import group_of
from heinzel.modules.heinzel._side_by_side import ALONE, HELPERS, LOOKS, InOrder, in_the_record
from heinzel.modules.heinzel._turn_bounds import AGAIN, TurnBounds
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def offered(name: str, *, read_only: bool) -> SimpleNamespace:
    return SimpleNamespace(name=f"mcp__srv__{name}", read_only=read_only, found=SimpleNamespace(namespace="srv"))


TOOLBOX = SimpleNamespace(
    tools=[],
    reads=lambda: frozenset(
        {"mcp__hz__desk_look", "mcp__srv__read", "search_tools", "mcp__hz__helper", "mcp__hz__ui_browser_scroll"}
    ),
    external=SimpleNamespace(every=lambda: [offered("read", read_only=True), offered("send", read_only=False)]),
)


@pytest.mark.parametrize(
    ("tool", "arguments", "group"),
    [
        ("mcp__hz__desk_look", {}, LOOKS),
        ("mcp__hz__desk_put", {}, ALONE),
        ("mcp__srv__read", {}, LOOKS),
        ("mcp__srv__send", {}, ALONE),
        ("search_tools", {"queries": ["mail"]}, LOOKS),
        ("tool_details", {"name": "mcp__srv__read"}, LOOKS),
        ("job_list", {}, LOOKS),
        ("web_search", {}, LOOKS),
        ("job_change", {"paused": True}, ALONE),
        ("use_tool", {"name": "source:current"}, LOOKS),
        ("use_tool", {"name": "source:suggest"}, ALONE),
        ("mcp__external__servers", {}, LOOKS),
        ("mcp__external__call", {"server": "srv", "name": "mcp__srv__read"}, LOOKS),
        ("mcp__external__call", {"server": "srv", "name": "mcp__srv__send"}, ALONE),
        ("mcp__external__call", {"server": "other", "name": "mcp__srv__read"}, ALONE),
        ("mcp__hz__ui_browser_scroll", {}, ALONE),
        ("mcp__hz__helper", {}, HELPERS),
        ("a_tool_nobody_knows", {}, ALONE),
    ],
)
def test_only_looks_and_helpers_run_beside_their_own_kind(tool, arguments, group):
    said = group_of(TOOLBOX, tool, arguments)
    assert (said() if callable(said) else said) == group


def test_the_same_look_twice_in_one_answer_goes_out_once():
    asked = []

    async def look(page: int) -> str:
        asked.append(page)
        await asyncio.sleep(0)  # the second one comes while this one is still out
        return f"page {page}"

    answers = [[ToolCallPart("mcp__papers__look", {"page": 1}) for _ in range(2)], [TextPart("Done.")]]
    model = FunctionModel(lambda _messages, _info: ModelResponse(answers.pop(0)))
    bounds = TurnBounds(60, lambda *_: "read", group=lambda *_: LOOKS)
    done = asyncio.run(Agent(model, tools=[Tool(look, name="mcp__papers__look")], capabilities=[bounds]).run("Read."))
    given = [part.content for m in done.all_messages() for part in m.parts if isinstance(part, ToolReturnPart)]
    assert asked == [1]
    assert sorted(given) == sorted(["page 1", f"{AGAIN}The answer stands above, whole."])


def test_a_call_that_is_cut_off_holds_nobody_back():
    async def run() -> list[str]:
        order, did = InOrder(), []

        async def one(name: str, group: str, *, hang: bool = False) -> None:
            async with order.turn(group):
                did.append(name)
                if hang:
                    await asyncio.Event().wait()

        hangs = asyncio.create_task(one("a change that hangs", ALONE, hang=True))
        waits = asyncio.create_task(one("a change that waits", ALONE))
        looks = asyncio.create_task(one("a look", LOOKS))
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert did == ["a change that hangs"]
        waits.cancel()
        hangs.cancel()
        await asyncio.wait({hangs, waits, looks}, timeout=scaled(5))
        return did

    assert asyncio.run(run()) == ["a change that hangs", "a look"]


def test_a_look_waits_for_the_line_of_the_one_before_it_and_for_nothing_else():
    def look(name: str, did: list[str]) -> None:
        did.append(name)
        in_the_record()

    async def run() -> list[str]:
        order, did, found = InOrder(), [], asyncio.Event()

        async def searches() -> None:
            async with order.turn(LOOKS):  # it writes its line elsewhere
                await found.wait()
                did.append("the web")

        async def looks(name: str) -> None:
            async with order.turn(LOOKS, noted=True):
                await asyncio.to_thread(look, name, did)

        web = asyncio.create_task(searches())
        await asyncio.wait_for(asyncio.gather(looks("mail"), looks("calendar")), timeout=scaled(20))
        found.set()
        await web
        return did

    assert asyncio.run(run()) == ["mail", "calendar", "the web"]


def test_what_is_named_behind_a_helper_waits_for_it_and_another_helper_does_not():
    async def run() -> list[str]:
        order, did, ends = InOrder(), [], asyncio.Event()

        async def one(name: str, group: str) -> None:
            async with order.turn(group):
                did.append(name)
                if group == HELPERS:
                    await ends.wait()

        calls = [("one", HELPERS), ("two", HELPERS), ("a look", LOOKS), ("a change", ALONE)]
        tasks = [asyncio.create_task(one(*call)) for call in calls]
        await asyncio.sleep(0.01)
        assert did == ["one", "two"]
        ends.set()
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=scaled(20))
        return did

    assert asyncio.run(run()) == ["one", "two", "a look", "a change"]


@pytest.mark.parametrize("stopped", [False, True])
def test_many_looks_behind_two_equal_ones_all_end_when_the_first_fails(stopped):
    """There are more calls than threads: whoever waits holds none, or the second one would never get to ask."""

    async def run() -> int:
        bounds = TurnBounds(60, lambda *_: "read", group=lambda *_: LOOKS)
        asked, away = [], threading.Event()

        def server() -> str:
            in_the_record()
            asked.append("server")
            if len(asked) == 1:
                away.wait(scaled(20))
                raise LookupError
            return "answer"

        def look() -> str:
            in_the_record()
            return "seen"

        async def one(number: int, name: str, run: Callable[[], str]) -> None:
            call, tool = SimpleNamespace(tool_call_id=str(number)), SimpleNamespace(name=name)
            args = {"page": 1 if name == "mcp__papers__find" else number}
            with contextlib.suppress(LookupError):
                await bounds.wrap_tool_execute(
                    None, call=call, tool_def=tool, args=args, handler=lambda _: asyncio.to_thread(run)
                )

        calls = [("mcp__papers__find", server)] * 2 + [("mcp__hz__desk_look", look)] * 45
        tasks = [asyncio.create_task(one(number, *call)) for number, call in enumerate(calls)]
        await asyncio.sleep(0.1)
        for task in tasks if stopped else ():
            task.cancel()
        away.set()
        _, hang = await asyncio.wait(tasks, timeout=scaled(20))
        return len(hang)

    assert asyncio.run(run()) == 0
