"""hz says "It was sent." only when it finds its own mark in the folder the server marks as Sent (ADR 0197)."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError, Participant
from heinzel.modules.system.runner.chat import ChatService
from heinzel.spec._in_sent import card_mark
from heinzel.spec._mail_signs import mail_sign
from tests.unit.modules.heinzel_job_answers_test import MAILS, YES_WE_ARE, Post, Writer, answer
from tests.unit.modules.heinzel_job_answers_twice_test import CANT_TELL, LOST, bound, stands
from tests.unit.modules.heinzel_job_helga_test import came

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def post():
    return Post()


@pytest.fixture
def ada(make_kernel, post):
    kernel = make_kernel(builtins=True, post=post.module({"read", "write"}), config=bound())
    with kernel.resolve(CurrentUser).local("cli"):
        yield Writer(kernel)


def lose(ada, post) -> None:
    """Write an answer and press it; it leaves, and hz does not hear of it."""
    ada.allow(MAILS)
    ada.writes(answer())
    post.breaks = LOST
    ada.press()
    post.breaks = None


def look(ada, number: int = -1):
    chat, card = ada.cards()[number]
    ada.kernel.resolve(ChatService).recover(chat, card.id)
    return stands(ada, number)


def changed(mail, headers=None, **message):
    return mail.model_copy(
        update={
            "message": mail.message.model_copy(update=message),
            "headers": mail.headers if headers is None else headers,
        }
    )


# Its own mark --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "puts",
    [
        {},
        {"message-id": "<CAx7@mail.example>"},  # a server that gives every mail its own Message-ID
        {"x-request-id": ""},  # one that drops what it does not know
    ],
)
def test_one_of_its_two_marks_is_enough(ada, post, puts):
    post.puts = puts
    lose(ada, post)
    card = look(ada)
    assert (card.status, card.in_sent, card.result) == ("done", None, "hz found it among the mails you sent.")


def test_the_marks_say_nothing_of_the_card_and_each_card_has_its_own(ada, post):
    ada.allow(MAILS)
    ada.writes(answer(), answer(mail_sign("m2"), "Dear Bo, we do."))
    ada.press(0)
    ada.press(1)
    marks = [each.headers["x-request-id"] for each in post.out]
    assert len(set(marks)) == 2
    cards = ada.cards()
    assert marks == [card_mark(chat, action.id) for chat, action in cards]
    assert not [each for each in marks for chat, _ in cards if chat in each]


@pytest.mark.parametrize("card", ["a1", "a2"])
def test_a_mark_shows_neither_its_chat_nor_its_card_at_any_place(card):
    """A card's id is two letters that any digest may have by chance: only one that always stands there tells of it."""
    chats = [f"{number:016x}" for number in range(64)]
    marks = [card_mark(chat, card) for chat in chats]
    assert not [mark for chat, mark in zip(chats, marks, strict=True) if chat in mark]
    assert all(len(set(place)) > 1 for place in zip(*marks, strict=True))


def _by_hand(mail):
    return changed(mail, headers={"message-id": "<1@post.example>"})


@pytest.mark.parametrize(
    "other",
    [
        _by_hand,
        lambda mail: changed(mail, sent=False, labels=["Sent"]),
        lambda mail: changed(mail, sent=False, labels=["Drafts"]),
        lambda mail: changed(mail, sent=False, labels=["INBOX"]),
        lambda mail: changed(mail, headers={**mail.headers, "x-request-id": "0" * 24, "message-id": "<0@post>"}),
    ],
    ids=["the same words by hand", "a folder only called Sent", "a draft", "the inbox", "another card's mark"],
)
def test_nothing_else_is_a_proof(ada, post, other):
    lose(ada, post)
    post.out = [other(post.out[0])]
    card = look(ada)
    assert (card.status, card.can_look) == ("uncertain", True)
    assert card.result.startswith("hz can't tell whether this was sent.")


def test_the_same_words_to_the_same_person_for_another_mail_are_another_answer(ada, post):
    """Emma wrote twice under one subject, and both get "Yes."; only the second one left."""
    post.mails.append(changed(came(3, "Emma", "Saturday", "And with your dog?"), sent=False))
    ada.allow(MAILS)
    ada.writes(answer(text="Yes."), answer(mail_sign("m3"), "Yes."))
    post.breaks, post.leaves = LOST, False
    ada.press(0)
    post.breaks, post.leaves = None, True
    ada.press(1)
    assert (len(post.sent), stands(ada, 1).status) == (1, "done")
    assert look(ada, 0).status == "uncertain"


# What the person judges by -------------------------------------------------------------------------------------------


def test_without_the_mark_the_card_lists_what_went_out_since_the_press(ada, post):
    lose(ada, post)
    pressed = stands(ada).decided
    own = _by_hand(post.out[0])
    offer = changed(
        own,
        id="s7",
        subject="Re: Offer",
        recipients=[Participant(name="Ada", email="ada@example.com"), Participant(email="bo@example.com")],
        received_at=pressed + timedelta(minutes=2),
    )
    before = changed(own, id="s8", subject="Long ago", received_at=pressed - timedelta(hours=1))
    post.out = [offer, own, before]
    card = look(ada)
    assert (card.status, card.result) == ("uncertain", "hz can't tell whether this was sent.")
    assert (card.in_sent.found, card.in_sent.sees, card.in_sent.more) == (False, True, 0)
    assert [(each.whom, each.subject) for each in card.in_sent.since] == [
        (["emma@example.com"], "Re: Saturday"),
        (["Ada", "bo@example.com"], "Re: Offer"),
    ]
    assert card.in_sent.since[1].at == pressed + timedelta(minutes=2)


