"""No mail leaves twice, and hz never says of one what it does not know (ADR 0197)."""

import threading
from contextlib import suppress
from datetime import timedelta

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import Config, CurrentUser, HeinzelError, OperationLet, Participant
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel import _job_answers
from heinzel.modules.system.runner.chat import ChatService, _answered, _store
from heinzel.services.core._identity import LOCAL_PERMISSIONS, CallIdentity
from heinzel.spec._mail_signs import mail_sign
from heinzel.testing import scaled
from tests.unit.modules.heinzel_job_answers_test import BO, MAILS, YES_WE_ARE, Post, Writer, answer
from tests.unit.modules.heinzel_job_helga_test import came

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LOST = HeinzelError("gws did not answer within 60 seconds; it may have happened: look in Google before trying again.")
CANT_TELL = "hz can't tell whether this was sent. Look in your Sent folder before you send again."


def bound(name: str = "post") -> Config:
    return Config(files=(), data={"capabilities": {"mail": name}})


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def ada(make_kernel, post):
    kernel = make_kernel(builtins=True, post=post.module({"read", "write"}), config=bound())
    with kernel.resolve(CurrentUser).local("cli"):
        yield Writer(kernel)


@pytest.fixture
def lost(ada, post):
    """An answer that left, and hz did not hear of it."""
    ada.allow(MAILS)
    ada.writes(answer())
    post.breaks = LOST
    ada.press()
    post.breaks = None
    return ada


def stands(ada, number: int = -1):
    return ada.cards()[number][1]


# The answer to "send" is lost ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("breaks", [LOST, HeinzelError("No answer."), TimeoutError("60 s"), KeyError("id")])
def test_a_press_whose_answer_was_lost_is_not_called_a_failure(ada, post, breaks):
    ada.allow(MAILS)
    ada.writes(answer())
    post.breaks = breaks
    [told] = ada.press().actions
    card = stands(ada)
    assert (len(post.sent), told.can_look) == (1, True)
    assert (card.status, card.result, card.can_look, card.settled) == ("uncertain", CANT_TELL, True, False)


@pytest.mark.parametrize(("breaks", "status"), [(HeinzelError("Google refuses (403)."), "failed"), (LOST, "uncertain")])
def test_what_still_lies_among_the_drafts_was_not_sent_unless_the_mailbox_itself_is_unsure(ada, post, breaks, status):
    ada.allow(MAILS)
    ada.writes(answer())
    post.breaks, post.leaves = breaks, False
    ada.press()
    assert stands(ada).status == status


def test_a_mail_gets_no_second_answer_after_a_lost_one(lost, post):
    lost.writes(answer(text="Dear Emma, yes, we are open."))
    assert [card.status for _, card in lost.cards()] == ["uncertain"]
    assert "has an answer already" in lost.said[-1]


def test_a_text_written_anew_does_not_follow_one_whose_answer_was_lost(ada, post):
    ada.allow(MAILS)
    ada.writes(answer())
    for text in ("Dear Emma, yes.", "Yes."):
        ada.store.rewrite(ada.session, ada.store.texts(ada.session)[-1].card, text)
    chat, _ = ada.cards()[0]
    held = ada.store.load(chat)
    held.actions[0].status, held.actions[0].result = "uncertain", ""
    held.actions = held.actions[:1]
    ada.store.save(held)
    assert ada.store.texts(ada.session) == []


def test_only_a_press_that_says_again_sends_it_again(lost, post):
    with pytest.raises(HeinzelError, match="hz can't tell whether this was sent"):
        lost.press()
    assert len(post.sent) == 1
    lost.press(again=True)
    assert (len(post.sent), stands(lost).status) == (2, "done")
    with pytest.raises(HeinzelError):
        lost.press(again=True)
    assert len(post.sent) == 2


def test_that_the_second_try_failed_says_nothing_of_the_first(lost, post):
    post.breaks, post.leaves = HeinzelError("Google refuses (403)."), False
    lost.press(again=True)
    card = stands(lost)
    assert (card.status, card.result) == ("uncertain", f"This try was not sent. Of the one before, {CANT_TELL}")
    lost.writes(answer())
    assert len(lost.cards()) == 1


def test_hz_finds_it_among_what_left(lost, post):
    pressed = stands(lost).decided
    chat, card = lost.cards()[0]
    [told] = lost.kernel.resolve(ChatService).recover(chat, card.id).actions
    assert (told.status, told.can_look) == ("done", False)
    assert (stands(lost).status, stands(lost).result) == ("done", "hz found it among the mails you sent.")
    [window] = post.looked
    assert window.since < pressed < window.until
    with pytest.raises(HeinzelError):
        lost.press(again=True)
    assert len(post.sent) == 1


def test_left_as_it_is_it_waits_no_more_and_stays_unknown(lost, post):
    assert lost.store.waiting() == {lost.session: 1}
    chat, card = lost.cards()[0]
    lost.kernel.resolve(ChatService).decline(chat, card.id)
    assert (stands(lost).status, stands(lost).settled, lost.store.waiting()) == ("uncertain", True, {})
    for press in (lost.press, lambda: lost.press(again=True)):
        with pytest.raises(HeinzelError):
            press()
    lost.writes(answer())
    assert (len(lost.cards()), len(post.sent)) == (1, 1)


