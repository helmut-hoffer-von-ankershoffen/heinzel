"""Chat, drafts and schedules on a plugin's own models, run by hz's engine (ADR 0159).

The plugin's model is a `FunctionModel`, or a real `AnthropicModel` whose HTTP client takes its bearer token from a
command and talks to a fake transport: what a company proxy speaking Anthropic's Messages API looks like.
"""

import asyncio
import contextvars
import json
from dataclasses import dataclass, field, replace

import httpx2
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.providers.anthropic import AnthropicProvider
from pydantic_ai.usage import RequestUsage

from heinzel import CurrentUser, HeinzelError, ModelOffer, ModelUnavailableError, UsageEntry
from heinzel.kernel import AiModelsSource
from heinzel.kernel._bindings import CapabilitySettings
from heinzel.kernel.ai._ai_models import PluginModelChoice
from heinzel.modules.heinzel import _thing_fence, _thing_models
from heinzel.modules.heinzel._autonomous_schedule import model_binding_fingerprint
from heinzel.modules.heinzel._levels import LevelChange
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._picture_destination import destination_of
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._models import RunnerSettings
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = pytest.mark.unit

REPLY = "Hello from the plugin's model"


def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """The final answer, through the output tool the engine asks for."""
    return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"report": "Answered", "summary": REPLY})])


@dataclass
class Plugin:
    """A plugin's `ai-models` adapter: three models, one of which didn't answer when last probed."""

    model_factory: object = None
    built: list[str] = field(default_factory=list)

    def models(self) -> list[ModelOffer]:
        return [
            ModelOffer(id="fast", thinking="adaptive"),
            ModelOffer(id="slow", thinking="budget"),
            ModelOffer(id="down", available=False),
        ]

    def model(self, model_id: str) -> Model:
        self.built.append(model_id)
        factory = self.model_factory
        return factory(model_id) if callable(factory) else FunctionModel(answer, model_name=model_id)


@dataclass
class Models:
    """The kernel's view of installed `ai-models` adapters, for the chat service."""

    plugin: Plugin
    version: str = "1.0.0"

    def offers(self, access: str) -> bool:
        return access == "acme"

    def source(self, access: str) -> AiModelsSource:
        return AiModelsSource(
            name=access, module="acme", distribution="heinzel-acme", version=self.version, adapter=self.plugin
        )


@dataclass
class Settings:
    """What `[capabilities]`, `[heinzel]` and `[ai.access]` say for the test."""

    access: str = "acme"
    model: str | None = None
    effort: str | None = None
    mode: str = "plan-unknown"

    def settings(self, cls, _section):
        if cls is CapabilitySettings:
            return CapabilitySettings(ai_access=self.access, agent_runner="claude-code")
        if cls is HeinzelSettings:
            return HeinzelSettings(subscription_budget_mode=self.mode)
        if cls is PluginModelChoice:
            return PluginModelChoice(plugin_model=self.model, plugin_effort=self.effort)
        if cls is RunnerSettings:
            return RunnerSettings()
        msg = f"Unexpected settings {cls.__name__}"
        raise AssertionError(msg)


def service(  # noqa: PLR0913 - every seam of the chat service
    crud, current, plugin: Plugin, settings: Settings, usage: list[UsageEntry], *, models: Models | None = None
):
    return UserChatService(
        crud,
        current,
        RunnerSnapshotService(),
        load=lambda: settings,  # type: ignore[arg-type, return-value]
        models=models or Models(plugin),
        usage=usage.append,
    )


