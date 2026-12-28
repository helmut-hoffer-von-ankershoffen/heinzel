"""New mail as one list (`hz mail new`), through an adapter in memory: core ships none (ADR 0094)."""

import io
import time
from datetime import UTC, datetime, timedelta
from typing import ClassVar
from zoneinfo import ZoneInfo

import pytest
from rich.console import Console, RenderableType

from heinzel import (
    Config,
    Gathered,
    HeinzelError,
    Kernel,
    MailContent,
    MailMessage,
    Module,
    Participant,
    SourceFailure,
    Window,
)
from heinzel.kernel import CAPABILITIES
from heinzel.modules import mail as mail_module
from heinzel.modules.heinzel._job_reads import readable
from heinzel.modules.mail import render_new
from heinzel.modules.mail._models import BEGINNING, LISTED, OPENED, OPENING_SECONDS, NewMail
from heinzel.modules.mail._service import read_new
from heinzel.services.session._chat_policy import _result_text
from heinzel.spec._chat_tool_contracts import RESULT_LIMIT
from heinzel.spec._place import Asker, asking
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 25, 7, 0, tzinfo=UTC)
ADA = Participant(name="Ada Lovelace", email="ada@example.com")


class Mailbox:
    """A mailbox in memory that records what it was asked; `most` is how many mails it hands over at once."""

    mails: ClassVar[list[MailContent]] = []
    asked: ClassVar[list[str]] = []
    opened: ClassVar[list[str]] = []
    broken: ClassVar[set[str]] = set()
    most: ClassVar[int] = 1000

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        self.asked.append(query)
        found = [each.message for each in self.mails if window.since <= each.message.received_at < window.until]
        if len(found) > self.most:
            msg = f"The window holds more than {self.most} matching messages"
            raise HeinzelError(msg)
        return sorted(found, key=lambda message: message.received_at)

    def read(self, message: str) -> MailContent:
        self.opened.append(message)
        if message in self.broken:
            msg = "too large"
            raise HeinzelError(msg)
        return next(each for each in self.mails if each.message.id == message)


for _name in CAPABILITIES["mail"].methods:
    if not hasattr(Mailbox, _name):
        setattr(Mailbox, _name, lambda *_: pytest.fail("a list of new mail only reads"))


@pytest.fixture(autouse=True)
def _empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Mailbox, "mails", [])
    monkeypatch.setattr(Mailbox, "asked", [])
    monkeypatch.setattr(Mailbox, "opened", [])
    monkeypatch.setattr(Mailbox, "broken", set())
    monkeypatch.setattr(Mailbox, "most", 1000)


def printed(shown: RenderableType) -> str:
    console = Console(width=120, file=io.StringIO())
    console.print(shown)
    return console.file.getvalue()  # type: ignore[attr-defined] - the buffer above


def came(
    number: int, text: str = "Hello.", *, unread: bool = True, headers: dict[str, str] | None = None, **more
) -> None:
    """Mail `number`, which came that many hours before now."""
    fields = {
        "sender": ADA,
        "subject": f"Mail {number}",
        "recipients": [Participant(name="You")],
        "received_at": NOW - timedelta(hours=number),
    }
    labels = ["INBOX", "UNREAD"] if unread else ["INBOX"]
    message = MailMessage.model_validate({"id": f"m{number}", "labels": labels} | fields | more)
    Mailbox.mails.append(MailContent(message=message, text=text, headers=headers or {}))


def test_an_empty_list_says_since_when_on_the_clock_of_this_computer():
    """ "No mail" is false when only the last day was read, and the hour in another time zone is wrong."""
    found = read_new(Mailbox(), 13, NOW)
    since, now = (NOW - timedelta(hours=13)).astimezone(), NOW.astimezone()
    assert found.covers == (
        f"Your inbox from {since:%A, %d %B, %H:%M} to now, {now:%A, %H:%M}. Whether mail came before is not known."
    )
    assert found.since.utcoffset() == since.utcoffset()
    came(1)
    assert read_new(Mailbox(), 13, NOW).mails[0].received_at.utcoffset() == now.utcoffset()


def test_the_days_and_hours_of_mail_are_on_the_clock_of_whoever_asks(monkeypatch, make_kernel):
    """The Mac is one hour ahead of its person: at 23:30 their day is not over (ADR 0251)."""
    monkeypatch.setenv("TZ", "Europe/Madrid")
    time.tzset()
    try:
        came(1, received_at=datetime(2026, 12, 24, 23, 30, tzinfo=UTC))
        found = read_new(Mailbox(), 24, NOW, ZoneInfo("Europe/Lisbon"))
        assert found.covers.startswith("Your inbox from Thursday, 24 December, 07:00 to now, Friday, 07:00.")
        assert found.mails[0].day == "Thursday, 24 December"
        assert read_new(Mailbox(), 24, NOW).mails[0].day == "Friday, 25 December"

        module = Module("post", "A mailbox in memory.")
        module.provides("mail", modes={"read"}, hosts=["mail.invalid"])(Mailbox)
        config = Config(files=(), data={"capabilities": {"mail": "post"}})
        kernel: Kernel = make_kernel(builtins=True, post=module, config=config)
        came(2, received_at=datetime.now(UTC) - timedelta(hours=2))
        for asker, town in ((Asker("phone", screen="iphone-app", zone="Europe/Lisbon"), "Lisbon"), (None, "Madrid")):
            with asking(asker):  # nobody, as in a terminal: the clock of this Mac
                new = mail_module.new(Mailbox(), kernel, 24).mails[0]
                one = mail_module.show(Mailbox(), kernel, new.mail)
            for at in (new.received_at, one.received_at):
                assert at.utcoffset() == at.astimezone(ZoneInfo(f"Europe/{town}")).utcoffset()
    finally:
        monkeypatch.undo()
        time.tzset()


