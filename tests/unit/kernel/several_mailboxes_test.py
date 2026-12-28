"""Mail from several connectors at once (ADR 0200): one list by time, ids that name their connector, who writes."""

from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest

from heinzel import (
    Config,
    DraftedMail,
    Gathered,
    HeinzelError,
    Kernel,
    Mail,
    MailContent,
    MailDraft,
    MailLabels,
    MailMessage,
    MailThread,
    Module,
    NotSupportedError,
    OperationLet,
    Participant,
    SentMail,
    SourceFailure,
    Window,
)
from heinzel.kernel import CAPABILITIES
from heinzel.kernel._bindings import CapabilitySettings
from heinzel.spec._mail_files import MailFile

pytestmark = pytest.mark.unit

START = datetime(2026, 3, 2, 8, tzinfo=UTC)
WEEK = Window(since=START, until=START + timedelta(days=7))


class Box:
    """A test-only mailbox: its mails by id with the hour they came, and what it was asked."""

    name: ClassVar[str] = "box"
    hours: ClassVar[dict[str, int]] = {}
    asked: ClassVar[list[tuple[str, object]]] = []
    unsupported: ClassVar[frozenset[str]] = frozenset({"draft"})

    def _content(self, message: str) -> MailContent:
        if message not in self.hours:
            msg = f"{self.name} has no mail {message}"
            raise HeinzelError(msg)
        return MailContent(
            message=MailMessage(
                id=message,
                thread=f"t-{message}",
                sender=Participant(name="Ada"),
                subject=f"{self.name} {message}",
                received_at=START + timedelta(hours=self.hours[message]),
            ),
            text="Hello",
        )

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        return [self._content(message).message for message in self.hours]

    def read(self, message: str) -> MailContent:
        self.asked.append((self.name, message))
        return self._content(message)

    def thread(self, thread: str) -> MailThread:
        return MailThread(id=thread, subject="", messages=[self._content(thread.removeprefix("t-"))])


class Writes(Box):
    """A test-only mailbox that keeps drafts, sends and files."""

    name = "post"
    hours: ClassVar[dict[str, int]] = {"1": 1, "2": 4}
    unsupported: ClassVar[frozenset[str]] = frozenset()

    def draft(self, draft: str) -> DraftedMail:
        return DraftedMail(id=draft, content=self._content("1"))

    def create_draft(self, draft: MailDraft) -> DraftedMail:
        self.asked.append((self.name, draft.reply_to))
        return DraftedMail(id="d1", content=self._content("1"))

    def send_draft(self, draft: str, seen: str) -> SentMail:
        self.asked.append((self.name, (draft, seen)))
        return SentMail(id="s1", thread="t-1")

    def relabel(self, thread: str, add: list[str], remove: list[str]) -> MailLabels:
        self.asked.append((self.name, (thread, *add, *remove)))
        return MailLabels(thread=thread, labels=add)

    def read_several(self, messages: list[str], seconds: float) -> list[MailContent]:
        self.asked.append((self.name, tuple(messages)))
        return [self._content(message) for message in reversed(messages) if message in self.hours]


class Looks(Box):
    """A test-only mailbox that only reads, and could not reach one of its accounts."""

    name = "look"
    hours: ClassVar[dict[str, int]] = {"1": 2, "9": 3}

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        failure = SourceFailure(source="Work", reason="The server refused the password.")
        return Gathered(super().messages(query, window), [failure])

    def read_several(self, messages: list[str], seconds: float) -> list[MailContent]:
        self.asked.append((self.name, tuple(messages)))
        return [self._content(message) for message in messages]


class Slow(Box):
    """A test-only mailbox without the read of several mails."""

    name = "slow"
    hours: ClassVar[dict[str, int]] = {"5": 5}


@pytest.fixture(autouse=True)
def asked(monkeypatch) -> list[tuple[str, object]]:
    monkeypatch.setattr(Box, "asked", [])
    return Box.asked


def boot(make_kernel, mail: object) -> Kernel:
    boxes = Module("boxes", "Provides mailboxes for tests.")
    boxes.provides("mail", modes={"read", "write"}, hosts=["post.example.test"], name="post")(Writes)
    boxes.provides("mail", modes={"read"}, hosts=["look.example.test"], name="look")(Looks)
    boxes.provides("mail", modes={"read"}, hosts=["slow.example.test"], name="slow")(Slow)
    desk = Module("desk", "Reads and writes mail for tests.", requires=["mail:read"])
    desk.operation(name="read")(reads)
    desk.operation(name="write", read_only=False, requires=["mail:read,write"])(writes)
    return make_kernel(boxes=boxes, desk=desk, config=Config(files=(), data={"capabilities": {"mail": mail}}))


HELD: list[Mail] = []


def reads(mail: Mail) -> str:
    """Hand the reader's handle to the test."""
    HELD[:] = [mail]
    return ""


def writes(mail: Mail) -> str:
    """Hand the writer's handle to the test."""
    HELD[:] = [mail]
    return ""


def handle(kernel: Kernel, name: str) -> Mail:
    let = next(let for record, let in kernel.lets(OperationLet) if record.qualname == "desk" and let.name == name)
    kernel.invoke(let)
    return HELD[0]


@pytest.fixture(params=[["look", "post"], ["post", "look"]], ids="-".join)
def both(request, make_kernel) -> Kernel:
    """Both orders: which one is bound first must not decide where a mail is found."""
    return boot(make_kernel, request.param)


