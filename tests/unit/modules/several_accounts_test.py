"""Several accounts and connectors read together: nothing is left out, taken for another, or back unasked (ADR 0200).

Everything is made up: connectors of the test, addresses of example.invalid, no vendor and no real sign-in.
"""

import threading
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest

from heinzel import (
    Config,
    CurrentUser,
    Gathered,
    Grant,
    GrantStatus,
    HeinzelError,
    Kernel,
    Mail,
    MailContent,
    MailMessage,
    Module,
    OperationLet,
    Participant,
    Settings,
    SignInAccount,
    SignInField,
    SignInOutcome,
    SignInProgress,
    SignInStatus,
    SourceFailure,
    Window,
)
from heinzel.kernel import CapabilityView, Prompter
from heinzel.modules.heinzel import HeinzelService, HeinzelSettings
from heinzel.modules.heinzel._job_sources import sources
from heinzel.modules.mail._service import read_new
from heinzel.modules.system.connector import ConnectorService, SignIns, access, connect, disconnect, rename
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

START = datetime(2026, 3, 2, 8, tzinfo=UTC)
READ = Grant(id="post-read", title="Read your mail", explanation="Lets hz read it.", capability="mail", modes=["read"])
HELD: list[Mail] = []


class Box:
    """A made-up mailbox with one mail."""

    unsupported: ClassVar[frozenset[str]] = frozenset({"thread", "draft"})

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        who = Participant(name="Ada")
        return [MailMessage(id="1", sender=who, subject="Hello", received_at=START - timedelta(hours=1))]

    def read(self, message: str) -> MailContent:
        return MailContent(message=self.messages("", Window(since=START, until=START))[0], text="Hello")


class Accounts:
    """A made-up connector that reads several accounts; its consent page is answered when the test says so."""

    names: ClassVar[dict[str, str]] = {}
    answered = threading.Event()

    def __init__(self, name: str = "") -> None:
        self.name = name

    def status(self, *, live: bool) -> SignInStatus:
        return SignInStatus(signed_in=True, grants=[GrantStatus(grant=READ, state="granted", needed=True)], live=live)

    def sign_in(self, grants, progress, stop) -> SignInOutcome:
        progress(SignInProgress(url="https://accounts.post.invalid/consent", finish_on="host"))
        while not (Accounts.answered.is_set() or stop.is_set()):
            stop.wait(scaled(0.01))
        if stop.is_set():
            return SignInOutcome(state="cancelled", message="stopped")
        Accounts.names[self.name] = "family@example.invalid"
        return SignInOutcome(state="succeeded", message="Signed in.")

    def sign_out(self) -> str:
        del Accounts.names[self.name]
        return f"{self.name} is removed."

    def accounts(self) -> list[SignInAccount]:
        others = [SignInAccount(name=name, account=who, signed_in=True) for name, who in self.names.items()]
        return [SignInAccount(name="Post", signed_in=True, first=True), *others]

    def for_account(self, name: str) -> "Accounts":
        return Accounts(name)

    def rename_account(self, name: str, to: str) -> None:
        self.names[to] = self.names.pop(name)


def take(mail: Mail) -> str:
    """Hand the reader's handle to the test."""
    HELD[:] = [mail]
    return ""


def boot(make_kernel, mail: object = "post", provider: type = Accounts, **more: Module) -> Kernel:
    post = Module("post", "Reads Post for tests.")
    post.provides("mail", modes={"read"}, hosts=["post.invalid"], name="post")(Box)
    post.sign_in(grants=[READ])(provider)
    desk = Module("desk", "Reads mail for tests.", requires=["mail:read"])
    desk.operation(name="take")(take)
    config = Config(files=(), data={"capabilities": {"mail": mail}})
    return make_kernel(post=post, desk=desk, config=config, **more)


def handle(kernel: Kernel) -> Mail:
    kernel.invoke(next(let for record, let in kernel.lets(OperationLet) if record.qualname == "desk"))
    return HELD[0]


@pytest.fixture
def pages(make_kernel, monkeypatch):
    monkeypatch.setattr(Accounts, "names", {"Family": "family@example.invalid"})
    monkeypatch.setattr(Accounts, "answered", threading.Event())
    kernel = boot(make_kernel)
    sign_ins = SignIns(kernel)
    return sign_ins, ConnectorService(kernel, kernel.resolve(CapabilityView), sign_ins)


