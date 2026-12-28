"""A person takes a talk back to before one of their messages; nothing is erased, and it can be undone (ADR 0242)."""

import json
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from heinzel import ActionGate, CurrentUser, HeinzelError, ProposedCall
from heinzel.kernel import McpChatSessions
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _rewind
from heinzel.modules.heinzel._chat_find import ChatQuestion, find
from heinzel.modules.heinzel._chat_times import times_of
from heinzel.modules.heinzel._data_journal import ASKED, note, press, questions
from heinzel.modules.heinzel._history_fts import indexed_search
from heinzel.modules.heinzel._history_search import HistorySearchRequest, search_history
from heinzel.modules.heinzel._inside import ChatSums
from heinzel.modules.heinzel._rewind import REWOUND, still_told
from heinzel.modules.heinzel._rewind_operations import Rewinds, cards_left_out
from heinzel.modules.heinzel._search_journal import note_asked, waiting
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._transcript import Transcript
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import SUMMARY, kept_summary
from heinzel.modules.system.runner.chat import ChatService, _left_out
from heinzel.spec._run_changes import Card
from tests.unit.modules.heinzel_context_test import part, room  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_operations_test import switched_on  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_turn_test import COSTS, Chat, prompt
from tests.unit.modules.long_turn_test import changes, desk, look, say, size  # noqa: F401 - fixtures
from tests.unit.modules.turn_steer_test import ask, scaled, writes_after  # noqa: F401 - a fixture
from tests.unit.modules.turn_summary_test import talk  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def events(talk):  # noqa: F811
    return talk.crud.repository.control_read(talk.session).events


def shown(talk) -> list[str]:  # noqa: F811
    return [message.id for message in talk.crud.snapshot(talk.session).messages if message.role == "user"]


def told(talk) -> list[str]:  # noqa: F811
    """The first two words of each message of the person that the AI heard with the last question."""
    return [" ".join(each["text"].split()[:2]) for each in talk.told() if each["role"] == "user"]


@pytest.fixture
def three(room):  # noqa: F811
    for number in range(3):
        room.turn(number)
    room.back = Rewinds(room.crud, room.session)
    return room


def test_the_talk_goes_on_from_before_any_message_and_its_words_come_back(three):
    before = len(events(three))
    gone = three.back.to("turn-1", look=False)
    assert (gone.messages, gone.exchanges, gone.done) == (4, 2, [])
    assert gone.text.startswith("message 1 ")
    assert shown(three) == ["turn-0"]
    assert len(events(three)) == before + 1, "one line was written and none erased"
    three.turn(7)
    assert told(three) == ["message 0", "message 7"]


def test_a_look_says_what_would_go_and_changes_nothing(three):
    seen = three.back.to("turn-0", look=True)
    assert (seen.messages, seen.exchanges, seen.rewind_id) == (6, 3, "")
    assert shown(three) == ["turn-0", "turn-1", "turn-2"]
    assert not three.events(REWOUND)


def test_more_than_the_person_saw_never_goes(three):
    with pytest.raises(HeinzelError, match="Something new was said"):
        three.back.to("turn-1", look=False, seen=2)
    assert len(shown(three)) == 3


def test_undo_brings_all_of_it_back_until_something_new_is_written(three):
    gone = three.back.to("turn-1", look=False)
    assert three.crud.snapshot(three.session).rewound.rewind_id == gone.rewind_id
    three.back.undo(gone.rewind_id)
    three.back.undo(gone.rewind_id)
    assert shown(three) == ["turn-0", "turn-1", "turn-2"]
    assert three.crud.snapshot(three.session).rewound is None
    three.turn(3)
    assert told(three) == ["message 0", "message 1", "message 2", "message 3"]
    again = three.back.to("turn-1", look=False)
    three.turn(4)
    assert three.crud.snapshot(three.session).rewound.rewind_id is None
    with pytest.raises(HeinzelError, match="written something new"):
        three.back.undo(again.rewind_id)
    assert shown(three) == ["turn-0", "turn-4"]


