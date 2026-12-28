"""A person reads word for word what an AI has before it, now and for an answer of long ago (ADR 0242)."""

import json
from types import SimpleNamespace

import pytest
from pydantic_ai.tools import ToolDefinition

from heinzel import HeinzelError, __version__
from heinzel.modules.heinzel import _context_text
from heinzel.modules.heinzel._chat_rules import Rules
from heinzel.modules.heinzel._context_had import HAD, WORDS, had_by, note_heard, tools_text
from heinzel.modules.heinzel._context_kept import ANSWERING
from heinzel.modules.heinzel._context_operations import person_only
from heinzel.modules.heinzel._context_text import ContextReader
from heinzel.modules.heinzel._first_word import first_word_after, hears_first_word
from heinzel.modules.heinzel._tool_words import ToolWords
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.heinzel_context_test import part, room  # noqa: F401 - fixtures
from tests.unit.modules.long_turn_test import desk, look, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import NOTES, say, talk  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def chat(room, monkeypatch):  # noqa: F811
    """The talk, with a reader of what its AI has, or had for the answer to one message."""
    monkeypatch.setattr(
        _context_text,
        "rules_now",
        lambda *_: Rules("Rules as of today.", [{"name": "clock", "description": "The time.", "parameters": {}}]),
    )
    kernel = SimpleNamespace(provides=lambda _: False, lets=lambda _: [])
    room.reader = lambda turn=None: ContextReader(
        kernel, room.crud, room.current, room.room, room.session, interactive_turn_id(turn) if turn else None
    )
    room.read = lambda ref, turn=None: room.reader(turn).text(ref)
    room.sent_lines = lambda: _lines(room.sent[-1])
    return room


def _lines(messages):
    content = messages[0].parts[0].content
    texts = [content] if isinstance(content, str) else [each for each in content if isinstance(each, str)]
    return [line for text in texts for line in text.split("\n")]


def test_every_line_the_ai_had_is_found_again_letter_for_letter(chat):
    chat.turn(1)
    chat.turn(2)
    had = chat.reader("turn-2").of_answer()
    assert had.recorded
    assert had.tokens
    refs = [item.ref for each in had.parts for item in each.items if item.ref and item.ref.split(":")[0] != "place"]
    shown = [chat.read(ref, "turn-2") for ref in refs if ref != "rules"]
    assert {each.kept for each in shown} == {"exact"}
    raw = [line for each in shown for line in each.raw.split("\n")]
    assert sorted(raw) == sorted(chat.sent_lines())


def test_an_old_answer_keeps_what_it_had_while_the_talk_goes_on(chat):
    chat.turn(1)
    first = chat.reader("turn-1").of_answer()
    chat.turn(2)
    assert chat.reader("turn-1").of_answer() == first
    assert [each.what for each in part(first, "talk").items] == ["yours"]
    assert [each.what for each in part(chat.reader("turn-2").of_answer(), "talk").items] == ["yours", "its", "yours"]


def test_the_journal_holds_no_second_copy_of_the_talk_and_one_of_the_rules(chat):
    chat.turn(1)
    chat.turn(2)
    kept = [json.dumps(chat.crud.read_body(chat.session, each)) for each in chat.events(HAD)]
    assert len(kept) == 2
    assert not any("message 1" in each for each in kept)
    words = [chat.crud.read_body(chat.session, each) for each in chat.events(WORDS)]
    assert not any("message 1" in each for each in words)
    assert len(words) == len(set(words))
    had = [had_by(chat.crud, chat.session, chat.events(HAD), interactive_turn_id(f"turn-{n}")) for n in (1, 2)]
    assert had[0].rules.sum == had[1].rules.sum


def test_the_rules_are_those_the_answer_had(chat):
    assert (chat.read("rules").text, chat.read("rules").kept) == ("Rules as of today.", "today")
    chat.turn(1)
    for turn in (None, "turn-1"):
        rules = chat.read("rules", turn)
        assert rules.kept == "exact"
        assert "Respond to the latest person message." in rules.text


