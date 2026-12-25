"""A Heinzel's turn streams its reply as the model writes it, and the journal keeps only the final message.

The model streams hz's typed outcome through Pydantic AI's output tool, or as JSON text when it takes no forced tool
choice; `ReplyStream` relays the new text of what people read of it as `text` events through the operation's
`Progress` (ADR 0045, ADR 0159). A model that can't stream answers whole, a failing relay never fails the turn, and no
partial text reaches the journal (ADR 0122).
"""

import asyncio
import json
from collections.abc import AsyncIterator, Mapping

import httpx2
import pytest
from pydantic_ai.messages import (
    FinalResultEvent,
    ModelMessage,
    PartDeltaEvent,
    PartStartEvent,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ToolCallPart,
    ToolCallPartDelta,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, DeltaToolCalls, FunctionModel
from pydantic_ai.profiles import ModelProfile

from heinzel import CurrentUser, UsageEntry
from heinzel.modules.heinzel._reply_stream import ReplyStream, reply_streams, reply_text, streams
from tests.unit.modules.user_chat_plugin_test import REPLY, Offers, Plugin, Settings, answer, anthropic_model, service
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = pytest.mark.unit

STREAMED = "Hello from the plugin's model, word by word"


async def chunks(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[DeltaToolCalls]:
    """The outcome's arguments in pieces of five characters, as a provider streams a tool call."""
    raw = json.dumps({"report": "Answered", "summary": STREAMED})
    name = info.output_tools[0].name
    for index in range(0, len(raw), 5):
        yield {0: DeltaToolCall(name=name if index == 0 else None, json_args=raw[index : index + 5])}


def streaming(model_id: str) -> Model:
    return FunctionModel(answer, stream_function=chunks, model_name=model_id)


async def written(messages: list[ModelMessage], info: AgentInfo) -> AsyncIterator[str]:
    """The outcome as JSON text in pieces of five characters, as Claude writes it when it thinks for itself."""
    assert info.model_request_parameters.output_mode == "native"
    raw = json.dumps({"report": "Answered", "summary": STREAMED})
    for index in range(0, len(raw), 5):
        yield raw[index : index + 5]


def native(model_id: str) -> Model:
    profile = ModelProfile(supports_json_schema_output=True, default_structured_output_mode="native")
    return FunctionModel(answer, stream_function=written, model_name=model_id, profile=profile)


class Events(list[tuple[str, dict[str, object]]]):
    """What the operation's stream received."""

    def __call__(self, kind: str, data: Mapping[str, object]) -> None:
        self.append((kind, dict(data)))

    def text(self) -> str:
        shown = ""
        for kind, data in self:
            assert kind == "text"
            shown = str(data["text"]) if data.get("replace") else shown + str(data["text"])
        return shown


def turn(tmp_path, plugin: Plugin, emit):
    current = CurrentUser(tmp_path / "identity")
    usage = list[UsageEntry]()
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, plugin, Settings(), usage)
        chat._emitter = lambda: emit
        replied = asyncio.run(chat.answer(session, "hello"))
        kinds = [event.kind for event in crud.repository.control_read(session).events]
        messages = crud.snapshot(session).messages
    return replied, kinds, messages, usage


@pytest.mark.parametrize("factory", [streaming, native])
def test_a_plugin_turn_streams_its_reply_piece_by_piece_and_keeps_only_the_final_message(tmp_path, factory):
    events = Events()
    replied, kinds, messages, usage = turn(tmp_path, Plugin(model_factory=factory), events)
    assert replied.message.text == STREAMED
    assert events.pop(0) == ("turn", {"turn": messages[-1].turn_id})  # which answer this is, before its first word
    assert len(events) > 3  # word by word, not one piece
    assert events.text() == replied.message.text  # what streamed is the final message
    assert kinds.count("message.replied") == 1
    assert [m.text for m in messages if m.role == "assistant"] == [STREAMED]  # no partial reached the journal
    assert [(u.cause, u.access, u.model) for u in usage] == [("chat", "acme", "fast")]  # the guard ran on the stream


BAKED = "First you weigh the flour, then you knead the dough 🍞, and in the end it bakes for an hour."


def on_the_wire(body: dict[str, object], *blocks: dict[str, object]) -> httpx2.Response:
    """One answer of Claude's API in its own events, with the pieces as short as the API writes them."""
    usage = {"input_tokens": 9, "output_tokens": 9}
    message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": []}
    events: list[dict[str, object]] = [{"type": "message_start", "message": message | {"usage": usage}}]
    for index, block in enumerate(blocks):
        kind, value = str(block["type"]), str(block.get("text", block.get("thinking", block.get("input"))))
        empty = {"thinking": {"thinking": "", "signature": ""}, "text": {"text": ""}, "tool_use": {"input": {}}}[kind]
        name, field = {
            "thinking": ("thinking_delta", "thinking"),
            "text": ("text_delta", "text"),
            "tool_use": ("input_json_delta", "partial_json"),
        }[kind]
        events.append({"type": "content_block_start", "index": index, "content_block": block | empty})
        events.extend(
            {"type": "content_block_delta", "index": index, "delta": {"type": name, field: value[at : at + 9]}}
            for at in range(0, len(value), 9)
        )
        events.append({"type": "content_block_stop", "index": index})
    stop = "tool_use" if blocks[-1]["type"] == "tool_use" else "end_turn"
    events += [{"type": "message_delta", "delta": {"stop_reason": stop}, "usage": usage}, {"type": "message_stop"}]
    text = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=text.encode())