def test_a_mail_connector_that_is_switched_on_and_not_there_is_named(make_kernel):
    """`mail = ["post", "imap"]` while the plugin of `imap` is missing, switched off or does not load."""
    found = read_new(handle(boot(make_kernel, ["post", "imap"])), 24, START)
    assert len(found.mails) == 1
    assert any("imap" in each.lower() for each in found.warnings), found.warnings


def test_a_removed_account_does_not_come_back_from_a_sign_in_still_open(pages):
    """The person presses Remove while the vendor's page of the same account still stands open in a tab."""
    sign_ins, service = pages
    started = connect(sign_ins, Prompter(), "post", account="Family")
    disconnect(service, sign_ins, "post", account="Family")
    Accounts.answered.set()
    for _ in range(300):
        if sign_ins.flow(started.id).state not in {"starting", "waiting"}:
            break
        threading.Event().wait(scaled(0.01))
    assert [each.name for each in access(service, "post").accounts] == ["Post"]


def test_the_card_before_a_yes_names_every_mailbox_that_is_read(make_kernel):
    """Helga's card says "reads your mail, from Post"; the second mailbox goes to the AI too."""
    other = Module("attic", "Reads Attic for tests.")
    other.provides("mail", modes={"read"}, hosts=["attic.invalid"], name="attic")(Box)
    [mail] = sources(boot(make_kernel, ["post", "attic"], attic=other), {"mail"})
    assert "attic" in mail.model_dump_json()


def test_a_connector_that_can_not_list_its_accounts_says_so(pages, monkeypatch):
    """The accounts vanish from the page while the sign-in beside them says that all is well."""

    def broken(self) -> list[SignInAccount]:
        msg = "account.json can't be read"
        raise HeinzelError(msg)

    monkeypatch.setattr(Accounts, "accounts", broken)
    seen = access(pages[1], "post")
    assert seen.accounts or seen.status.problem or seen.message


class _Field:
    """What a plugin gives that brings its own class, as heinzel-google does for an older hz."""

    id, title, hint, url = "app-password", "App password", "", ""
    file, secret, optional, value = False, True, False, "abcd-kept-efgh"


class Careless(Accounts):
    def fields(self) -> list[SignInField]:
        return [_Field()]  # type: ignore[list-item]

    def sign_in_with(self, values) -> SignInOutcome:
        return SignInOutcome(state="succeeded", message="Signed in.")


def test_what_is_kept_of_a_secret_never_leaves_whatever_the_connector_says(make_kernel):
    """`hz system connector access` prints it, and the page puts it into the field."""
    kernel = boot(make_kernel, provider=Careless)
    sign_ins = SignIns(kernel)
    seen = access(ConnectorService(kernel, kernel.resolve(CapabilityView), sign_ins), "post")
    assert "abcd-kept-efgh" not in seen.model_dump_json()


def test_two_connectors_with_one_mailbox_each_say_whose_a_mail_is(make_kernel):
    """The first thing people will have: Google with one account, and one mailbox elsewhere. Neither names itself."""
    other = Module("attic", "Reads Attic for tests.")
    other.provides("mail", modes={"read"}, hosts=["attic.invalid"], name="attic")(Box)
    found = read_new(handle(boot(make_kernel, ["post", "attic"], attic=other)), 24, START)
    assert len({each.account for each in found.mails} - {None}) == 2, [each.account for each in found.mails]


class Named(Box):
    """A connector with several accounts, which names them itself; one of them could not be read."""

    def messages(self, query: str, window: Window) -> list[MailMessage]:
        [mail] = super().messages(query, window)
        named = [mail.model_copy(update={"id": name, "account": name}) for name in ("Family", self.other)]
        return Gathered(named, [SourceFailure(source="Work", reason="refused")])

    other = "Club"


class Elsewhere(Named):
    other = "Choir"