def test_an_answer_from_before_hz_kept_it_says_so_and_nothing_is_made_up(chat):
    chat.turn(1)
    events = chat.events(HAD)
    reader = chat.reader("turn-1")
    reader._events = [each for each in reader._events if each not in events]
    assert reader.of_answer().model_dump(include={"recorded", "parts", "tokens"}) == {
        "recorded": False,
        "parts": [],
        "tokens": None,
    }
    with pytest.raises(HeinzelError, match="has not kept"):
        reader.text("rules")


def test_a_summary_reads_as_it_was_for_that_answer(chat):
    for number in range(7):
        chat.turn(number)
    old = chat.read("summary", "turn-6")
    assert (old.text, old.kept) == (NOTES, "exact")
    chat.room.add(chat.session, "And the key hangs left.")
    assert chat.read("summary", "turn-6") == old
    assert "hangs left" in chat.read("summary").raw


def test_what_changed_since_is_never_shown_as_what_the_ai_got(chat, monkeypatch):
    chat.turn(1)
    ref = part(chat.reader("turn-1").of_answer(), "talk").items[0].ref
    told = _context_text.entry_of
    monkeypatch.setattr(_context_text, "entry_of", lambda *args: told(*args) | {"more": "than it had"})
    shown = chat.read(ref, "turn-1")
    assert (shown.kept, shown.raw) == ("words", "")
    assert shown.text.startswith("message 1")


def test_a_message_that_is_no_longer_kept_says_so(chat, monkeypatch):
    chat.turn(1)
    monkeypatch.setattr(_context_text, "entry_of", lambda *_: None)
    shown = chat.read(part(chat.context(), "talk").items[0].ref)
    assert (shown.kept, shown.text) == ("expired", "")


def test_keys_are_taken_out_of_what_a_person_reads(chat):
    chat.ask("secret", "My password: hunter2-very-long, keep it")
    refs = [item.ref for item in part(chat.context(), "talk").items if item.what == "yours"]
    shown = chat.read(refs[0])
    assert shown.hidden
    assert "hunter2" not in shown.model_dump_json()


def test_each_tool_reads_with_its_arguments_and_in_the_form_the_ai_got(chat, monkeypatch):
    chat.turn(1)
    schema = {"type": "object", "required": ["day"], "properties": {"day": {"type": "string", "description": "When."}}}
    offered = ToolDefinition(name="mcp__films__find", description="Finds a film.\nMore.", parameters_json_schema=schema)
    text = tools_text([offered])
    reader = chat.reader("turn-1")
    place = SimpleNamespace(name="films", sum="films", tools=1, length=len(text))
    monkeypatch.setattr(_context_text, "words_of", lambda *_: text)
    for as_lines in (False, True):
        reader._had = reader._had.model_copy(update={"places": [place], "as_lines": as_lines})
        entry = reader.text("place:films").entries[0]
        assert (entry.name, entry.text) == ("find", "Finds a film.")
        shown = reader.text(entry.ref)
        assert [(each.name, each.kind, each.needed, each.text) for each in shown.fields] == [
            ("day", "string", True, "When.")
        ]
        assert (shown.kept, shown.place, shown.text) == ("exact", "films", "Finds a film.\nMore.")
        whole = ToolWords.of(offered).whole
        assert shown.raw == whole if as_lines else json.loads(shown.raw)["parameters"] == schema


def test_a_connector_that_was_never_fetched_shows_its_tools_as_they_are_today(chat):
    found = SimpleNamespace(title="mcp__films__find", description="Finds.", schema={})
    chat.turn(1)
    reader = chat.reader()
    servers = SimpleNamespace(tools_for=lambda name: [found] if name == "films" else [])
    reader.kernel = SimpleNamespace(provides=lambda _: True, resolve=lambda _: servers)
    shown = reader.text("place:films")
    assert (shown.kept, shown.on_demand, [each.name for each in shown.entries]) == ("today", True, ["find"])
    gone = reader.text("place:maps")
    assert (gone.kept, gone.entries) == ("no", [])


