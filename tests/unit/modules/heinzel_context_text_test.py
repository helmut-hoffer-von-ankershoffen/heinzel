"""A person reads word for word what an AI has before it, now and for an answer of long ago (ADR 0242)."""

import json
from types import SimpleNamespace

import pytest
from pydantic_ai.tools import ToolDefinition

from heinzel import HeinzelError, __version__
from heinzel.modules.heinzel import _context_text, _interactive_turn
from heinzel.modules.heinzel._chat_rules import Rules
from heinzel.modules.heinzel._context_had import HAD, WORDS, _Lines, had_by, note_heard, sum_of, tools_text
from heinzel.modules.heinzel._context_kept import ANSWERING
from heinzel.modules.heinzel._context_operations import person_only
from heinzel.modules.heinzel._context_text import ContextReader
from heinzel.modules.heinzel._first_word import first_word_after, hears_first_word
from heinzel.modules.heinzel._person_profile import BEGINS
from heinzel.modules.heinzel._rewind_operations import Rewinds
from heinzel.modules.heinzel._tool_words import ToolWords
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import SUMMARY
from heinzel.modules.heinzel._two_places import NOW, with_line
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


def test_the_profile_of_the_person_is_not_copied_into_the_chat(chat, monkeypatch):
    """They may empty it, and then no chat still holds it."""
    front, wants = _interactive_turn.in_front, f"{BEGINS}Nele likes short answers."
    monkeypatch.setattr(_interactive_turn, "in_front", lambda *notes: front(*notes, wants))
    chat.turn(1)
    assert any("Nele likes" in each for each in chat.sent_lines()), "the AI had it"
    kept = [json.dumps(chat.crud.read_body(chat.session, each)) for each in chat.events(WORDS) + chat.events(HAD)]
    assert not any("Nele likes" in each for each in kept)
    assert None in [item.ref for item in part(chat.reader("turn-1").of_answer(), "itself").items]


def test_where_anybody_was_is_not_copied_into_the_chat(chat, monkeypatch):
    """Both places go out with one question and are kept nowhere, not even as a fingerprint of a town (ADR 0251)."""
    where = f"{NOW}Your person and you are both in Lisbon, Portugal. It is Mon 2026-12-28 09:31."
    monkeypatch.setattr(_interactive_turn, "places_line", lambda *_, **__: where)
    chat.turn(1)
    assert any(where in each for each in chat.sent_lines()), "the AI had it"
    kept = [json.dumps(chat.crud.read_body(chat.session, each)) for each in chat.events(WORDS) + chat.events(HAD)]
    sums = [sum_of(each) for each in chat.sent_lines() if where in each]
    assert not any(word in each for each in kept for word in ("Lisbon", *sums))
    had = had_by(chat.crud, chat.session, chat.events(HAD), interactive_turn_id("turn-1"))
    assert [each.whose for each in had.lines].count("place") == 1
    assert None in [item.ref for item in part(chat.reader("turn-1").of_answer(), "itself").items]


def test_the_line_of_a_turn_that_is_taken_up_leaves_no_trace_either(chat):
    line = _Lines(chat.crud, chat.session, [], None).of(with_line(f"{NOW}You are in Lisbon.", "Go on."))[0]
    assert (line.whose, line.sum) == ("place", sum_of(NOW))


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


KEYS = ("ghp_" + "a1B2" * 6, "sk-" + "Zz09" * 6, "pin: 48215", "Authorization: Basic " + "QUJD" * 4)
"""Made up, each of a kind that is known by the word it begins with."""


def shows(shown, key):
    """Whether any field of the answer holds it; in JSON a line break is a sign and a letter."""
    return key.rsplit(" ", 1)[-1] in shown.model_dump_json()


@pytest.mark.parametrize("key", KEYS)
def test_a_key_behind_a_line_break_is_in_no_field(chat, key):
    words = f"Keep this for later\n{key}\nand tell nobody"
    chat.ask("secret", words)
    chat.turn(2)
    refs = [item.ref for item in part(chat.context(), "talk").items if item.what == "yours"]
    mine = [chat.read(ref, turn) for ref in refs for turn in (None, "turn-2")]
    assert sum("Keep this" in each.raw for each in mine) == 2, "the exact form is there"
    reader = chat.reader()
    data = {"title": "Bins", "task": words, "with": [{"password": "plums"}]}
    of_hz = _context_text.line({"role": "system", "text": f"About you: {json.dumps(data)}"})
    reader._had, reader._rules = None, Rules("", [{"name": "clock", "description": words, "parameters": {}}])
    others = [reader._data("job:0", "job", data), reader._from_hz("front", [of_hz]), reader.text("tool:hz:clock")]
    for shown in [*mine, *others]:
        assert not shows(shown, key), shown.ref
        assert "plums" not in shown.model_dump_json()
        assert shown.hidden == ("Keep this" in shown.model_dump_json()), shown.ref


