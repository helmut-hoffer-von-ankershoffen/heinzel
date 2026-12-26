"""A plugin's own AI models end to end in an isolated profile: listed, chosen, tested and chatted with (ADR 0159).

The made-up plugin in tests/fixtures/ai_models answers through a `FunctionModel`, so nothing leaves the machine.
"""

import json
import sys
import tomllib
from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel

from heinzel import Config, Kernel, ModelOffer, Module, NotSupportedError
from heinzel.kernel import Document, Documents, user_config_dir
from heinzel.testing.heads import operate
from tests.integration.chat_test import AUTH, web_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures/ai_models"))
from heinzel_models_demo import STREAMED
from heinzel_models_demo import module as demo

pytestmark = pytest.mark.integration


def hz(kernel: Kernel, operation: str, **arguments: object) -> tuple[int, dict]:
    result = operate("cli", kernel, operation, **arguments)
    return result.status, result.payload


def test_the_plugins_models_are_an_ai_access_option_with_their_hosts(make_kernel):
    code, listing = hz(make_kernel(builtins=True, models_demo=demo), "ai.access.list")
    assert code == 0
    option = next(o for o in listing["options"] if o["name"] == "demo-models")
    assert (option["title"], option["plugin"], option["module"]) == ("Demo models", "heinzel-test", "models_demo")
    assert option["models"] == ["demo-fast", "demo-deep", "demo-retired"]
    assert option["unavailable_models"] == ["demo-retired"]
    assert (option["model"], option["core_engine"], option["setup"], option["status"]) == (
        "demo-fast",
        True,
        "plugin-model",
        "not tested",
    )
    assert option["hosts"] == ["ai-proxy.example.invalid"]


def test_use_test_and_pick_a_model_through_the_cli(make_kernel):
    code, used = hz(make_kernel(builtins=True, models_demo=demo), "ai.access.use", name="demo-models")
    assert code == 0, used
    assert used["selected"] == "demo-models"
    assert used["note"] is None, "the engine runner is bound for the chat with the picker and coding handoffs"
    coding = next(use for use in used["uses"] if use["use"] == "coding")
    assert (
        coding["runs"]
        == "hz's own engine on the models of Demo models, with read-only file tools in the session's folder"
    )
    pinned = tomllib.loads((user_config_dir() / "config.toml").read_text(encoding="utf-8"))
    assert pinned["ai"]["access"]["plugin_model"] == "demo-fast", "pinned: a new first row never changes the model"
    chat = next(use for use in used["uses"] if use["use"] == "chat")
    assert chat["runs"] == "hz's own engine on the models of Demo models"
    code, tested = hz(make_kernel(builtins=True, models_demo=demo), "ai.access.test", name="demo-models")
    assert (code, tested["ok"], tested["model"], tested["detail"]) == (0, True, "demo-fast", "OK")
    code, _ = hz(
        make_kernel(builtins=True, models_demo=demo),
        "system.config.set",
        key="ai.access.plugin_model",
        value="demo-retired",
    )
    assert code == 0
    code, refused = hz(make_kernel(builtins=True, models_demo=demo), "ai.access.test", name="demo-models")
    assert refused["ok"] is False
    assert "demo-retired is unavailable" in refused["detail"]
    assert refused["fix"] == "hz system config set ai.access.plugin_model demo-fast"
    code, models = hz(make_kernel(builtins=True, models_demo=demo, config=Config.load()), "ai.models")
    assert [(m["name"], m["available"]) for m in models["models"]] == [
        ("demo-fast", True),
        ("demo-deep", True),
        ("demo-retired", False),
    ]
    assert models["billing"] == "api"


@pytest.mark.parametrize("every", [False, True])
def test_a_connection_test_counts_with_its_price_and_who_paid(make_kernel, every):
    """Else one press on Test makes every sum of the month "at least"."""
    house = Module("house", "A made-up plan with models of a known price.")

    @house.provides("ai-models", modes={"read"}, hosts=["ai.example.invalid"], name="house-plan")
    class HousePlan:
        title, summary, billing, prices = "House plan", "Made up.", "plan", "anthropic"

        def models(self) -> list[ModelOffer]:
            return [ModelOffer(id="claude-haiku-5-5")]

        def model(self, model_id: str) -> TestModel:
            return TestModel(custom_output_text="OK", model_name=model_id)

    code, tested = hz(make_kernel(builtins=True, house=house), "ai.access.test", name="house-plan", all=every)
    assert code == 0, tested
    _, usage = hz(make_kernel(builtins=True, house=house), "ai.usage")
    today = usage["today"]
    assert (today["runs"], today["unpriced"]) == (1, 0)
    assert today["cost_usd"] == today["covered_usd"] > 0


