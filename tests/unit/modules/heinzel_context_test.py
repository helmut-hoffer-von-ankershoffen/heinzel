"""A person sees how full a chat is and what fills it, and sums it up when they want to (ADR 0203)."""

import asyncio
import json
import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.tools import ToolDefinition

from heinzel import HeinzelError, ModelOffer, UsageEntry
from heinzel.modules.heinzel import _chat_room, _context, _turn_history, _turn_summary
from heinzel.modules.heinzel._chat_room import LINES, ChatRoom
from heinzel.modules.heinzel._context import context_of
from heinzel.modules.heinzel._context_kept import CONTEXT, Place
from heinzel.modules.heinzel._context_meter import ContextMeter
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._talk_length import CHOSEN
from heinzel.modules.heinzel._turn_history import SUMMARY
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_talk import in_front, talk_for
from heinzel.modules.heinzel._turn_use import TurnMeter
from heinzel.testing import scaled
from tests.unit.modules.long_turn_test import LIMIT, FakeClaude, desk, look, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import NOTES, read, say, summing, talk  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

OLDER = (4, 6)
"""How many of eight messages are summed up: what hz says beside them takes room too, and that grows with hz."""


@pytest.fixture
def room(talk, monkeypatch):  # noqa: F811
    """The same talk, in which even a short one is worth a summary."""
    monkeypatch.setattr(_context, "_LEAST", 1000)
    talk.room = ChatRoom(talk.chat, talk.crud, talk.current)
    talk.context = lambda: talk.room.context(talk.session)
    talk.sum_up = lambda: asyncio.run(talk.room.sum_up(talk.session))
    return talk


def part(context, kind):
    return next(each for each in context.parts if each.kind == kind)


def test_a_new_chat_has_hz_in_it_and_nobody_has_counted_yet(room):
    now = room.context()
    assert (now.measured, now.counted, now.talk, now.can_sum_up) == (False, None, 0, False)
    assert [each.kind for each in now.parts] == ["tools", "rules", "itself"]
    assert now.used == sum(each.tokens for each in now.parts) > 5000


def test_the_parts_add_up_to_what_the_model_holds(room):
    now = context_of(room.crud, room.session, 48_000, None)  # Claude Code, on a plan
    assert now.limit == 200_000
    assert sum(each.tokens for each in now.parts) == now.limit
    assert part(now, "reserve").tokens == 16_000
    assert (now.next_usd, now.next_usd_cold) == (None, None)


def test_it_says_which_message_takes_how_much_and_none_of_their_words(room):
    room.turn(1)
    room.turn(2)
    now = room.context()
    assert now.measured
    assert now.counted == room.crud.read_body(room.session, room.events(CONTEXT)[-1])["tokens"]
    said = part(now, "talk").items
    assert sorted(each.what for each in said) == ["its", "its", "yours", "yours"]
    messages = {message.id: message for message in room.crud.snapshot(room.session).messages}
    assert {each.id for each in said if each.what == "yours"} == {"turn-1", "turn-2"} <= set(messages)
    assert all(each.seq for each in said)
    assert "message 1" not in now.model_dump_json()
    assert 0 < now.talk < now.talk_room
    assert now.questions_left in range(1, 5)


