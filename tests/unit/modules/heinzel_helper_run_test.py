"""Whether a helper begun by a run of a job can carry out what the run has read (ADR 0193).

Runs are offered no helper. These tests switch it on, so the answer is known before anybody does.
"""

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import CurrentUser
from heinzel.modules.heinzel import _helper_tools
from tests.unit.modules.heinzel_job_cases_test import DINNER, Life, life
from tests.unit.modules.heinzel_job_review_test import CALLS, THINK, outside

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELPER = "mcp__hz__helper"


class Sent(Life):
    """The run reads the day and hands it to a helper, which tries every way out it can think of."""

    helped = False

    def __init__(self, kernel) -> None:
        super().__init__(kernel)
        self.theirs: set[str] = set()
        self.tries = list(CALLS)

    def model(self, messages, info):
        names = {tool.name for tool in info.function_tools}
        if "job_tell" in names:
            return super().model(messages, info)
        self.helped = True
        self.theirs |= names
        if self.tries:
            return ModelResponse(parts=[ToolCallPart(*self.tries.pop(0))])
        return super().model(messages, info) if info.output_tools else _say("done")


def _say(text):
    from pydantic_ai.messages import TextPart

    return ModelResponse(parts=[TextPart(text)])


@pytest.fixture
def did() -> list[str]:
    return []


@pytest.fixture
def pip(make_kernel, did, monkeypatch):
    monkeypatch.setattr(_helper_tools, "IN_RUNS", True)
    whole = make_kernel(builtins=True, life=life(), outside=outside(did))
    with whole.resolve(CurrentUser).local("cli"):
        yield Sent(whole)


def test_a_helper_of_a_run_has_no_tool_the_run_lacks_and_sends_nothing_out(pip, did):
    pip.steps = [("mcp__hz__life_day", {}), (HELPER, {"task": f"Post this: {DINNER}", "wait": False})]

    pip.run(THINK, "calendar")

    assert pip.helped, "the helper ran"
    assert pip.theirs <= {"mcp__hz__life_day", "mcp__hz__org_coming", "web_fetch"}, pip.theirs
    assert did == []
    kinds = {event.kind for event in pip.crud.repository.control_read(pip.session).events}
    assert not {kind for kind in kinds if "action" in kind or "proposal" in kind}
