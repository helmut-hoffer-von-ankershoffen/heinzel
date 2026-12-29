"""Going back in time in a chat: sections by rules, days, a page around a place, headings and the search (ADR 0234).

Everything in here is made up.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel import _chat_headings
from heinzel.modules.heinzel._chat_find import CUT, ChatQuestion, find
from heinzel.modules.heinzel._chat_headings import headings_of, keep_headings
from heinzel.modules.heinzel._chat_times import LONG, PAUSE, SOONEST, cut, times_of
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._message_wakes import JOB
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._transcript import Line, Term
from tests.e2e._long_talk import MARKER, questions
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_transcript_test import Talk, talk  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 12, 15, 11, 0, tzinfo=UTC)


class Said:
    """Lines as a journal has them, without a journal."""

    def __init__(self) -> None:
        self.lines: list[Line] = []
        self.now = NOON

    def __call__(self, who: str = "person", *, after: float = 1, run: str = "", begins: bool = False) -> "Said":
        self.now += timedelta(minutes=after)
        event = SessionEvent.model_construct(seq=len(self.lines) + 1, ts=self.now, kind="message.accepted", data={})
        self.lines.append(Line(event, who, run, begins=begins))
        return self

    def run(self, title: str, *, after: float = 60) -> "Said":
        return self("hz", after=after, run=title, begins=True)("heinzel", run=title)

    @property
    def sections(self) -> list[list[int]]:
        return [[line.event.seq for line in part] for part in cut(self.lines, BERLIN)]


@pytest.mark.parametrize("hour", range(24))
def test_the_made_up_talk_of_the_browser_walk_has_its_marker_begin_a_section_at_any_hour(hour):
    asked = questions(2_500, datetime(2026, 12, 28, hour, 8, tzinfo=BERLIN))
    index = next(index for index, (_, words) in enumerate(asked) if words == MARKER)
    assert len(asked) == 2_500
    assert asked[index][0] - asked[index - 1][0] >= PAUSE


@pytest.fixture
def asks(talk):  # noqa: F811
    """The person looks at the chat in the app; what they or the Heinzel say is said as ever."""
    with talk.person.user.local("web-session"):
        yield


@pytest.fixture
def said() -> Said:
    return Said()


def test_twenty_quiet_minutes_begin_a_new_section(said):
    said()("heinzel")(after=19)("heinzel")(after=20)("heinzel")
    assert said.sections == [[1, 2, 3, 4], [5, 6]]


def test_an_answer_stays_with_its_question_however_long_it_took(said):
    said()("heinzel", after=45)(after=1)
    assert said.sections == [[1, 2, 3]]


def test_a_new_day_begins_a_new_section_where_the_person_lives(said):
    said.now = datetime(2026, 12, 15, 22, 55, tzinfo=UTC)  # five minutes to midnight in Berlin
    said(after=0)("heinzel")(after=9)
    assert said.sections == [[1, 2], [3]]


def test_the_runs_of_a_job_are_one_section_until_somebody_speaks(said):
    said()("heinzel")
    for _ in range(720):
        said.run("Morning look")
    said.run("Mail")
    said(after=2)("heinzel")
    parts = cut(said.lines, BERLIN)
    assert [len(part) for part in parts] == [2, 1442, 2]


def test_one_long_afternoon_is_cut_at_the_longest_pause_near_the_fortieth_message(said):
    for number in range(1, 101):
        said(after=5 if number in {31, 70} else 1)("heinzel")
    parts = said.sections
    asked = [sum(said.lines[place - 1].who == "person" for place in part) for part in parts]
    assert asked == [30, 39, 31]
    assert max(asked) <= LONG
    assert parts[1][0] == 2 * 30 + 1, "at the pause before the 31st"


def test_a_cut_stays_where_it_is_when_more_is_said(said):
    for number in range(150):
        said(after=1 + number % 7)("heinzel")
    whole = said.sections
    for length in range(2, len(said.lines), 7):
        begins = [part[0].event.seq for part in cut(said.lines[:length], BERLIN)]
        # The burst that still grows may be cut for the first time; a cut there was never goes.
        assert begins == [part[0] for part in whole][: len(begins)]
    assert SOONEST < LONG


# With a real journal -------------------------------------------------------------------------------------------------


@pytest.mark.usefixtures("asks")
def test_the_times_tell_days_sections_and_first_words_and_no_message(talk):  # noqa: F811
    talk.said("Which songs does the choir sing?\nAnd when?", "Three of them.", days=-3)
    talk.said("And the band?", "At nine.", days=-3)
    talk.said("Where is my umbrella?", "In the hall, it has " + "a secret " * 60, days=-1)
    times = times_of(talk.crud, talk.session, "UTC")
    assert [(each.first, each.count, each.kind) for each in times.sections] == [
        ("Which songs does the choir sing? And when?", 4, "talk"),
        ("Where is my umbrella?", 2, "talk"),
    ]
    assert [(day.said, day.runs) for day in times.days] == [(2, 0), (1, 0)]
    assert times.last == times.sections[-1].end
    assert "secret" not in times.model_dump_json()


def test_a_zone_there_is_not_says_so(talk):  # noqa: F811
    with pytest.raises(HeinzelError, match="no time zone"):
        times_of(talk.crud, talk.session, "Woods/Larch")


@pytest.mark.usefixtures("asks")
def test_an_empty_chat_has_no_times(talk):  # noqa: F811
    times = times_of(talk.crud, talk.session, "UTC")
    assert (times.last, times.sections, times.days) == (0, [], [])


@pytest.mark.usefixtures("asks")
def test_a_page_opens_around_a_message_and_goes_on_both_ways(talk):  # noqa: F811
    for number in range(40):
        talk.said(f"Question {number}", f"Answer {number}", days=-1)
    whole = talk.crud.snapshot(talk.session, limit=200).messages
    meant = next(each for each in whole if each.text == "Question 20")
    page = talk.crud.snapshot(talk.session, around=meant.seq, limit=20)
    texts = [each.text for each in page.messages]
    assert page.place == meant.seq
    assert texts.index("Question 20") == 6, "some of what was before stands above it"
    assert len(texts) == 20
    assert talk.crud.snapshot(talk.session, cursor=page.earlier_cursor, limit=20).messages[-1].text == "Answer 16"
    assert talk.crud.snapshot(talk.session, cursor=page.next_cursor, limit=20).messages[0].text == "Question 27"


@pytest.mark.usefixtures("asks")
def test_a_page_around_the_newest_message_is_the_end_of_the_chat(talk):  # noqa: F811
    for number in range(30):
        talk.said(f"Question {number}", f"Answer {number}", days=-1)
    page = talk.crud.snapshot(talk.session, around=10**9, limit=20)
    assert [page.messages[-1].text, len(page.messages), page.next_cursor] == ["Answer 29", 20, None]


@pytest.mark.usefixtures("asks")
def test_a_page_opens_at_a_moment(talk):  # noqa: F811
    talk.said("Early", "Yes.", days=-5)
    talk.said("Late", "Yes.", days=-1)
    now = datetime.now(UTC)
    meant = {each.seq: each.text for each in talk.crud.snapshot(talk.session).messages}
    assert meant[talk.crud.snapshot(talk.session, around=now - timedelta(days=3)).place] == "Late"
    assert meant[talk.crud.snapshot(talk.session, around=now - timedelta(days=30)).place] == "Early"
    assert meant[talk.crud.snapshot(talk.session, around=now + timedelta(days=1)).place] == "Yes."


@pytest.mark.usefixtures("asks")
def test_a_name_the_person_gave_stays_whatever_the_model_says(talk):  # noqa: F811
    talk.said("Which songs does the choir sing?", "Three.", days=-3)
    talk.said("Where is my umbrella?", "In the hall.", days=-1)
    one, two = (each.place for each in times_of(talk.crud, talk.session, "UTC").sections)
    keep_headings(talk.crud, talk.session, {one: "Choir", two: "Umbrella"}, "model")
    keep_headings(talk.crud, talk.session, {one: "  Our   songs "}, "person")
    keep_headings(talk.crud, talk.session, {one: "Singing"}, "model")
    named = [(each.title, each.by) for each in times_of(talk.crud, talk.session, "UTC").sections]
    assert named == [("Our songs", "person"), ("Umbrella", "model")]
    keep_headings(talk.crud, talk.session, {one: ""}, "person")
    assert times_of(talk.crud, talk.session, "UTC").sections[0].title == ""


@pytest.mark.usefixtures("asks")
def test_a_sheet_full_of_the_longest_headings_can_be_kept_and_a_broken_one_costs_no_chat(talk):  # noqa: F811
    talk.said("Hello", "Hello.")
    longest = dict.fromkeys(range(128, 256), "合" * _chat_headings.LONGEST)
    keep_headings(talk.crud, talk.session, longest, "model")
    assert len(headings_of(talk.crud, talk.session, longest)) == len(longest)
    root = talk.crud.repository.owner_store("control", lambda _a, _b: {}, "t").root
    (root / talk.session / "checkpoint-headings-1.json").write_text("{\n")
    assert headings_of(talk.crud, talk.session, longest) == {}


@pytest.mark.usefixtures("asks")
def test_the_headings_stand_with_the_chat_and_not_in_its_journal(talk):  # noqa: F811
    talk.said("Hello", "Hello.")
    before = len(talk.crud.repository.control_read(talk.session).events)
    keep_headings(talk.crud, talk.session, {1: "Larch"}, "person")
    assert len(talk.crud.repository.control_read(talk.session).events) == before


@pytest.mark.usefixtures("asks")
def test_a_guess_leaves_the_disk_once_its_messages_are_gone_and_the_persons_own_heading_stays(talk):  # noqa: F811
    talk.said("Which songs does the choir sing?", "Three.", days=-3)
    talk.said("Where is my umbrella?", "In the hall.", days=-2)
    talk.said("And the birch?", "In March.", days=-1)
    one, two, three = (each.place for each in times_of(talk.crud, talk.session, "UTC").sections)
    keep_headings(talk.crud, talk.session, {one: "Choir", three: "Birch"}, "model")
    keep_headings(talk.crud, talk.session, {two: "Umbrella"}, "person")
    folder = talk.crud.repository.owner_store("control", lambda _a, _b: {}, "t").root / talk.session
    kept = {event.data["body_id"] for event in talk.events("message.accepted") + talk.events("message.replied")[-1:]}
    kept -= {event.data["body_id"] for event in talk.events("message.accepted")[:2]}
    for body in (folder / "turns").iterdir():
        if body.stem not in kept:
            body.unlink()
    assert [each.title for each in times_of(talk.crud, talk.session, "UTC").sections] == ["", "Umbrella", "Birch"]
    sheet = (folder / "checkpoint-headings-0.json").read_text()
    assert "Choir" not in sheet
    assert "Umbrella" in sheet
    assert "Birch" in sheet


# The search ----------------------------------------------------------------------------------------------------------


def looked(talk, words: str = "", **more):  # noqa: F811
    with talk.person.user.local("web-session"):
        return find(talk.crud, ChatQuestion(session_id=talk.session, words=words, **more))


def test_every_word_must_be_there_and_the_newest_comes_first(talk):  # noqa: F811
    talk.said("Is the choir on Friday?", "The choir sings on Friday.", days=-9)
    talk.said("And the band?", "On Friday too.", days=-2)
    found = looked(talk, "friday choir")
    assert [hit.text for hit in found.hits] == ["The choir sings on Friday.", "Is the choir on Friday?"]
    assert (found.total, found.places, found.looked) == (2, [hit.place for hit in found.hits], 4)


def test_the_words_are_marked_where_they_stand_also_with_other_letters(talk):  # noqa: F811
    talk.said("Ja, die Chöre!", "Der Kirchenchor.")
    marked = {hit.text: [hit.text[begin:end] for begin, end in hit.marks] for hit in looked(talk, "chor").hits}
    assert marked == {"Ja, die Chöre!": ["Chör"], "Der Kirchenchor.": ["chor"]}


def test_a_long_message_is_shown_around_the_word(talk):  # noqa: F811
    talk.said("x", "so " * 400 + "the umbrella " + "and " * 400)
    [hit] = looked(talk, "umbrella").hits
    assert "umbrella" in hit.text
    assert len(hit.text) <= CUT + 2
    assert [hit.text[begin:end] for begin, end in hit.marks] == ["umbrella"]


def test_only_a_day_or_only_what_one_of_them_said(talk):  # noqa: F811
    talk.said("Larch one", "Larch two", days=-9)
    talk.said("Larch three", "Larch four", days=-2)
    day = (datetime.now(UTC) - timedelta(days=2)).date()
    assert {hit.text for hit in looked(talk, "larch", since=day, until=day).hits} == {"Larch three", "Larch four"}
    assert {hit.text for hit in looked(talk, "larch", who="person").hits} == {"Larch one", "Larch three"}
    assert looked(talk, "larch", who="heinzel", since=day).total == 1


def test_a_look_for_nothing_says_so_and_signs_alone_find_nothing(talk):  # noqa: F811
    with pytest.raises(HeinzelError, match="what to look for"):
        looked(talk)
    assert looked(talk, "?!").total == 0


def test_all_chats_are_looked_through_without_a_name(talk):  # noqa: F811
    talk.said("Larch here", "Yes.")
    with talk.person.user.local("web-session"):
        other = talk.crud.new_chat("other", "Anton", None).session_id
        talk.crud.accept(other, MessageRequest(request_id="o-1", text="Larch there"))
        found = find(talk.crud, ChatQuestion(words="larch"))
    assert {(hit.session_id, hit.text) for hit in found.hits} == {(talk.session, "Larch here"), (other, "Larch there")}
    assert (found.places, found.damaged) == ([], 0)


@pytest.mark.parametrize("journal", ["main", "control"])
def test_one_damaged_chat_is_counted_and_the_others_are_looked_through(talk, journal):  # noqa: F811
    talk.said("Larch here", "Yes.")
    with talk.person.user.local("web-session"):
        other = talk.crud.new_chat("other", "Anton", None).session_id
        talk.crud.accept(other, MessageRequest(request_id="o-1", text="Larch there"))
        root = talk.crud.repository.owner_store(journal, lambda _a, _b: {}, "t").root
        with (root / other / "session.jsonl").open("a") as spine:
            spine.write("{}\n")
        found = find(talk.crud, ChatQuestion(words="larch"))
        assert [(hit.session_id, hit.text) for hit in found.hits] == [(talk.session, "Larch here")]
        assert (found.total, found.damaged) == (1, 1)
        if journal == "control":
            with pytest.raises(HeinzelError):  # asked for by itself, it says what is wrong
                find(talk.crud, ChatQuestion(session_id=other, words="larch"))


def test_the_line_that_woke_a_heinzel_for_a_message_is_never_found_for_the_chat_hides_it(talk):  # noqa: F811
    talk.said("Did Nele write?", "Not yet.", days=-1)
    now = datetime.now(UTC).isoformat()
    began = {"job_id": JOB, "title": "Message from Nele", "meant_for": now, "started_at": now, "until": now}
    with talk.person.user.local("cli"), talk.crud.repository.control_writer(talk.session) as writer:
        writer.append(STARTED, key="run-1", data=began)
    talk.ask("Message from Nele, 10:32", key="run-1")
    talk.answer("run-1", "Nele says the choir sings.")
    with talk.person.user.local("web-session"):
        whole = talk.crud.snapshot(talk.session).messages
    assert [each.text for each in whole if each.job_run and each.role == "user"] == ["Message from Nele, 10:32"]
    assert [hit.text for hit in looked(talk, "nele").hits] == ["Nele says the choir sings.", "Did Nele write?"]


@pytest.mark.parametrize(
    ("said", "text", "marked"),
    [("red", "shared red RED", ["red", "RED"]), ("bike red", "a red bike", ["red", "bike"]), ("ß", "Straße ß", ["ß"])],
)
def test_marks_follow_the_same_rule_as_finding(said, text, marked):
    term = Term.of(said)
    assert [text[begin:end] for begin, end in term.spans_in(text)] == marked
