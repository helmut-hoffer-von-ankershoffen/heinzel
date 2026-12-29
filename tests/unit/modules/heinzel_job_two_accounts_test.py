"""A morning brief over two accounts of one made-up person, from the run to Today (ADR 0194, ADR 0200).

The connector stands for one that joins its vendor's accounts: a mail says whose it is, the calendars of the added
account carry its name, and an account that can't be read is named beside what the other one gave.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import (
    CalendarSource,
    Config,
    CurrentUser,
    Event,
    Gathered,
    HeinzelError,
    MailContent,
    MailMessage,
    Module,
    Participant,
    SourceFailure,
)
from heinzel.kernel import CAPABILITIES
from heinzel.modules.heinzel import _job_operations
from tests.unit.modules.heinzel_job_cases_test import Life
from tests.unit.modules.heinzel_job_helga_test import BRIEF, READS
from tests.unit.modules.heinzel_job_today_test import card

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ENDED = "Its sign-in has ended. Sign in again in Settings."
MAILS = {"Work": "Minutes of the review", "Family": "The school trip"}
CALENDARS = {
    "work": ("Work", "Talk with Bo"),
    "home": ("Family", "Dentist"),
    "ours": ("Our family (Family)", "Ada sings"),
}


class Accounts:
    """Two accounts of one connector, Work and Family; Family has a calendar the family shares."""

    def __init__(self) -> None:
        self.ended = ""
        """The account whose sign-in has ended."""

    def _readable(self, account: str) -> bool:
        return account != self.ended

    def module(self) -> Module:
        accounts, made = self, Module("larch", "A made-up connector with two accounts.")

        class Mailboxes:
            def messages(self, _query, _window):
                failures = [SourceFailure(source=each, reason=ENDED) for each in MAILS if not accounts._readable(each)]
                found = [self.read(each).message for each in MAILS if accounts._readable(each)]
                return Gathered(found, failures)

            def read(self, message):
                sent = MailMessage(
                    id=message,
                    account=message,
                    sender=Participant(name="Bo", email="bo@example.com"),
                    subject=MAILS[message],
                    received_at=datetime.now(UTC) - timedelta(hours=1),
                    labels=["INBOX", "UNREAD"],
                )
                return MailContent(message=sent, text="Please look at this today.")

        class Calendars:
            def calendars(self):
                return [
                    CalendarSource(id=key, title=title, primary=key == "work") for key, (title, _) in CALENDARS.items()
                ]

            def events_for(self, calendar, window):
                account = "Work" if calendar == "work" else "Family"
                if not accounts._readable(account):
                    raise HeinzelError(ENDED)
                start = window.since + timedelta(minutes=30)
                return [
                    Event(id=calendar, title=CALENDARS[calendar][1], start=start, end=start + timedelta(hours=1)),
                ]

            def events(self, window):
                return self.events_for("work", window)

            def free_busy(self, _people, _window):
                return []

        for name in CAPABILITIES["mail"].methods:
            if not hasattr(Mailboxes, name):
                setattr(Mailboxes, name, lambda *_: pytest.fail("a run only reads"))
        made.provides("mail", modes={"read"}, name="larch", hosts=["larch.invalid"])(Mailboxes)
        made.provides("calendar", modes={"read"}, name="larch", hosts=["larch.invalid"])(Calendars)
        return made


class Helga(Life):
    """Writes into the report what it heard, and nothing else: each mail with its account, each event it was told."""

    def model(self, messages, info):
        if not self.steps:
            heard = "\n".join([*self.said, str(messages[-1].parts[-1].content)])
            mails = re.findall(r'"subject": ?"([^"]+)".*?"account": ?"([^"]+)"', heard, re.DOTALL)
            events = [event for _, event in CALENDARS.values() if event in heard]
            self.report = "\n".join([*(f"- {subject} ({account})" for subject, account in mails), *events])
        return super().model(messages, info)


@pytest.fixture
def accounts():
    return Accounts()


@pytest.fixture
def helga(make_kernel, accounts, monkeypatch):
    monkeypatch.setattr(_job_operations, "_service_runs", lambda _kernel: True)
    chosen = Config(files=(), data={"capabilities": {"mail": "larch"}})
    kernel = make_kernel(builtins=True, larch=accounts.module(), config=chosen)
    with kernel.resolve(CurrentUser).local("cli"):
        made = Helga(kernel)
        made.steps = list(READS)
        yield made


def test_the_brief_on_today_holds_the_mail_and_the_calendars_of_both_accounts(helga):
    _, run = helga.run(BRIEF, "mail", "calendar")
    assert (run.outcome, run.unread) == ("done", [])
    shown = card(helga)
    assert (shown.title, shown.notes) == ("Morning brief", [])
    for told in ("Minutes of the review (Work)", "The school trip (Family)", "Talk with Bo", "Dentist", "Ada sings"):
        assert told in shown.text


@pytest.mark.parametrize(("ended", "other"), [("Family", "Work"), ("Work", "Family")])
def test_an_account_that_can_not_be_read_is_named_and_hides_nothing_of_the_other(helga, accounts, ended, other):
    accounts.ended = ended
    _, run = helga.run(BRIEF, "mail", "calendar")
    assert run.outcome == "done"
    shown = card(helga)
    assert f"{MAILS[other]} ({other})" in shown.text
    assert MAILS[ended] not in shown.text
    assert ("Talk with Bo" in shown.text, "Ada sings" in shown.text) == (other == "Work", other == "Family")
    assert shown.notes[0] == "Not everything was read:"
    assert shown.notes[1:] == run.unread
    assert f"Your mail: {ended} could not be read: {ENDED}" in run.unread
    calendars = [title for key, (title, _) in CALENDARS.items() if (key == "work") == (ended == "Work")]
    assert [f"Your calendar: {title}: {ENDED}" for title in calendars] == [
        line for line in run.unread if line.startswith("Your calendar")
    ]
