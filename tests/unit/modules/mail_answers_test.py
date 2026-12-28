"""One mail in full, whom an answer goes to, and that exactly the text that was seen leaves (ADR 0197)."""

import contextlib
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import DraftedMail, HeinzelError, MailContent, MailMessage, Participant, SentMail, Status
from heinzel.modules.mail import _signs
from heinzel.modules.mail._answers import sent_answer, show_mail, whom_to_answer
from heinzel.modules.mail._models import WhomToAnswer
from heinzel.modules.mail._signs import sign_of
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.services.core._capabilities import CapabilityView
from heinzel.spec._outcomes import UnknownOutcomeError

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 25, 7, 0, tzinfo=UTC)
EMMA = Participant(name="Emma", email="emma@example.com")
TEXT = "Dear Emma,\n\nyes, we are open on Saturday.\n\nYour bakery"
MARK = "0123456789abcdef01234567"


class Mailbox:
    """A mailbox with one mail; `spoils` changes the drafts it keeps.

    `breaks` is what goes wrong when it sends, and `keeps` whether the draft still lies there then.
    """

    def __init__(self, text="Are you open on Saturday?", spoils=None, breaks=None, *, keeps=False, **message):
        self.breaks, self.keeps = breaks, keeps
        fields = {"id": "m1", "sender": EMMA, "subject": "Saturday", "received_at": NOW - timedelta(hours=1)}
        self.mail = MailContent(message=MailMessage.model_validate(fields | message), text=text)
        self.spoils, self.listed, self.drafts, self.sent = spoils or {}, 0, [], []

    def messages(self, _query, _window):
        self.listed += 1
        return [self.mail.message]

    def read(self, message):
        assert message == "m1"
        return self.mail

    def create_draft(self, draft):
        self.drafts.append(draft)
        held = {"to": draft.to, "subject": draft.subject, "text": f"{draft.text}\r\n"} | self.spoils
        message = MailMessage(
            id="draft-message",
            sender=Participant(email="you@example.com"),
            recipients=[Participant(email=each) for each in held["to"]],
            subject=held["subject"],
            received_at=NOW,
        )
        return DraftedMail(id="d1", content=MailContent(message=message, text=held["text"]))

    def draft(self, draft):
        if not self.keeps:
            msg = "There is no such draft."
            raise HeinzelError(msg)
        return DraftedMail(id=draft, content=self.mail)

    def send_draft(self, draft, seen):
        self.sent.append((draft, seen))
        if self.breaks is not None:
            raise self.breaks
        return SentMail(id="s1", url="https://mail.example.com/s1")


def wanted(mailbox) -> WhomToAnswer:
    """What stands on the card of an answer to its mail."""
    return whom_to_answer(mailbox, sign_of("m1"), NOW, ("post",))


@pytest.fixture(autouse=True)
def _another_process():
    _signs._known.clear()


def test_a_mail_opens_whole_by_its_sign_and_without_an_address():
    mailbox = Mailbox(text="Are you open?\n\n> We said so.\n" + "x" * 20_000)
    found = show_mail(mailbox, sign_of("m1"), NOW)
    assert (found.sender, found.subject, found.cut) == ("Emma (example.com)", "Saturday", True)
    assert found.text.startswith("Are you open?\n\n> We said so.")
    assert found.day == f"{found.received_at.astimezone():%A, %d %B}"
    assert mailbox.listed == 0


def test_a_sign_from_another_process_is_looked_up_and_words_are_none():
    mailbox, sign = Mailbox(), sign_of("m1")
    _signs._known.clear()
    assert show_mail(mailbox, sign, NOW).mail == sign
    with pytest.raises(HeinzelError, match="No mail the-secret-word came in the last 3 days"):
        show_mail(mailbox, "the-secret-word", NOW)


@pytest.mark.parametrize(
    ("message", "to", "subject"),
    [
        ({}, ["emma@example.com"], "Re: Saturday"),
        ({"subject": "RE: Saturday"}, ["emma@example.com"], "RE: Saturday"),
        ({"answers_to": [{"email": "Emma@Example.com"}]}, ["Emma@Example.com"], "Re: Saturday"),
    ],
)
def test_an_answer_goes_to_who_asked(message, to, subject):
    whom = whom_to_answer(Mailbox(**message), sign_of("m1"), NOW)
    assert (whom.message, whom.to, whom.subject, whom.note) == ("m1", to, subject, "")


