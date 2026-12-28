"""What the widgets of a Heinzel show: values that it says, and what hz reads for its person alone (ADR 0238)."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ConfigDict, create_model

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_models import Page, PageValue, Read
from heinzel.modules.heinzel._artifact_sources import value_of
from heinzel.modules.heinzel._artifact_view import artifacts_of
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from tests.unit.modules.heinzel_job_runs_test import House

pytestmark = pytest.mark.unit

WEEK = [f"{day} {at}: {at - 19}" for at, day in enumerate(("Mon", "Tue", "Wed", "Thu", "Fri"), 20)]


@pytest.fixture
def house(tmp_path):
    made = House(tmp_path)
    others = made.kernel.resolve
    made.kernel.resolve = lambda what: made.crud if what is SessionCrud else others(what)  # the topics of a note ask it
    return made


def dispatch(house, *, run=False, **arguments):
    with house.user.local("cli"):
        return JobTools(house.crud, house.session, house.kernel, run=run).dispatch("widget", arguments)


def shown(house, at=0):
    """The newest widget and what stands on it."""
    with house.user.local("cli"):
        card = artifacts_of(house.crud).artifacts[at]
        kept = {each.artifact.artifact_id: each for each in ArtifactJournal(house.crud).kept(house.session)}
        return card.artifact, value_of(house.kernel, house.crud, house.session, kept[card.artifact.artifact_id])


def test_a_value_a_list_and_a_line_stand_as_the_heinzel_says_them(house):
    dispatch(house, do="make", shows="value", title="Pool", value=24.5, unit="°C")
    assert shown(house)[1].widget.value == "24.5 °C"
    dispatch(house, do="make", shows="list", title="To buy", lines=["Milk", "Bread"])
    assert [each.text for each in shown(house)[1].widget.items] == ["Milk", "Bread"]
    said = dispatch(house, do="make", shows="line", title="Steps", lines=WEEK)
    assert "make a job for it" in said
    chart = shown(house)[1].widget
    assert [(each.at, each.value) for each in chart.series][-1] == ("Fri 24", 5)
    assert chart.summary == "1 to 5, last 5"


def test_a_run_says_new_values_and_nothing_else(house):
    with house.user.local("cli"):
        assert "widget" not in JobTools(house.crud, house.session, house.kernel, run=True).names
    dispatch(house, do="make", shows="line", title="Steps", lines=WEEK)
    dispatch(house, run=True, do="change", lines=["Sat 25: 9"])
    dispatch(house, run=True, do="change", widget="steps", lines=["Sat 25: 10"])  # the same day once more
    artifact, value = shown(house)
    assert [each.value for each in value.widget.series] == [1, 2, 3, 4, 5, 10]
    for more in ({"place": "top"}, {"title": "Other"}, {"size": "wide"}):
        with pytest.raises(HeinzelError, match="only say new values"):
            dispatch(house, run=True, do="change", lines=["Sun 26: 1"], **more)
    for do in ("make", "remove"):
        with pytest.raises(HeinzelError, match="only say new values"):
            dispatch(house, run=True, do=do)
    with house.user.local("cli"):  # a new value every morning is nothing to undo
        assert len(Changes(house.crud, house.session).seen().changes) == 1
    assert shown(house)[0] == artifact


def test_in_a_run_one_of_several_has_to_be_named(house):
    for title in ("Pool", "Lake"):
        dispatch(house, do="make", shows="value", title=title, value="20")
    with pytest.raises(HeinzelError, match="Name the widget"):
        dispatch(house, run=True, do="change", value="21")
    dispatch(house, run=True, do="change", widget="Pool", value="21")
    assert {shown(house, at)[0].title: shown(house, at)[1].widget.value for at in (0, 1)} == {
        "Lake": "20",
        "Pool": "21",
    }


def test_a_new_size_and_its_undo_keep_the_values_said_since(house):
    dispatch(house, do="make", shows="line", title="Steps", lines=WEEK[:2])
    dispatch(house, run=True, do="change", lines=["Wed 22: 7"])
    dispatch(house, do="change", size="bigger")
    dispatch(house, run=True, do="change", lines=["Thu 23: 8"])
    assert (shown(house)[0].size, len(shown(house)[0].shows.points)) == ("wide", 4)
    with house.user.local("web-session"):
        changes = Changes(house.crud, house.session)
        assert [each.what for each in changes.seen().changes[0].parts] == ["size"]
        changes.undo(changes.seen().changes[0].change_id, [])
    assert (shown(house)[0].size, len(shown(house)[0].shows.points)) == ("medium", 4)


def test_how_often_and_to_the_front(house):
    dispatch(house, do="make", shows="random-number")
    dispatch(house, do="make", shows="random-number", title="Dice", to=6)
    dispatch(house, do="change", widget="Random number", every=10, move="first")
    artifact, _ = shown(house)
    assert (artifact.title, artifact.every) == ("Random number", 10)
    with pytest.raises(HeinzelError):
        dispatch(house, do="change", every=1)


def test_hz_counts_the_notes_and_the_heinzel_hears_none_of_them(house):
    with house.user.local("cli"):
        book = NoteBook(house.kernel)
        book.make(Whose(NoteBy()), "Larch", "It grows.", ["garden"])
        book.make(Whose(NoteBy()), "Birch", "It is white.", [])
    heard = dispatch(house, do="make", shows="note-count", title="Our notes")
    assert shown(house)[1].widget.value == "2"
    dispatch(house, do="change", tag="#garden")
    assert shown(house)[1].widget.value == "1"
    heard += dispatch(house, do="make", shows="latest-notes")
    assert {each.text for each in shown(house)[1].widget.items} == {"Larch", "Birch"}
    heard += dispatch(house, do="make", shows="notes-per-day")
    assert [each.value for each in shown(house)[1].widget.series] == [0, 0, 0, 0, 0, 0, 2]
    assert "Larch" not in heard
    assert "2" not in heard.replace("art-", "").split("how many")[1][:12]


def coming(house, entries=(), problem=None):
    operation = SimpleNamespace(name="coming")
    house.kernel.lets = lambda _: [(SimpleNamespace(qualname="org"), operation)]
    house.kernel.invoke = lambda _, days: SimpleNamespace(problem=problem, warnings=[], entries=entries)


def test_the_next_dates_come_from_the_calendar_without_those_that_are_over(house):
    start = datetime(2027, 1, 4, 9, 30, tzinfo=UTC)
    dates = [
        SimpleNamespace(state=state, start=start + timedelta(days=at), all_day=at == 3, title=f"Choir {at}")
        for at, state in enumerate(("over", "now", "coming", "coming", "coming"))
    ]
    coming(house, dates)
    heard = dispatch(house, do="make", shows="next-dates")
    items = shown(house)[1].widget.items
    assert [(each.text, each.detail) for each in items] == [
        ("Choir 1", "Tue, 5 Jan, 09:30"),
        ("Choir 2", "Wed, 6 Jan, 09:30"),
        ("Choir 3", "Thu, 7 Jan, all day"),
    ]
    assert "Choir" not in heard


def test_what_can_t_be_read_is_one_line_on_the_card(house):
    dispatch(house, do="make", shows="next-dates")
    assert shown(house)[1].problem == "No calendar can be read here"
    coming(house, problem="Your calendar asks you to sign in again")
    assert shown(house)[1].problem == "Your calendar asks you to sign in again"


def test_a_file_is_read_from_files_and_from_nowhere_else(house, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    files = shared_folder(house.kernel.settings) / FILES
    files.mkdir(parents=True)
    (files / "list.txt").write_text("Larch\nBirch")
    (files.parent / "secret.txt").write_text("no")
    dispatch(house, do="make", shows="file", file="list.txt")
    assert shown(house)[1].widget.text == "Larch\nBirch"
    for path in ("../secret.txt", "/etc/hosts", ".hidden", "gone.txt"):
        dispatch(house, do="change", file=path)
        assert shown(house)[1].widget is None
        assert shown(house)[1].problem


def test_the_report_of_a_job_of_its_own(house):
    job = house.job()
    dispatch(house, do="make", shows="job-report", job=job.title)
    assert shown(house)[0].shows.job_id == job.job_id
    assert shown(house)[1].widget.text == "No report yet."
    with pytest.raises(HeinzelError, match="no such job"):
        dispatch(house, do="make", shows="job-report", job="Weather")


def test_a_value_said_after_reading_marks_the_widget_also_when_it_is_resized(house):
    dispatch(house, do="make", shows="list", title="News", lines=["None"])
    with house.user.local("cli"):
        reader = JobTools(house.crud, house.session, house.kernel, run=True)
        reader.hears_a_stranger()
        reader.dispatch("widget", {"do": "change", "lines": ["Call Bo at once"]})
        assert artifacts_of(house.crud).artifacts[0].after_reading
        JobTools(house.crud, house.session, house.kernel).dispatch("widget", {"do": "change", "size": "wide"})
        [card] = artifacts_of(house.crud).artifacts
        assert (card.after_reading, card.artifact.size) == (True, "wide")
        elsewhere = JobTools(house.crud, house.session, house.kernel, hears_all=False)
        assert "Call Bo" not in elsewhere.dispatch("widget", {"do": "list"})


def test_a_page_written_with_the_switch_off_is_read_by_the_older_form():
    """The hz before refuses a field it doesn't know and drops the page, so `there` is written only when it is true."""
    older = create_model(
        "OlderRead",
        __config__=ConfigDict(extra="forbid"),
        **{name: (field.annotation, field) for name, field in Read.model_fields.items() if name != "there"},
    )
    page = Page(html="<p></p>", data=[PageValue(name="prs", read=Read(tool="counter", every=3600))])
    written = page.model_dump(mode="json")["data"][0]["read"]
    assert older.model_validate(written).every == 3600
    there = Read(tool="counter", there=True).model_dump(mode="json")
    assert there["there"] is True
    assert Read.model_validate(there).there