def test_says_who_wrote_about_what_and_how_it_begins_and_never_an_address():
    came(1, "Lunch tomorrow?\n\n> On Monday you wrote:\n> never mind\nAda")
    came(
        3, "Sale", unread=False, headers={"List-Id": "<news.example.org>"}, sender=Participant(email="no@shop.example")
    )
    came(5, sender=Participant(name="bob@example.net"), recipients=[ADA, ADA, ADA])
    came(30)
    found = read_new(Mailbox(), 24, NOW)
    assert [(each.sender, each.subject, each.unread, each.others, each.mailing_list) for each in found.mails] == [
        ("Ada Lovelace (example.com)", "Mail 1", True, 0, False),
        ("somebody at shop.example", "Mail 3", False, 0, True),
        ("somebody at example.net", "Mail 5", True, 2, False),
    ]
    assert found.mails[0].beginning == "Lunch tomorrow? Ada"
    assert (found.unread, found.left_out, found.warnings, found.since) == (2, 0, [], NOW - timedelta(hours=24))
    assert "@" not in found.model_dump_json()
    assert Mailbox.asked == ["label:INBOX"]  # the same question whatever a Heinzel has read before


def test_a_full_inbox_opens_what_is_unread_first_and_counts_the_rest():
    for number in range(LISTED + 7):
        came(number, "word " * 400, unread=number % 2 == 1, received_at=NOW - timedelta(minutes=number), url="u" * 60)
    found = read_new(Mailbox(), 24, NOW)
    assert (len(found.mails), found.left_out, found.unread) == (LISTED, 7, (LISTED + 7) // 2)
    opened = [each for each in found.mails if each.beginning]
    assert len(opened) == OPENED == len(Mailbox.opened)
    assert all(each.unread for each in opened)
    assert len(opened[0].beginning or "") <= BEGINNING
    assert len(found.model_dump_json()) < 20_000  # what a Heinzel's AI gets of one answer


def heard(found: NewMail) -> str:
    """What a Heinzel's AI gets of it, which may not be cut."""
    said = _result_text(found)
    assert len(said) <= RESULT_LIMIT
    return said


def test_an_ordinary_full_inbox_is_heard_whole():
    """Long subjects and web addresses leave less room for the first words, and take no mail away (review, H2)."""
    subject = "Re: Minutes of Tuesday's meeting and the open points for next week"
    link = "https://mail.example.com/mail/?authuser=somebody#all/18c2f0a9b7d6e5f4"
    for number in range(LISTED):
        came(number, 'He said "no". ' * 90, subject=f"{subject} no. {number}.", url=link)
    found = read_new(Mailbox(), 72, NOW)
    said = heard(found)
    assert (len(found.mails), found.left_out) == (LISTED, 0)
    assert all(f"no. {number}." in said for number in range(LISTED))
    assert len([each for each in found.mails if each.beginning]) == OPENED


@pytest.mark.parametrize("where", ["subject", "name", "both"])
def test_a_stranger_s_long_words_hide_no_other_mail(where):
    long = 'a@b.example "' * 1000
    for number in range(1, 39):
        came(
            number,
            long,
            subject=long if where != "name" else "Hi",
            sender=Participant(name="x" * 10_000 if where != "subject" else "Bo", email="bo@evil.example"),
            url="https://evil.example/" + "y" * 10_000,
            received_at=NOW - timedelta(minutes=number),
        )
    came(20, subject="Your appointment today was moved to 08:15")
    found = read_new(Mailbox(), 24, NOW)
    assert found.left_out + len(found.mails) == 39
    assert "moved to 08:15" in heard(found) or found.left_out > 0
    assert len(found.mails) > 30


def test_a_mailbox_that_opens_several_at_once_is_asked_once():
    class Quick(Mailbox):
        def read_several(self, messages: list[str], seconds: float) -> list[MailContent]:
            self.asked.append(f"{len(messages)} in {seconds:g} s")
            return [each for each in self.mails if each.message.id in messages and each.message.id != "m2"]

    for number in range(1, 4):
        came(number)
    found = read_new(Quick(), 24, NOW)
    assert (Mailbox.asked, Mailbox.opened) == (["label:INBOX", f"3 in {OPENING_SECONDS} s"], [])
    assert [each.beginning for each in found.mails] == ["Hello.", None, "Hello."]
    assert found.warnings == ["1 mail was not opened; sender and subject are listed."]


def test_too_much_for_the_mailbox_gives_the_newest_part_and_says_so():
    Mailbox.most = 3
    for number in range(1, 9):
        came(number)
    found = read_new(Mailbox(), 12, NOW)
    assert [each.subject for each in found.mails] == ["Mail 1", "Mail 2", "Mail 3"]
    assert found.warnings == [
        "Only the newest part of the 12 hours was read: The window holds more than 3 matching messages"
    ]
    Mailbox.most = 0
    with pytest.raises(HeinzelError, match="more than 0"):
        read_new(Mailbox(), 12, NOW)


def test_a_mail_that_cannot_be_opened_is_listed_all_the_same():
    came(1)
    came(2)
    Mailbox.broken = {"m1"}
    found = read_new(Mailbox(), 24, NOW)
    assert [each.beginning for each in found.mails] == [None, "Hello."]
    assert found.warnings == ["1 mail was not opened; sender and subject are listed."]


def test_a_slow_mailbox_gives_fewer_first_words_not_an_endless_wait(monkeypatch):
    came(1)
    came(2)
    monkeypatch.setattr("heinzel.modules.mail._service.OPENING_SECONDS", -1)
    found = read_new(Mailbox(), 24, NOW)
    assert (Mailbox.opened, [each.subject for each in found.mails]) == ([], ["Mail 1", "Mail 2"])
    assert found.warnings == ["2 mails were not opened; sender and subject are listed."]


class Together(Mailbox):
    """The same mailbox, which opens several mails in one go and leaves out those it can't open."""

    seconds: ClassVar[list[float]] = []

    def read_several(self, messages: list[str], seconds: float) -> list[MailContent]:
        self.seconds.append(seconds)
        found = [each for each in self.mails if each.message.id in messages and each.message.id not in self.broken]
        if not found:
            msg = "none of them could be opened"
            raise HeinzelError(msg)
        return found


def test_a_mailbox_that_opens_several_mails_in_one_go_is_asked_once(monkeypatch):
    monkeypatch.setattr(Together, "seconds", [])
    for number in (1, 2, 3):
        came(number, f"Words {number}")
    Mailbox.broken = {"m2"}
    found = read_new(Together(), 24, NOW)
    assert [each.beginning for each in found.mails] == ["Words 1", None, "Words 3"]
    assert found.warnings == ["1 mail was not opened; sender and subject are listed."]
    assert (Together.seconds, Mailbox.opened) == ([60], [])
    Mailbox.broken = {"m1", "m2", "m3"}
    assert read_new(Together(), 24, NOW).warnings == ["3 mails were not opened; sender and subject are listed."]


class Several(Together):
    """Mail of several mailboxes at once, of which one can't be read."""

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        failure = SourceFailure(source="Family", reason="its sign-in\nhas ended.")
        return Gathered(super().messages(query, window), [failure])


def test_mail_of_several_mailboxes_says_which_and_what_could_not_be_read():
    came(1, account="Private")
    came(2, account="Work")
    found = read_new(Several(), 24, NOW)
    assert [each.account for each in found.mails] == ["Private", "Work"]
    assert found.warnings == ["Family could not be read: its sign-in has ended."]
    shown = printed(render_new(found))
    assert "Account" in shown
    assert "Private" in shown
    assert "Family could not be read" in shown
    Mailbox.mails.clear()
    came(1)
    assert "Account" not in printed(render_new(read_new(Mailbox(), 24, NOW)))


@pytest.mark.parametrize(("adapter", "opened"), [(Mailbox, ["m1"]), (Together, [])])
def test_through_hz_a_mailbox_is_read_together_only_where_it_can(make_kernel, adapter, opened):
    module = Module("post", "A mailbox in memory.")
    module.provides("mail", modes={"read"}, hosts=["mail.invalid"])(adapter)
    kernel: Kernel = make_kernel(
        builtins=True, post=module, config=Config(files=(), data={"capabilities": {"mail": "post"}})
    )
    came(1, received_at=datetime.now(UTC) - timedelta(hours=1))
    answer = operate("cli", kernel, "mail.new")
    assert (answer.payload["mails"][0]["beginning"], Mailbox.opened) == ("Hello.", opened)


def test_a_run_may_read_it_and_without_a_mailbox_hz_says_how_to_connect_one(make_kernel):
    module = Module("post", "A mailbox in memory.")
    module.provides("mail", modes={"read"}, hosts=["mail.invalid"])(Mailbox)
    kernel: Kernel = make_kernel(
        builtins=True, post=module, config=Config(files=(), data={"capabilities": {"mail": "post"}})
    )
    assert "mail" in readable(kernel)
    came(1, received_at=datetime.now(UTC) - timedelta(hours=1), subject="[bold]Hi[/bold]")
    answer = operate("cli", kernel, "mail.new")
    assert (answer.status, answer.payload["mails"][0]["subject"]) == (0, "[bold]Hi[/bold]")
    none = operate("cli", make_kernel(builtins=True), "mail.new")
    assert none.status != 0
    assert "mail" in str(none.detail).lower()
