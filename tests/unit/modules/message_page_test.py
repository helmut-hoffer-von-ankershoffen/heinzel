"""A conversation is opened at its end, however long it is, and read back page by page without a hole."""

import pytest

from heinzel import CurrentUser, HeinzelError, SessionEvent
from heinzel.modules.heinzel._message_page import EarlierCursor, LaterCursor, decoded, encoded, message_page
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, history_cursor_before
from heinzel.modules.heinzel._session_models import MessageRequest, SessionCosts, SessionMessage
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.session_crud_test import AT

pytestmark = pytest.mark.unit


@pytest.fixture
def service(tmp_path):
    current = CurrentUser(tmp_path / "state" / "identity")
    repository = PersonalSessionRepository(current, clock=lambda: AT)
    with current.local("cli"):
        yield SessionCrud(repository, lambda: SessionCosts(session_max_usd=2, message_max_usd=0.2), clock=lambda: AT)


def asked(service: SessionCrud, session: str, numbers: range) -> None:
    """Questions with their answers, as a chat records them."""
    for number in numbers:
        service.accept(session, MessageRequest(request_id=f"q{number}", text=f"Question {number}"))
        at = service.repository.control_read(session).events[-1].ts
        turn = interactive_turn_id(f"q{number}")
        reply = SessionMessage(
            id=f"a{number}", seq=1, turn_id=turn, role="assistant", text=f"Answer {number}", at=at, status="completed"
        )
        with service.repository.control_writer(session) as writer:
            body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
            data = {"message_id": reply.id, **body.model_dump(mode="json")}
            writer.append("message.replied", key=turn, turn=turn, data=data)


@pytest.mark.parametrize("turns", [1, 25, 26, 60])
def test_the_newest_question_and_its_answer_are_on_the_page_a_chat_opens_with(service, turns):
    session = service.new_chat("create-1").session_id
    asked(service, session, range(turns))
    opened = service.snapshot(session)
    assert [m.text for m in opened.messages[-2:]] == [f"Question {turns - 1}", f"Answer {turns - 1}"]
    assert len(opened.messages) == min(50, 2 * turns)
    assert (opened.has_more, opened.next_cursor, opened.next_after_seq) == (False, None, None)
    assert (opened.earlier_cursor is None) == (turns <= 25)


def test_reading_back_shows_every_message_once_and_forward_the_same_again(service):
    session = service.new_chat("create-1").session_id
    asked(service, session, range(60))
    page = service.snapshot(session)
    pages = [page]
    while page.earlier_cursor:
        page = service.snapshot(session, cursor=page.earlier_cursor)
        pages.insert(0, page)
    assert [len(each.messages) for each in pages] == [20, 50, 50]
    assert [m.text for each in pages for m in each.messages] == [
        f"{kind} {number}" for number in range(60) for kind in ("Question", "Answer")
    ]
    assert page.has_more
    behind = service.snapshot(session, cursor=page.next_cursor)
    assert behind.messages[0].text == "Question 10"
    assert behind.earlier_cursor
    assert service.snapshot(session, cursor=behind.earlier_cursor).messages == page.messages


def test_an_older_page_stays_the_same_while_the_conversation_goes_on(service):
    session = service.new_chat("create-1").session_id
    asked(service, session, range(30))
    cursor = service.snapshot(session).earlier_cursor
    before = service.snapshot(session, cursor=cursor).messages
    asked(service, session, range(30, 33))
    assert service.snapshot(session, cursor=cursor).messages == before


def test_a_place_a_search_found_can_be_read_in_both_directions(service):
    session = service.new_chat("create-1").session_id
    asked(service, session, range(60))
    journal = service.repository.control_read(session)
    target = next(e.seq for e in journal.events if e.key == "message-q20")
    high = journal.events[-1].seq
    landed = service.snapshot(
        session, cursor=history_cursor_before(service, session, target, high, journal.hashes[high - 1])
    )
    assert landed.messages[0].text == "Question 20"
    assert landed.has_more
    assert service.snapshot(session, cursor=landed.earlier_cursor).messages[-1].text == "Answer 19"


def test_the_page_before_belongs_to_its_own_conversation(service):
    session, other = service.new_chat("create-1").session_id, service.new_chat("create-2").session_id
    asked(service, session, range(26))
    asked(service, other, range(1))
    with pytest.raises(HeinzelError, match="different conversation"):
        service.snapshot(other, cursor=service.snapshot(session).earlier_cursor)


def test_a_page_without_messages_leads_nowhere():
    session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
    empty = message_page(session, [], None, 50)
    assert (empty.events, empty.earlier, empty.later) == ([], None, None)
    one = SessionEvent(seq=3, ts=AT, prev=None, kind="message.accepted", key="message-m1")
    for cursor in (EarlierCursor(session_id=session, before=3), LaterCursor(session_id=session, after=3)):
        assert message_page(session, [one], decoded(encoded(cursor)), 50).events == []