def test_what_its_tools_gave_back_is_read_call_by_call(chat):
    def looks(messages, info):
        return look(1) if len(messages) == 1 else say(info, "Done looking.")

    chat.respond = looks
    chat.ask("looks", "Look once")
    chat.turn(2)
    work = next(each for each in chat.reader("looks").of_answer().parts if each.kind == "work")
    assert work.tokens > 0
    listed = chat.read("work", "looks")
    assert len(listed.entries) == 1
    assert chat.read(listed.entries[0].ref, "looks").what == "tool-answers"
    with pytest.raises(HeinzelError, match="not in what"):
        chat.read(listed.entries[0].ref, "turn-2")


@pytest.mark.parametrize("ref", ["", "nothing", "message:999999", "message:x", "job:7", "tool:hz:none", "note:n-1"])
def test_what_its_ai_does_not_have_can_not_be_read(chat, ref):
    chat.turn(1)
    with pytest.raises(HeinzelError):
        chat.read(ref)


def test_everything_the_view_lists_opens(chat):
    for number in range(6):
        chat.turn(number)
    now = chat.room.context(chat.session, every=True)
    items = [item for each in now.parts for item in each.items]
    assert all(item.ref for item in items)
    assert {chat.read(item.ref).ref for item in items} == {item.ref for item in items}


def test_every_lists_what_the_short_view_leaves_out(chat, monkeypatch):
    monkeypatch.setattr("heinzel.modules.heinzel._context.LISTED", 1)
    chat.turn(1)
    assert (len(part(chat.context(), "talk").items), part(chat.context(), "talk").more) == (1, 1)
    whole = part(chat.room.context(chat.session, every=True), "talk")
    assert (len(whole.items), whole.more) == (2, 0)


def test_the_list_and_the_text_say_the_same_size(chat):
    chat.turn(1)
    for listed, turn in ((chat.context(), None), (chat.reader("turn-1").of_answer(), "turn-1")):
        for ref in ("rules", "place:answer", "place:hz"):
            tokens = next(item.tokens for each in listed.parts for item in each.items if item.ref == ref)
            assert chat.read(ref, turn).tokens == pytest.approx(tokens, abs=1), (ref, turn)


def test_a_small_part_is_listed_too(chat):
    chat.turn(1)
    reader = chat.reader("turn-1")
    reader._had = reader._had.model_copy(update={"rate": 0.0001})
    assert {each.kind for each in reader.of_answer().parts} >= {"rules", "talk"}
    assert all(item.tokens for each in reader.of_answer().parts for item in each.items)


def test_only_the_person_reads_it():
    asks = SimpleNamespace(principal="somebody else", authentication="local")
    with pytest.raises(HeinzelError, match="Only you"):
        person_only(SimpleNamespace(context=lambda: asks, owner=lambda: "me"))


def test_the_first_word_counts_from_the_start_of_the_turn_and_only_once(chat):
    shown = []
    turn = interactive_turn_id("turn-1")
    told = hears_first_word(turn, lambda kind, data: shown.append((kind, dict(data))))
    chat.turn(1)
    told("step", {"title": "Looks"})
    assert first_word_after(chat.events("interactive.started"), turn) is None
    told("text", {"text": ""})
    told("text", {"text": "Plums"})
    told("text", {"text": "Plums and"})
    assert len(shown) == 4
    assert first_word_after(chat.events("interactive.started"), turn) >= 0
    assert first_word_after(chat.events("interactive.started"), turn) is None
    assert hears_first_word(turn, None) is None


def test_a_meter_from_before_an_update_takes_nothing_and_breaks_nothing(chat):
    """An hz that updated itself still holds the class it started with (ADR 0180)."""

    class Before:
        __slots__ = ("__weakref__", "last")

    meter = Before()
    ANSWERING["old"] = meter
    note_heard("old", None, None)
    assert not hasattr(meter, "heard")


def test_an_answer_says_which_hz_wrote_it_and_no_time_nobody_saw(chat):
    answer = chat.turn(1)
    assert answer.hz_version == __version__
    assert answer.first_word_seconds is None
