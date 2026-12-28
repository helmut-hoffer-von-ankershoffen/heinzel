"""What an answer has read stays read: nothing is read twice, each step is cached, and it ends with words (ADR 0203)."""

import asyncio
import json
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace

import httpx2
import pytest
from pydantic_ai import Agent, Tool
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import CachePoint, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.usage import RequestUsage, RunUsage

from heinzel.kernel import ModelOffer
from heinzel.modules.heinzel._answer_limits import AnswerLimits, counted
from heinzel.modules.heinzel._engine import TurnLimits
from heinzel.modules.heinzel._key_bills import billed
from heinzel.modules.heinzel._turn_bounds import AGAIN, NOW, TOO_LATE, TurnBounds
from heinzel.modules.heinzel._turn_pace import WORK, WORK_ANYWHERE, TurnPace, fitting
from heinzel.services.session._chat_policy import untrusted
from heinzel.spec._ai_model_types import PROMPT_CACHE
from tests.unit.modules.long_turn_test import LOOK, desk, say, size  # noqa: F401 - fixtures
from tests.unit.modules.user_chat_plugin_test import Models, Paid

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

PAPERS = 17


class OnAKey(FunctionModel):
    """A scripted model that hz takes for Claude on a key."""

    system = "anthropic"


@dataclass
class Reader:
    """Reads papers, three at a time, until it knows each one, and reads one again when it is told to.

    It is billed the way Claude is: what stands in front of a mark is kept, and found again as long as it is the same.
    """

    calls: Counter[int] = field(default_factory=Counter)
    heeds: bool = True
    kept: set[tuple[str, ...]] = field(default_factory=set)
    told: bool = False

    def __call__(self, messages, info) -> ModelResponse:
        texts = [str(getattr(part, "content", part)) for message in messages for part in message.parts]
        self.told = any(NOW in text for text in texts)
        results = [part for message in messages for part in message.parts if isinstance(part, ToolReturnPart)]
        known = {int(str(part.content).split("page ")[1].split(" ")[0]) for part in results if self._knows(part)}
        missing = [page for page in range(1, PAPERS + 1) if page not in known]
        if not missing or (self.told and self.heeds):
            answer = say(info, f"I know {len(known)} papers.")
        else:
            self.calls.update(missing[:3])
            answer = ModelResponse(parts=[ToolCallPart(LOOK, {"page": page}) for page in missing[:3]])
        answer.usage = self._usage([self._offered(info), *texts], messages, info)
        answer.model_name = "claude-sonnet-5-6"
        return answer

    @staticmethod
    def _knows(part) -> bool:
        return "page " in str(part.content) and "Call it again" not in str(part.content)

    @staticmethod
    def _offered(info) -> str:
        return f"{info.instructions}{[tool.name for tool in info.function_tools]}".ljust(40_000)

    def _usage(self, blocks, messages, info) -> RequestUsage:
        talk = messages[0].parts[-1]
        marks = {1}
        if isinstance(talk, UserPromptPart) and any(isinstance(each, CachePoint) for each in talk.content):
            marks.add(1 + len(messages[0].parts))
        if (info.model_settings or {}).get("anthropic_cache_messages"):
            marks.add(len(blocks))
        tokens = [len(block) // 4 for block in blocks]
        found = max((at for at in range(1, len(blocks) + 1) if tuple(blocks[:at]) in self.kept), default=0)
        self.kept |= {tuple(blocks[:mark]) for mark in marks}
        read, held = sum(tokens[:found]), sum(tokens[: max(marks)])
        return RequestUsage(
            input_tokens=sum(tokens),
            cache_read_tokens=read,
            cache_write_tokens=max(0, held - read),
            output_tokens=300,
        )


@pytest.fixture
def reader(desk, request):  # noqa: F811
    """A Heinzel whose Claude reads papers on a key; `window` is what its plugin says of the model's room."""
    window = getattr(request, "param", 1_000_000)
    made = Reader()

    class Wide(Paid):
        def models(self) -> list[ModelOffer]:
            return [ModelOffer(id="claude-sonnet-5-6", context_window=window)]

    desk.chat._models = Models(Wide(model_factory=lambda name: OnAKey(made, model_name=name)))
    made.cost = lambda: billed(desk.crud.repository.control_read(desk.session).events)
    return made


@pytest.mark.parametrize("size", [12_000])
@pytest.mark.parametrize("reader", [1_000_000, None], indirect=True)
def test_a_question_over_seventeen_papers_reads_each_of_them_once(desk, reader):  # noqa: F811
    """With room for all of them, and with a model whose room nobody knows, where older ones keep their beginning.

    Before, the second one read them again and again until its dollar was gone.
    """
    reply = desk.ask("papers", "What do these papers say?")
    assert (reply.text, reply.ending) == (f"I know {PAPERS} papers.", None)
    assert reader.calls == dict.fromkeys(range(1, PAPERS + 1), 1)
    assert reader.cost() < 0.45


@pytest.mark.parametrize("size", [12_000])
@pytest.mark.parametrize("heeds", [True, False])
def test_near_its_limit_an_answer_ends_with_words(desk, reader, heeds):  # noqa: F811
    """And one that doesn't listen gets no more tools, and hz says what it did."""
    costs = desk.crud.costs().model_copy(update={"message_max_usd": 0.2})
    desk.crud.costs = lambda: costs
    reader.heeds = heeds
    reply = desk.ask("papers", "What do these papers say?")
    assert reader.told
    assert sum(reader.calls.values()) > 0
    ran = [event for event in desk.events("interactive.tool") if event.data.get("status") == "completed"]
    if heeds:
        assert reply.text.startswith("I know ")
        assert reply.ending is None
        assert reader.cost() < 0.2
        assert len(ran) == sum(reader.calls.values())
    else:
        assert "it reached your limit of $0.20 for one answer" in reply.text
        assert "- desk look (" in reply.text
        assert len(ran) < sum(reader.calls.values())


@pytest.mark.parametrize(
    ("kind", "tokens", "pages"),
    [
        ("input_tokens", 400_000, 2),  # read afresh
        ("cache_write_tokens", 400_000, 2),
        ("cache_read_tokens", 400_000, 9),  # as many counted one by one would have ended it as early
        ("cache_read_tokens", 4_000_000, 2),
    ],
)
def test_near_the_most_tokens_an_answer_ends_with_words(desk, kind, tokens, pages):  # noqa: F811
    """A plugin that names no price is held by its tokens, and what came from the cache counts a tenth, as it costs."""

    def respond(messages, info):
        read = len(desk.asked) - 1
        if read == 9 or NOW in str(messages[-1].parts):
            return say(info, f"{read} pages.")
        usage = RequestUsage(**{"input_tokens": tokens, kind: tokens})
        return ModelResponse([ToolCallPart(LOOK, {"page": read})], usage=usage)

    desk.respond = respond
    reply = desk.ask("long")
    assert (reply.text, reply.ending) == (f"{pages} pages.", None)


@pytest.mark.parametrize(
    ("kind", "most"),
    [("input_tokens", 1000), ("cache_write_tokens", 1000), ("output_tokens", 1000), ("cache_read_tokens", 10_000)],
)
def test_the_most_tokens_of_an_answer_are_counted_as_they_are_priced(kind, most):
    def used(tokens: int) -> RunUsage:
        read = {} if kind == "output_tokens" else {"input_tokens": tokens}
        return RunUsage(**{**read, kind: tokens})

    limits = AnswerLimits(total_tokens=1000, output_tokens=None)
    held = limits.usage_limits()
    assert counted(limits, used(most)) == 1000
    for check in (held.check_tokens, held.check_before_request):
        check(used(most))
        with pytest.raises(UsageLimitExceeded, match="total_tokens_limit of 1000"):
            check(used(most + 10))
    assert counted(TurnLimits(), used(most)) == most  # what a person approved is counted one by one


def test_an_answer_reads_as_much_as_its_model_surely_holds():
    usual = TurnPace()
    assert usual.work_bytes == fitting(usual, None).work_bytes == WORK_ANYWHERE
    assert fitting(usual, 200_000).work_bytes == fitting(usual, 1_000_000).work_bytes == WORK
    long_talk = fitting(TurnPace(history_bytes=240_000), 200_000)
    assert (long_talk.history_bytes, long_talk.work_bytes) == (240_000, 240_000)
    assert fitting(usual, 32_000).work_bytes == WORK_ANYWHERE


def asking(*calls):
    """A model that makes these calls, one a step, then ends."""
    left = list(calls)
    return FunctionModel(lambda _messages, _info: ModelResponse([left.pop(0) if left else TextPart("Done.")]))


@pytest.mark.parametrize("handed_on", [lambda _, said: said, untrusted], ids=["bare", "in hz's frame"])
def test_a_server_outside_hz_is_asked_the_same_thing_once(handed_on):
    asked = []

    def call(server: str, page: int) -> str:
        asked.append((server, page))
        return handed_on(server, "Error: not now" if page == 3 else f"page {page} of {server}: {'x' * 3000}")

    def look(page: int) -> str:
        asked.append(page)
        return "as it stands now"

    bounds = TurnBounds(60, lambda *_: "read")
    again = [("mcp__external__call", {"page": 1, "server": "papers"}), ("mcp__hz__look", {"page": 1})]
    calls = [
        ToolCallPart("mcp__external__call", {"server": "papers", "page": 1}),
        *(ToolCallPart(name, args) for name, args in again * 2),
        *(ToolCallPart("mcp__external__call", {"server": "papers", "page": 3}) for _ in range(2)),
    ]
    tools = [Tool(call, name="mcp__external__call"), Tool(look, name="mcp__hz__look")]
    done = asyncio.run(Agent(asking(*calls), tools=tools, capabilities=[bounds]).run("Read."))
    assert asked == [("papers", 1), 1, 1, ("papers", 3), ("papers", 3)]  # what failed may be tried again
    given = [part.content for m in done.all_messages() for part in m.parts if isinstance(part, ToolReturnPart)]
    assert given[1] == f"{AGAIN}The answer stands above, whole."
    bounds._shorten(done.all_messages(), 0, 1)
    whole = asyncio.run(
        bounds.wrap_tool_execute(
            None, call=calls[0], tool_def=SimpleNamespace(name=calls[0].tool_name), args=calls[0].args, handler=None
        )
    )
    assert whole == AGAIN + given[0]  # once it is shortened, it is given again from what hz kept


def test_claude_keeps_each_step_and_the_long_talk_with_four_marks_at_most(monkeypatch):
    """Anthropic takes no more than four, and every one of these has its use."""
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)  # the transport is fake, nothing leaves
    seen = []

    def api(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        step = len(seen)
        begun, said = (
            ({"type": "text", "text": ""}, {"type": "text_delta", "text": "Done."})
            if step == 4
            else (
                {"type": "tool_use", "id": f"call-{step}", "name": "look", "input": {}},
                {"type": "input_json_delta", "partial_json": f'{{"page": {step}}}'},
            )
        )
        usage = {"input_tokens": 1, "output_tokens": 1}
        whole = {"id": f"m{step}", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6", "content": []}
        events = [
            {"type": "message_start", "message": {**whole, "usage": usage}},
            {"type": "content_block_start", "index": 0, "content_block": begun},
            {"type": "content_block_delta", "index": 0, "delta": said},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn" if step == 4 else "tool_use"},
                "usage": usage,
            },
            {"type": "message_stop"},
        ]
        lines = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
        return httpx2.Response(200, text=lines, headers={"content-type": "text/event-stream"})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(api))
    provider = AnthropicProvider(api_key="unused", base_url="https://ai.example.invalid", http_client=client)
    model = AnthropicModel("claude-sonnet-5-6", provider=provider)

    def look(page: int) -> str:
        """Look at one page."""
        return f"page {page}"

    agent = Agent(model, instructions="Be brief.", tools=[look], capabilities=[TurnBounds(60)])
    asyncio.run(agent.run(["the talk", "the question", CachePoint()], model_settings=PROMPT_CACHE))
    for body in seen:
        assert json.dumps(body).count('"cache_control"') <= 4
        assert "cache_control" in body["system"][-1]
        assert "cache_control" in body["tools"][-1]
        assert "cache_control" in body["messages"][0]["content"][-1]  # the talk
        assert "cache_control" in body["messages"][-1]["content"][-1]  # what grew
    assert [len(body["messages"]) for body in seen] == [1, 3, 5, 7]


def test_nothing_is_run_once_an_answer_must_end():
    bounds = TurnBounds(60, near=lambda: True)
    bounds._told = 0
    given = asyncio.run(bounds.wrap_tool_execute(None, call=None, tool_def=None, args={}, handler=None))
    assert given == TOO_LATE
