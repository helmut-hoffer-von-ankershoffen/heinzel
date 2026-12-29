"""Two connectors hold one person's mail: one that is missing or only reads takes nothing from the other (ADR 0200)."""

import contextlib

import pytest

from heinzel import Config, CurrentUser, Grant, GrantStatus, SignInAccount, SignInStatus
from heinzel.kernel import CapabilityView, Requirement
from heinzel.modules.heinzel._data_journal import press, questions
from heinzel.spec._mail_signs import mail_sign
from heinzel.testing.heads import operate
from tests.unit.modules.heinzel_job_answers_test import ANSWER, MAILS, NEW, Post, Writer, answer
from tests.unit.modules.heinzel_job_review_test import turn

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

READS, WRITES = {"read"}, {"read", "write"}
LETS = Grant(id="read", title="Read", explanation="Reads your mail.", capability="mail", modes=["read"])
ONLY_READS = "Nothing was done: hz may only read the mail in Spare, so no answer can go out from there."


@pytest.fixture
def two(make_kernel, monkeypatch):
    """A Heinzel of somebody whose mail is bound to `order`, with a made-up mailbox for each of `modes`."""
    monkeypatch.setattr("heinzel.modules.heinzel._job_sources._SAID", {})

    def made(order: list[str], sign_in=None, **modes: set[str]) -> tuple[Writer, dict[str, Post]]:
        posts = {name: Post(name) for name in modes}
        modules = {name: post.module(modes[name]) for name, post in posts.items()}
        if sign_in is not None:
            modules["post"].sign_in(grants=[LETS])(lambda: sign_in)
        config = Config(files=(), data={"capabilities": {"mail": order}})
        kernel = make_kernel(builtins=True, config=config, **modules)
        here.enter_context(kernel.resolve(CurrentUser).local("cli"))
        return Writer(kernel), posts

    with contextlib.ExitStack() as here:
        yield made


def asked(ada: Writer) -> str:
    """The question of a turn that wanted to read the mail."""
    turn(ada, "day", (NEW, {}))
    [question] = questions(ada.crud.repository.control_read(ada.session).events)
    return question.id


def reads(ada: Writer, *steps) -> None:
    """A turn with `steps`, once the person let it always read their mail."""
    message = press(ada.crud, ada.session, asked(ada), "always")
    ada.said.clear()
    turn(ada, message.request_id, *steps)


@pytest.mark.parametrize("order", [["post", "gone"], ["gone", "post"]])
def test_a_missing_connector_is_named_and_the_mail_of_the_other_is_read(two, order):
    """The one that is missing may stand first: it is the default of what names no mail."""
    ada, _ = two(order, post=READS)
    new = operate("cli", ada.kernel, "mail.new", hours=72).payload
    assert [mail["account"] for mail in new["mails"]] == ["Post", "Post"]
    [warning] = new["warnings"]
    assert warning.startswith("Gone could not be read: ")
    reads(ada, (NEW, {"hours": 72}))
    [heard] = [said for said in ada.said if "Saturday" in said]
    assert "Cake" in heard
    assert "Gone could not be read" in heard


@pytest.mark.parametrize("order", [["post", "spare"], ["spare", "post"]])
def test_what_serves_is_the_first_that_can(two, order):
    ada, _ = two(order, post=WRITES, spare=READS)
    view = ada.kernel.resolve(CapabilityView)
    assert view.serves(Requirement.parse("mail:read")) == (order[0], None)
    assert view.serves(Requirement.parse("mail:write")) == ("post", None)


def test_when_none_can_the_first_says_why(two):
    ada, _ = two(["spare", "post"], post=READS, spare=READS)
    view = ada.kernel.resolve(CapabilityView)
    assert view.serves(Requirement.parse("mail:write")) == ("spare", "spare serves only read, not write")


@pytest.mark.parametrize("order", [["post", "spare"], ["spare", "post"]])
def test_an_answer_no_mailbox_can_send_gets_no_card(two, order):
    """The tool is there for the mailbox that can, whichever stands first; for the other one it says why not."""
    ada, posts = two(order, post=WRITES, spare=READS)
    reads(ada, (NEW, {}), answer(mail_sign("spare:m1")), answer(mail_sign("post:m1")))
    assert ANSWER in ada.tools_seen
    assert any(ONLY_READS in said for said in ada.said)
    [(_, card)] = ada.cards()
    assert card.letter.mailbox.startswith("Post")
    ada.press()
    assert (len(posts["post"].sent), posts["spare"].sent) == (1, [])


def test_a_run_writes_no_such_answer_either(two):
    ada, _ = two(["post", "spare"], post=WRITES, spare=READS)
    ada.allow(MAILS)
    ada.writes((NEW, {}), answer(mail_sign("spare:m1")))
    assert any(ONLY_READS in said for said in ada.said)
    assert ada.cards() == []


class SignIn:
    """The sign-in of a connector with two accounts; that of Family has ended."""

    def accounts(self) -> list[SignInAccount]:
        return [SignInAccount(name="Work", first=True), SignInAccount(name="Family")]

    def for_account(self, name: str) -> "SignIn":
        one = SignIn()
        lets = GrantStatus(grant=LETS, state="granted", needed=False)
        one.status = lambda **_: SignInStatus(signed_in=name != "Family", grants=[lets])
        return one

    def status(self, **_) -> SignInStatus:
        return SignInStatus(signed_in=True)


def shown(ada: Writer) -> dict:
    """The one question as the page in the chat gets it."""
    [question] = operate("web", ada.kernel, "heinzel.data-rights", session_id=ada.session).payload["questions"]
    return question


def test_the_question_in_the_chat_names_every_account_and_the_one_that_is_signed_out(two):
    ada, _ = two(["post"], SignIn(), post=READS)
    with ada.user.local("web-session"):
        asked(ada)
        source = shown(ada)["source"]
    assert source["accounts"] == ["Work", "Family"]
    assert source["partly"] == "You are not signed in to Family. Sign in there in Settings."


def test_the_question_in_the_chat_names_every_connector(two):
    ada, _ = two(["gone", "post", "spare"], post=READS, spare=READS)
    with ada.user.local("web-session"):
        asked(ada)
        source = shown(ada)["source"]
    assert (source["provider"], source["beside"]) == ("post", ["spare"])
    assert source["partly"] == "Gone can't be reached for your mail. Look in Settings."
