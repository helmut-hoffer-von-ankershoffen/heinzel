"""The older part of a long talk is summed up before anybody needs it, so that no question waits for it (ADR 0203)."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pydantic_ai.exceptions import ModelHTTPError

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller
from heinzel.modules.heinzel import _chat_room, _session_crud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_history import SUMMARY, Older, Summary, older_part
from heinzel.modules.heinzel._turn_pace import TurnPace
from tests.unit.modules.heinzel_context_test import room  # noqa: F401 - a fixture
from tests.unit.modules.long_turn_test import desk, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_summary_test import NOTES, ROOM, say, summing, talk  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def long(room):  # noqa: F811
    """Four questions and answers of 400 characters each: more than three quarters of the room, and all of it fits."""
    room.prepare = lambda: asyncio.run(room.room.prepare(room.session))
    for number in range(3):
        room.turn(number)
        assert not room.prepare()  # too short yet
    room.turn(3)
    return room


def words(entries):
    return [entry["text"].split(" ")[1] for entry in entries if entry["role"] == "user"]


def test_no_question_waits_for_a_summary_that_was_prepared(long):
    assert long.prepare()
    assert len(long.summaries) == 1
    assert not long.prepare()  # one is enough
    assert not long.room.summary(long.session).text  # not used yet, so nothing has changed for anybody
    long.turn(4)
    while long.told()[0]["role"] != "summary_of_older_messages":
        assert words(long.told()[:-1])[0] == "0"  # until the room is full the talk goes along as it is
        long.turn(len(long.asked))
    assert len(long.summaries) == 1
    notes, *rest = long.told()
    assert (notes["text"], notes["messages"]) == (NOTES, 6)
    assert words(rest)[0] == "3"  # nothing falls between the two
    assert long.room.summary(long.session).messages == 6


def test_about_half_of_the_room_is_word_for_word_when_it_is_used(long):
    long.prepare()
    long.turn(4)
    while long.told()[0]["role"] != "summary_of_older_messages":
        long.turn(len(long.asked))
    kept = sum(len(str(entry)) for entry in long.told()[1:-1])
    assert ROOM * 0.4 < kept < ROOM * 0.8


def test_a_talk_that_no_longer_fits_is_summed_up_before_the_next_question_too(long):
    long.ask("large", "message large ".ljust(1500, "m"))
    asked = len(long.summaries)
    long.turn(5)
    waited = len(long.summaries) - asked
    assert waited == 1  # nobody prepared one: that question had to
    long.ask("larger", "message larger ".ljust(1500, "m"))
    assert long.prepare()
    before = len(long.summaries)
    long.turn(7)
    assert len(long.summaries) == before


def test_one_that_failed_is_tried_again_only_some_messages_later_and_stops_nothing(long):
    answer = long.respond

    def broken(messages, info):
        if summing(info):
            raise ModelHTTPError(503, "scripted")
        return answer(messages, info)

    long.respond = broken
    asked = len(long.asked)
    assert not long.prepare()
    assert not long.prepare()
    assert len(long.asked) == asked + 1
    assert not long.events(SUMMARY)  # the question that needs one asks for it itself
    long.respond = answer
    for number in range(4, 7):
        long.turn(number)
    assert long.summaries


def test_the_length_somebody_chose_says_when_it_is_time(room):  # noqa: F811
    """hz's own setting is far from full; three quarters of the 24 kB its person chose are."""
    room.chat.pace = lambda: TurnPace(history_bytes=240_000)
    for number in range(5):
        room.ask(f"turn-{number}", f"message {number} ".ljust(4000, "m"))
    assert not asyncio.run(room.room.prepare(room.session))
    room.room.sum_up_at(room.session, 24)
    assert asyncio.run(room.room.prepare(room.session))
    assert len(room.summaries) == 1


def test_a_message_nobody_will_ever_answer_holds_up_no_summary(room, monkeypatch):  # noqa: F811
    """An older hz accepted a long one and refused it: the chat goes on, so its older part is summed up as well."""
    with monkeypatch.context() as older:
        older.setattr(_session_crud, "marked", dict)
        room.crud.accept(room.session, MessageRequest(request_id="refused", text="word " * 6000))
    for number in range(4):
        room.turn(number)
    assert room.context().can_sum_up
    assert asyncio.run(room.room.prepare(room.session))
    for number in range(4, 9):
        room.turn(number)
    assert room.told()[0]["role"] == "summary_of_older_messages"
    assert len(room.summaries) <= 3  # not one with every question