def test_a_tool_that_takes_a_password_still_says_what_that_is(chat):
    field = {"type": "string", "description": "What opens the door."}
    tool = {
        "name": "clock",
        "description": "The time.",
        "parameters": {"type": "object", "properties": {"password": field | {"default": "plums"}}},
    }
    reader = chat.reader()
    reader._rules = Rules("", [tool])
    shown = reader.text("tool:hz:clock")
    assert json.loads(shown.raw)["parameters"]["properties"]["password"]["description"] == "What opens the door."
    assert [(each.name, each.text) for each in shown.fields] == [("password", "What opens the door.")]


@pytest.mark.parametrize("key", KEYS)
def test_a_choice_that_looks_like_a_key_is_in_no_field(chat, key):
    deep = {"type": "object", "properties": {"with": {"enum": [key, "none"]}, "password": {"default": "plums"}}}
    schema = {"type": "object", "properties": {"by": {"enum": ["hand", f"or\n{key}"]}, "how": deep}}
    reader = chat.reader()
    reader._rules = Rules("", [{"name": "clock", "description": "The time.", "parameters": schema}])
    shown = reader.text("tool:hz:clock")
    assert [each.name for each in shown.fields] == ["by", "how"]
    assert "hand" in shown.fields[0].kind
    assert "none" in shown.fields[1].kind
    assert not shows(shown, key)
    assert "plums" not in shown.model_dump_json()
    assert shown.hidden


def numbered(chat):
    """Every summary is another one."""
    answer, made = chat.respond, []

    def respond(messages, info):
        if "You keep the notes" not in (info.instructions or ""):
            return answer(messages, info)
        made.append(f"NOTES NUMBER {len(made) + 1}")
        return say(info, made[-1])

    chat.respond = respond
    return made


def test_after_going_back_the_summary_is_the_one_the_ai_has(chat):
    made = numbered(chat)
    for number in range(9):
        chat.turn(number)
    assert len(made) > 1
    assert chat.read("summary").text == made[-1]
    Rewinds(chat.crud, chat.session).to("turn-5", look=False)
    now = chat.read("summary")
    assert (now.text, now.kept) == (made[0], "exact")
    count = len(made)
    chat.turn(20)
    assert len(made) == count
    had = chat.read("summary", "turn-20")
    assert (had.text, had.kept) == (made[0], "exact")
    assert had.raw in chat.sent_lines()
    [line] = [each for each in chat.reader("turn-20")._had.lines if each.whose == "summary"]
    assert line.seq == chat.events(SUMMARY)[0].seq
    # What an answer had before anybody went back stays what it had.
    assert chat.read("summary", "turn-8").text == made[-1]


def test_what_the_person_went_back_from_is_not_read_as_what_the_ai_has(chat):
    for number in range(2):
        chat.turn(number)
    gone = part(chat.context(), "talk").items[-1].ref
    around = part(chat.context(), "around").items[-1].ref
    Rewinds(chat.crud, chat.session).to("turn-1", look=False)
    for ref in (gone, around):
        with pytest.raises(HeinzelError, match="not in what"):
            chat.read(ref)


def test_the_talk_is_listed_in_its_order_and_everything_else_by_size(chat, monkeypatch):
    for number, words in enumerate(("Short", "This one is a good deal longer than the others are", "Then")):
        chat.ask(f"turn-{number}", words)
    for kind in ("talk", "around"):
        places = [item.seq for item in part(chat.context(), kind).items]
        assert places == sorted(places), kind
    monkeypatch.setattr("heinzel.modules.heinzel._context.LISTED", 3)
    listed = part(chat.context(), "talk")
    every = part(chat.room.context(chat.session, every=True), "talk").items
    assert sorted(item.tokens for item in listed.items) == sorted(item.tokens for item in every)[-3:]
    assert [item.seq for item in listed.items] == sorted(item.seq for item in listed.items)
    assert listed.more == 3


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
