"""A chat of thousands of messages is read once for a look at its talk, not once for each of its messages."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import SessionEvent
from heinzel.modules.heinzel import _turn_history
from heinzel.modules.heinzel._record_index import RecordIndex
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import messages_before
from heinzel.services.session import _session_store, _spine_memory
from tests.unit.kernel.session_store_test import append, settled, store
from tests.unit.modules.long_turn_test import desk, say, size

__all__ = ["desk", "settled", "size"]

pytestmark = pytest.mark.unit

AT = datetime(2026, 12, 26, 12, tzinfo=UTC)


def _event(seq: int, kind: str, *, key: str | None = None, turn: str | None = None, **data) -> SessionEvent:
    return SessionEvent(seq=seq, ts=AT, prev=None, kind=kind, key=key, turn=turn, data=data)


class Counted(list):
    """A record that knows how many of its steps were looked at."""

    looked = 0

    def __iter__(self):
        for event in super().__iter__():
            self.looked += 1
            yield event


def test_the_talk_of_a_long_chat_is_found_with_a_few_looks_at_its_record(monkeypatch):
    hashed, record = [], Counted()
    monkeypatch.setattr(
        _turn_history, "interactive_turn_id", lambda message: hashed.append(message) or interactive_turn_id(message)
    )
    for number in range(500):
        said = interactive_turn_id(f"m{number}")
        record.append(_event(2 * number + 1, "message.accepted", key=f"message-m{number}", message_id=f"m{number}"))
        record.append(_event(2 * number + 2, "message.replied", key=said, turn=said))
    record.append(_event(1001, "message.accepted", key="message-now", message_id="now"))
    before = messages_before(record, record[-1], "somebody")
    assert [event.seq for event in before] == list(range(1, 1001))
    assert len(hashed) == 500
    assert record.looked <= 3 * len(record)


def test_the_steps_of_a_key_and_of_a_turn_keep_their_order():
    first, second = _event(1, "interactive.started", key="k", turn="t"), _event(3, "message.replied", key="k", turn="t")
    index = RecordIndex(
        [first, _event(2, "chat.renamed"), second, _event(4, "interactive.tool", key="other", turn="u")]
    )
    assert list(index.keyed("k")) == list(index.of_turn("t")) == [first, second]
    assert [list(index.keyed(None)), list(index.keyed("gone")), list(index.of_turn(None))] == [[], [], []]


@pytest.mark.usefixtures("settled")
def test_journals_that_are_longer_than_all_others_together_are_remembered_beside_them(tmp_path, monkeypatch):
    sessions = store(tmp_path)
    for name in ("short", "long", "longer"):
        append(sessions, session=name, data={"text": "x" * (0 if name == "short" else 2000)})
    memory = _spine_memory.SpineMemory(most=1000, alone=4000)
    monkeypatch.setattr(_session_store, "_REMEMBERED", memory)
    scans, scan = [], _spine_memory.SpineMemory.scan
    monkeypatch.setattr(
        _spine_memory.SpineMemory, "scan", lambda self, *asked: scans.append(asked[1]) or scan(self, *asked)
    )
    for name in ("short", "long", "short", "long", "short"):
        assert len(sessions.read(name).events) == 1
    assert sorted(set(scans)) == ["long", "short"]
    again = len(scans)
    for name in ("short", "long"):
        sessions.read(name)
    assert len(scans) == again  # neither is opened again
    sessions.read("longer")
    asked = len(scans)
    for name in ("long", "longer", "short") * 3:
        assert len(sessions.read(name).events) == 1
    assert len(scans) == asked  # two long chats in turn: none is thrown out by the other
    append(sessions, session="longer", data={"text": "y" * 3000})
    for _ in range(2):
        assert [len(event.data["text"]) for event in sessions.read("longer").events] == [2000, 3000]
    assert [name for _, name in memory.held.long] == ["long"]  # that one is too long now: it is read each time


def test_long_journals_nobody_asks_for_give_their_memory_back(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(_spine_memory, "time", SimpleNamespace(monotonic=lambda: now[0]))
    held = _spine_memory._Held(10, 100)
    for name, long in (("Ada", 50), ("Nele", 60), ("today", 5)):
        held.keep(name, long, f"the talk of {name}", 0)
    now[0] += _spine_memory.ALONE_FOR
    assert (held.get("today"), held.get("Ada")) == ("the talk of today", "the talk of Ada")
    assert list(held.long) == ["Nele", "Ada"]
    now[0] += 1
    assert held.get("today") == "the talk of today"
    assert list(held.long) == ["Ada"]  # in use a moment ago
    now[0] += _spine_memory.ALONE_FOR
    assert (held.get("today"), held.get("Ada"), len(held.long)) == ("the talk of today", None, 0)


def test_long_journals_are_remembered_up_to_a_bound_together_and_the_one_used_last_stays():
    held = _spine_memory._Held(10, 100)
    for number in range(10):
        held.keep(f"chat-{number}", 40, number, 0)
    assert list(held.long) == [f"chat-{number}" for number in range(5, 10)]
    assert held.get("chat-5") == 5
    held.keep("large", 100, "large", 0)
    assert list(held.long) == ["chat-9", "chat-5", "large"]
    assert held.get("chat-6") is None
    held.keep("too large", 101, "nothing", 0)
    assert held.get("too large") is None
    assert len(held.long) == 3
    held.keep("large", 5, "short again", 0)
    assert (list(held.long), held.get("large"), held.size) == (["chat-9", "chat-5"], "short again", 5)


def test_a_chat_that_is_too_long_to_be_remembered_is_answered_as_any_other(desk, monkeypatch):
    desk.respond = lambda _messages, info: say(info, f"Answer {len(desk.asked)}.")
    for each in range(3):
        desk.ask(f"with-{each}", f"Question {each}")
    memory = _spine_memory.SpineMemory(most=0, alone=0)
    monkeypatch.setattr(_session_store, "_REMEMBERED", memory)
    said = desk.ask("without", "Question 3")
    talk = str(desk.sent[-1])
    assert said.text == "Answer 4."
    assert all(f"Question {each}" in talk for each in range(4))
    assert all(f"Answer {each}." in talk for each in range(1, 4))
    assert "omitted" not in talk
    assert not memory.held.long
    assert not memory.held.things


def _two_sessions(tmp_path, monkeypatch):
    """Two sessions with a journal and a body each, both remembered; and how one of them is read."""
    sessions = store(tmp_path)
    journals, words = _spine_memory.SpineMemory(), _spine_memory.BodyMemory()
    monkeypatch.setattr(_session_store, "_REMEMBERED", journals)
    monkeypatch.setattr(_session_store, "_WORDS", words)
    hashes = {}
    for name in ("Ada", "Nele"):
        append(sessions, session=name)
        with sessions.writer(name) as writer:
            hashes[name] = writer.append_body("body", f"what {name} said")

    def read(name):
        return len(sessions.read(name).events), sessions.body(name, "body", expected_hash=hashes[name])

    def held():
        return {name for _, name in journals.held.things}, {name for _, name, _, _ in words.held.things}

    return sessions, (journals, words), read, held


@pytest.mark.usefixtures("settled")
def test_a_session_that_is_deleted_for_good_leaves_the_memory_and_no_other_does(tmp_path, monkeypatch):
    sessions, memories, read, held = _two_sessions(tmp_path, monkeypatch)
    for memory in memories:
        memory.forget(sessions.root, "Ada")  # nothing is held yet
    first = {name: read(name) for name in ("Ada", "Nele")}
    assert held() == ({"Ada", "Nele"}, {"Ada", "Nele"})
    for memory in memories:
        memory.forget(sessions.root / "elsewhere", "Ada")
        memory.forget(sessions.root, "Ad")
    assert held() == ({"Ada", "Nele"}, {"Ada", "Nele"})
    for memory in memories:
        memory.forget(sessions.root, "Ada")
    assert held() == ({"Nele"}, {"Nele"})
    assert memories[0].held.size == sum(size for size, _ in memories[0].held.things.values())
    assert {name: read(name) for name in ("Ada", "Nele")} == first  # its files are still there, so it can be read
    assert held() == ({"Ada", "Nele"}, {"Ada", "Nele"})


@pytest.mark.usefixtures("settled")
@pytest.mark.parametrize("late", ["follow", "_seal", "_body_lines"])
def test_a_read_that_began_before_a_deletion_brings_nothing_back(tmp_path, monkeypatch, late):
    """Its words are forgotten while a journal is read, while the index confirms it, and while a body is read."""
    sessions, memories, read, held = _two_sessions(tmp_path, monkeypatch)
    module = _session_store if late == "_body_lines" else _spine_memory
    real, done = getattr(module, late), []

    def slow(*asked):
        found = real(*asked)
        found = list(found) if late == "follow" else found
        # The first look at the seal of a journal that is held is the one that confirms it.
        if not done and (late != "_seal" or memories[0].held.things):
            done.append(late)
            for memory in memories:
                memory.forget(sessions.root, "Ada")
        return found

    monkeypatch.setattr(module, late, slow)
    if late == "_body_lines":
        assert read("Ada")[1] == ["what Ada said"]
        assert "Ada" not in held()[1]
    else:
        assert len(sessions.read("Ada").events) == 1
        assert held()[0] == set()
    assert done == [late]
    read("Ada")
    assert held() == ({"Ada"}, {"Ada"})  # only what began before is not kept


def test_a_line_written_while_its_session_is_deleted_brings_nothing_back(tmp_path, monkeypatch):
    sessions, memories, read, held = _two_sessions(tmp_path, monkeypatch)
    read("Ada")
    assert "Ada" in held()[0]
    real = SessionEvent.model_validate_json

    def slow(line):
        memories[0].forget(sessions.root, "Ada")
        return real(line)

    known = memories[0].held.things[str(sessions.root), "Ada"][1]
    monkeypatch.setattr(_spine_memory, "SessionEvent", SimpleNamespace(model_validate_json=slow))
    append(sessions, session="Ada")
    assert known.confirmed is not None
    assert held()[0] == set()