def said(**fields: str) -> dict[str, object]:
    return {"type": "text", "text": json.dumps(fields, ensure_ascii=False)}


def on_a_key(tmp_path, monkeypatch, *answers: tuple[dict[str, object], ...]):
    """A turn on Claude's own API, as a key reaches it; nothing leaves this computer."""
    monkeypatch.setattr("pydantic_ai.models.ALLOW_MODEL_REQUESTS", True)
    left, events = list(answers), Events()

    def api(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        assert body["stream"]
        return on_the_wire(body, *left.pop(0))

    replied, _kinds, messages, _usage = turn(tmp_path, Offers(model_factory=anthropic_model(api)), events)
    assert left == []
    assert events.pop(0) == ("turn", {"turn": messages[-1].turn_id})
    return replied.message.text, events


@pytest.mark.parametrize(
    "fields",
    [
        {"report": BAKED},  # nearly every answer of Claude: only this field has to be there
        {"report": "Answered", "summary": BAKED},
        {"summary": BAKED, "report": "Answered"},
    ],
)
def test_an_answer_on_a_key_grows_in_whichever_field_it_stands(tmp_path, monkeypatch, fields):
    text, events = on_a_key(tmp_path, monkeypatch, (said(**fields),))
    assert text == BAKED
    assert events.text() == BAKED  # once, and nothing of the other field beside it
    assert len(events) > 5  # word by word
    if next(iter(fields)) != "report":
        assert not any(data.get("replace") for _kind, data in events)  # a report after it is never on the screen


def test_words_beside_a_tool_call_leave_the_screen_and_the_answer_after_it_grows(tmp_path, monkeypatch):
    look: dict[str, object] = {"type": "tool_use", "id": "t1", "name": "look", "input": '{"at": "calendar"}'}
    thinks: dict[str, object] = {"type": "thinking", "thinking": "I have to look first."}
    first = (thinks, said(report="I look at your calendar first."), look)
    text, events = on_a_key(tmp_path, monkeypatch, first, (said(report=BAKED),))  # the second one does not think
    assert text == BAKED
    gone = events.index(("text", {"text": "", "replace": True}))  # hz does what the call asks and drops these words
    assert Events(events[:gone]).text() == "I look at your calendar first."
    after = Events(events[gone + 1 :])
    assert after.text() == BAKED
    assert len(after) > 5


def test_the_explanation_grows_and_the_question_under_it(tmp_path, monkeypatch):
    why, asks = "By myself I can't order anything: an order always needs your yes.", "Shall I remind you at 18:00?"
    text, events = on_a_key(tmp_path, monkeypatch, (said(report=why, question=asks),))
    assert text == events.text() == f"{why}\n\n{asks}"
    assert not any(data.get("replace") for _kind, data in events)  # nothing on the screen moves


def test_an_answer_hz_refuses_leaves_the_screen_before_the_next_one(tmp_path, monkeypatch):
    refused = said(report="Nothing to do", nothing_to_do="maybe")
    text, events = on_a_key(tmp_path, monkeypatch, (refused,), (said(report=BAKED),))
    assert text == BAKED
    assert ("text", {"text": "", "replace": True}) in events
    assert events.text() == BAKED


def test_a_model_that_cannot_stream_answers_whole_with_nothing_relayed(tmp_path):
    events = Events()
    replied, _kinds, messages, usage = turn(tmp_path, Plugin(), events)
    assert replied.message.text == REPLY
    assert events == [("turn", {"turn": messages[-1].turn_id})]  # which answer will come, and none of its words
    assert len(usage) == 1


def test_a_failing_relay_never_fails_the_turn(tmp_path, caplog):
    def broken(kind: str, data: Mapping[str, object]) -> None:
        msg = "the browser left"
        raise OSError(msg)

    with caplog.at_level("WARNING"):
        replied, *_ = turn(tmp_path, Plugin(model_factory=streaming), broken)
    assert replied.message.text == STREAMED
    assert any(getattr(r, "event", "") == "heinzel.reply_stream.failed" for r in caplog.records)


@pytest.mark.parametrize("factory", [None, streaming])
def test_attended_turn_streams_diagnostics_without_message_content(tmp_path, factory):
    events = Events()
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = service(crud, current, Plugin(**({"model_factory": factory} if factory else {})), Settings(), [])
        chat._emitter = lambda: events
        answer = asyncio.run(
            chat.dispatch(
                session, "hello", lambda: chat._owner(session, "hello"), 10, 30, user_proposals=True, attended=True
            )
        )
    assert answer.message.text == (STREAMED if factory else REPLY)
    snapshots = [data for kind, data in events if kind == "diagnostics"]
    assert snapshots
    assert snapshots[-1]["requests"] == 1
    assert snapshots[-1]["context"]["messages"] > 0
    assert REPLY not in repr(snapshots)
    assert STREAMED not in repr(snapshots)


class Whole(Model):
    """A model that answers only whole requests, like Claude Code's subscription model."""

    async def request(self, *args, **kwargs):  # pragma: no cover - never called here
        raise NotImplementedError

    @property
    def model_name(self) -> str:
        return "whole"

    @property
    def system(self) -> str:
        return "test"


def test_only_a_model_that_streams_gets_the_relay():
    events = Events()
    assert streams(streaming("fast"))
    assert not streams(FunctionModel(answer))
    assert not streams(Whole())
    assert reply_streams(events, Whole()) == []
    assert reply_streams(None, streaming("fast")) == []
    assert len(reply_streams(events, streaming("fast"))) == 1


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ('{"report": "Answered", "summary": "Good morning, ev', "Good morning, ev"),
        ('{"report": "Answ', None),
        ('{"report": "Good morning, ev', "Good morning, ev"),
        ('{"report": "Answered", "summary": "', None),  # the field people read has begun: its first word comes
        ('{"summary": "Done", "report": "Answered"}', "Done"),
        ('{"report": "That needs a day.", "question": "Which d', "That needs a day.\n\nWhich d"),
        ('{"report": "Good morning", "question": null, "summary": null}', "Good morning"),
        ('{"reason": "Nothing new", "lessons": [], "nothing_to_do": true', None),  # none of these is for people
        ('{"question": "Which day?"}', "Which day?"),
        ('{"summary": "Done", "question": "Next?"}', "Done\n\nNext?"),
        ('{"summary": ""', None),
        ("[1, 2", None),
        ("not json", None),
        ("", None),
    ],
)
def test_the_reply_is_the_field_people_read_as_far_as_it_is_written(arguments, expected):
    assert reply_text(arguments) == expected