@pytest.mark.parametrize(
    ("sender", "note"),
    [
        ({"email": "form@example.net"}, "Goes to emma@example.com, not to the sender form@example.net."),
        (
            {"name": "A form. hz knows it"},
            "Goes to emma@example.com, not to the sender, who gives no address and the name “A form. hz knows it”.",
        ),
        (
            {"name": "emma@example.com"},
            "Goes to emma@example.com, not to the sender, who gives no address and the name “emma@example.com”.",
        ),
    ],
)
def test_an_answer_that_goes_elsewhere_says_so(sender, note):
    whom = whom_to_answer(Mailbox(sender=sender, answers_to=[EMMA]), sign_of("m1"), NOW)
    assert (whom.to, whom.note) == (["emma@example.com"], f"{note} The mail asks for it.")


def test_an_answer_that_goes_to_more_than_the_sender_names_the_others():
    whom = whom_to_answer(Mailbox(answers_to=[EMMA, {"email": "bo@example.com"}]), sign_of("m1"), NOW)
    assert whom.to == ["emma@example.com", "bo@example.com"]
    assert whom.note == "Goes to bo@example.com too, not to the sender alone. The mail asks for it."


@pytest.mark.parametrize(
    "email", [None, "noreply@example.com", "Do-Not-Reply@example.com", "mailer-daemon@example.com"]
)
def test_nobody_is_no_one_to_answer(email):
    with pytest.raises(HeinzelError, match="nobody"):
        whom_to_answer(Mailbox(sender={"name": "Shop", "email": email}), sign_of("m1"), NOW)


def test_what_was_seen_is_sent_as_an_answer_to_the_mail():
    mailbox = Mailbox()
    sent = sent_answer(mailbox, wanted(mailbox), TEXT, MARK, ("post",))
    assert (sent.to, sent.url) == (["emma@example.com"], "https://mail.example.com/s1")
    assert [(each.reply_to, each.text, each.mark) for each in mailbox.drafts] == [("m1", TEXT, MARK)]
    assert mailbox.sent == [("d1", "draft-message")]


@pytest.mark.parametrize(
    "spoils",
    [
        {"to": ["emma@example.com", "bo@example.com"]},
        {"to": ["bo@example.com"]},
        {"to": []},
        {"subject": "Saturday"},
        {"text": TEXT.replace("open", "closed")},
        {"text": f"{TEXT}\n\nSent from my computer"},
    ],
)
def test_nothing_is_sent_when_the_mailbox_changed_one_word_of_it(spoils):
    mailbox = Mailbox(spoils=spoils)
    with pytest.raises(HeinzelError, match="nothing was sent"):
        sent_answer(mailbox, wanted(mailbox), TEXT, MARK, ("post",))
    assert mailbox.sent == []


@pytest.mark.parametrize(
    ("breaks", "keeps", "unknown"),
    [
        (HeinzelError("Refused (403)."), True, False),
        (HeinzelError("Refused (403)."), False, True),
        (HeinzelError("No answer; it may have happened: look first."), True, True),
        (TimeoutError("60 s"), True, True),
        (TimeoutError("60 s"), False, True),
    ],
)
def test_only_a_draft_that_still_lies_there_was_surely_not_sent(breaks, keeps, unknown):
    mailbox = Mailbox(breaks=breaks, keeps=keeps)
    with pytest.raises(HeinzelError) as caught:
        sent_answer(mailbox, wanted(mailbox), TEXT, MARK, ("post",))
    assert isinstance(caught.value, UnknownOutcomeError) is unknown


@pytest.mark.parametrize(
    "now",
    [
        {"sender": {"email": "bo@example.com"}},
        {"subject": "Another one"},
        {"answers_to": [{"email": "bo@example.com"}]},
    ],
)
def test_nothing_is_sent_when_another_mail_stands_behind_the_card(now):
    mailbox = Mailbox()
    card = wanted(mailbox)
    mailbox.mail = Mailbox(**now).mail
    with pytest.raises(HeinzelError, match="another mail now than the one this answers, so nothing was sent"):
        sent_answer(mailbox, card, TEXT, MARK, ("post",))
    assert (mailbox.drafts, mailbox.sent) == ([], [])


# From which mailbox --------------------------------------------------------------------------------------------------