def test_after_a_week_it_waits_no_more(lost, monkeypatch):
    real = _store.now
    monkeypatch.setattr(_store, "now", lambda: real() + timedelta(days=8))
    assert (stands(lost).status, stands(lost).settled, lost.store.waiting()) == ("uncertain", True, {})


# hz ended in the middle of a press ------------------------------------------------------------------------------------


@pytest.fixture
def cut(ada):
    """A card whose press was under way when hz ended."""
    ada.allow(MAILS)
    ada.writes(answer())
    chat, _ = ada.cards()[0]
    held = ada.store.load(chat)
    held.actions[0].status = "running"
    ada.store.save(held)
    return ada


def test_a_press_that_was_cut_off_says_that_nobody_knows(cut, post):
    assert (stands(cut).status, stands(cut).result, stands(cut).can_look) == ("uncertain", CANT_TELL, True)
    assert cut.store.waiting() == {cut.session: 1}
    cut.writes(answer())
    assert len(cut.cards()) == 1
    cut.press(0, again=True)
    assert (len(post.sent), stands(cut).status) == (1, "done")


def test_a_press_that_is_under_way_is_not_called_cut_off(ada, post):
    ada.allow(MAILS)
    ada.writes(answer())
    seen = []
    post.before = lambda: seen.append(stands(ada).status)
    ada.press()
    assert (seen, stands(ada).status) == (["running"], "done")


def test_the_mail_of_a_press_that_was_cut_off_can_be_looked_for_and_let_go(cut, post):
    chat, card = cut.cards()[0]
    cut.kernel.resolve(ChatService).recover(chat, card.id)
    assert stands(cut).status == "uncertain"
    cut.kernel.resolve(ChatService).decline(chat, card.id)
    assert (stands(cut).status, stands(cut).settled, post.sent) == ("uncertain", True, [])


# One mail, one answer ------------------------------------------------------------------------------------------------


def test_two_calls_at_once_leave_one_answer(ada, post, monkeypatch):
    """A model may call one tool twice in one answer; hz runs both at the same time."""
    ada.allow(MAILS)
    both, box = threading.Barrier(2, timeout=scaled(0.5)), {"open": True}
    real, first = _job_answers.whom_for, ada.model

    def slow(kernel, sign):  # the mailbox takes a moment
        found = real(kernel, sign)
        with suppress(threading.BrokenBarrierError):
            both.wait()
        return found

    def model(messages, info):
        if box.pop("open", False):
            ada.said.append("")
            return ModelResponse(parts=[ToolCallPart(*answer()), ToolCallPart(*answer(text="Dear Emma, no."))])
        return first(messages, info)

    ada.model = model
    monkeypatch.setattr(_job_answers, "whom_for", slow)
    ada.writes()
    assert [card.status for _, card in ada.cards()] == ["pending"]


@pytest.fixture
def two(ada):
    """Two Heinzels; each wrote an answer to the same mail."""
    other = Writer(ada.kernel)
    other.session = other.crud.new_chat("another", "Bea").session_id
    for each in (ada, other):
        each.allow(MAILS)
    ada.writes(answer())
    other.writes(answer(text="Dear Emma, no."), answer(BO, "Dear Bo, we do."))
    return ada, other


def test_a_second_answer_to_a_mail_says_the_first_and_goes_only_by_a_press_that_knows_it(two, post):
    ada, other = two
    assert stands(other, 0).before is None
    ada.press()
    first = stands(other, 0).before
    assert (first.at, first.text, first.sure) == (stands(ada).decided, YES_WE_ARE, True)
    assert stands(other, 1).before is None
    with pytest.raises(HeinzelError, match=r"This mail got an answer at .*\. This one was not sent"):
        other.press(0)
    assert (len(post.sent), stands(other, 0).status) == (1, "pending")
    other.press(0, again=True)
    assert (post.sent[-1][2], stands(other, 0).status) == ("Dear Emma, no.", "done")


def test_two_presses_at_the_same_moment_send_one(two, post):
    ada, other = two
    inside, go, refused = threading.Event(), threading.Event(), []

    def wait():
        inside.set()
        go.wait(scaled(30))

    def press():
        with ada.user.local("web-session"):
            ada.press()

    post.before = wait
    one = threading.Thread(target=press)
    one.start()
    assert inside.wait(scaled(30))
    try:
        other.press(0)
    except HeinzelError as exc:
        refused.append(str(exc))
    go.set()
    one.join(scaled(30))
    assert (len(post.sent), len(refused)) == (1, 1)