def run(relay: ReplyStream, *events) -> None:
    async def feed() -> None:
        for event in events:
            await relay.on_event(None, event=event)  # type: ignore[arg-type]

    asyncio.run(feed())


def test_only_the_output_call_is_relayed_and_a_retried_reply_starts_over():
    events = Events()
    relay = ReplyStream(events)
    run(
        relay,
        PartStartEvent(index=0, part=TextPart("thinking aloud")),
        PartStartEvent(index=1, part=ToolCallPart("use_tool", '{"summary": "not the reply', tool_call_id="tool")),
        PartDeltaEvent(index=1, delta=ToolCallPartDelta(args_delta='"}')),
        PartStartEvent(index=2, part=ToolCallPart("final_result", '{"summary": "First ', tool_call_id="out")),
        FinalResultEvent(tool_name="final_result", tool_call_id="out"),
        PartDeltaEvent(index=2, delta=ToolCallPartDelta(args_delta='try"}')),
        PartDeltaEvent(index=0, delta=ToolCallPartDelta(args_delta="ignored")),  # not a tool call
        # A retried request: a new response whose output call starts over at the same index.
        PartStartEvent(index=2, part=ToolCallPart("final_result", None, tool_call_id="again")),
        PartDeltaEvent(index=2, delta=ToolCallPartDelta(args_delta='{"summary": "Second ', tool_call_id="again")),
        FinalResultEvent(tool_name="final_result", tool_call_id="again"),
        PartDeltaEvent(index=2, delta=ToolCallPartDelta(args_delta={"summary": "Second try"})),
    )
    assert events == [
        ("text", {"text": "First "}),
        ("text", {"text": "try"}),
        ("text", {"text": "Second ", "replace": True}),
        ("text", {"text": "try"}),
    ]
    assert events.text() == "Second try"


def test_a_reply_written_as_json_text_is_relayed_and_words_before_a_tool_call_are_not():
    events = Events()
    relay = ReplyStream(events)
    text = FinalResultEvent(tool_name=None, tool_call_id=None)
    run(
        relay,
        PartStartEvent(index=0, part=TextPart("I look at your ")),
        text,
        PartDeltaEvent(index=0, delta=TextPartDelta("calendar first.")),
        PartStartEvent(index=1, part=ToolCallPart("use_tool", '{"summary": "not the reply"}', tool_call_id="tool")),
        # The next response: thinking, then the outcome.
        PartStartEvent(index=0, part=ThinkingPart("hm")),
        PartStartEvent(index=1, part=TextPart('{"report": "x", "summary": "Two ')),
        text,
        PartDeltaEvent(index=1, delta=TextPartDelta('things"}')),
    )
    assert events == [("text", {"text": "Two "}), ("text", {"text": "things"})]


def test_an_unknown_call_id_relays_nothing_wrong():
    events = Events()
    relay = ReplyStream(events)
    run(
        relay,
        FinalResultEvent(tool_name=None, tool_call_id=None),  # nothing was written yet
        PartStartEvent(index=0, part=ToolCallPart("final_result", {"summary": "Whole"}, tool_call_id="x")),
        FinalResultEvent(tool_name="final_result", tool_call_id="other"),  # falls back to the newest call
    )
    assert events == [("text", {"text": "Whole"})]
