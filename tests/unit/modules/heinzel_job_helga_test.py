"""A morning brief over all mail and all calendars of a made-up person, from the run to Today (ADR 0194)."""

from datetime import timedelta

import pytest
from pydantic import BaseModel

from heinzel import CalendarSource, CurrentUser, Event, HeinzelError, Module, TextWidget
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.org._selection import CalendarChoice
from tests.unit.modules.heinzel_job_cases_test import Life
from tests.unit.modules.heinzel_job_today_test import card

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BRIEF = HeinzelJob(
    job_id="brief",
    title="Morning brief",
    task="Read all my email of the last day and all my calendars, the family one too, and write what matters today.",
    when=JobWhen(times=["07:00"]),
    tell="every-time",
    today=True,
)
READS = [("mcp__hz__org_coming", {}), ("mcp__hz__post_lately", {})]
SAID = "Two mails wait. Ada sings at 16:00."


class Lately(BaseModel):
    """The mails of the last day."""

    problem: str | None = None
    warnings: list[str] = []
    mails: list[str] = []


class World:
    """What the made-up connectors answer now."""

    def __init__(self) -> None:
        self.broken: dict[str, str] = {}
        self.mail: Lately | HeinzelError = Lately(mails=["Bo: can we talk at 10?", "The library: your book is due."])

    def modules(self) -> dict[str, Module]:
        world = self
        dates, post = Module("dates", "A made-up calendar service."), Module("post", "A made-up mailbox.")

        @dates.provides("calendar", modes={"read"}, name="dates", hosts=["dates.invalid"])
        class Dates:
            def calendars(self):
                return [
                    CalendarSource(id="own", title="Own", primary=True),
                    CalendarSource(id="family", title="Family"),
                    CalendarSource(id="club", title="Chess club"),
                ]

            def events_for(self, calendar, window):
                if calendar in world.broken:
                    raise HeinzelError(world.broken[calendar])
                title = {"own": "Talk with Bo", "family": "Ada sings", "club": "Open evening"}[calendar]
                start = window.since + timedelta(minutes=30)
                return [Event(id=calendar, title=title, start=start, end=start + timedelta(hours=1))]

            def events(self, window):
                return self.events_for("own", window)

            def free_busy(self, _people, _window):
                return []

        @post.operation(private=True, data="mail", contained=True)
        def lately() -> Lately:
            """List the mails of the last day."""
            if isinstance(world.mail, HeinzelError):
                raise world.mail
            return world.mail

        return {"dates": dates, "post": post}


@pytest.fixture
def world():
    return World()


@pytest.fixture
def helga(make_kernel, world):
    kernel = make_kernel(builtins=True, **world.modules())
    with kernel.resolve(CurrentUser).local("cli"):
        made = Life(kernel)
        made.steps, made.report = list(READS), SAID
        yield made


def brief(helga):
    """One run; what it may read is asked for before the first one."""
    again = helga.journal.runs(helga.session, BRIEF.job_id)
    _, run = helga.run(BRIEF, *([] if again else ["mail", "calendar"]))
    return run


def test_the_brief_reads_all_mail_and_every_calendar_that_is_on(helga):
    helga.kernel.resolve(CalendarChoice).choose("dates", ["club"])
    run = brief(helga)
    assert (run.outcome, run.report) == ("done", SAID)
    calendars, mails = helga.said[1:3]
    for words, heard in (("Talk with Bo", calendars), ("Ada sings", calendars), ("your book is due", mails)):
        assert words in heard
    assert "Open evening" not in calendars
    shown = card(helga)
    assert isinstance(shown, TextWidget)
    assert (shown.title, shown.text, shown.heinzel.name) == ("Morning brief", SAID, "Pip")
    assert helga.notices.sent == [("Pip", "There is something to read for you in the chat.")]


def test_the_report_names_what_could_not_be_read_whatever_the_heinzel_says(helga, world):
    world.broken = {"family": "Your sign-in ended. Ask ada@example.com."}
    world.mail = Lately(mails=["Bo: can we talk at 10?"], warnings=["12 more mails were left out."])
    run = brief(helga)
    assert run.outcome == "done"
    text, below = run.report.split("\n\nhz could not read everything:\n\n")
    assert text == SAID
    family, mail = below.splitlines()
    assert family.startswith("- Your calendar: Family: Your sign-in ended. Ask ")
    assert "ada@example.com" not in family
    assert mail == "- Your mail: 12 more mails were left out."
    assert helga.crud.snapshot(helga.session).messages[-1].text == run.report == card(helga).text


@pytest.mark.parametrize("gone", [Lately(problem="Your mailbox is locked."), HeinzelError("Your mailbox is locked.")])
def test_a_brief_that_read_nothing_is_no_brief(helga, world, gone):
    assert brief(helga).outcome == "done"
    world.broken = dict.fromkeys(("own", "family", "club"), "The service is away.")
    world.mail = gone
    helga.steps, helga.report = list(READS), "Nothing needs you today."
    run = brief(helga)
    assert (run.outcome, run.reason) == (
        "failed",
        "Nothing was read. Your calendar: None of your calendars could be read.",
    )
    assert "- Your mail: Your mailbox is locked." in run.report
    shown = card(helga).text
    assert "did not get done:** Nothing was read." in shown
    assert shown.endswith(SAID)
    assert "Nothing needs you today." not in shown


def test_a_second_try_that_works_leaves_no_line(helga, world):
    world.broken = {"family": "The service is away."}
    first = helga.model

    def back_again(messages, info):
        if len(helga.said) == 1:
            world.broken = {}
        return first(messages, info)

    helga.steps = [READS[0], READS[0]]
    helga.model = back_again
    assert brief(helga).report == SAID
