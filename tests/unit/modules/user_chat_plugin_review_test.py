"""The Head A review's probes of a plugin's models in chat, kept as tests (ADR 0159): bounded builds, a free event
loop, one listing thread, capped answers, effort on the wire, and a usable chat after a failure."""

import asyncio
import itertools
import json
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress

import httpx2
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider

from heinzel import CurrentUser, HeinzelError, ModelOffer, UsageEntry
from heinzel.kernel import AiModelsSource
from heinzel.kernel.ai._ai_models import list_offers
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.testing import scaled
from tests.unit.modules.user_chat_plugin_test import REPLY, Plugin, Settings, answer, answer_from, service
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = pytest.mark.unit


# --- R2: plugin.model() runs synchronously on the event loop with no timeout -------------------------------------
BLOCKING_BUILD_SECONDS = 1.5
"""How long the negative control blocks the loop."""


class SlowBuild(Plugin):
    """A build that hangs (a hung SSO prompt or a network call) until the event loop releases it, `limit` at most.

    Only a free loop can release it, so a build run on the loop itself still blocks it for the whole `limit`.
    """

    def __init__(self, limit: float | None = None) -> None:
        super().__init__()
        self.limit = scaled(30) if limit is None else limit
        self.started = threading.Event()
        self.release = threading.Event()
        self.released = False

    def model(self, model_id: str) -> Model:
        self.started.set()
        self.released = self.release.wait(self.limit)
        return super().model(model_id)


def loop_gap(plugin: "SlowBuild | SlowList", work: Callable[[], Awaitable[object]]) -> float:
    """Measure gaps across `work` and release the build on the first tick after it starts."""

    async def main() -> float:
        ticks = [time.monotonic()]

        async def ticker() -> None:
            while True:
                ticks.append(time.monotonic())
                if plugin.started.is_set():
                    plugin.release.set()
                await asyncio.sleep(0.05)

        task = asyncio.create_task(ticker())
        try:
            await work()
        finally:
            ticks.append(time.monotonic())  # A block that ends with the turn counts even if the ticker never ran.
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        return max(b - a for a, b in itertools.pairwise(ticks))

    return asyncio.run(main())


def test_probe_r2_a_hanging_model_build_is_bounded(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    plugin = SlowBuild()
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        # Warm the import-heavy first answer, so the cold imports (slow under coverage on a loaded runner)
        # are not counted as the plugin's block; the probe then measures only the build.
        warm = crud.new_chat("warm").session_id
        crud.accept(warm, MessageRequest(request_id="warm", text="Warm"))
        asyncio.run(service(crud, current, Plugin(), Settings(), []).answer(warm, "warm"))
        chat = service(crud, current, plugin, Settings(), [])
        gap = loop_gap(plugin, lambda: chat.answer(session, "hello"))
    assert plugin.released, "the build timed out waiting for the event loop to release it"
    assert gap < plugin.limit / 2, f"the longest event-loop gap during the chat turn was {gap:.1f}s"


def test_probe_r2_still_sees_a_build_that_blocks_the_loop():
    plugin = SlowBuild(limit=BLOCKING_BUILD_SECONDS)

    async def on_the_loop() -> None:
        plugin.model("fast")  # what the probe guards against: the build called on the loop itself

    gap = loop_gap(plugin, on_the_loop)
    assert not plugin.released, "the direct model build should prevent the event loop from releasing it"
    assert gap >= 1.0, f"a build on the loop blocked it only {gap:.1f}s; the probe would miss it"


# --- R3: a turn asks the plugin for its models, which may take as long as it likes, off the event loop ------------
class SlowList(Plugin):
    """The cache refresh is slow now and then: until a free event loop releases it, as in `SlowBuild`."""

    def __init__(self) -> None:
        super().__init__()
        self.limit = scaled(30)
        self.started = threading.Event()
        self.release = threading.Event()
        self.released = False

    def models(self) -> list[ModelOffer]:
        self.started.set()
        self.released = self.release.wait(self.limit)
        return super().models()


def test_probe_r3_asking_the_plugin_for_its_models_does_not_block_the_event_loop(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = SlowList()
        chat = service(crud, current, plugin, Settings(), [])
        gap = loop_gap(plugin, lambda: chat.answer(session, "hello"))
    assert plugin.started.is_set()
    assert plugin.released, "models() inside the turn held the event loop, which alone could release it"
    assert gap < plugin.limit / 2, f"the event loop was blocked {gap:.1f}s by models() inside the turn"


# --- R4: a hung models() leaks one thread per listing ----------------------------------------------------------------
class Hung:
    def __init__(self) -> None:
        self.release = threading.Event()

    def models(self) -> list[ModelOffer]:
        self.release.wait(scaled(30))
        return [ModelOffer(id="x")]

    def model(self, model_id: str) -> object:
        raise NotImplementedError


def test_probe_r4_a_hung_models_call_does_not_leak_a_thread_per_listing():
    hung = Hung()
    source = AiModelsSource(name="hung", module="m", distribution="d", version="1", adapter=hung)  # type: ignore[arg-type]
    before = threading.active_count()
    try:
        for _ in range(10):
            offers, note = list_offers(source, timeout=scaled(0.05))
            assert offers == []
            assert "took longer" in note
        grown = threading.active_count() - before
    finally:
        hung.release.set()
    assert grown <= 1, f"{grown} threads stuck in the plugin's models() after 10 listings"


# --- R5: no output cap on the plugin path (the Claude path caps at 128 KiB) ------------------------------------------
def test_probe_r5_a_huge_answer_is_capped(tmp_path):
    def huge(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[
                ToolCallPart(info.output_tools[0].name, {"report": "x", "summary": "A" * (1024 * 1024)})
            ]  # eight times the cap, quick on a busy runner
        )

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=lambda mid: FunctionModel(huge, model_name=mid))
        chat = service(crud, current, plugin, Settings(), [])
        try:
            replied = asyncio.run(chat.answer(session, "hello"))
        except HeinzelError:
            return  # refusing it is fine too
    assert len(replied.message.text) <= 128 * 1024, f"stored a {len(replied.message.text)} character answer"


# --- R6: budget-style thinking on a real AnthropicModel: what reaches the wire --------------------------------------
def _anthropic_capture(bodies: list[dict]) -> object:
    def proxy(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        bodies.append(body)
        return answer_from(body)  # streamed when Anthropic's client asks for it (large max_tokens)

    def factory(model_id: str) -> Model:
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(proxy))
        provider = AnthropicProvider(api_key="k", base_url="https://ai-proxy.example.invalid", http_client=client)
        return AnthropicModel(model_id, provider=provider)

    return factory


@pytest.mark.parametrize(("model", "effort"), [("slow", "high"), ("slow", "max"), ("fast", "high")])
def test_probe_r6_effort_reaches_the_wire_in_a_form_anthropic_accepts(tmp_path, monkeypatch, model, effort):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)
    bodies: list[dict] = []
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=_anthropic_capture(bodies))
        chat = service(crud, current, plugin, Settings(model=model, effort=effort), [])
        asyncio.run(chat.answer(session, "hello"))
    body = bodies[0]
    thinking = body.get("thinking") or {}
    choice = (body.get("tool_choice") or {}).get("type")
    if model == "slow":
        assert thinking.get("type") == "enabled"
        assert choice not in {"any", "tool"}, "Anthropic rejects forced tool use with extended thinking"
        assert body["max_tokens"] > thinking["budget_tokens"]
    else:
        assert thinking.get("type") == "adaptive"
        assert (body.get("output_config") or {}).get("effort") == effort
    system = body.get("system")
    assert isinstance(system, list), "instructions go as blocks so the last one can carry cache_control"
    assert system[-1].get("cache_control") == {"type": "ephemeral", "ttl": "5m"}