def chat_on_demo_deep(make_kernel, tmp_path) -> tuple[TestClient, str]:
    """The web head with the demo plugin's `demo-deep` picked, and a Heinzel's chat holding one accepted message."""
    hz(make_kernel(builtins=True, models_demo=demo), "ai.access.use", name="demo-models")
    hz(
        make_kernel(builtins=True, models_demo=demo),
        "system.config.set",
        key="ai.access.plugin_model",
        value="demo-deep",
    )
    kernel = make_kernel(builtins=True, models_demo=demo, config=Config.load())
    client = web_client(kernel, tmp_path)
    created = client.post("/api/heinzel/new-chat", headers=AUTH, json={"request_id": "new"})
    assert created.status_code == 200, created.text
    session = created.json()["session_id"]
    accepted = client.post(
        "/api/heinzel/chat", headers=AUTH, json={"session_id": session, "request_id": "hello", "message": "Hello"}
    )
    assert accepted.status_code == 200, accepted.text
    return client, session


def test_a_chat_turn_through_the_web_head_runs_on_the_plugins_model(make_kernel, tmp_path):
    client, session = chat_on_demo_deep(make_kernel, tmp_path)
    answer = client.post("/api/heinzel/answer-chat", headers=AUTH, json={"session_id": session, "request_id": "hello"})
    assert answer.status_code == 200, answer.text
    message = answer.json()["message"]
    assert message["text"] == STREAMED  # a model that streams answers streamed, whether anyone listens or not
    assert message["backend_binding"]["backend"] == "demo-models"
    assert message["backend_binding"]["model"] == "demo-deep"
    assert message["billing"] == "api"
    code, usage = hz(make_kernel(builtins=True, models_demo=demo), "ai.usage", by="access")
    assert code == 0
    assert [row["key"] for row in usage["breakdowns"]["access"]] == ["demo-models"]


def test_a_heinzels_reply_streams_through_the_web_head_and_ends_as_the_same_final_message(make_kernel, tmp_path):
    client, session = chat_on_demo_deep(make_kernel, tmp_path)
    body = {"session_id": session, "request_id": "hello"}
    with client.stream("POST", "/api/stream/heinzel/answer-chat", headers=AUTH, json=body) as response:
        assert response.status_code == 200
        raw = "".join(response.iter_text())
    frames = [block.split("\n", 1) for block in raw.strip().split("\n\n") if block.startswith("event:")]
    events = [(head.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for head, data in frames]
    texts = [data for kind, data in events if kind == "text"]
    assert len(texts) > 3, events  # piece by piece
    assert events[-1][0] == "result"
    final = events[-1][1]["data"]["message"]
    assert "".join(str(data["text"]) for data in texts) == final["text"] == STREAMED
    again = client.post("/api/heinzel/answer-chat", headers=AUTH, json=body)  # the journal's message, not a partial
    assert again.json()["message"] == final


class HalfDocs:
    """A documents connector that reads but can't replace a section."""

    unsupported: ClassVar[frozenset[str]] = frozenset({"replace_section"})

    def read(self, ref: str) -> Document:
        return Document(ref=ref, title="Plan", text="x")


def test_not_supported_is_an_answer_on_every_head(make_kernel):
    docs = Module("half-docs", "Reads documents.")
    docs.provides("documents", modes={"read", "write"}, hosts=["docs.invalid"])(HalfDocs)
    user = Module("editor", "Edits a document.")

    @user.operation(read_only=False, requires=["documents:read,write"], heads={"cli", "api"})
    def replace(documents: Documents) -> str:
        """Replace a section."""
        documents.replace_section("plan", "m", "text")
        return "replaced"

    kernel = make_kernel(half_docs=docs, editor=user)
    result = operate("cli", kernel, "editor.replace")
    assert result.status == 1
    assert "This documents connector can't replace section." in result.detail
    refused = operate("api", kernel, "editor.replace")
    assert refused.status == 400
    assert refused.payload == {
        "error": "This documents connector can't replace section.",
        "code": "not_supported",
        "capability": "documents",
        "method": "replace_section",
    }
    assert issubclass(NotSupportedError, Exception)
