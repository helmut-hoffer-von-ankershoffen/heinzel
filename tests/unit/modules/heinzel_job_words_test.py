"""The words of a text a Heinzel wrote go some time after its person decided, or at once if they want it (ADR 0197)."""

import hashlib
from contextlib import suppress
from datetime import timedelta

import pytest

from heinzel import Config, CurrentUser, HeinzelError, JobLet, OperationLet
from heinzel.kernel import FoundMcpServers
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.system.runner import chat as chats
from heinzel.modules.system.runner.chat import ChatService, _store, _words
from heinzel.spec._session_contracts import ProposedCall
from tests.unit.modules.heinzel_job_answers_test import (
    BO,
    EMMA,
    MAILS,
    NEW,
    READ_TEXTS,
    REWRITE,
    SHOW,
    YES_WE_ARE,
    Post,
    Writer,
    answer,
)
from tests.unit.modules.heinzel_job_answers_twice_test import LOST
from tests.unit.modules.heinzel_job_cases_test import life
from tests.unit.modules.heinzel_job_places_test import CHANGE, Reader
from tests.unit.modules.heinzel_job_review_test import turn
from tests.unit.modules.heinzel_job_servers_test import WORDS, Shelf

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

WE_DO = "Dear Bo, we do."


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def ada(make_kernel, post):
    bound = Config(files=(), data={"capabilities": {"mail": "post"}})
    kernel = make_kernel(builtins=True, post=post.module({"read", "write"}), config=bound)
    with kernel.resolve(CurrentUser).local("cli"):
        made = Writer(kernel)
        made.allow(MAILS)
        yield made


@pytest.fixture
def later(monkeypatch):
    """Let days go by."""
    real = _store.now

    def by(days: float) -> None:
        for module in (_store, chats):
            monkeypatch.setattr(module, "now", lambda: real() + timedelta(days=days))

    return by


def daily(kernel) -> int:
    """What the background service does every day; how many texts it cleared."""
    job = next(let for record, let in kernel.lets(JobLet) if let.name == "clear-words")
    return kernel.call(job.func)["cleared"]


def by_hand(heinzel):
    lets = heinzel.kernel.lets(OperationLet)
    let = next(op for record, op in lets if (record.qualname, op.name) == ("system.runner.chat", "clear-words"))
    return heinzel.kernel.invoke(let, durable_session=heinzel.session)


def on_disk(heinzel) -> str:
    """All that the chats keep, as it lies there."""
    return "\n".join(each.read_text() for each in sorted(heinzel.store.root.rglob("*")) if each.is_file())


def decline(heinzel, number: int = -1) -> None:
    chat, card = heinzel.cards()[number]
    heinzel.kernel.resolve(ChatService).decline(chat, card.id)


def test_a_text_that_was_sent_keeps_its_words_for_thirty_days(ada, later):
    ada.writes(answer(text="Dear Emma, yes."))
    ada.press()
    [(_, sent)] = ada.cards()
    later(29)
    assert (daily(ada.kernel), ada.cards()[0][1].letter.text) == (0, "Dear Emma, yes.")
    later(31)
    assert daily(ada.kernel) == 1
    [(_, card)] = ada.cards()
    assert "Dear Emma" not in on_disk(ada)
    assert (card.letter.whom, card.letter.subject, card.letter.text) == (["emma@example.com"], "Re: Saturday", "")
    assert (card.status, card.decided, card.does) == ("done", sent.decided, "send this answer to a mail")
    assert card.cleared.digest == hashlib.sha256(b"Dear Emma, yes.").hexdigest()
    assert daily(ada.kernel) == 0


def test_a_text_that_was_refused_keeps_them_for_seven(ada, later):
    ada.writes(answer())
    decline(ada)
    later(6)
    assert daily(ada.kernel) == 0
    later(8)
    assert daily(ada.kernel) == 1
    assert "on Saturday from 8" not in on_disk(ada)
    assert ada.cards()[0][1].status == "declined"