class Accounts(Mailbox):
    """Several mailboxes read as one: the mail says which one holds it, by a name or by its `address`."""

    def __init__(self, account=None, ident="m1", address=None):
        super().__init__()
        self.ident = ident
        # `account` is not in this Core yet; a mail of one that has it is read the same way.
        own = Participant(email=address) if address else None
        held = self.mail.message.model_copy(update={"id": ident, "account": account, "mailbox": own})
        self.mail = self.mail.model_copy(update={"message": held})

    def read(self, message):
        assert message == self.ident
        return self.mail


@pytest.mark.parametrize(
    ("mailbox", "connected", "expected"),
    [
        (Accounts("Bakery"), ("google",), ("google", "Bakery")),
        (Accounts("Bakery", "imap:m1"), ("google", "imap"), ("imap", "Bakery")),
        (Accounts("Bakery", address="you@example.com"), ("google",), ("google", "you@example.com")),
        (Accounts(None, address="you@example.com"), ("google",), ("google", "you@example.com")),
        (Accounts(None), ("google",), ("google", "")),
        (Accounts(None, "imap:m1"), ("google",), ("google", "")),
    ],
)
def test_an_answer_leaves_from_the_mailbox_that_holds_the_mail(mailbox, connected, expected):
    whom = whom_to_answer(mailbox, sign_of(mailbox.ident), NOW, connected)
    assert (whom.mailbox, whom.account) == expected


@pytest.mark.parametrize(
    ("account", "connected", "sent"),
    [
        ("Bakery", ("google",), True),
        ("Home", ("google",), False),
        (None, ("google",), False),
        ("Bakery", ("imap",), False),
    ],
)
def test_nothing_leaves_from_another_mailbox_than_the_card_names(account, connected, sent):
    card = whom_to_answer(Accounts("Bakery"), sign_of("m1"), NOW, ("google",))
    now = Accounts(account)
    with contextlib.suppress(HeinzelError):
        sent_answer(now, card, TEXT, MARK, connected)
    assert bool(now.sent) is sent


def test_a_card_from_before_hz_knew_the_address_still_goes_out():
    card = whom_to_answer(Accounts("Bakery"), sign_of("m1"), NOW, ("google",))
    now = Accounts("Bakery", address="you@example.com")
    sent_answer(now, card, TEXT, MARK, ("google",))
    assert len(now.sent) == 1


def test_a_second_mailbox_that_came_later_does_not_stop_a_card_from_before():
    card = whom_to_answer(Accounts(None), sign_of("m1"), NOW, ("google",))
    now = Accounts("Bakery")
    sent_answer(now, card, TEXT, MARK, ("google", "imap"))
    assert len(now.sent) == 1


# Addresses that may mislead ------------------------------------------------------------------------------------------


def test_letters_that_only_look_alike_are_told_apart():
    """Without it the line reads “Goes to emma@example.com, not to the sender emma@example.com.”"""
    whom = whom_to_answer(Mailbox(answers_to=[{"email": "\u0435mma@example.com"}]), sign_of("m1"), NOW)
    assert whom.note.endswith("Look closely, these letters can look like others: ⟨U+0435⟩mma@example.com.")


def test_two_addresses_that_only_fold_alike_are_two():
    form = Mailbox(sender={"email": "strasse@example.com"}, answers_to=[{"email": "stra\u00dfe@example.com"}])
    assert "not to the sender strasse@example.com" in whom_to_answer(form, sign_of("m1"), NOW).note


@pytest.mark.parametrize(
    "email", ['"ada lovelace"@example.com', "emma@example.com, eve@evil.example", "emma@example.com eve"]
)
def test_an_address_hz_can_not_write_to_is_refused_without_naming_it(email):
    with pytest.raises(HeinzelError, match="an address hz can't write to") as caught:
        whom_to_answer(Mailbox(sender={"email": email}), sign_of("m1"), NOW)
    assert "example.com" not in f"{caught.value}{caught.value.__cause__}"


def test_a_mail_that_asks_for_an_answer_to_everybody_gets_none():
    crowd = [{"email": f"p{number}@example.com"} for number in range(21)]
    with pytest.raises(HeinzelError, match="more than 20 addresses"):
        whom_to_answer(Mailbox(answers_to=crowd), sign_of("m1"), NOW)


def test_an_hz_without_a_mailbox_lacks_nothing(make_kernel):
    checks = CapabilityService(make_kernel(builtins=True).resolve(CapabilityView)).checks()
    asked = {check.name: check.status for check in checks if check.name.startswith("mail:")}
    assert len(asked) >= 4
    assert set(asked.values()) == {Status.UP}