def test_the_list_is_short_and_has_those_to_the_same_person_first(ada, post):
    lose(ada, post)
    own = _by_hand(post.out[0])
    to_others = [changed(own, id=f"s{n}", recipients=[Participant(email=f"p{n}@example.com")]) for n in range(20, 32)]
    post.out = [*to_others, own]
    found = look(ada).in_sent
    assert (len(found.since), found.more) == (10, 3)
    assert ["emma@example.com"] in [each.whom for each in found.since]


@pytest.mark.parametrize("left", [True, False])
def test_a_mailbox_that_marks_nothing_as_sent_is_no_proof_that_nothing_left(ada, post, left):
    lose(ada, post)
    post.out = [changed(post.out[0], sent=None)] if left else []
    post.mails = [changed(each, sent=None) for each in post.mails]
    card = look(ada)
    assert (card.status, card.result) == ("uncertain", CANT_TELL)
    assert (card.in_sent.sees, card.in_sent.since) == (False, [])


def test_nothing_new_in_the_sent_folder_is_said_as_such(ada, post):
    lose(ada, post)
    post.out = []
    card = look(ada)
    assert (card.in_sent.sees, card.in_sent.since, card.looked is not None) == (True, [], True)


def test_one_of_several_mailboxes_that_can_not_be_read_makes_no_empty_list(ada, post, monkeypatch):
    lose(ada, post)
    post.out = []

    class Partly(list):
        failures = (SimpleNamespace(source="Bakery", reason="No sign-in."),)

    monkeypatch.setattr(post.box, "messages", lambda *_: Partly())
    with pytest.raises(HeinzelError, match="Bakery could not be read now, so hz can't tell what was sent"):
        look(ada)
    assert (stands(ada).status, stands(ada).in_sent) == ("uncertain", None)


def test_let_go_the_card_keeps_nothing_of_other_mails(ada, post):
    lose(ada, post)
    post.out = [_by_hand(post.out[0])]
    assert look(ada).in_sent.since
    chat, card = ada.cards()[0]
    ada.kernel.resolve(ChatService).decline(chat, card.id)
    assert stands(ada).in_sent is None
    assert YES_WE_ARE in stands(ada).letter.text


# A press counts for the card as it was seen --------------------------------------------------------------------------


@pytest.fixture
def three(ada):
    """Three Heinzels; each wrote an answer to the same mail."""
    heinzels = [ada]
    for name in ("Bea", "Cyd"):
        one = Writer(ada.kernel)
        one.session = one.crud.new_chat(name, name).session_id
        heinzels.append(one)
    for one in heinzels:
        one.allow(MAILS)
        one.writes(answer(text=f"From {one.session}"))
    return heinzels


def test_a_press_that_saw_another_first_answer_sends_nothing(three, post):
    first, second, third = three
    first.press()
    seen = stands(third).shown
    second.press(again=True)
    with pytest.raises(HeinzelError, match="This card changed since you saw it, so nothing was done"):
        third.press(again=True, seen=seen)
    assert (len(post.sent), stands(third).status) == (2, "pending")
    third.press(again=True)
    assert len(post.sent) == 3


def test_a_card_that_is_unsure_says_that_its_mail_got_another_answer_meanwhile(three, post):
    first, second, _ = three
    post.breaks = LOST
    first.press()
    post.breaks, seen = None, stands(first).shown
    second.press(again=True)
    assert stands(first).before.sure is True
    with pytest.raises(HeinzelError, match="changed since you saw it"):
        first.press(again=True, seen=seen)
    assert len(post.sent) == 2


def test_a_press_on_an_answer_says_which_card_it_saw(ada, post):
    ada.allow(MAILS)
    ada.writes(answer())
    chat, card = ada.cards()[0]
    with pytest.raises(HeinzelError, match="only by you, on its card in the app"):
        ada.kernel.resolve(ChatService).confirm(chat, card.id)
    assert (post.sent, stands(ada).status) == ([], "pending")


# The list of answered mails breaks -----------------------------------------------------------------------------------


def test_a_mail_that_was_found_is_told_as_sent_though_the_list_can_not_be_read(ada, post):
    lose(ada, post)
    (ada.store.root / ".answers.json").write_text("{")
    card = look(ada)
    assert (len(post.sent), card.status, card.result) == (1, "done", "hz found it among the mails you sent.")


@pytest.mark.parametrize(("breaks", "status"), [(None, "done"), (LOST, "uncertain")])
def test_a_list_that_breaks_while_a_mail_leaves_makes_no_error_of_it(ada, post, breaks, status):
    ada.allow(MAILS)
    ada.writes(answer())
    kept = ada.store.root / ".answers.json"
    post.before, post.breaks = lambda: kept.write_text("{"), breaks
    assert ada.press().actions[-1].status == status
    assert len(post.sent) == 1