def test_a_chat_turn_runs_on_the_plugins_model_without_claude_code(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin, usage = Plugin(), list[UsageEntry]()
        chat = service(crud, current, plugin, Settings(), usage)
        replied = asyncio.run(chat.answer(session, "hello"))
        unknown = crud.snapshot(session).costs.unknown_turns
    assert replied.message.text == REPLY
    binding = replied.message.backend_binding
    assert (binding.backend, binding.mode, binding.model) == ("acme", "api", "fast")
    assert replied.message.billing == "api"
    assert replied.message.cost_usd is None
    assert unknown == 1
    assert plugin.built == ["fast"]
    assert [(u.cause, u.access, u.model, u.cost_usd) for u in usage] == [("chat", "acme", "fast", None)]
    assert usage[0].input_tokens > 0


def test_changed_plugin_destination_cannot_receive_an_already_accepted_screenshot(tmp_path, monkeypatch):
    photo = b"\xff\xd8\xffsample"
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _: True)
    monkeypatch.setattr(_thing_fence, "picture", lambda *_: _thing_fence.Picture(photo, 1, 1))
    seen = []

    def respond(messages, info):
        seen.extend(messages)
        return answer(messages, info)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, _ = setup_chat(current)
        session = crud.new_chat("pictures").session_id
        plugin = Plugin(model_factory=lambda name: FunctionModel(respond, model_name=name))
        common = "https://example.org/" + "a" * 80
        plugin.goes_to = common + "/first"
        chat = service(crud, current, plugin, Settings(), [])
        chosen = chat.plugin_selected(session)
        assert chosen.destination.label == common[:80]
        assert chosen.destination.id != destination_of(replace(chosen.source, name="other-adapter")).id
        assert chosen.destination.id != destination_of(replace(chosen.source, distribution="other-plugin")).id
        picture = ThingJournal(crud, session).take(photo, "screen.jpg", "chat", destination=chosen.destination)
        crud.accept(session, MessageRequest(request_id="screen", text="What is this?", attachment_ids=[picture.file]))
        plugin.goes_to = common + "/second"
        other = chat.plugin_selected(session)
        assert other.destination.label == chosen.destination.label
        assert other.destination.id != chosen.destination.id
        assert chosen.held() != chat._plugin_held(session)
        with pytest.raises(HeinzelError, match="shared only with"):
            asyncio.run(chat.answer(session, "screen"))
        assert seen == []
        plugin.goes_to = common + "/first"
        asyncio.run(chat.answer(session, "screen"))

        def received_picture():
            return any(
                photo == getattr(item, "data", None)
                for msg in seen
                for part in msg.parts
                for item in (part.content if isinstance(getattr(part, "content", None), list) else [])
            )

        assert received_picture()
        seen.clear()
        plugin.goes_to = common + "/second"
        crud.accept(session, MessageRequest(request_id="again", text="What was the previous message?"))
        asyncio.run(chat.answer(session, "again"))
        assert seen
        assert not received_picture()


class FullUsageLog(list[UsageEntry]):
    """A usage log whose disk is full."""

    def append(self, entry: UsageEntry) -> None:
        msg = "disk full"
        raise OSError(msg)


def test_a_failing_usage_log_never_fails_a_good_answer_and_the_engine_prints_no_banner(tmp_path, caplog):
    import pydantic_ai

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"), caplog.at_level("WARNING"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(), Settings(), FullUsageLog())
        replied = asyncio.run(chat.answer(session, "hello"))
    assert replied.message.text == REPLY
    assert "ai.usage.record_failed" in caplog.text
    assert pydantic_ai.BANNER_ENABLED is False


def test_the_chosen_model_and_effort_reach_the_plugin_model(tmp_path):
    seen: list[dict[str, object]] = []

    def factory(model_id: str) -> Model:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            seen.append(dict(info.model_settings or {}))
            return answer(messages, info)

        return FunctionModel(respond, model_name=model_id)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=factory)
        chat = service(crud, current, plugin, Settings(model="slow", effort="high"), [])
        asyncio.run(chat.answer(session, "hello"))
    assert plugin.built == ["slow"]
    assert seen[0]["anthropic_thinking"] == {"type": "enabled", "budget_tokens": 16384}
    assert seen[0]["max_tokens"] > 16384


