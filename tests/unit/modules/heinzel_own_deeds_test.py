"""A Heinzel says what it did from hz's record, and no name of what may repeat something private (ADR 0259)."""

import re
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _commands, _own_deeds, _transcript_tools, _two_places
from heinzel.modules.heinzel._data_journal import note_read, note_stranger
from heinzel.modules.heinzel._done_files import Files
from heinzel.modules.heinzel._interactive_turn import interactive_turn_id
from heinzel.modules.heinzel._job_records import ENDED, ROLE, SAVED, STARTED
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._own_deeds import NAME, DeedsTool
from heinzel.modules.heinzel._own_records import OWN_SAVED
from heinzel.modules.heinzel._own_run_tools import OwnRunTools
from heinzel.modules.heinzel._space_record import Whose as ChangedBy
from tests.unit.modules.heinzel_done_test import Pip
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac
from tests.unit.modules.heinzel_thing_turn_test import results

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
LONG_AGO = {"from": "2020-01-01"}


class Doer(Pip):
    """A Heinzel whose record the test writes, where doing it for real would take a whole hz."""

    def told(self, **asked) -> str:
        return DeedsTool(self.kernel, self.crud, self.session, talks=True).do(LONG_AGO | asked)

    def write(self, kind, *, key=None, turn=None, **data) -> None:
        with self.crud.repository.control_writer(self.session) as writer:
            writer.append(kind, key=key, turn=turn, data=data)

    def answers(self, turn: str) -> str:
        """An answer of the chat that begins; its turn."""
        self.write("interactive.started", key=turn, turn=turn, message_id=turn)
        return turn

    def helper(self, turn: str, name: str, state: str = "done", **ended) -> None:
        self.write("helper.started", key=f"h-{name}", turn=turn, id=f"h-{name}", name=name, task=name)
        self.write("helper.ended", key=f"h-{name}-ended", id=f"h-{name}", state=state, words=f"{name} said", **ended)

    def ran(self, run: str, title: str, job: str = "job-1", outcome: str = "done") -> str:
        """A run of a job, begun and ended; its turn."""
        until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        self.write(STARTED, key=run, job_id=job, title=title, until=until, meant_for=None)
        turn = self.answers(interactive_turn_id(run))
        self.write(ENDED, key=run, job_id=job, outcome=outcome)
        return turn

    def file(self, name: str, *whose, outside: int = 0) -> None:
        record = self.hands.record()
        record.look()
        (self.space / name).write_text(name)
        record.look([ChangedBy(*each) for each in whose], outside=outside)

    def note(self, title: str, turn: str, **mark) -> None:
        by = NoteBy(heinzel=self.session, name="Pip", turn=turn)
        NoteBook(self.kernel).make(Whose(by, NoteMark(**mark)), title, "Said.")


@pytest.fixture
def pip(make_kernel, monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    made = Doer(kernel, user)
    with user.local("web-session"):
        yield made


def lines(said: str) -> list[str]:
    """What it did, without the times."""
    return [line[6:] for line in said.splitlines() if re.match(r"\d\d:\d\d ", line)]


# What must not be told ------------------------------------------------------------------------------------------------


@on_a_mac
@pytest.mark.parametrize("mark", [note_read, note_stranger])
def test_what_was_done_in_a_turn_that_read_something_has_no_name(pip, mark):
    pip.run("Go", ("Letter of Dr Larch", "echo a > larch.txt; exit 3"))
    turn = interactive_turn_id("turn-1")
    pip.helper(turn, "larch-look")
    pip.note("Larch", turn)
    assert pip.told().lower().count("larch") == 4
    mark(pip.crud.repository, pip.session, turn, "mail")
    said = pip.told()
    assert "larch" not in said.lower()
    assert [line.split(", after")[0] for line in lines(said)] == [
        "command (name left out): failed with exit code 3",
        "made a file (name left out)",
        "sub-Heinzel (name left out): done",
        "wrote a new note (name left out)",
    ]
    assert "transcript_search" in said


@pytest.mark.parametrize("ended", [{"outside": True}, {"private": True}])
def test_a_sub_heinzel_that_read_something_has_no_name(pip, ended):
    pip.helper(pip.answers("turn-a"), "larch", **ended)
    assert lines(pip.told()) == ["sub-Heinzel (name left out): done"]


def test_a_mark_on_the_sub_heinzel_alone_counts_as_well(pip):
    pip.helper(pip.answers("turn-a"), "larch")
    note_read(pip.crud.repository, pip.session, "turn-a.h-larch", "mail")
    assert lines(pip.told()) == ["sub-Heinzel (name left out): done"]


def test_a_turn_hz_does_not_know_counts_as_one_that_read(pip):
    pip.helper("turn-nobody", "larch")
    pip.note("larch", "")
    pip.file("larch.txt", (pip.session, "", "Larch"))
    pip.file("larch2.txt", (pip.session, "c-gone", "Larch"))
    said = pip.told()
    assert "larch" not in said
    assert len(lines(said)) == 4


def test_a_file_or_a_note_with_somebody_elses_words_has_no_name_after_a_clean_turn_too(pip, monkeypatch):
    turn = pip.answers("turn-a")
    monkeypatch.setattr(_own_deeds.Deeds, "_all_clean", lambda *_: True)
    pip.file("larch.txt", (pip.session, "", "x"), outside=1)
    pip.file("plain.txt", (pip.session, "", "x"))
    pip.note("larch", turn, strangers=True)
    pip.note("larch letter", turn, private=["mail"])
    pip.note("Beans", turn)
    assert lines(pip.told()) == [
        "made a file (name left out)",
        "made a file in Files “plain.txt”",
        "wrote a new note (name left out)",
        "wrote a new note (name left out)",
        "wrote a new note “Beans”",
    ]


def test_a_later_answer_of_a_chat_that_heard_a_stranger_has_no_names_even_without_a_mark(pip):
    pip.helper(pip.answers("turn-a"), "before")
    pip.answers("turn-b")
    note_stranger(pip.crud.repository, pip.session, "turn-b", "web")
    pip.write("message.replied", key="turn-b", turn="turn-b", message_id="reply-b")
    pip.helper(pip.answers("turn-c"), "larch")
    said = pip.told()
    assert "“before”" in said
    assert "larch" not in said
    pip.ran("run-1", "Water the beans")
    assert "“Water the beans”" in pip.told(), "a run hears nothing of the chat"


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        (SAVED, {"job_id": "job-1", "after_reading": True}),
        (ROLE, {"after_reading": True}),
        (OWN_SAVED, {"entry_id": "job-1", "after_reading": True}),
        (OWN_SAVED, {"entry_id": "job-1"}),  # its words can't be read, so nobody knows
        (SAVED, {"job_id": "job-1", "after_reading": "?"}),
    ],
)
def test_a_run_whose_own_words_were_written_after_a_read_has_no_name(pip, kind, data):
    pip.ran("run-1", "Larch")
    assert "Larch" in pip.told()
    pip.write(kind, **data)
    assert lines(pip.told()) == ["run of a job (name left out): done"]