def test_going_back_in_time_leads_only_to_what_still_counts(three):
    """The page around a place, the days and the search of the person (ADR 0234) know nothing of what went."""
    there = {each.id: each for each in three.crud.snapshot(three.session).messages if each.role == "user"}
    three.back.to("turn-1", look=False)
    last = three.crud.snapshot(three.session).messages[-1].seq
    for around in (there["turn-2"].seq, there["turn-2"].at):
        page = three.crud.snapshot(three.session, around=around)
        assert [each.id for each in page.messages if each.role == "user"] == ["turn-0"]
        assert page.place == last, "the newest that counts, for the one meant is gone"
    times = times_of(three.crud, three.session, "UTC")
    assert (times.last, sum(day.said for day in times.days)) == (last, 1)
    assert find(three.crud, ChatQuestion(session_id=three.session, words="message 2")).total == 0
    assert find(three.crud, ChatQuestion(session_id=three.session, words="message 0")).places == [there["turn-0"].seq]


def test_the_same_press_twice_goes_back_once(three):
    first = three.back.to("turn-1", look=False)
    assert three.back.to("turn-1", look=False).rewind_id == first.rewind_id
    assert len(three.events(REWOUND)) == 1


def test_one_goes_back_again_from_an_earlier_place(three):
    three.back.to("turn-2", look=False)
    three.turn(5)
    second = three.back.to("turn-1", look=False)
    assert second.exchanges == 2, "what has gone already is not counted again"
    assert shown(three) == ["turn-0"]
    three.back.undo(second.rewind_id)
    assert shown(three) == ["turn-0", "turn-1", "turn-5"]


def test_nothing_goes_while_an_answer_is_on_its_way(three):
    three.crud.accept(three.session, MessageRequest(request_id="waits", text="And?"))
    with pytest.raises(HeinzelError, match="Stop it first"):
        three.back.to("turn-1", look=False)


def test_only_a_message_of_the_person_in_this_talk_can_be_gone_back_to(three):
    answer = three.crud.snapshot(three.session).messages[1].id
    for message in ("nobody-wrote-this", answer):
        with pytest.raises(HeinzelError, match="no such message"):
            three.back.to(message, look=False)
    three.back.to("turn-1", look=False)
    with pytest.raises(HeinzelError, match="no such message"):
        three.back.to("turn-2", look=False)


def test_no_agent_goes_back_or_undoes_it(three):
    kernel = three.chat._tools_kernel
    run, operations = kernel.invoke, {let.name: let for _record, let in kernel.lets(OperationLet)}
    back, undo = operations["rewind-chat"], operations["undo-rewind"]
    assert not {"mcp", "api"} & {*back.heads, *undo.heads}
    asked = {"session_id": three.session, "message_id": "turn-1"}
    with calling(Caller("chat", "agent")), pytest.raises(HeinzelError):
        run(back, **asked)
    assert len(shown(three)) == 3
    gone = run(back, **asked)
    assert shown(three) == ["turn-0"]
    with calling(Caller("chat", "agent")), pytest.raises(HeinzelError):
        run(undo, session_id=three.session, rewind_id=gone.rewind_id)
    run(undo, session_id=three.session, rewind_id=gone.rewind_id)
    assert len(shown(three)) == 3


def test_what_the_heinzel_did_stays_done_and_the_look_says_so(three, changes):  # noqa: F811
    answers = [look(1)]
    three.respond = lambda _sent, info: answers.pop() if answers else say(info, "Done")
    three.ask("does", "Do it")
    assert three.back.to("turn-1", look=True).done == ["desk look"]
    three.respond = lambda _sent, info: say(info, "Nothing")


@pytest.fixture
def cards(three):
    """Leaves a card in the talk, and presses it."""
    kernel = three.chat._tools_kernel
    chats, sessions = kernel.resolve(ChatService), kernel.resolve(McpChatSessions)
    look = next(let for _record, let in kernel.lets(OperationLet) if let.name == "rewind-chat")

    def left():
        chat, asked = sessions.heinzel_actions(three.session), {"page": 1}
        call = ProposedCall(
            session=chat, module="desk", operation="look", tool="desk_look", arguments=asked, command=""
        )
        kernel.resolve(ActionGate).propose(call)
        return chat, sessions.heinzel_actions_chats(three.session)[-1].actions[-1]

    def says(message="turn-1"):
        return kernel.invoke(look, session_id=three.session, message_id=message, dry_run=True).done

    return SimpleNamespace(left=left, says=says, chats=chats, sessions=sessions)


def test_what_was_done_after_a_yes_on_a_card_is_named_before_anybody_goes_back(cards):
    chat, card = cards.left()
    assert cards.says() == [], "it only waits"
    assert card.does
    cards.chats.confirm(chat, card.id, seen=card.shown)
    assert cards.says() == [f"After your yes: {card.does}"]


