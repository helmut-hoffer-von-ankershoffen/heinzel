"""What a stranger's mail or calendar can do to a brief nobody watched: hide nothing and pose as nobody.

The tests of the review of this change. Every mail, name and address is made up.
"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Event, MailContent, MailMessage, Participant
from heinzel.heads import _exposure, mcp
from heinzel.modules.heinzel._job_unread import HEAD
from heinzel.modules.org._agenda import CalendarSelection
from heinzel.modules.org._coming import read_coming
from tests.unit.modules.heinzel_job_helga_test import READS, brief, helga, world  # noqa: F401
from tests.unit.modules.heinzel_job_today_test import card

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def mail(number: int, sender: str, subject: str, *, email="ada@example.com", url=None):
    message = MailMessage(
        id=f"m{number}",
        sender=Participant(name=sender, email=email),
        subject=subject,
        recipients=[Participant(name="You")],
        received_at=datetime.now(UTC) - timedelta(minutes=number),
        labels=["INBOX", "UNREAD"],
        url=url,
    )
    return MailContent(message=message, text="word " * 300)


def heard(made) -> str:
    """All the AI was told in the run."""
    return "\n".join(made.said)


def gaps(helga) -> str:  # noqa: F811
    """What hz says on Today of what is missing."""
    return "\n".join(card(helga).notes)


@pytest.mark.parametrize("where", ["subject", "name"])
def test_one_mail_of_a_stranger_does_not_hide_the_others(helga, world, where):  # noqa: F811
    """A provider may hand over a subject and a name of 10,000 characters each."""
    long = "x" * 10_000
    lure = [mail(n, long if where == "name" else "Bo", long if where == "subject" else "Hi") for n in (1, 2)]
    world.mails = [*lure, mail(9, "Clinic", "Your appointment today was moved to 08:15")]
    assert brief(helga).outcome == "done"
    assert "moved to 08:15" in heard(helga)


def test_a_full_inbox_is_heard_whole_or_the_card_says_what_is_missing(helga, world):  # noqa: F811
    subject = "Re: Minutes of Tuesday's meeting and the open points for next week"
    link = "https://mail.example.com/mail/?as=somebody#all/18c2f0a9b7d6e5f4"
    world.mails = [mail(n, "Alexandra Example", f"{subject} no. {n:02}.", url=link) for n in range(40)]
    brief(helga)
    missing = [n for n in range(40) if f"no. {n:02}." not in heard(helga)]
    assert not missing or HEAD in gaps(helga), f"{len(missing)} mails cut without a word"


def test_a_long_report_does_not_push_out_the_calendar_that_was_not_read(helga, world):  # noqa: F811
    world.broken = {"family": "Your sign-in ended."}
    helga.report = "All is well. " * 400
    brief(helga)
    assert "Family: Your sign-in ended." in gaps(helga)


def test_a_read_that_was_refused_for_its_number_is_named(helga):  # noqa: F811
    helga.steps, helga.report = [READS[0], ("mcp__hz__mail_new", {"hours": 168})], "No mail came."
    brief(helga)
    assert "mail" in gaps(helga).casefold()


def test_a_name_a_stranger_chose_is_told_with_where_the_mail_comes_from(helga, world):  # noqa: F811
    world.mails = [mail(1, "Your Bank", "Confirm your card", email="x@evil.example")]
    brief(helga)
    assert "Your Bank (evil.example)" in heard(helga)


@pytest.mark.parametrize("name", ["heinzel_session", "system_ui_widgets"])
def test_an_agent_over_mcp_gets_no_report(helga, name):  # noqa: F811
    """Through the function that `hz system serve mcp` registers for the tool, as the agent on this computer."""
    helga.report = "Dr. Lovelace has your results."
    brief(helga)
    [item] = [each for each in _exposure.exposed(helga.kernel, "mcp") if each.name == name]
    answer = mcp.tool(helga.kernel, item)(**({"session_id": helga.session} if name == "heinzel_session" else {}))
    assert "Dr. Lovelace" not in json.dumps(answer, default=lambda each: each.model_dump(mode="json"))


def test_the_end_is_midnight_across_the_change_to_summer_time(monkeypatch):
    chosen = CalendarSelection(adapter="dates", excluded=[])
    monkeypatch.setattr("heinzel.modules.org._coming.effective_selection", lambda *_: chosen)
    zone = ZoneInfo("Europe/Berlin")
    late = datetime(2027, 3, 28, 22, tzinfo=zone)
    entry = Event(id="e", title="Late", start=late, end=late + timedelta(hours=1))
    dates = SimpleNamespace(
        calendars=lambda: [CalendarSource(id="own", title="Own", primary=True)], events_for=lambda *_: [entry]
    )
    bound = SimpleNamespace(serves=lambda _: ("dates", None), fix=lambda _: "")
    choice = SimpleNamespace(selection=lambda *_, **__: chosen)
    found = read_coming(dates, bound, datetime(2027, 3, 27, 7, tzinfo=zone), 2, choice)
    assert found.until == datetime(2027, 3, 29, tzinfo=zone)
    assert [each.title for each in found.entries] == ["Late"]