def test_a_run_that_read_mail_has_no_name(pip):
    note_read(pip.crud.repository, pip.session, pip.ran("run-1", "Larch", outcome="failed"), "mail")
    assert lines(pip.told()) == ["run of a job (name left out): failed"]


def test_nothing_of_another_heinzel_is_told(pip):
    other = Doer.__new__(Doer)
    other.__dict__ |= pip.__dict__
    other.session = pip.crud.new_chat("other", "Nora").session_id
    turn = other.answers("turn-a")
    other.helper(turn, "larch")
    other.note("larch", turn)
    other.file("larch.txt", (other.session, "", "x"))
    other.ran("run-1", "larch")
    assert "nothing" in pip.told()
    pip.file("both.txt", (pip.session, "", "x"), (other.session, "", "larch"))
    [line] = lines(pip.told())
    assert line.startswith("made a file (name left out): another Heinzel worked there at the same time")


@on_a_mac
def test_neither_what_went_in_nor_what_came_back_nor_a_key_is_told(pip):
    pip.run("Go", ("Use token=larch77larch", "echo oak; exit 1"))
    pip.helper(interactive_turn_id("turn-1"), "look", "failed", answer="birch")
    said = pip.told()
    assert "“Use token=[hidden]”" in said
    assert not any(word in said for word in ("larch", "oak", "birch", "look said", "exit 1;"))


# What it is for -------------------------------------------------------------------------------------------------------


@on_a_mac
def test_a_day_comes_back_whole_in_order_and_with_what_failed(pip):
    pip.run("Write it", ("Write the list", "echo milk > list.txt"))
    pip.run("Fail", ("Count", "exit 3"))
    turn = interactive_turn_id("turn-2")
    pip.helper(turn, "find the ladder")
    pip.ran("run-1", "Water the beans", outcome="failed")
    pip.note("Beans", turn)
    said = pip.told()
    assert [re.sub(r", after [\d.]+ seconds", "", line) for line in lines(said)] == [
        "command “Write the list”: done",
        "made a file in Files “list.txt”",
        "command “Count”: failed with exit code 3",
        "sub-Heinzel “find the ladder”: done",
        "run of a job “Water the beans”: failed",
        "wrote a new note “Beans”",
    ]
    assert (
        "In all: 1 change of a file, 2 commands (1 failed), 1 sub-Heinzel, 1 run of a job (1 failed), "
        "1 change of a note." in said
    )
    assert f"{datetime.now().astimezone():%a %Y-%m-%d}:" in said
    failed = pip.told(failed=True)
    assert [line.split(":")[0] for line in lines(failed)] == ["command “Count”", "run of a job “Water the beans”"]
    # The same files as its person sees under Done.
    shown = Files(pip.crud, pip.session, pip.hands, pip.works().commands).page().files
    assert [each.path for each in shown] == ["list.txt"]