def test_mail_of_all_connectors_is_one_list_by_time_and_a_silent_account_is_named(both):
    found = handle(both, "read").messages("", WEEK)
    assert [(each.id, each.thread) for each in found] == [
        ("post:1", "post:t-1"),
        ("look:1", "look:t-1"),
        ("look:9", "look:t-9"),
        ("post:2", "post:t-2"),
    ]
    assert [(each.source, each.reason) for each in found.failures] == [("Work", "The server refused the password.")]


def test_a_mail_finds_its_connector_in_a_process_that_never_listed_it(both, asked):
    mail = handle(both, "read")
    content = mail.read("look:1")
    assert (content.message.id, content.message.subject) == ("look:1", "look 1")
    thread = mail.thread("post:t-2")
    assert (thread.id, [each.message.id for each in thread.messages]) == ("post:t-2", ["post:2"])
    assert asked == [("look", "1")]
    with pytest.raises(HeinzelError, match="name the connector"):
        mail.read("1")


def test_several_mails_are_asked_of_their_own_connector_and_stand_in_the_order_asked(both, asked):
    found = handle(both, "read").read_several(["post:2", "look:9", "post:1", "post:2", "post:7"], 5.0)
    assert [each.message.id for each in found] == ["post:2", "look:9", "post:1"]
    assert sorted(asked) == [("look", ("9",)), ("post", ("2", "1", "7"))]


def test_the_files_of_a_mail_come_from_the_mailbox_that_holds_it(both, asked, monkeypatch):
    def attachments(self, messages, seconds):
        self.asked.append((self.name, tuple(messages)))
        return {each: [MailFile(id="2", name=f"{self.name}.pdf")] for each in messages if each in self.hours}

    def attachment(self, message, attachment, limit):
        return f"{self.name} {message} {attachment} {limit}".encode()

    monkeypatch.setattr(Box, "attachments", attachments, raising=False)
    monkeypatch.setattr(Box, "attachment", attachment, raising=False)
    mail = handle(both, "read")
    found = mail.attachments(["post:2", "look:9", "post:7"], 5.0)
    assert {key: [each.name for each in files] for key, files in found.items()} == {
        "post:2": ["post.pdf"],
        "look:9": ["look.pdf"],
    }
    assert sorted(asked) == [("look", ("9",)), ("post", ("2", "7"))]
    assert mail.attachment("look:9", found["look:9"][0].id, 100) == b"look 9 2 100"
    with pytest.raises(HeinzelError):
        mail.attachment("elsewhere:9", "2", 100)


def test_a_connector_that_fails_leaves_the_mails_of_the_others(both):
    mail = handle(both, "read")
    assert [each.message.id for each in mail.read_several(["look:gone", "post:1"], 5.0)] == ["post:1"]
    with pytest.raises(HeinzelError, match="No mail connector could read several: Look: look has no mail gone"):
        mail.read_several(["look:gone"], 5.0)


def test_without_the_quick_read_everywhere_the_caller_reads_one_by_one(make_kernel):
    mail = handle(boot(make_kernel, ["post", "slow"]), "read")
    with pytest.raises(NotSupportedError):
        mail.read_several(["post:1", "slow:5"], 5.0)
    assert [each.message.id for each in mail.read_several(["post:1"], 5.0)] == ["post:1"]


def test_a_reply_and_what_follows_stay_in_the_mailbox_of_the_mail(both, asked):
    mail = handle(both, "write")
    drafted = mail.create_draft(MailDraft(text="Yes", reply_to="post:2"))
    assert (drafted.id, drafted.content.message.id) == ("post:d1", "post:1")
    sent = mail.send_draft(drafted.id, drafted.content.message.id)
    assert (sent.id, sent.thread) == ("post:s1", "post:t-1")
    assert mail.relabel("post:t-1", ["done"], ["inbox"]).thread == "post:t-1"
    assert asked == [("post", "2"), ("post", ("d1", "1")), ("post", ("t-1", "done", "inbox"))]


def test_a_new_draft_goes_to_the_first_that_writes_and_one_that_only_reads_says_so(both, asked):
    mail = handle(both, "write")
    new = MailDraft(to=["ada@example.org"], subject="Hello", text="Hi")
    assert mail.create_draft(new).id == "post:d1"
    assert asked == [("post", None)]
    with pytest.raises(HeinzelError, match="look serves mail only to read; it can't create_draft"):
        mail.create_draft(MailDraft(text="Yes", reply_to="look:1"))


def test_one_connector_keeps_its_ids_and_names_who_it_could_not_read(make_kernel):
    mail = handle(boot(make_kernel, "look"), "read")
    found = mail.messages("", WEEK)
    assert [each.id for each in found] == ["1", "9"]
    assert [each.source for each in found.failures] == ["Work"]
    assert mail.read("9").message.id == "9"


def test_mail_takes_one_name_a_list_or_commas_and_is_never_chosen_by_itself():
    assert CapabilitySettings.model_validate({"mail": "google"}).bound_all("mail") == ("google",)
    assert CapabilitySettings.model_validate({"mail": "google,imap"}).bound_all("mail") == ("google", "imap")
    assert CapabilitySettings.model_json_schema()["properties"]["mail"]["x-options"]["multiple"] is True
    assert CAPABILITIES["mail"].automatic is False