@pytest.mark.parametrize(
    ("state", "named"),
    [
        ("done", ["After your yes: send a mail"]),
        ("pressed", ["After your yes, being done now: send a mail"]),
        ("unknown", ["Nobody knows whether this was done: send a mail"]),
        *((state, []) for state in ("waits", "failed", "refused", "gone")),
    ],
)
def test_how_a_card_stands_says_whether_it_is_named(cards, three, monkeypatch, state, named):
    began = next(event.ts for event in events(three) if event.data.get("message_id") == "turn-1")

    def card(what, state, proposed, decided):
        return Card("c/a1", "", "", what, "send", state, "", began + proposed, decided and began + decided)

    second = timedelta(seconds=1)
    here = [
        card("send a mail", state, second, 2 * second),
        card("book a table", "done", -2 * second, -second),  # over before the part that goes
    ]
    monkeypatch.setattr(type(cards.sessions), "readable_cards", lambda *_: (here, False))
    assert cards.says() == named


def test_a_card_of_before_that_was_pressed_since_is_named_and_two_alike_are_counted(cards, three, monkeypatch):
    began = next(event.ts for event in events(three) if event.data.get("message_id") == "turn-1")
    second = timedelta(seconds=1)
    one = Card("c/a1", "", "", "send a mail", "send", "done", "", began - second, began + second)
    monkeypatch.setattr(type(cards.sessions), "readable_cards", lambda *_: ([one, replace(one, card="c/a2")], False))
    assert cards.says() == ["After your yes: send a mail (2 times)"]


LEFT_OUT = "What came of some of your cards can't be read now"


def newer(file):
    """As a newer hz may write it: with a word this one does not know."""
    file.write_text(json.dumps(json.loads(file.read_text()) | {"title": {"words": "of a newer hz"}}))


def cut(file):
    file.write_bytes(file.read_bytes()[:-9])


def empty(file):
    file.write_text("")


def shut(file):
    file.chmod(0)


def cut_short(file):
    """So early that it no longer says whose it is."""
    file.write_bytes(file.read_bytes()[:20])


@pytest.mark.parametrize("breaks", [newer, cut, cut_short, empty, shut])
def test_a_card_whose_file_is_broken_is_not_passed_over_in_silence(cards, three, breaks):
    kernel = three.chat._tools_kernel
    chat, card = cards.left()
    cards.chats.confirm(chat, card.id, seen=card.shown)
    assert (cards.says(), cards_left_out(kernel, three.session)) == ([f"After your yes: {card.does}"], False)
    breaks(cards.sessions.root / chat / "session.json")
    assert (cards.says(), cards_left_out(kernel, three.session)) == ([LEFT_OUT], True)
    # What can still be read is named all the same: this one stands in a chat of its own.
    other, card = cards.left()
    assert other != chat
    cards.chats.confirm(other, card.id, seen=card.shown)
    assert cards.says() == [f"After your yes: {card.does}", LEFT_OUT]


def test_a_chat_that_is_found_and_refuses_is_left_out_and_the_others_are_named(cards, monkeypatch):
    chat, card = cards.left()
    cards.chats.confirm(chat, card.id, seen=card.shown)
    monkeypatch.setattr(_left_out, "bound_to", lambda *_: [chat, "0" * 16])
    assert cards.says() == [f"After your yes: {card.does}", LEFT_OUT]


def test_a_broken_chat_of_another_heinzel_or_without_cards_is_no_concern(cards, three):
    chat, card = cards.left()
    cards.chats.confirm(chat, card.id, seen=card.shown)
    root = cards.sessions.root
    for name, text in (("1" * 16, '{"title": "heinzel hz-01ARZ3NDEKTSV4RRFFQ69G5FAV'), ("2" * 16, "{")):
        (root / name).mkdir()
        (root / name / "session.json").write_text(text)
    (root / ("1" * 16) / "proposals.jsonl").write_text("{}")
    assert cards.says() == [f"After your yes: {card.does}"]


def test_cards_that_can_not_be_read_at_all_are_not_passed_over_in_silence(cards, monkeypatch):
    def refuses(*_):
        msg = "damaged"
        raise HeinzelError(msg)

    monkeypatch.setattr(type(cards.sessions), "personal_owner", refuses)
    assert cards.says() == ["What came of your cards can't be read now"]