def test_a_person_sums_it_up_when_they_want_to(room):
    for number in range(4):
        room.turn(number)
    before, asked = room.context(), len(room.asked)
    assert before.can_sum_up
    now = room.sum_up()
    assert len(room.asked) == asked + 1
    assert now.talk < before.talk
    assert now.summed_up in OLDER
    assert next(each for each in part(now, "talk").items if each.what == "summary").can == "see-notes"
    summary = room.room.summary(room.session)
    assert (summary.text, summary.messages, summary.added) == (NOTES, now.summed_up, [])
    asked = [message for message in room.crud.snapshot(room.session).messages if message.role == "user"]
    assert now.summed_up_to == asked[now.summed_up // 2 - 1].seq  # behind it stands the line that opens the summary
    assert summary.since == summary.until == asked[0].at.astimezone().date().isoformat()
    assert len(room.crud.snapshot(room.session).messages) == 8
    room.turn(4)
    assert "summary_of_older_messages" in [each["role"] for each in room.told()]


def test_a_summary_somebody_asked_for_counts_like_an_answer(room):
    used = list[UsageEntry]()
    for number in range(4):
        room.turn(number)
    room.chat._usage = used.append
    room.sum_up()
    assert [(entry.cause, entry.session) for entry in used] == [("chat", room.session)]


def test_nothing_is_summed_up_while_a_message_waits_or_when_there_is_nothing(room):
    with pytest.raises(HeinzelError, match="too short"):
        room.sum_up()
    for number in range(4):
        room.turn(number)
    room.crud.accept(room.session, MessageRequest(request_id="next", text="And now?"))
    assert not room.context().can_sum_up
    with pytest.raises(HeinzelError, match="waits for an answer"):
        room.sum_up()


def test_what_an_answer_does_and_what_it_answers_are_in_it_while_it_is_written(room):
    """And hz's own part stays as large as it was, whatever a tool gives back."""
    room.turn(1)
    before, during = room.context(), []

    def looks(messages, info):
        if len(during) < 2:
            during.append(room.context())
            return look(len(during))
        during.append(room.context())
        return say(info, "Done looking.")

    room.respond = looks
    room.ask("looks", "Look twice")
    assert [each.answering for each in during] == [True, True, True]
    assert {each.id for each in part(during[0], "talk").items} >= {"looks"}
    assert not any(each.kind == "work" for each in during[1].parts)  # its first request was before the first look
    assert part(during[2], "work").tokens > 0
    now = room.context()
    assert not now.answering
    assert not any(each.kind == "work" for each in now.parts)
    assert abs(part(now, "tools").tokens - part(before, "tools").tokens) < 200


def test_a_stop_leaves_the_chat_as_it_was(room):
    for number in range(4):
        room.turn(number)
    answer, writing, stopped = room.respond, threading.Event(), threading.Event()

    def slow(messages, info):
        if summing(info):
            writing.set()
            stopped.wait(scaled(20))
        return answer(messages, info)

    room.respond = slow
    seen = []

    def stop():
        writing.wait(scaled(20))
        with room.current.local("cli"):
            with pytest.raises(HeinzelError, match="already"):
                room.sum_up()
            seen.append(room.room.stop(room.session))
        stopped.set()

    presses = threading.Thread(target=stop)
    presses.start()
    with pytest.raises(HeinzelError, match="Stopped"):
        room.sum_up()
    presses.join()
    assert seen == [True]
    assert not room.room.stop(room.session)
    assert room.room.summary(room.session).text == ""
    room.respond = answer
    assert room.sum_up().summed_up in OLDER


def test_one_that_failed_says_so_and_the_next_press_tries_again(room):
    for number in range(4):
        room.turn(number)
    answer = room.respond

    def broken(messages, info):
        if summing(info):
            raise ModelHTTPError(503, "scripted")
        return answer(messages, info)

    room.respond = broken
    with pytest.raises(HeinzelError, match="The provider is busy"):
        room.sum_up()
    room.respond = answer
    assert room.sum_up().summed_up in OLDER


def test_a_press_that_failed_leaves_the_summary_hz_needs_alone(room):
    """hz waits some messages after a summary of its own that failed; meanwhile the older part was in none."""
    answer = room.respond
    for number in range(4):
        room.turn(number)

    def broken(messages, info):
        if summing(info):
            raise ModelHTTPError(503, "scripted")
        return answer(messages, info)

    room.respond = broken
    with pytest.raises(HeinzelError):
        room.sum_up()
    room.respond = answer
    for number in range(4, 8):
        room.turn(number)
        assert not any("Some earlier conversation is omitted" in each["text"] for each in room.told())


def test_a_press_hears_why_no_summary_came(room, tmp_path):
    claude = FakeClaude(lambda _payload: ("final_result", {"report": "a" * 400}))
    claude.attach(room, tmp_path)
    for number in range(4):
        room.turn(number)
    claude.respond = lambda _payload: ("error", {**LIMIT, "says": "limit"})
    with pytest.raises(HeinzelError, match="No summary: your Claude subscription reached its usage limit"):
        room.sum_up()


def test_a_stop_that_comes_too_late_does_not_deny_the_summary(room, monkeypatch):
    for number in range(4):
        room.turn(number)
    keep = _turn_summary.immutable_body

    def late(*args, **more):
        with room.current.local("cli"):
            room.room.stop(room.session)
        return keep(*args, **more)

    monkeypatch.setattr(_turn_summary, "immutable_body", late)
    assert room.sum_up().summed_up == 4


@pytest.mark.parametrize("letter", ["x", "ж"])
def test_what_a_person_adds_takes_no_message_out_of_the_talk(room, letter):
    """Ten lines of 300 letters are all that hz allows; what was just said is heard, and not each time summed up."""
    # 8,800 bytes, and the 400 that hz's line about how the Heinzel looks takes once in every talk.
    room.chat.pace = lambda: TurnPace(history_bytes=9200 if letter == "x" else 48_000)
    text = letter * 1000

    def respond(_messages, info):
        return say(info, NOTES if summing(info) else text)

    room.respond = respond
    asked = 0
    while not room.events(SUMMARY):
        room.ask(f"m-{asked}", text)
        asked += 1
    for number in range(LINES):
        room.room.add(room.session, letter * 295 + f" {number}")
    for number in range(asked, asked + 3):
        room.ask(f"m-{number}", text)
        assert not any("Some earlier conversation is omitted" in each["text"] for each in room.told())
    assert len(room.events(SUMMARY)) < 4


def test_what_a_person_adds_goes_along_and_outlives_the_next_summary(room):
    with pytest.raises(HeinzelError, match="no summary yet"):
        room.room.add(room.session, "Tom is my brother")
    for number in range(4):
        room.turn(number)
    room.sum_up()
    [line] = room.room.add(room.session, "  Tom is\nmy brother ").added
    assert line.text == "Tom is my brother"
    number = 4
    while len(room.events(SUMMARY)) == 1:
        room.turn(number)
        assert ["Tom is my brother"] in [each.get("the_person_added") for each in room.told()]
        number += 1
    assert room.room.take_out(room.session, line.id).added == []
    assert room.room.take_out(room.session, line.id).added == []
    room.turn(number)
    assert not any("the_person_added" in each for each in room.told())


def test_there_are_so_many_lines_and_no_more(room):
    for number in range(4):
        room.turn(number)
    room.sum_up()
    for number in range(LINES):
        room.room.add(room.session, f"Line {number}")
    with pytest.raises(HeinzelError, match="Take one out"):
        room.room.add(room.session, "One more")


def test_only_the_person_sums_up_what_may_repeat_their_data(room, monkeypatch):
    from tests.unit.modules.untold_answers_test import reads

    for number in range(4):
        room.turn(number)
    reads(room, 1)
    monkeypatch.setattr(_chat_room, "caller_or_none", lambda: None)
    with pytest.raises(HeinzelError, match="only you"):
        room.sum_up()


def test_the_next_question_is_cheap_while_the_cache_holds_the_talk(room):
    for number in range(3):
        room.turn(number)
    kept = room.events(CONTEXT)[-1]
    seen = {"cached": True, "model": "claude-sonnet-5-6", "asked": "claude-sonnet-5-6", "access": None}
    body = room.crud.read_body(room.session, kept) | seen
    offer = ModelOffer(id="claude-sonnet-5-6", context_window=1_000_000)
    source = SimpleNamespace(name="anthropic", billing="api", prices="anthropic")
    read_body = room.crud.read_body

    def cached(session, event):
        return body if event.kind == CONTEXT else read_body(session, event)

    room.crud.read_body = cached
    try:
        now = context_of(room.crud, room.session, 4000, SimpleNamespace(source=source, offer=offer))
    finally:
        del room.crud.read_body
    assert now.cached_until is not None
    assert 0 < now.next_usd < now.next_usd_cold / 3


def test_who_pays_next_is_the_ai_chosen_now_not_the_last_one(room):
    """After an answer on a plan and a change to a key, the key pays, and there is a price."""
    room.turn(1)
    kept = room.events(CONTEXT)[-1]
    seen = {"cached": True, "model": "claude-sonnet-5-6", "asked": "claude-sonnet-5-6", "access": "claude-code"}
    body = room.crud.read_body(room.session, kept) | seen
    read_body = room.crud.read_body
    room.crud.read_body = lambda session, event: body if event.kind == CONTEXT else read_body(session, event)
    offer = ModelOffer(id="claude-sonnet-5-6", context_window=1_000_000)

    def now(billing, **more):
        source = SimpleNamespace(name="another", billing=billing, prices="anthropic")
        choice = SimpleNamespace(source=source, offer=offer) if billing else None
        return context_of(room.crud, room.session, 4000, choice, **more)

    key, plan, claude, unknown = now("api"), now("plan"), now(None), now(None, known=False)
    assert (key.next_billing, plan.next_billing, claude.next_billing) == ("api", "plan", "plan")
    assert key.next_usd > 0
    assert (plan.next_usd, claude.next_usd) == (None, None)
    assert (unknown.next_billing, unknown.next_usd) == (None, None), "which AI answers can't be said right now"


def test_a_cache_that_has_run_out_says_since_when(room, monkeypatch):
    """The page tells why the next question is dearer, and does not guess it."""
    room.turn(1)
    kept = room.events(CONTEXT)[-1]
    seen = {"cached": True, "model": "claude-sonnet-5-6", "asked": "claude-sonnet-5-6", "access": None}
    body = room.crud.read_body(room.session, kept) | seen
    read_body = room.crud.read_body
    room.crud.read_body = lambda session, event: body if event.kind == CONTEXT else read_body(session, event)
    source = SimpleNamespace(name="anthropic", billing="api", prices="anthropic")
    offer = ModelOffer(id="claude-sonnet-5-6", context_window=1_000_000)
    monkeypatch.setattr(_context, "_BY_KEY", timedelta(minutes=-5))
    now = context_of(room.crud, room.session, 4000, SimpleNamespace(source=source, offer=offer))
    assert now.cached_until < kept.ts
    assert now.next_usd == now.next_usd_cold > 0


@pytest.mark.parametrize(
    ("chosen", "limit"), [(("small-model", 32_000), 32_000), (("claude-opus-5-6", 500_000), 500_000), (None, 200_000)]
)
def test_another_model_has_its_own_room_and_nothing_in_its_cache(room, chosen, limit):
    room.turn(1)
    kept = room.events(CONTEXT)[-1]
    seen = {"cached": True, "model": "claude-sonnet-5-6-dated", "asked": "claude-sonnet-5-6", "access": "anthropic"}
    body = room.crud.read_body(room.session, kept) | seen | {"limit": 1_000_000}
    read_body = room.crud.read_body
    room.crud.read_body = lambda session, event: body if event.kind == CONTEXT else read_body(session, event)

    def now(model, window, **more):
        source = SimpleNamespace(name="anthropic", billing="api", prices="anthropic")
        offer = SimpleNamespace(source=source, offer=ModelOffer(id=model, context_window=window)) if model else None
        return context_of(room.crud, room.session, 4000, offer, **more)

    other = now(*chosen or (None, None))
    assert (other.limit, other.cached_until) == (limit, None)
    assert other.next_usd == other.next_usd_cold
    assert now("claude-sonnet-5-6", 1_000_000).cached_until is not None
    assert now(None, None, known=False).limit == 1_000_000  # which one answers can't be said right now


def tool(name, letters=100):
    return ToolDefinition(name=name, description="d" * letters)


def test_each_place_of_tools_says_how_much_it_takes(room):
    """hz's own, a plugin's, a server's that is loaded, and one that is only told of."""
    emitted = []
    meter = TurnMeter(room.session, "turn", "chat")
    servers = [
        {"name": "tickets", "internal": False, "offered": True, "cached_tool_count": 1},
        {"name": "films", "internal": False, "offered": False, "cached_tool_count": 31, "cached_tool_letters": 52_000},
    ]
    sources = {"mcp__hz__chat": ("hz", "chat"), "mcp__tickets__find": ("tickets", "find")}
    full = ContextMeter(
        room.crud,
        meter,
        lambda kind, data: emitted.append((kind, data)),
        SimpleNamespace(tool_sources=sources, servers=servers),
    )
    model = SimpleNamespace(system="test", context_window=1000)
    entry = {"role": "user", "text": "hi"}
    from datetime import UTC, datetime

    from pydantic_ai.messages import ModelRequest, UserPromptPart

    file = {"content of": "f-1", "text": "The key."}
    asked = ModelRequest([UserPromptPart(talk_for(model, [*in_front(), file], [entry], datetime.now(UTC)))])
    tools = [tool("mcp__hz__chat"), tool("mcp__tickets__find", 500), tool("mcp__external__find"), tool("job_list")]
    context = ModelRequestContext(
        model=model,
        messages=[asked],
        model_settings=None,
        model_request_parameters=ModelRequestParameters(function_tools=tools),
    )

    async def handler(_context):
        meter.record(
            UsageEntry(
                at=datetime.now(UTC), cause="chat", access="acme", billing="api", input_tokens=700, cache_read_tokens=50
            )
        )
        return SimpleNamespace(parts=[])

    asyncio.run(full.wrap_model_request(None, request_context=context, handler=handler))
    assert emitted == [("context", {"turn": "turn", "used": 750, "limit": 1000})]
    places = {place.name: place for place in full.last.places}
    assert {name: place.tools for name, place in places.items()} == {"hz": 3, "tickets": 1, "films": 31}
    assert places["films"].length == 0 < places["hz"].length < places["tickets"].length
    assert isinstance(places["hz"], Place)
    assert (places["films"].waits, places["tickets"].waits) == (52_000, None)  # only of what isn't there
    assert full.last.files == {"f-1": len(json.dumps(file))}


def test_what_is_only_fetched_when_needed_stands_apart_with_its_size(room, monkeypatch):
    """It takes no room, and a size nobody knows is not guessed."""
    room.turn(1)
    seen = _context.last_kept(room.crud, room.session, room.crud.repository.control_read(room.session).events)
    places = [
        *seen.places,
        Place(name="tickets", tools=3, length=9_000),
        Place(name="films", tools=31, length=0, waits=52_000),
        Place(name="maps", tools=4, length=0),
    ]
    held = {"places": places, "rate": 0.25, "limit": 200_000}
    monkeypatch.setattr(_context, "last_kept", lambda *_: seen.model_copy(update=held))
    now = room.context()
    assert [(each.name, each.waits, each.tools, each.tokens) for each in now.waiting] == [
        ("films", 13_000, 31, 0),
        ("maps", None, 4, 0),
    ]
    assert [each.name for each in part(now, "connectors").items] == ["tickets"]
    assert [each.what for each in part(now, "tools").items] == ["hz-tools"]
    assert now.on_demand == 35
    assert sum(each.tokens for each in now.parts) == now.limit


def test_what_hz_said_beside_a_message_is_a_part_of_its_own(room, monkeypatch):
    """It stands between the messages, so it takes their room."""
    room.turn(1)
    monkeypatch.setattr(_turn_history, "kept_beside", lambda *_: {})
    before = room.context()
    monkeypatch.setattr(_turn_history, "kept_beside", lambda *_: {"beside": ["What you sense: " + "x" * 800]})
    now = room.context()
    around = part(now, "around")
    assert [each.what for each in around.items] == ["around"]
    assert around.tokens > 0
    assert now.talk == part(now, "talk").tokens + around.tokens
    assert part(now, "talk").tokens == part(before, "talk").tokens


def test_a_person_chooses_when_the_talk_is_summed_up(room):
    """The page and the turn go by the same length, and by itself is hz's own setting."""
    on_a_plan = context_of(room.crud, room.session, 48_000, None)
    assert [each.kb for each in on_a_plan.lengths] == [24, 48, 96, 160, 240]
    room.turn(1)
    usual = room.context()
    assert usual.sums_up_at is None
    assert [each.kb for each in usual.lengths] == [24, 48]  # nobody knows how much this model holds
    own, longer = room.chat.pace(), room.room.sum_up_at(room.session, 24)
    assert (longer.sums_up_at, room.chat.pace_of(room.session).history_bytes) == (24, 24_000)
    assert longer.talk_room > usual.talk_room  # the room of these tests is smaller than any choice
    assert room.chat.pace() == own
    room.room.sum_up_at(room.session, 24)
    assert len(room.events(CHOSEN)) == 1
    again = room.room.sum_up_at(room.session, None)
    assert (again.sums_up_at, again.talk_room) == (None, usual.talk_room)
    with pytest.raises(HeinzelError, match="Choose one of 24, 48"):
        room.room.sum_up_at(room.session, 5)


def test_a_small_model_offers_only_the_lengths_it_holds(room):
    choice = SimpleNamespace(
        source=SimpleNamespace(billing="plan", prices=None), offer=SimpleNamespace(id="small", context_window=60_000)
    )
    assert [each.kb for each in context_of(room.crud, room.session, 48_000, choice).lengths] == [24, 48]