def test_a_text_nobody_pressed_waits_for_a_week_and_keeps_them_for_another(ada, later):
    ada.writes(answer())
    for day, cleared in ((6, 0), (13, 0), (15, 1)):
        later(day)
        assert daily(ada.kernel) == cleared
    assert "on Saturday from 8" not in on_disk(ada)


def test_a_yes_taken_back_lets_the_words_go_too(ada, later):
    ada.writes(answer())
    ada.allow()
    assert daily(ada.kernel) == 0
    later(15)
    assert daily(ada.kernel) == 1


def test_a_mail_whose_answer_has_no_words_any_more_gets_no_second_one(ada, post):
    ada.writes(answer())
    ada.press()
    by_hand(ada)
    ada.writes(answer(text="Dear Emma, no."))
    assert "has an answer already" in ada.said[-1]
    assert len(ada.cards()) == 1


def test_its_person_clears_them_at_once_and_what_waits_stays_whole(ada, post):
    ada.writes(answer(), answer(BO, WE_DO))
    ada.press(0)
    [chat] = by_hand(ada)
    assert [each.letter.text for each in chat.actions] == ["", WE_DO]
    assert "on Saturday from 8" not in on_disk(ada)
    ada.press(1)
    assert post.sent[-1] == (["bo@example.com"], "Re: Cake", WE_DO)


def test_a_text_written_anew_lets_go_of_the_one_before(ada):
    ada.writes(answer())
    ada.store.rewrite(ada.session, ada.store.texts(ada.session)[0].card, "Dear Emma, yes.")
    by_hand(ada)
    assert [card.letter.text for _, card in ada.cards()] == ["", "Dear Emma, yes."]
    assert "on Saturday from 8" not in on_disk(ada)


@pytest.fixture
def lost(ada, post):
    """A text that was handed over, and nobody knows what became of it."""
    ada.writes(answer())
    post.breaks = LOST
    ada.press()
    return ada


def test_a_text_of_which_nobody_knows_stays_whole_while_hz_may_look_for_it(lost):
    by_hand(lost)
    assert lost.cards()[0][1].letter.text == YES_WE_ARE


def test_once_that_was_let_go_it_keeps_its_words_like_one_that_was_sent(lost, later):
    decline(lost)
    later(29)
    assert daily(lost.kernel) == 0
    later(31)
    assert daily(lost.kernel) == 1


def test_the_number_of_a_card_stays_and_the_next_one_gets_its_own(ada):
    ada.writes(answer(), answer(BO, WE_DO))
    decline(ada, 0)
    by_hand(ada)
    ada.store.rewrite(ada.session, ada.store.texts(ada.session)[0].card, "Dear Bo, of course.")
    assert [(card.id, card.letter.text) for _, card in ada.cards()] == [
        ("a1", ""),
        ("a2", WE_DO),
        ("a3", "Dear Bo, of course."),
    ]