def test_a_question_about_private_data_goes_with_its_answer_and_comes_back_with_undo(three):
    turn = interactive_turn_id("turn-2")
    note(three.crud.repository, three.session, turn, "mail", ASKED)
    note_asked(three.crud, three.session, turn, "plums", "example.com")
    [question] = questions(events(three))
    gone = three.back.to("turn-1", look=False)
    assert questions(events(three)) == []
    assert waiting(events(three)) is None
    with pytest.raises(HeinzelError, match="is closed"):
        press(three.crud, three.session, question.id, "always")
    assert three.crud.snapshot(three.session).rewound.rewind_id == gone.rewind_id
    three.back.undo(gone.rewind_id)
    assert questions(events(three)) == [question]


def test_a_search_asked_for_in_the_part_that_went_can_not_be_pressed(three):
    note_asked(three.crud, three.session, interactive_turn_id("turn-2"), "plums", "example.com")
    assert waiting(events(three)) is not None
    three.back.to("turn-1", look=False)
    assert waiting(events(three)) is None


def test_an_answer_that_only_looked_did_nothing(three):
    answers = [look(1)]
    three.respond = lambda _sent, info: answers.pop() if answers else say(info, "Done")
    three.ask("looks", "Look")
    assert three.back.to("looks", look=True).done == []


def test_no_search_finds_it_and_no_transcript_holds_it(three):
    asked = HistorySearchRequest(session_id=three.session, query="message 1")
    short = HistorySearchRequest(session_id=three.session, query="1 ")
    assert [each.id for each in indexed_search(three.crud, asked).items] == ["turn-1"]
    three.back.to("turn-1", look=False)
    assert indexed_search(three.crud, asked).items == []
    assert search_history(three.crud, asked).items == []
    assert "turn-1" not in [each.id for each in indexed_search(three.crud, short).items]
    lines = Transcript(three.crud, three.session).lines
    assert [line.event.data["message_id"] for line in lines if line.who == "person"] == ["turn-0"]
    assert [each.id for each in three.crud.recent_history(three.session) if each.role == "user"] == ["turn-0"]


def test_a_place_a_search_found_before_leads_nowhere_afterwards(three):
    asked = HistorySearchRequest(session_id=three.session, query="message 1")
    [cursor] = indexed_search(three.crud, asked).jump_cursors
    three.crud.snapshot(three.session, cursor=cursor)
    three.back.to("turn-1", look=False)
    with pytest.raises(HeinzelError, match="cursor"):
        three.crud.snapshot(three.session, cursor=cursor)


def test_the_sum_of_the_talk_forgets_the_messages_and_never_the_money(three, monkeypatch):
    whole = SessionCrud.read_message
    paid = {"cost_usd": 0.5, "seconds": 7, "billing": "api"}
    monkeypatch.setattr(
        SessionCrud,
        "read_message",
        lambda *args: read.model_copy(update=paid) if (read := whole(*args)).role == "assistant" else read,
    )
    sums = ChatSums()
    full = sums.of(three.crud, three.session, events(three)).so_far
    assert (full.messages, full.answers, full.seconds, full.cost_usd) == (6, 3, 21, 1.5)
    gone = three.back.to("turn-1", look=False)
    now = sums.of(three.crud, three.session, events(three)).so_far
    assert (now.messages, now.answers, now.seconds, now.cost_usd) == (2, 1, 7, 1.5)
    three.back.undo(gone.rewind_id)
    assert sums.of(three.crud, three.session, events(three)).so_far == full


def test_a_summary_that_tells_of_it_is_no_longer_used(room):  # noqa: F811
    for number in range(6):
        room.turn(number)
    assert kept_summary(room.crud, room.session, events(room)) is not None
    back = Rewinds(room.crud, room.session)
    gone = back.to("turn-1", look=False)
    assert kept_summary(room.crud, room.session, still_told(room.crud, room.session, events(room))) is None
    assert room.context().summed_up == 0
    room.turn(7)
    assert [each["role"] for each in room.told() if each["role"] != "system"] == ["user", "assistant", "user"]
    assert gone.exchanges == 5


def test_a_summary_of_what_came_before_stays(room):  # noqa: F811
    for number in range(6):
        room.turn(number)
    kept = kept_summary(room.crud, room.session, events(room))
    Rewinds(room.crud, room.session).to("turn-5", look=False)
    assert kept_summary(room.crud, room.session, still_told(room.crud, room.session, events(room))) == kept