def test_a_card_whose_press_ended_before_anything_left_can_be_pressed_again(ada, post, monkeypatch):
    ada.allow(MAILS)
    ada.writes(answer())
    with monkeypatch.context() as cut:
        cut.setattr(ChatService, "_confirm_locked", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        cut.setattr(_answered, "_ended", lambda *_: None)
        with pytest.raises(KeyboardInterrupt):
            ada.press()
    assert (stands(ada).status, stands(ada).before) == ("pending", None)
    ada.press()
    assert (len(post.sent), stands(ada).status) == (1, "done")


@pytest.mark.parametrize(("leaves", "sure"), [(True, False), (False, None)])
def test_an_answer_that_was_lost_counts_and_one_that_surely_failed_does_not(two, post, leaves, sure):
    ada, other = two
    post.breaks, post.leaves = LOST if leaves else HeinzelError("Refused (403)."), leaves
    ada.press()
    before = stands(other, 0).before
    assert (before.sure if before else None) is sure


def test_the_list_of_answered_mails_keeps_no_word_and_no_address(two, post):
    two[0].press()
    kept = (two[0].store.root / ".answers.json").read_text()
    assert mail_sign("m1") in kept
    assert not [word for word in ("emma", 'm1"', "Saturday", "open") if word in kept.lower()]


def test_with_a_list_that_can_not_be_read_nothing_is_sent(two, post):
    (two[0].store.root / ".answers.json").write_text("{")
    with pytest.raises(HeinzelError, match="can't read which of your mails were answered, so nothing was sent"):
        two[0].press()
    assert (post.sent, stands(two[0]).status) == ([], "pending")


# The mailbox it leaves from ------------------------------------------------------------------------------------------


def of_two(make_kernel, private: Post, shop: Post, name: str):
    modes = {"read", "write"}
    return make_kernel(builtins=True, config=bound(name), private=private.module(modes), shop=shop.module(modes))


def test_an_old_card_does_not_go_out_from_another_mailbox(make_kernel):
    private, shop = Post("private"), Post("shop")
    before = of_two(make_kernel, private, shop, "private")
    with before.resolve(CurrentUser).local("cli"):
        ada = Writer(before)
        ada.allow(MAILS)
        ada.writes(answer())
        [(chat, card)] = ada.cards()
    assert (card.letter.mailbox, card.letter.more) == ("Private", [])
    after = of_two(make_kernel, private, shop, "shop")
    with after.resolve(CurrentUser).local("cli"):
        after.resolve(ChatService).confirm(chat, card.id, seen=card.shown)
        [now] = after.resolve(McpChatSessions).load(chat).actions
    assert (private.sent, shop.sent, now.status) == ([], [], "failed")
    assert "another mailbox now than the one on this card, so nothing was sent" in now.result


# Only a card ---------------------------------------------------------------------------------------------------------


def let(ada, name: str, module: str = "mail") -> OperationLet:
    return next(op for record, op in ada.kernel.lets(OperationLet) if (record.qualname, op.name) == (module, name))


def test_no_head_reaches_what_sends(ada):
    assert let(ada, "post-answer").heads == set()
    assert let(ada, "answer-in-sent").heads == set()
    assert "send-answer" not in {op.name for _, op in ada.kernel.lets(OperationLet)}


@pytest.mark.parametrize("by", ["cli", "api-bearer", "mcp-stdio", "daemon", "self-chat"])
def test_only_the_app_and_a_paired_device_send_it_though_others_may_read_the_card(ada, post, by):
    """The press is the person's, as the yes to a job is (ADR 0194, 6): having read the card is no press."""
    ada.allow(MAILS)
    ada.writes(answer())
    chat, card = ada.cards()[0]
    confirm = let(ada, "confirm", "system.runner.chat")
    who = CallIdentity(ada.user.principal(), by, "key-1", "hz-api", LOCAL_PERMISSIONS)
    for again in (False, True):
        with ada.user.using(who), pytest.raises(HeinzelError, match="only by you, on its card in the app"):
            ada.kernel.invoke(confirm, session=chat, action=card.id, seen=card.shown, again=again)
    assert (post.sent, stands(ada).status) == ([], "pending")


@pytest.mark.parametrize("by", ["web-session", "web-device"])
def test_the_press_in_the_app_or_on_a_paired_device_sends_it(ada, post, by):
    ada.allow(MAILS)
    ada.writes(answer())
    chat, card = ada.cards()[0]
    with ada.user.using(CallIdentity(ada.user.principal(), by, "key-1", "hz-web", LOCAL_PERMISSIONS)):
        ada.kernel.invoke(let(ada, "confirm", "system.runner.chat"), session=chat, action=card.id, seen=card.shown)
    assert (len(post.sent), stands(ada).status) == (1, "done")


def test_an_address_hz_can_not_write_to_makes_no_card_and_stands_in_no_log(ada, post, caplog):
    mail = came(3, "Ada", "Order", "Two loaves, please.")
    odd = Participant(name="Ada", email='"ada lovelace"@example.com')
    post.mails.append(mail.model_copy(update={"message": mail.message.model_copy(update={"sender": odd})}))
    ada.allow(MAILS)
    with caplog.at_level("DEBUG"):
        ada.writes(answer(mail_sign("m3"), "Dear Ada, they are ready."))
    assert ada.cards() == []
    assert "names an address hz can't write to" in ada.said[-1]
    assert "lovelace" not in f"{caplog.text}{ada.said}"
