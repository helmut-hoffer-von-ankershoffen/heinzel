"""The runner chat on hz's own engine with a plugin's models, end to end in an isolated profile (ADR 0159).

A made-up plugin brings streaming `FunctionModel`s, so nothing leaves the machine. The chat's MCP server is the real
`hz system serve mcp --chat <session>`, started by the engine runner over stdio.
"""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCalls, FunctionModel

from heinzel import Config, Kernel, ModelOffer, Module
from heinzel.modules.ai.access._engine_runner import ENGINE
from heinzel.testing.heads import Outcome, operate
from tests.integration.chat_test import AUTH, stream_events, web_client

pytestmark = pytest.mark.integration

SEEN: list[tuple[str, list[str], list[str]]] = []


def streaming_models() -> Module:
    module = Module("stream-models", "Made-up streaming models through a made-up company proxy.")

    @module.provides("ai-models", modes={"read"}, hosts=["ai-proxy.example.invalid"], name="stream-models")
    class StreamModels:
        def models(self) -> list[ModelOffer]:
            return [
                ModelOffer(id="fast", context_window=200_000),
                ModelOffer(id="deep", thinking="adaptive", efforts=["low", "high"]),
                ModelOffer(id="retired", available=False),
            ]

        def model(self, model_id: str) -> FunctionModel:
            async def stream(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str | DeltaToolCalls]:
                asked = [
                    str(p.content) for m in messages for p in getattr(m, "parts", []) if isinstance(p, UserPromptPart)
                ]
                SEEN.append((model_id, asked, sorted(t.name for t in info.function_tools)))
                for word in ("Hello ", "from ", model_id):
                    yield word

            return FunctionModel(stream_function=stream, model_name=model_id)

    return module


@pytest.fixture
def kernel(make_kernel: Any) -> Kernel:
    SEEN.clear()
    config = Config(files=(), data={"capabilities": {"ai_access": "stream-models", "agent_runner": ENGINE}})
    return make_kernel(builtins=True, streammodels=streaming_models(), config=config)


def hz(kernel: Kernel, operation: str, **arguments: object) -> Outcome:
    return operate("cli", kernel, operation, **arguments)


def test_a_chat_on_a_plugins_model_answers_and_continues_its_session(kernel: Kernel) -> None:
    session = hz(kernel, "system.runner.chat.open").payload["id"]

    first = hz(kernel, "system.runner.chat.send", session=session, message="hi")
    second = hz(kernel, "system.runner.chat.send", session=session, message="and again", model="deep", effort="high")

    assert first.status == 0, first.detail
    assert second.status == 0, second.detail
    shown = hz(kernel, "system.runner.chat.show", session=session).payload
    answers = [m for m in shown["messages"] if m["role"] == "assistant"]
    assert [a["text"] for a in answers] == ["Hello from fast", "Hello from deep"]
    assert answers[1]["model"] == "deep"
    (model1, asked1, tools1), (model2, asked2, _tools2) = SEEN
    assert (model1, model2) == ("fast", "deep")
    assert asked1 == ["User: hi"]
    assert asked2 == ["User: hi", "User: and again"]  # the session's history, then only the new message
    history = kernel.settings.state_dir / "chat" / session / "engine-history.json"
    assert history.is_file()
    removed = hz(kernel, "system.runner.chat.remove", session=session)
    assert removed.status == 0, removed.detail
    assert not history.exists()  # the history goes with its chat
    assert tools1
    assert all(name.startswith("mcp__hz__") for name in tools1)  # hz's own chat server, nothing else


def test_an_unavailable_model_is_refused_naming_others(kernel: Kernel) -> None:
    session = hz(kernel, "system.runner.chat.open").payload["id"]

    refused = hz(kernel, "system.runner.chat.send", session=session, message="hi", model="retired")

    answer = refused.payload["messages"][-1]
    assert answer["status"] == "failed"
    assert "The model retired is unavailable" in answer["detail"]
    assert "fast" in answer["detail"]
    assert not SEEN


def test_the_web_head_streams_the_engine_s_answer(kernel: Kernel, tmp_path: Path) -> None:
    client = web_client(kernel, tmp_path)
    opened = client.post("/api/system/runner/chat/open", headers=AUTH).json()
    with client.stream(
        "POST", "/api/stream/system/runner/chat/send", params={"session": opened["id"], "message": "hi"}, headers=AUTH
    ) as response:
        body = "".join(response.iter_text())

    events = stream_events(body)
    assert [kind for kind, _ in events] == ["text", "text", "text", "result"]
    assert "".join(data["text"] for kind, data in events if kind == "text") == "Hello from fast"