def test_accounts_of_the_same_name_say_of_which_connector_they_are(make_kernel):
    """Both have a Family, and both a Work that could not be read; what is named once keeps its short name."""
    post, attic = Module("post", "Reads Post for tests."), Module("attic", "Reads Attic for tests.")
    post.provides("mail", modes={"read"}, hosts=["post.invalid"], name="post")(Named)
    attic.provides("mail", modes={"read"}, hosts=["attic.invalid"], name="attic")(Elsewhere)
    desk = Module("desk", "Reads mail for tests.", requires=["mail:read"])
    desk.operation(name="take")(take)
    config = Config(files=(), data={"capabilities": {"mail": ["post", "attic"]}})
    found = read_new(handle(make_kernel(post=post, attic=attic, desk=desk, config=config)), 24, START)
    assert {each.account for each in found.mails} == {"Family (Post)", "Club", "Family (Attic)", "Choir"}
    assert found.warnings == ["Work (Post) could not be read: refused", "Work (Attic) could not be read: refused"]


def test_a_mail_read_by_its_id_says_whose_it_is_too(make_kernel):
    other = Module("attic", "Reads Attic for tests.")
    other.provides("mail", modes={"read"}, hosts=["attic.invalid"], name="attic")(Box)
    assert handle(boot(make_kernel, ["post", "attic"], attic=other)).read("attic:1").message.account == "Attic"


def test_with_one_connector_nothing_is_named(make_kernel):
    [mail] = read_new(handle(boot(make_kernel)), 24, START).mails
    assert mail.account is None


def test_a_renamed_account_keeps_its_new_name_after_a_sign_in_still_open(pages):
    sign_ins, service = pages
    started = connect(sign_ins, Prompter(), "post", account="Family")
    rename(service, sign_ins, "post", account="Family", to="Choir")
    Accounts.answered.set()
    assert sign_ins.flow(started.id).state == "cancelled"
    assert [each.name for each in access(service, "post").accounts] == ["Post", "Choir"]


CONTRACT = """\
---
name: brief
kind: responsibility
version: 1.0.0
description: Keeps a brief of the day's mail.
hz:
  schema: 1
  title: Brief
  requires: [mail:read]
  inputs:
    mails: {read: mail.messages, args: {query: ""}, window: 1d}
  outputs:
    brief: {format: markdown}
---

# Brief

### Goal

The brief is current.

### Requires

- `mails`: the mail of the last day.

### Maintains

- `brief`: what came.

### Done when

- [ ] Every mail is in it.
"""


class Partly(Box):
    def messages(self, query: str, window: Window) -> list[MailMessage]:
        return Gathered(super().messages(query, window), [SourceFailure(source="Work", reason="refused")])


class Runner:
    def run(self, prompt, *, contract, tools, timeout, budget):
        raise NotImplementedError


def test_a_contract_hears_which_mailbox_is_missing(make_kernel, tmp_path):
    """`fetch` hands the agent the bare list: a brief written from it can't say that an account is missing."""
    (tmp_path / "brief.prose.md").write_text(CONTRACT)
    fakes = Module("fakes", "Adapters for tests.")
    fakes.provides("mail", modes={"read"}, hosts=["post.invalid"], name="post")(Partly)
    fakes.provides("agent-runner", modes={"read"}, name="fake")(Runner)
    data = {"capabilities": {"mail": "post", "agent_runner": "fake"}, "heinzel": {"user_dir": str(tmp_path)}}
    kernel = make_kernel(builtins=True, fakes=fakes, config=Config(files=(), data=data))
    settings = Config(files=(), data={}).settings(Settings, "hz")
    service = HeinzelService(kernel, kernel.resolve(HeinzelSettings), settings, clock=lambda: START)
    packet = service.run("brief", dry_run=True).packet
    assert packet is not None
    assert "Hello" in packet.prompt
    assert "Work" in packet.prompt


def test_an_empty_account_name_never_means_the_connector_itself(make_kernel, monkeypatch):
    """`hz system connector disconnect google --account "$NAME"` with NAME unset signs the first account out."""
    gone: list[str] = []
    monkeypatch.setattr(Accounts, "sign_out", lambda self: gone.append(self.name) or "gone")
    kernel = boot(make_kernel, builtins=True)
    let = next(
        let
        for record, let in kernel.lets(OperationLet)
        if (record.qualname, let.name) == ("system.connector", "disconnect")
    )
    with kernel.resolve(CurrentUser).local("cli"), pytest.raises(HeinzelError):
        kernel.invoke(let, name="post", account="")
    assert gone == []