@on_a_mac
def test_the_tool_is_there_in_a_chat_and_leaves_the_record_as_it_was(pip):
    pip.run("Write it", ("Write the list", "echo milk > list.txt"))
    before = pip.crud.repository.control_read(pip.session).events
    pip.told()
    assert pip.crud.repository.control_read(pip.session).events == before
    [said] = results(pip.says("What did you do today?", calls=[(NAME, {})]))
    assert "“list.txt”" in said
    turn = interactive_turn_id("turn-2")
    events = [e for e in pip.crud.repository.control_read(pip.session).events if e.turn == turn]
    assert not {e.kind for e in events} & {"data.read", "outside.heard"}, "whoever asks hears nothing private"


def test_it_is_there_when_the_heinzel_woke_itself(pip):
    pip.helper(pip.answers("turn-a"), "find the ladder")
    tools = OwnRunTools(pip.crud, pip.session, pip.kernel, run=True)
    assert NAME in tools.names
    assert NAME in {each["name"] for each in tools.schemas()}
    assert "“find the ladder”" in tools.dispatch(NAME, dict(LONG_AGO))


def test_an_empty_day_says_so(pip):
    said = pip.told(**{"from": "2020-01-01", "to": "2020-01-01"})
    assert said == "What you did from Wed 2020-01-01 00:00 to Wed 2020-01-01 23:59, by hz's record: nothing."


@pytest.mark.parametrize(
    "asked", [{"from": "2026-01-02", "to": "2026-01-01"}, {"from": "soon"}, {"from": "2100-01-01"}, {"whose": "Nora"}]
)
def test_what_does_not_fit_is_refused(pip, asked):
    with pytest.raises(HeinzelError):
        DeedsTool(pip.kernel, pip.crud, pip.session, talks=True).do(asked)


def test_a_long_week_is_cut_and_every_part_of_it_can_be_had(pip, monkeypatch):
    begin = datetime.now(UTC) - timedelta(days=6)
    clock = SimpleNamespace(now=begin)
    monkeypatch.setattr(pip.crud.repository, "clock", lambda: clock.now)
    turn = pip.answers("turn-a")
    for number in range(300):
        clock.now = begin + timedelta(minutes=20 * number)
        pip.helper(turn, f"task {number:03}")
    seen, asked, parts = set[str](), {"from": f"{begin - timedelta(days=1):%Y-%m-%d}"}, 0
    while asked:
        said = pip.told(**asked)
        assert len(said) < _own_deeds.ROOM + 1500
        seen |= set(re.findall(r"“(task \d+)”", said))
        more = re.search(r"ask again with from “(.+?)” and to “(.+?)”", said)
        asked, parts = ({"from": more[1], "to": more[2]} if more else {}), parts + 1
        assert parts < 10
    assert parts > 1
    assert len(seen) == 300


def test_many_files_of_one_moment_are_one_line(pip, monkeypatch):
    monkeypatch.setattr(_own_deeds.Deeds, "_all_clean", lambda *_: True)
    record = pip.hands.record()
    record.look()
    for number in range(40):
        (pip.space / f"p{number:02}.txt").write_text("x")
    record.look([ChangedBy(pip.session, "", "x")])
    [line] = lines(pip.told())
    assert line.startswith("made 40 files in Files “p00.txt”")
    assert line.endswith("“p11.txt” and 28 more")
    assert "40 changes of files" in pip.told()


def test_what_still_works_is_told_today_and_what_was_lost_says_so(pip, monkeypatch):
    clock = SimpleNamespace(now=datetime.now(UTC) - timedelta(days=2))
    monkeypatch.setattr(pip.crud.repository, "clock", lambda: clock.now)
    turn = pip.answers("turn-a")
    pip.write("helper.started", turn=turn, id="h-1", name="long one", task="x")
    monkeypatch.setattr(_own_deeds, "at_work", lambda *_: True)
    today = DeedsTool(pip.kernel, pip.crud, pip.session, talks=True)
    assert "“long one”: still at work" in today.do({})
    monkeypatch.setattr(_own_deeds, "at_work", lambda *_: False)
    assert "nothing" in today.do({})
    assert "“long one”: was cut off" in pip.told()


def test_a_part_that_cannot_be_read_is_named(pip, monkeypatch):
    def broken(*_args, **_more):
        raise HeinzelError(str(_args))

    monkeypatch.setattr(_own_deeds, "noted", broken)
    assert "The notes can't be read now" in pip.told()


def test_its_day_and_its_times_are_on_the_clock_of_the_person(pip, monkeypatch):
    """A person who travels has another clock than the workspace (ADR 0251)."""
    for hours in (13, -11):  # one of the two has another day than here
        zone = timezone(timedelta(hours=hours))
        for module in (_two_places, _transcript_tools):
            monkeypatch.setattr(module, "person_zone", lambda zone=zone: zone)
        pip.note(f"Beans {hours}", "")
        now = datetime.now(UTC)
        said = pip.told(**{"from": "today"})
        times = {f"{at.astimezone(zone):%H:%M}" for at in (now, now - timedelta(minutes=1))}
        assert re.findall(r"^\d\d:\d\d", said, re.MULTILINE)[-1] in times
        assert f"{now.astimezone(zone):%a %Y-%m-%d}:" in said
