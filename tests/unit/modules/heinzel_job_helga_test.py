"""A morning brief over all mail and all calendars of a made-up person, from the run to Today (ADR 0194)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import (
    CalendarSource,
    Config,
    CurrentUser,
    Event,
    Grant,
    HeinzelError,
    MailContent,
    MailMessage,
    Module,
    Participant,
    SignInStatus,
    TextWidget,
)
from heinzel.heads._exposure import exposed
from heinzel.heads.mcp import tool
from heinzel.kernel import CAPABILITIES
from heinzel.modules.heinzel import _job_operations
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_operations import jobs_view
from heinzel.modules.heinzel._job_reader import KEPT
from heinzel.modules.heinzel._job_report import is_stray
from heinzel.modules.heinzel._job_sources import sources
from heinzel.modules.heinzel._job_times import moment_words
from heinzel.modules.heinzel._job_turn import JobTurn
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
READS = [("mcp__hz__org_coming", {}), ("mcp__hz__mail_new", {})]
SAID = "Two mails wait. Ada sings at 16:00."


def came(number: int, sender: str, subject: str, text: str) -> MailContent:
    """A mail of the last hours."""
    message = MailMessage(
        id=f"m{number}",
        sender=Participant(name=sender, email=f"{sender.lower()}@example.com"),
        subject=subject,
        recipients=[Participant(name="You")],
        received_at=datetime.now(UTC) - timedelta(hours=number),
        labels=["INBOX", "UNREAD"],
    )
    return MailContent(message=message, text=text)


class World:
    """What the made-up connectors answer now."""

    def __init__(self) -> None:
        self.broken: dict[str, str] = {}
        self.mails = [came(1, "Bo", "Talk", "Can we talk at 10?"), came(3, "Library", "Reminder", "Your book is due.")]

    def dates(self) -> Module:
        """A calendar service with three calendars."""
        world, dates = self, Module("dates", "A made-up calendar service.")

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

        return dates

    def post(self) -> Module:
        """A mailbox that can only be read."""
        world, post = self, Module("post", "A made-up mailbox.")

        class Mailbox:
            def messages(self, _query, window):
                if "mail" in world.broken:
                    raise HeinzelError(world.broken["mail"])
                return [each.message for each in world.mails if window.since <= each.message.received_at]

            def read(self, message):
                if message in world.broken:
                    raise HeinzelError(world.broken[message])
                return next(each for each in world.mails if each.message.id == message)

        for name in CAPABILITIES["mail"].methods:
            if not hasattr(Mailbox, name):
                setattr(Mailbox, name, lambda *_: pytest.fail("a run only reads"))
        post.provides("mail", modes={"read"}, name="post", hosts=["post.invalid"])(Mailbox)

        return post


@pytest.fixture
def world():
    return World()


@pytest.fixture
def helga(make_kernel, world, monkeypatch):
    monkeypatch.setattr(_job_operations, "_service_runs", lambda _kernel: True)
    bound = Config(
        files=(), data={"capabilities": {"mail": "post"}}
    )  # a mailbox is read only once the person has chosen it
    kernel = make_kernel(builtins=True, dates=world.dates(), post=world.post(), config=bound)
    with kernel.resolve(CurrentUser).local("cli"):
        made = Life(kernel)
        made.steps, made.report = list(READS), SAID
        yield made


def waits(run):
    """What the notice of a run that read private data says."""
    return f"The report of {(run.meant_for or run.started_at).astimezone():%H:%M} is in the chat."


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
    for words, heard in (("Talk with Bo", calendars), ("Ada sings", calendars), ("Your book is due", mails)):
        assert words in heard
    assert "Open evening" not in calendars
    shown = card(helga)
    assert isinstance(shown, TextWidget)
    assert (shown.title, shown.text, shown.heinzel.name) == ("Morning brief", SAID, "Pip")
    assert helga.notices.sent == [("Pip", waits(run))]


def test_the_report_names_what_could_not_be_read_whatever_the_heinzel_says(helga, world):
    world.broken = {"family": "Your sign-in ended. Ask ada@example.com.", "m3": "Too large"}
    run = brief(helga)
    assert run.outcome == "done"
    family, mail = run.unread
    assert family.startswith("Your calendar: Family: Your sign-in ended. Ask ")
    assert "ada@example.com" not in family
    assert mail == "Your mail: 1 mail was not opened; sender and subject are listed."
    shown = card(helga)
    assert (run.report, shown.text, shown.notes) == (SAID, SAID, ["Not everything was read:", family, mail])
    said = helga.crud.snapshot(helga.session).messages[-1].text
    assert said.startswith("Not everything was read:\n\n- Your calendar: Family: ")
    assert said.endswith(f"\n- {mail}\n\n{SAID}")


def test_a_brief_that_read_nothing_is_no_brief(helga, world):
    assert brief(helga).outcome == "done"
    world.broken = dict.fromkeys(("own", "family", "club"), "The service is away.") | {"mail": "The mailbox is locked."}
    helga.steps, helga.report = list(READS), "Nothing needs you today."
    run = brief(helga)
    assert (run.outcome, run.reason) == (
        "failed",
        "Nothing was read. Your calendar: None of your calendars could be read.",
    )
    assert "Your mail: The mailbox is locked." in run.unread
    shown = card(helga)
    assert "did not get done: Nothing was read." in shown.notes[0]
    assert shown.text == SAID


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


@pytest.mark.parametrize("end", ["<!--", "```", "<script>"])
def test_nothing_the_heinzel_writes_can_hide_what_hz_says(helga, world, end):
    """Markdown hides everything behind an open comment (review, H3)."""
    world.broken = {"family": "Your sign-in ended."}
    helga.report = "All is well. " * 400 + f"\n\n{end}"
    run = brief(helga)
    said = helga.crud.snapshot(helga.session).messages[-1].text
    assert said.index("Family: Your sign-in ended.") < said.index("All is well.")
    assert card(helga).notes[1:] == run.unread == ["Your calendar: Family: Your sign-in ended."]


def test_the_name_of_a_shared_calendar_is_no_link_in_the_words_of_hz(helga, world):
    """Whoever shares a calendar names it (review, H4)."""
    world.broken = {"family": "Not found: [Sign in again](https://login.example/hz) <b> www.login.example"}
    [line] = brief(helga).unread
    assert "://" not in line
    assert "www." not in line
    said = helga.crud.snapshot(helga.session).messages[-1].text
    assert "\\[Sign in again\\](login.example/hz) \\<b\\> login.example" in said


@pytest.mark.parametrize(
    ("steps", "never"),
    [([READS[0]], ["mail"]), ([], ["mail", "calendar"]), ([READS[0], ("mcp__hz__mail_new", {"hours": 168})], ["mail"])],
)
def test_what_the_run_did_not_look_at_is_named(helga, steps, never):
    """An entry says "the mail is read already": the run obeys, and its person must hear that it did not look."""
    helga.steps, helga.report = steps, "Nothing in your mail needs you."
    run = brief(helga)
    assert run.unread == [f"Your {kind}: this run did not look at it." for kind in never]
    assert (run.outcome, run.reason) == ("partly", f"It did not look at your {' and your '.join(never)}.")
    assert card(helga).notes[1:] == run.unread
    assert helga.notices.sent == [("Pip", waits(run))]


def test_a_second_job_is_measured_by_what_it_used_to_read(helga):
    """The yes is for the Heinzel: a job that never reads mail does not say so every time."""
    other = BRIEF.model_copy(update={"job_id": "water", "title": "Water"})
    brief(helga)
    helga.steps = []
    assert helga.run(other)[1].unread == []
    helga.steps = [READS[0]]
    assert (run := helga.run(other)[1]).unread == []
    assert run.read == ["calendar"]
    helga.steps = []
    assert helga.run(other)[1].unread == ["Your calendar: this run did not look at it."]


def test_a_run_hears_when_the_report_before_it_was_made(helga):
    first = brief(helga)
    assert "Your report before this one" not in helga.said[0]
    helga.said.clear()
    helga.steps = list(READS)
    brief(helga)
    assert f"Your report before this one is from {moment_words(first.started_at)}." in helga.said[0]


def test_one_word_is_no_report(helga):
    """It is asked once more; a second stray word is a run that failed, and never a card."""
    helga.report = "wrong"
    run = brief(helga)
    assert (run.outcome, run.reason) == ("failed", "The Heinzel wrote only “wrong”, which is no report.")
    assert sum("that is no report" in each for each in helga.said) == 1
    assert card(helga).text == ""
    helga.steps, helga.report = list(READS), "7"
    assert brief(helga).outcome == "done"


@pytest.mark.parametrize(("text", "stray"), [("wrong", True), ("**Done.**", True), ("7", False), ("23°C", False)])
def test_what_counts_as_one_stray_word(text, stray):
    assert is_stray(text) is stray
    assert not is_stray("It is 13:00.")
    assert not is_stray("会議は十時です。")


def test_the_card_says_where_the_data_comes_from_and_what_is_missing(helga, make_kernel, world):
    shown = {each.data: each for each in jobs_view(helga.crud, helga.kernel, helga.session).sources}
    assert (shown["mail"].provider, shown["mail"].problem) == ("post", "")
    assert shown["calendar"].provider == "dates"
    unbound = make_kernel(builtins=True, post=world.post())
    mail, calendar = (each for each in sources(unbound, {"mail", "calendar"}))
    assert (mail.provider, mail.others) == (None, ["post"])
    assert mail.problem == "No mailbox is connected yet. Connect one in Settings."
    assert calendar.problem == "No calendar is connected yet. Connect one in Settings."


def test_an_agent_reads_that_there_was_a_run_and_nothing_of_its_report(helga):
    """Through the function that `hz system serve mcp` registers for the tool (review, H6)."""
    helga.report = "Dr. Lovelace has your results."
    brief(helga)
    [item] = [each for each in exposed(helga.kernel, "mcp-stdio") if each.name == "heinzel_session"]
    line, report = tool(helga.kernel, item)(session_id=helga.session).messages[-2:]
    assert (line.text.partition(",")[0], report.text) == ("Morning brief", KEPT)
    assert helga.crud.recent_history(helga.session)[-1].text == KEPT  # the prompt of an agent in a terminal
    assert helga.report in helga.crud.snapshot(helga.session).messages[-1].text  # its person reads it all


@pytest.mark.parametrize("signed_in", [True, False])
def test_a_second_mailbox_that_nobody_asked_is_named(make_kernel, world, signed_in, monkeypatch):
    """hz reads the one that is chosen; "all my mail" must not hide the other (review, H8)."""
    monkeypatch.setattr("heinzel.modules.heinzel._job_sources._SAID", {})
    home = world.post()
    second = Module("home", "A second made-up mailbox.")
    second.provides("mail", modes={"read"}, name="home", hosts=["home.invalid"])(home.lets[0].factory)

    grant = Grant(id="mail-read", title="Read mail", explanation="Reads your mail.", scopes=["mail"], default=True)

    @second.sign_in(grants=[grant])
    def sign_in():
        return SimpleNamespace(status=lambda **_: SignInStatus(signed_in=signed_in))

    bound = Config(files=(), data={"capabilities": {"mail": "post"}})
    kernel = make_kernel(builtins=True, dates=world.dates(), post=world.post(), home=second, config=bound)
    with kernel.resolve(CurrentUser).local("cli"):
        made = Life(kernel)
        made.steps, made.report = list(READS), SAID
        run = brief(made)
    assert run.outcome == "done"
    assert run.unread == (["Your mail: only Post was read, not Home."] if signed_in else [])


def test_a_run_hears_from_when_to_when_and_how_today_stands(helga):
    """At 19:45 a plan said "No appointments today": the four of the day were over, and nobody told it."""
    assert brief(helga).outcome == "done"
    heard = "\n".join(helga.said)
    assert "00:00 to" in heard
    assert "in Own, Family, Chess club. It is now" in heard
    assert '"today":' in heard
    assert '"state":' in heard
    assert "Your inbox from" in heard


def test_a_run_that_reads_may_call_no_time_empty_that_it_did_not_read():
    said = JobTurn("Morning brief, 19:45", None, frozenset({"calendar", "mail"})).instructions
    for words in ("nothing more today, not that there was nothing", "go on with tomorrow", "say since when"):
        assert words in said
    assert "since when" not in JobTurn("Time, 19:45", None, frozenset()).instructions


def test_no_program_gets_mail_over_mcp_and_a_run_gets_the_short_list(helga):
    """The words of mails are for the person and their own Heinzel under their yes (review, S7)."""
    for head in ("mcp-stdio", "mcp-http", "api"):
        assert "mail_new" not in {each.name for each in exposed(helga.kernel, head)}
    assert "mail_new" in {each.name for each in exposed(helga.kernel, "cli")}
    assert brief(helga).outcome == "done"
    read = {name for name in helga.offered if name.startswith("mcp__hz__")}
    assert read == {"mcp__hz__org_coming", "mcp__hz__mail_new"}
