"""Review, 26 December: what a helper knows of the private data its Heinzel has read before it starts one."""

import time
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel import _helper_tools, _search_ways
from heinzel.modules.heinzel._helpers import running
from heinzel.modules.heinzel._web_tools import SEARCH
from heinzel.testing._timing import scaled
from tests.unit.modules import heinzel_helper_test as bench
from tests.unit.modules.long_turn_test import say

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
desk, size = bench.desk, bench.size
SECRET = "Larch street 7 rash"


@pytest.mark.parametrize("read", [False, True], ids=["read-nothing", "read-private"])
@pytest.mark.parametrize("wait", [True, False], ids=["waits", "goes-on"])
def test_a_helper_searches_without_a_card_only_if_nothing_private_was_read(desk, monkeypatch, wait, read):
    went, heard = [], []

    class Web:
        goes_to = "Made-up Search"
        standing = SimpleNamespace(key="ok")

        def search(self, words, wish):
            went.append(words)
            return []

    monkeypatch.setattr(_search_ways, "service_search", lambda *_a: Web())
    monkeypatch.setattr(_search_ways, "own_search", lambda *_a: None)
    run = _helper_tools.Helpers._run

    def after_a_read(self, arguments, task, *, wait):
        assert self.caller.rights is not None, "the bench has rights"
        if read:
            self.caller.rights.note_read("documents")  # as a read of the person's papers does
        return run(self, arguments, task, wait=wait)

    monkeypatch.setattr(_helper_tools.Helpers, "_run", after_a_read)

    def respond(messages, info):
        if bench.helps(info):
            if not bench.answered(messages):
                return ModelResponse(parts=[ToolCallPart(SEARCH, {"words": SECRET})])
            heard.extend(bench.results(messages))
            return say(info, "ok")
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers(f"look up {SECRET}", wait=wait)

    desk.respond = respond
    desk.ask("one")
    until = time.monotonic() + scaled(10)
    while time.monotonic() < until and not heard:
        time.sleep(scaled(0.05))
    while time.monotonic() < until and any(
        r.state == "running" for r in running(desk.chat._tools_kernel, desk.session)
    ):
        time.sleep(scaled(0.05))
    assert heard, "the helper had the tool and heard an answer"
    assert went == ([] if read else [SECRET]), heard