def test_an_unavailable_model_is_refused_before_the_turn_and_names_others(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin()
        chat = service(crud, current, plugin, Settings(model="down"), [])
        with pytest.raises(ModelUnavailableError, match=r"ai\.access\.plugin_model fast") as refused:
            asyncio.run(chat.answer(session, "hello"))
        assert not any(e.kind == "interactive.started" for e in crud.repository.control_read(session).events)
    assert refused.value.others == ["fast", "slow"]
    assert plugin.built == []


def test_a_heinzel_on_its_own_way_is_not_held_to_the_model_pinned_for_another(tmp_path):
    """The pinned model and effort belong to the way chosen in Settings; "acme" has never heard of either."""
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        crud.profile(session, "own-way", 1, level=LevelChange(provider="acme"))
        plugin = Plugin()
        chat = service(crud, current, plugin, Settings(access="claude-code", model="opus", effort="high"), [])
        chosen = chat.plugin_selected(session)
        replied = asyncio.run(chat.answer(session, "hello"))
    assert (chosen.offer.id, chosen.effort) == ("fast", None)
    assert replied.message.text == REPLY
    assert plugin.built == ["fast"]


@pytest.mark.parametrize(
    ("billing", "prices", "why"),
    [("api", None, "doesn't say what an answer costs"), ("plan", "anthropic", "is paid by a plan")],
)
def test_an_ai_without_a_price_is_refused_when_every_answer_has_a_dollar_limit(tmp_path, billing, prices, why):
    """The person hears it before the first message, and nothing is built or asked."""
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Paid(billing=billing, prices=prices)
        chat = service(crud, current, plugin, Settings(mode="usd-cap"), [])
        said = chat.access_problem(session)
        with pytest.raises(HeinzelError) as refused:
            asyncio.run(chat.answer(session, "hello"))
    assert why in said
    assert "Settings" in said
    assert str(refused.value) == said
    assert plugin.built == []


@dataclass
class Paid(Plugin):
    """A plugin that says who pays, and whose list prices hold."""

    billing: str = "api"
    prices: str | None = "anthropic"

    def models(self) -> list[ModelOffer]:
        return [ModelOffer(id="claude-haiku-4-5")]


def test_a_dollar_limit_for_every_answer_lets_an_ai_with_prices_work(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Paid(), Settings(mode="usd-cap"), usage := [])
        assert chat.access_problem(session) is None
        replied = asyncio.run(chat.answer(session, "hello"))
    assert replied.message.text == REPLY
    assert usage[0].cost_usd > 0


def test_an_answer_that_came_and_is_not_used_is_counted(tmp_path):
    """A safety check stopped it, or it never matched the schema: the plugin refuses it, and it was paid for."""

    class DeclinedError(ModelUnavailableError):
        response = ModelResponse(
            parts=[], usage=RequestUsage(input_tokens=1000, output_tokens=100), model_name="claude-haiku-4-5"
        )

    def decline(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        model = "claude-haiku-4-5"
        raise DeclinedError(model)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Paid(model_factory=lambda model_id: FunctionModel(decline, model_name=model_id))
        chat = service(crud, current, plugin, Settings(), usage := [])
        asyncio.run(chat.answer(session, "hello"))
    assert [(entry.input_tokens, entry.output_tokens) for entry in usage] == [(1000, 100)]
    assert usage[0].cost_usd > 0


def test_a_stopped_request_is_in_the_record_with_a_cost_nobody_knows(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        here = contextvars.copy_context()

        async def works(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
            here.run(chat.stop, session, "hello")
            await asyncio.sleep(30)
            return ModelResponse(parts=[])

        plugin = Paid(model_factory=lambda model_id: FunctionModel(works, model_name=model_id))
        chat = service(crud, current, plugin, Settings(), usage := [])
        replied = asyncio.run(chat.answer(session, "hello"))
    assert replied.message.ending == "stopped"
    assert [(entry.model, entry.cost_usd) for entry in usage] == [("claude-haiku-4-5", None)]


def test_a_plugin_that_is_gone_is_called_gone(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        said = service(crud, current, Plugin(), Settings(access="house"), []).access_problem(session)
    assert said.startswith("The plugin that brings the AI house is not installed or is off.")


def test_changing_the_model_mid_turn_stops_it_before_the_next_request(tmp_path):
    settings = Settings()

    def factory(model_id: str) -> Model:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            settings.model = "slow"  # the person picks another model while the turn runs
            return ModelResponse(parts=[ToolCallPart("unknown_tool", {})])

        return FunctionModel(respond, model_name=model_id)

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(model_factory=factory), settings, [])
        message = asyncio.run(chat.answer(session, "hello")).message
    assert message.ending == "provider"
    assert "The selected AI access or model changed during this turn" in message.text


def test_the_schedule_fingerprint_follows_plugin_version_and_model(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, _session = setup_chat(current)
        plugin, settings = Plugin(), Settings()
        models = Models(plugin)
        chat = service(crud, current, plugin, settings, [], models=models)
        first = model_binding_fingerprint(chat)
        assert model_binding_fingerprint(chat) == first
        settings.model = "slow"
        assert model_binding_fingerprint(chat) != first
        settings.model = None
        models.version = "1.0.1"
        assert model_binding_fingerprint(chat) != first
    assert chat.binding_terms()["distribution"] == "heinzel-acme"


def test_claude_code_stays_selected_when_the_access_is_not_a_plugins_models(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, _session = setup_chat(current)
        chat = service(crud, current, Plugin(), Settings(access="claude-code"), [])
        assert chat.plugin_selected() is None


class PluginAuth(httpx2.Auth):
    """How a plugin might sign its requests: its own business, here a fixed bearer token."""

    def auth_flow(self, request: httpx2.Request):
        request.headers.pop("x-api-key", None)
        request.headers["authorization"] = "Bearer plugin-token"
        yield request


def anthropic_reply(body: dict[str, object]) -> dict[str, object]:
    """Anthropic's Messages API answer: the final answer through the output tool, or as JSON text when thinking is on
    (Pydantic AI can't force a tool then, so it asks for the output in the text)."""
    tools = [t["name"] for t in body.get("tools", [])]  # type: ignore[attr-defined, index]
    answer = {"report": "ok", "summary": REPLY}
    content = (
        [{"type": "tool_use", "id": "t1", "name": "final_result", "input": answer}]
        if "final_result" in tools
        else [{"type": "text", "text": json.dumps(answer)}]
    )
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": body["model"],
        "content": content,
        "stop_reason": "tool_use" if "final_result" in tools else "end_turn",
        "usage": {
            "input_tokens": 120,
            "output_tokens": 30,
            "cache_read_input_tokens": 1000,
            "cache_creation_input_tokens": 200,
        },
    }


def sse(body: dict[str, object]) -> httpx2.Response:
    """The same answer as Anthropic's server-sent events, in several deltas, for a streamed request."""
    reply = anthropic_reply(body)
    [block] = reply["content"]  # type: ignore[misc]
    usage = reply["usage"]
    events: list[tuple[str, dict[str, object]]] = [
        ("message_start", {"type": "message_start", "message": {**reply, "content": [], "stop_reason": None}}),
    ]
    if block["type"] == "text":
        start = {"type": "text", "text": ""}
        text = block["text"]
        deltas = [{"type": "text_delta", "text": text[i : i + 7]} for i in range(0, len(text), 7)]
    else:
        start = {**block, "input": {}}
        raw = json.dumps(block["input"])
        deltas = [{"type": "input_json_delta", "partial_json": raw[i : i + 7]} for i in range(0, len(raw), 7)]
    events.append(("content_block_start", {"type": "content_block_start", "index": 0, "content_block": start}))
    events += [("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": d}) for d in deltas]
    events.append(("content_block_stop", {"type": "content_block_stop", "index": 0}))
    delta = {"stop_reason": reply["stop_reason"], "stop_sequence": None}
    events.append(("message_delta", {"type": "message_delta", "delta": delta, "usage": usage}))
    events.append(("message_stop", {"type": "message_stop"}))
    text = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=text.encode())


def answer_from(body: dict[str, object]) -> httpx2.Response:
    """A streamed answer when the request asks for one (Anthropic's client does for a large `max_tokens`)."""
    return sse(body) if body.get("stream") else httpx2.Response(200, json=anthropic_reply(body))


def anthropic_model(proxy):
    """What a plugin's `model()` returns: a stock AnthropicModel whose client signs the plugin's own way."""

    def factory(model_id: str) -> Model:
        client = httpx2.AsyncClient(auth=PluginAuth(), transport=httpx2.MockTransport(proxy))
        provider = AnthropicProvider(api_key="unused", base_url="https://ai-proxy.example.invalid", http_client=client)
        return AnthropicModel(model_id, provider=provider)

    return factory


def test_an_anthropic_proxy_answers_a_chat_turn_with_the_effort_and_output_cap(tmp_path, monkeypatch):
    """A company proxy speaking Anthropic's Messages API, signed the plugin's own way."""
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)  # the transport is fake, nothing leaves
    seen: list[tuple[str, dict[str, object], dict[str, str]]] = []

    def proxy(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append((request.url.path, body, dict(request.headers)))
        return answer_from(body)

    current = CurrentUser(tmp_path / "identity")
    usage: list[UsageEntry] = []
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin = Plugin(model_factory=anthropic_model(proxy))
        chat = service(crud, current, plugin, Settings(model="slow", effort="max"), usage)
        replied = asyncio.run(chat.answer(session, "hello"))
    assert replied.message.text == REPLY
    [(path, body, headers)] = seen
    assert path == "/v1/messages"
    assert headers["authorization"] == "Bearer plugin-token"
    assert "x-api-key" not in headers
    assert body["thinking"] == {"type": "enabled", "budget_tokens": 63999}
    assert body["max_tokens"] > 63999
    assert [(u.input_tokens, u.output_tokens, u.cost_usd, u.model) for u in usage] == [(120, 30, None, "slow")]
    assert usage[0].tokens == 120 + 30 + 1000 + 200, "what came from the cache is counted once"


@dataclass
class Offers(Plugin):
    """A plugin with one Claude model by its real name, which says what an answer costs."""

    name: str = "claude-sonnet-5-6"
    billing: object = "api"
    prices: object = "anthropic"

    def models(self) -> list[ModelOffer]:
        return [ModelOffer(id=self.name, thinking="adaptive")]


@pytest.mark.parametrize(
    ("says", "billing", "dollars"),
    [
        ({}, "api", 0.00114),  # 120 at $2, 1000 read at $0.10, 200 written at $2.50, 30 written out at $10, per million
        ({"billing": "plan"}, "plan", 0.00114),
        ({"prices": 7, "billing": "gift"}, "api", None),  # not what hz knows: as if it said nothing
    ],
)
def test_an_answer_says_who_pays_and_what_it_costs(tmp_path, monkeypatch, says, billing, dollars):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)  # the transport is fake, nothing leaves
    plugin = Offers(model_factory=anthropic_model(lambda request: answer_from(json.loads(request.content))), **says)
    current, usage = CurrentUser(tmp_path / "identity"), list[UsageEntry]()
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        replied = asyncio.run(service(crud, current, plugin, Settings(), usage).answer(session, "hello"))
    assert replied.message.billing == billing
    assert usage[0].billing == billing
    assert usage[0].cost_usd == (None if dollars is None else pytest.approx(dollars))


@pytest.mark.parametrize("says", [{"prices": None}, {"name": "claude-made-up-9"}])
def test_a_key_whose_answers_have_no_price_is_not_used(tmp_path, says):
    """The plugin says that a key pays, and nobody knows how much: no limit in dollars could hold it."""
    current = CurrentUser(tmp_path / "identity")
    plugin = Offers(model_factory=lambda _name: pytest.fail("the model was built"), **says)
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, plugin, Settings(), [])
        with pytest.raises(HeinzelError, match=f"hz doesn't know what {plugin.name} costs"):
            asyncio.run(chat.answer(session, "hello"))
        assert "Choose another model in Settings, AI." in chat.access_problem(session)


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (401, "The provider refused the request (401): check the plugin's sign-in."),
        (429, "The provider is busy or rate-limited (429); try again shortly."),
        (500, "The provider failed the request (500); try again later."),
    ],
)
def test_a_provider_failure_is_a_clean_answer_and_the_conversation_goes_on(tmp_path, monkeypatch, status, said):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)
    secret = "Bearer leaked-token in the proxy's error body"

    def proxy(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": secret}})

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(model_factory=anthropic_model(proxy)), Settings(), [])
        message = asyncio.run(chat.answer(session, "hello")).message
        state = chat.turn_state(session, "hello").status
    assert message.ending == "provider"
    assert f"finished: {said}\n\nNothing was done yet." in message.text
    assert "leaked" not in message.text
    assert state == "completed", "no tool ran, so nothing is uncertain: the next message works at once"


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (400, "prompt is too long: 250000 tokens > 200000 maximum; Bearer leaked-token"),
        (413, "Request too large; Bearer leaked-token"),
    ],
)
def test_a_too_long_prompt_says_so_without_the_provider_s_words(tmp_path, monkeypatch, status, said):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)

    def proxy(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status, json={"type": "error", "error": {"type": "invalid_request_error", "message": said}}
        )

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(model_factory=anthropic_model(proxy)), Settings(), [])
        message = asyncio.run(chat.answer(session, "hello")).message
    assert message.ending == "provider"
    assert (
        f"The conversation is longer than the model can read ({status}): start a new chat, or pick a model with a "
        "larger context window."
    ) in message.text
    assert "leaked" not in message.text


def test_an_unknown_model_at_the_provider_names_it_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)

    def proxy(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(404, json={"type": "error", "error": {"type": "not_found_error", "message": "no"}})

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(model_factory=anthropic_model(proxy)), Settings(), [])
        message = asyncio.run(chat.answer(session, "hello")).message
    assert message.ending == "provider"
    assert "the provider doesn't know it" in message.text