# --- A: an effort the offer doesn't list is still sent ---------------------------------------------------------------
def test_probe_a_effort_outside_the_offers_list_is_not_sent(tmp_path):
    seen: list[dict] = []

    class Narrow(Plugin):
        def models(self) -> list[ModelOffer]:
            return [ModelOffer(id="fast", thinking="adaptive", efforts=["low"])]

    def factory(model_id: str) -> Model:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            seen.append(dict(info.model_settings or {}))
            return answer(messages, info)

        return FunctionModel(respond, model_name=model_id)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Narrow(model_factory=factory), Settings(effort="max"), [])
        try:
            asyncio.run(chat.answer(session, "hello"))
        except HeinzelError:
            return
    assert seen[0].get("anthropic_effort") != "max"


# --- R7: a plugin model raising mid-turn: clean error, and the next message still runs --------------------------------
def test_probe_r7_a_raising_plugin_model_leaves_a_usable_chat(tmp_path):
    state = {"n": 0}

    def flaky(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        state["n"] += 1
        if state["n"] == 1:
            msg = "proxy said no; Authorization: Bearer eyJSECRET"
            raise RuntimeError(msg)
        return answer(messages, info)

    from heinzel.modules.heinzel._session_models import MessageRequest

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=lambda mid: FunctionModel(flaky, model_name=mid))
        chat = service(crud, current, plugin, Settings(), [])
        first = asyncio.run(chat.answer(session, "hello")).message
        # The turn ends in an answer the person can go on from; what the model said stays out of it.
        assert (first.status, first.ending) == ("failed", "provider")
        assert "The plugin's model failed (RuntimeError)." in first.text
        assert 'Say "Go on" to carry on from here.' in first.text
        assert not any(secret in first.model_dump_json() for secret in ("eyJSECRET", "Bearer", "proxy said no"))
        crud.accept(session, MessageRequest(request_id="again", text="Again"))
        replied = asyncio.run(chat.answer(session, "again"))
    assert replied.message.text == REPLY


def test_probe_usage_entry_has_no_header_fields():
    assert not {f for f in UsageEntry.model_fields if "token" in f and not f.endswith("_tokens")}


# --- the packages behind an answer load on use: one that fails only then ----------------------------------------------
def test_an_import_that_fails_inside_a_turn_ends_it_with_the_usual_words(tmp_path):
    def broken(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        msg = "cannot import name 'BetaMessage' from 'anthropic.types.beta'"
        raise ImportError(msg)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=lambda mid: FunctionModel(broken, model_name=mid))
        chat = service(crud, current, plugin, Settings(), [])
        said = asyncio.run(asyncio.wait_for(chat.answer(session, "hello"), timeout=scaled(3))).message
        assert (said.status, said.ending) == ("failed", "provider")
        assert "The plugin's model failed (ImportError)." in said.text
        assert 'Say "Go on" to carry on from here.' in said.text
        assert "BetaMessage" not in said.text
        state = chat.turn_state(session, "hello")
        assert (state.status, state.running) == ("completed", False)