def test_a_heinzel_deleted_while_its_summary_is_written_gets_none_and_nobody_hears_of_it(long, monkeypatch):
    """From then on its journal takes no more writers: that ends the work, and it isn't begun again."""
    answer, before = long.respond, long.crud.repository.control_read(long.session).events

    def gone(*_args, **_kinds):
        msg = "This Heinzel is deleted"
        raise HeinzelError(msg)

    def deleted_meanwhile(messages, info):
        if summing(info):
            monkeypatch.setattr(type(long.crud.repository), "control_writer", gone)
        return answer(messages, info)

    long.respond = deleted_meanwhile
    long.room._in_time(long.session)
    long.room._in_time(long.session)
    assert len(long.summaries) == 1
    assert long.crud.repository.control_read(long.session).events == before
    assert long.session not in _chat_room._RUNNING


def test_an_hz_that_ended_while_it_wrote_one_keeps_no_half_and_the_next_one_goes_on(long, monkeypatch):
    answer = long.respond

    def ended(messages, info):
        if summing(info):
            raise SystemExit
        return answer(messages, info)

    long.respond = ended
    before = long.crud.repository.control_read(long.session).events
    with pytest.raises(SystemExit):
        long.prepare()
    assert long.crud.repository.control_read(long.session).events == before  # nothing that a start would have to judge
    long.respond = answer
    monkeypatch.setattr(_chat_room, "_RUNNING", {})  # as in a process that has just begun
    monkeypatch.setattr(_chat_room, "_TRIED", {})
    long.turn(4)  # what the person writes then is answered
    assert long.prepare()
    assert len(long.events(SUMMARY)) == 1


def test_a_press_goes_before_the_one_nobody_waits_for(long):
    ahead = _chat_room._Ahead(kept=ROOM)
    with _chat_room._once(long.session, ahead):
        assert not long.prepare()
        assert long.sum_up().summed_up == 4
        assert ahead.ending == "stopped"
    assert long.session not in _chat_room._RUNNING


@pytest.mark.parametrize(
    ("caller", "begins"),
    [
        (Caller("person", "web-session", attended=True), True),
        (Caller("person", "api-bearer", attended=True), True),
        (Caller("person", "cli", attended=True), False),
        (Caller("daemon", "tick"), False),
        (Caller("heinzel", "one", session="one", attended=True), False),
    ],
)
def test_only_an_answer_of_a_process_that_stays_has_one_prepared(room, monkeypatch, caller, begins):  # noqa: F811
    begun = []
    monkeypatch.setattr(
        _chat_room.threading, "Thread", lambda **_kinds: begun.append(1) or type("T", (), {"start": int})
    )
    monkeypatch.setattr(_chat_room, "caller_or_none", lambda: caller)
    room.room.ahead(room.session)
    assert bool(begun) == begins


def test_a_summary_names_the_days_and_the_files_of_what_it_covers(long):
    events = long.crud.repository.control_read(long.session).events
    first = datetime(2026, 12, 21, 12, tzinfo=UTC)
    given = {0: ["file-a"], 2: ["file-b", "file-a"]}
    talk_ = [e for e in events if e.kind in {"message.accepted", "message.replied"}]
    talk_ = [
        e.model_copy(
            update={
                "ts": first.replace(day=21 + number // 2),
                "data": {
                    **e.data,
                    **({"things": given[number // 2]} if number % 2 == 0 and number // 2 in given else {}),
                },
            }
        )
        for number, e in enumerate(talk_)
    ]
    older = older_part(long.crud, long.session, events, talk_, ROOM // 2, None)
    assert (older.since, older.until, older.files) == ("2026-12-21", "2026-12-23", ("file-b", "file-a"))
    entry = Summary.within(ROOM, NOTES, older).entry()
    assert entry["days"] == "2026-12-21 to 2026-12-23"
    assert entry["files_they_gave"] == ["file-b", "file-a"]
    # The next one begins where this one began, and keeps its files.
    before = replace(Summary.within(ROOM, NOTES, older), through=talk_[1].seq, files=("file-c",), since="2026-12-01")
    later = older_part(long.crud, long.session, events, talk_, ROOM // 2, before)
    assert (later.since, later.files) == ("2026-12-01", ("file-c", "file-b", "file-a"))


def test_a_summary_of_an_older_hz_has_no_days():
    entry = Summary.within(ROOM, NOTES, Older([], 3, 2, incomplete=False)).entry()
    assert not {"days", "files_they_gave"} & set(entry)