def test_a_summary_written_while_the_part_was_gone_is_not_used_once_it_is_back(room):  # noqa: F811
    """Else the messages that came back would stand behind a summary that never knew them."""
    for number in range(3):
        room.turn(number)
    back = Rewinds(room.crud, room.session)
    gone = back.to("turn-1", look=False)
    # hz's own runs may talk on: they are no words of the person, so the way back stays open.
    with room.crud.repository.control_writer(room.session) as writer:
        from heinzel.modules.heinzel._session_bodies import immutable_body

        whole = {"text": "Notes", "through": 10_000, "messages": 2, "incomplete": False}
        body = immutable_body(writer, "conversation-summary", whole, control=True)
        writer.append(SUMMARY, key="summary-x", data={**body.model_dump(mode="json"), "rewound": [gone.rewind_id]})
    now = lambda: kept_summary(room.crud, room.session, still_told(room.crud, room.session, events(room)))  # noqa: E731
    assert now() is not None
    back.undo(gone.rewind_id)
    assert now() is None


def test_a_summary_that_was_being_written_meanwhile_is_not_used(room, monkeypatch):  # noqa: F811
    """hz sums up ahead while nobody waits: one that read the part before it went is written behind the line."""
    for number in range(4):
        room.turn(number)
    answer, back = room.respond, Rewinds(room.crud, room.session)

    def respond(sent, info):
        if "You keep the notes" in (info.instructions or ""):
            back.to("turn-1", look=False)
        return answer(sent, info)

    room.respond = respond
    room.sum_up()
    assert [event.kind for event in events(room)][-2:] == [REWOUND, SUMMARY]
    assert room.context().summed_up == 0


def test_words_that_an_answer_took_in_go_with_its_question(desk, ask):  # noqa: F811
    writes_after(desk, 1, ("second", "Only the blue ones"))
    ask("first", "Look at the pages").result(scaled(30))
    gone = Rewinds(desk.crud, desk.session).to("second", look=False)
    assert gone.text == "Look at the pages\n\nOnly the blue ones"
    assert (gone.messages, gone.exchanges) == (3, 2)
    assert desk.crud.snapshot(desk.session).messages == []


def test_words_an_earlier_answer_took_in_stay_with_it(desk, ask):  # noqa: F811
    """The third was heard while the first was answered, before the second had its turn."""

    def respond(_sent, info):
        if len(desk.sent) == 1:
            desk.crud.accept(desk.session, MessageRequest(request_id="second", text="Then the bill"))
            desk.crud.accept(desk.session, MessageRequest(request_id="third", text="Blue ones", when_busy="steer"))
            return look(1)
        return say(info, "Done")

    desk.respond = respond
    ask("first", "Look").result(scaled(30))
    ask("second").result(scaled(30))
    gone = Rewinds(desk.crud, desk.session).to("second", look=False)
    assert (gone.text, gone.messages) == ("Then the bill", 2)
    kept = [message.id for message in desk.crud.snapshot(desk.session).messages if message.role == "user"]
    assert kept == ["first", "third"]


def test_the_ai_no_longer_has_a_file_that_came_with_it_and_the_person_does(make_kernel, switched_on):  # noqa: F811
    kernel = make_kernel(builtins=True)
    chat = Chat(kernel, kernel.resolve(CurrentUser))
    costs = chat.add("costs.csv", COSTS)
    chat.says("Hello")
    chat.says("What did it cost?", costs)
    with chat.user.local("web-session"):
        gone = Rewinds(chat.crud, chat.session).to("turn-2", look=False)
    assert [thing.id for thing in gone.things] == [costs]
    said, contents = prompt(chat.says("And now?"))
    assert contents == []
    assert "costs.csv" not in str(said)
    assert "file_read" not in chat.tools
    said, contents = prompt(chat.says("Again with it", costs))
    assert "costs.csv" in str(said)


def test_a_retired_heinzel_stays_as_it_is(three):
    three.crud.retire(three.session, "retire")
    with pytest.raises(HeinzelError, match="retired"):
        three.back.to("turn-1", look=False)


def test_the_line_of_a_summary_has_one_name():
    """`_rewind` names it too, for it must not load the parts of a turn."""
    assert _rewind._SUMMARY == SUMMARY