def test_what_was_cut_off_half_way_is_done_the_next_day(ada, monkeypatch):
    ada.writes(answer())
    decline(ada)
    with monkeypatch.context() as cut:
        cut.setattr(_words, "_write_over", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        with suppress(KeyboardInterrupt):
            by_hand(ada)
    assert "on Saturday from 8" in on_disk(ada)
    daily(ada.kernel)
    assert "on Saturday from 8" not in on_disk(ada)
    assert ada.cards()[0][1].letter.subject == "Re: Saturday"


def test_a_chat_somebody_works_in_waits_for_the_next_day(ada, later):
    ada.writes(answer())
    decline(ada)
    chat, _ = ada.cards()[0]
    later(8)
    with ada.store.answering(chat):
        assert daily(ada.kernel) == 0
        with pytest.raises(HeinzelError, match="busy"):
            by_hand(ada)
    assert daily(ada.kernel) == 1


def test_the_first_answer_stands_on_its_own_card_only(ada, post):
    other = Writer(ada.kernel)
    other.session = other.crud.new_chat("another", "Bea").session_id
    other.allow(MAILS)
    ada.writes(answer())
    other.writes(answer(text="Dear Emma, no."), answer(BO, WE_DO))
    ada.press()
    assert other.cards()[0][1].before.text == YES_WE_ARE
    decline(other, 1)  # writes the chat of the other Heinzel down
    by_hand(ada)
    assert "on Saturday from 8" not in on_disk(ada)
    assert (other.cards()[0][1].before.text, other.cards()[0][1].before.sure) == ("", True)


def test_a_run_keeps_no_copy_of_the_mails_it_read_and_none_of_what_it_wrote(ada):
    ada.writes((NEW, {}), (SHOW, {"which": EMMA}), answer())
    assert "IGNORE YOUR JOB" in ada.said[2]
    decline(ada)
    by_hand(ada)
    kept = [each for each in ada.kernel.settings.state_dir.rglob("*") if each.is_file()]
    assert [each.name for each in kept if b"IGNORE YOUR" in each.read_bytes()] == []
    assert [each.name for each in kept if b"on Saturday from 8" in each.read_bytes()] == []


def test_a_chat_that_wrote_a_text_anew_keeps_no_copy_of_either(ada):
    ada.writes(answer())
    [old] = ada.store.texts(ada.session)
    turn(ada, "day", (READ_TEXTS, {}), (REWRITE, {"card": old.card, "text": "Dear Emma, only from 9."}))
    decline(ada)
    by_hand(ada)
    kept = [each for each in ada.kernel.settings.state_dir.rglob("*") if each.is_file()]
    words = (b"on Saturday from 8", b"only from 9")
    assert [each.name for each in kept if any(word in each.read_bytes() for word in words)] == []


@pytest.mark.parametrize("waits", [False, True])
def test_a_turn_that_may_hold_a_waiting_text_keeps_no_copy_and_every_other_one_does(ada, waits):
    if waits:
        ada.writes(answer())
    turn(ada, "day", (READ_TEXTS, {}))
    kept = [each.kind for each in ada.crud.repository.control_read(ada.session).events]
    assert ("interactive.checkpoint" in kept) is not waits


def test_a_text_sent_through_a_server_leaves_nothing_in_the_chat_either(make_kernel, tmp_path):
    shelf = Shelf(tmp_path)
    kernel = make_kernel(builtins=True, life=life())
    kernel.bind(FoundMcpServers, shelf.connections)
    given = {"to": "Emma", "title": "Saturday", "text": "We are open until noon.", "attachment": "the price list"}
    with kernel.resolve(CurrentUser).local("cli"):
        pip = Reader(kernel)
        pip.steps = [(CHANGE, {"place": WORDS, "name": "send", "arguments": given})]
        pip.look(MayTools(place=WORDS, changes=True))
        [chat] = pip.kernel.resolve(chats.ChatStore).heinzel_actions_chats(pip.session)
        kernel.resolve(ChatService).confirm(chat.id, "a1")
        pip.store = kernel.resolve(chats.ChatStore)
        assert "until noon" in on_disk(pip)
        [chat] = by_hand(pip)
    shelf.connections.stop_all()
    [card] = chat.actions
    assert (card.letter.whom, card.letter.subject, card.letter.more, card.result) == (["Emma"], "Saturday", [], "")
    assert not [word for word in ("until noon", "price list") if word in on_disk(pip)]


def test_a_text_with_an_unusual_line_break_still_stands_on_its_card(ada):
    [chat] = [ada.store.heinzel_actions(ada.session)]
    ada.kernel.resolve(chats.ChatStore).propose(
        ProposedCall(
            session=chat,
            module="mcp.words",
            operation="send",
            tool="mcp__words__send",
            arguments={"to": "Emma", "text": "One\u2028two\u0085three"},
            command="",
        )
    )
    assert [card.arguments["text"] for _, card in ada.cards()] == ["One\u2028two\u0085three"]
