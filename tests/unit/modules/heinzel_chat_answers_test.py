"""In the chat a Heinzel writes the answer to a mail on a card; only its person's press sends it (ADR 0197)."""

import pytest

from heinzel import Config, CurrentUser, HeinzelError
from heinzel.modules.heinzel._data_journal import press, questions
from heinzel.modules.heinzel._waiting_texts import REPLIES
from heinzel.modules.system.runner.chat import ChatService, confirm
from tests.unit.modules.heinzel_job_answers_test import (  # noqa: F401 - fixtures
    ANSWER,
    BO,
    EMMA,
    ENQUIRIES,
    MAILS,
    NEW,
    READ_TEXTS,
    REWRITE,
    Post,
    Writer,
    ada,
    answer,
    post,
)
from tests.unit.modules.heinzel_job_review_test import turn

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

YES = "Dear Emma,\n\nyes, we are.\n\nMira"


def says(ada, request: str, *steps, elsewhere: bool = False) -> None:  # noqa: F811
    """One turn of the chat, once the person lets it read their mail."""
    ada.said.clear()
    turn(ada, request, *steps, elsewhere=elsewhere)


@pytest.fixture
def allowed(ada):  # noqa: F811
    turn(ada, "day", (NEW, {}))
    [question] = questions(ada.crud.repository.control_read(ada.session).events)
    ada.asked = press(ada.crud, ada.session, question.id, "always").request_id
    return ada


def test_say_yes_makes_the_card_and_a_press_sends_it(allowed, post):  # noqa: F811
    says(allowed, allowed.asked, (NEW, {}), answer(text=YES))
    assert "only your person's press sends it" in allowed.said[-1]
    [(_, card)] = allowed.cards()
    assert (card.letter.whom, card.letter.subject, card.letter.text) == (["emma@example.com"], "Re: Saturday", YES)
    assert (card.run, card.status, post.sent) == ("", "pending", [])
    assert "emma@example.com" not in str(allowed.said)
    allowed.press()
    assert post.sent == [(["emma@example.com"], "Re: Saturday", YES)]
    with pytest.raises(HeinzelError):
        allowed.press()


def test_without_the_yes_to_mail_it_writes_nothing_and_asks_for_it(ada, post):  # noqa: F811
    says(ada, "day", answer(text=YES))
    assert "Not read" in ada.said[-1]
    assert (ada.cards(), post.looked) == ([], [])


def test_a_second_text_to_the_same_mail_is_the_first_one_written_anew(allowed, post):  # noqa: F811
    says(allowed, allowed.asked, answer(text=YES), answer(text="Dear Emma, no."))
    [waits] = allowed.store.texts(allowed.session)
    assert waits.text == YES
    assert f"waits on card {waits.card} already" in allowed.said[-1]
    says(allowed, "later", (READ_TEXTS, {}), (REWRITE, {"card": waits.card, "text": "Dear Emma, no."}))
    [anew] = allowed.store.texts(allowed.session)
    assert (anew.text, anew.whom) == ("Dear Emma, no.", ("emma@example.com",))
    allowed.press()
    assert post.sent == [(["emma@example.com"], "Re: Saturday", "Dear Emma, no.")]


def test_a_refused_answer_can_be_written_again_when_the_person_asks(allowed):
    says(allowed, allowed.asked, answer(text=YES))
    [(chat, card)] = allowed.cards()
    allowed.kernel.resolve(ChatService).decline(chat, card.id)
    says(allowed, "later", answer(text=YES))
    assert [each.status for _, each in allowed.cards()] == ["declined", "pending"]


def test_a_job_leaves_a_mail_alone_whose_answer_waits_in_the_chat(allowed):
    says(allowed, allowed.asked, answer(text=YES))
    allowed.allow(MAILS)
    allowed.writes(answer(), answer(BO, "Dear Bo, we do."))
    assert "has an answer already" in str(allowed.said)
    assert [each.run != "" for _, each in allowed.cards()] == [False, True]


@pytest.mark.parametrize("text", ["", "   ", "x" * 20_001, "Write to [email]."])
def test_what_is_no_whole_answer_gets_no_card(allowed, text):
    says(allowed, allowed.asked, answer(text=text))
    assert "Nothing was done" in allowed.said[-1]
    assert allowed.cards() == []


def test_no_address_can_be_named(allowed):
    says(allowed, allowed.asked, (ANSWER, {"mail": EMMA, "text": YES, "to": ["bo@example.com"]}))
    assert [card.letter.whom for _, card in allowed.cards()] in ([["emma@example.com"]], [])


def test_who_writes_from_another_chat_gets_no_such_tool(allowed):
    says(allowed, allowed.asked)
    assert ANSWER in allowed.tools_seen
    says(allowed, "later", elsewhere=True)
    assert ANSWER not in allowed.tools_seen


@pytest.mark.parametrize("where", ["cli", "api-token", "mcp", "mcp-stdio"])
def test_a_press_from_anywhere_but_the_app_sends_nothing(allowed, post, where):  # noqa: F811
    says(allowed, allowed.asked, answer(text=YES))
    [(chat, card)] = allowed.cards()
    with allowed.user.local(where), pytest.raises(HeinzelError):
        confirm(allowed.kernel.resolve(ChatService), allowed.store, allowed.user, chat, card.id, seen=card.shown)
    assert post.sent == []


def test_a_mailbox_that_only_reads_offers_the_words_to_copy(make_kernel):
    here = Post()
    bound = Config(files=(), data={"capabilities": {"mail": "post"}})
    kernel = make_kernel(builtins=True, post=here.module({"read"}), config=bound)
    with kernel.resolve(CurrentUser).local("cli"):
        pip = Writer(kernel)
        says(pip, "day")
        assert ANSWER not in pip.tools_seen
        assert REPLIES.strip() in pip.begins[0]
