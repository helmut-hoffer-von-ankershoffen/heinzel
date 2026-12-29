"""Rules on files, tools, programs and variables, from what the Heinzel writes down to the run (ADR 0264)."""

import contextlib
import json
import os
import shutil
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import (
    _rule_files,
    _rule_process,
    _rule_sources,
    _rule_tools,
    _thing_folder,
    _thing_models,
)
from heinzel.modules.heinzel._data_journal import READ
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._rule_models import Comparison
from heinzel.modules.heinzel._rule_sources import Look, found, source_of
from heinzel.modules.heinzel._rule_values import NothingThereError
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.testing import scaled
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_rule_world import LISBON, PORTO, World

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

OWN_KINDS = _rule_sources.kind_of


class RealFiles(World):
    """The made-up world with real files, and tools and programs that the test makes."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        monkeypatch.setattr(_rule_sources, "kind_of", OWN_KINDS)
        monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)
        self.home = (tmp_path / "home").resolve()
        self.home.mkdir()
        monkeypatch.setattr(_thing_folder, "_home", lambda: self.home)
        monkeypatch.setenv("HOME", str(self.home))
        self.files = tmp_path / "data" / "Heinzel" / "Files"
        self.files.mkdir(parents=True)
        self.programs, self.answers, self.asked = set[str](), dict[str, object](), list[str]()
        monkeypatch.setattr(_rule_process, "_running", lambda _look: [_program(name) for name in self.programs])
        monkeypatch.setattr(_rule_tools, "Reading", lambda *_: self)

    def put(self, name: str, text: str | bytes, *, ago: float = 10, top: Path | None = None) -> Path:
        """Somebody saves a file, `ago` seconds before now."""
        path = (top or self.files) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode() if isinstance(text, str) else text)
        at = self.now.timestamp() - ago
        os.utime(path, (at, at))
        return path

    def at_moment(self, **more) -> Look:
        return Look(self.kernel, self.crud, self.session, self.now, **more)

    # What stands for the tools of hz

    def agreed(self, read):
        return read.model_copy(update={"stamp": "s"})

    def answer(self, read):
        self.asked.append(read.tool)
        said = self.answers.get(read.tool)
        if isinstance(said, Exception):
            raise said
        return said, False


def _program(name: str):
    return SimpleNamespace(info={"name": name}, pid=1, create_time=lambda: 1.0, memory_percent=lambda: 12.5)


def _boxes(many: int) -> str:
    return "# Todo\n" + "- [x] done\n" + "- [ ] open\n" * many


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = RealFiles(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


# The cases ------------------------------------------------------------------------------------------------------------


def test_more_than_ten_open_tasks_in_todo(world):  # case 2
    world.put("todo.md", _boxes(3))
    said = world.trigger({"of": {"file": "todo.md", "take": "open"}, "more": 10, "back": 7})
    assert "the number of open tasks in “Files/todo.md” is more than 10 (until below 7)" in said
    assert "now 3: not so" in said
    began = world.look()
    for many in (10, 11, 12, 9, 11, 8, 12):
        world.put("todo.md", _boxes(many), ago=10)
        began += world.look()
        world.restart()
    assert began == 1
    assert "the number of open tasks in “Files/todo.md”: 11" in world.prompts[-1]
    world.put("todo.md", _boxes(6))
    assert world.look() == 0
    world.put("todo.md", _boxes(11))
    assert world.look() == 1


SPENDING = {"file": "spending.csv", "way": "amount", "take": "sum", "where": {"date": "$month"}}


def test_the_sum_of_a_month_wakes_once_however_often_the_file_changes(world):  # case 3
    month, before = f"{world.now:%Y-%m}", f"{world.now - timedelta(days=40):%Y-%m-%d}"
    lines = ["date,category,amount", f"{before},books,900"]
    world.put("spending.csv", "\n".join(lines) + "\n")
    said = world.trigger({"of": SPENDING, "more": 500})
    assert "the sum of “amount” in “Files/spending.csv” (only where “date” is in this month) is more than 500" in said
    assert "now 0: not so" in said
    began = world.look()
    for amount in (200, 200, 90, 11, 40, 60, 100):
        lines.append(f"{month}-02,books,{amount}")
        world.put("spending.csv", "\n".join(lines) + "\n")
        began += world.look()
        if amount == 11:
            assert began == 1
            assert ": 501" in world.prompts[-1]
            world.restart()
    assert began == 1
    world.wait(days=32)  # another month: the sum begins anew, although nobody touched the file
    assert world.look() == 0
    assert world.shows().outcome is False


def test_a_project_becomes_blocked(world):  # case 4
    world.put("project.yaml", "name: Porto\nstatus: open\n")
    said = world.trigger({"of": {"file": "Files/project.yaml", "way": "status"}, "is": "blocked"})
    assert "“status” in “Files/project.yaml” is “blocked”" in said
    assert "foreign data" in said
    world.look()
    world.restart()
    world.put("project.yaml", "name: Porto\nstatus: Blocked\n")
    assert world.look() == 1
    heard = world.prompts[-1]
    assert heard.index("foreign data") < heard.index("in “Files/project.yaml”: Blocked")
    assert world.look() == 0


BUILD = {"of": {"tool": "counter_builds", "way": ["builds", 0, "state"]}, "is": "failed"}


def test_the_build_turns_red_and_green_again(world):  # case 5
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    world.trigger(BUILD, wake="both")
    began = world.look()
    world.answers["counter_builds"] = {"builds": [{"state": "failed"}]}
    began += world.look(1)
    assert began == 0  # hz asks every five minutes
    assert world.look(5) == 1
    world.answers["counter_builds"] = HeinzelError("the server is away")
    for _ in range(6):
        assert world.look(5) == 0
    world.restart()
    world.answers["counter_builds"] = {"builds": [{"state": "failed"}]}
    assert world.look(65) == 0
    assert world.shows().lines[0].part.known
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    assert world.look(5) == 1
    assert "stopped being true" in world.prompts[-1]


RUNS = {"of": {"program": "ffmpeg", "take": "runs"}, "is": True}


def test_when_the_program_is_done(world):  # case 6
    said = world.trigger(RUNS, wake="false")
    assert "“ffmpeg” runs on your Mac" in said
    assert "It is not true now, so nothing can end yet" in said
    world.look()
    world.programs.add("FFmpeg")
    assert world.look() == 0
    world.restart()
    world.programs.clear()
    assert world.look() == 1
    assert "stopped being true" in world.prompts[-1]


def test_a_red_build_or_many_tasks_while_at_work_on_a_weekday(world):  # case 11
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    world.put("todo.md", _boxes(2))
    world.trigger(
        {
            "all": [
                {"any": [BUILD, {"of": {"file": "todo.md", "take": "open"}, "more": 5}]},
                {"of": "near", "at": "work", "is": True},
                {"of": "weekday", "is": "weekday"},
            ]
        }
    )
    while world.now.weekday() != 0:
        world.wait(days=1)
    assert world.look() == 0
    world.put("todo.md", _boxes(6))
    assert world.look() == 0  # at home
    world.map.person = PORTO
    assert world.look() == 1
    world.answers["counter_builds"] = {"builds": [{"state": "failed"}]}
    world.restart()
    assert world.look(5) == 0  # it is so already
    world.map.person = LISBON
    assert world.look() == 0
    world.put("todo.md", _boxes(1))
    world.map.person = PORTO
    assert world.look() == 1


def test_a_film_is_done_or_failed_and_the_mac_has_power(world, monkeypatch):  # case 12
    on_battery = [False]
    monkeypatch.setattr("heinzel.modules.heinzel._rule_properties.OnBattery.now", _battery(on_battery))
    world.programs.add("ffmpeg")
    world.put("status.json", '{"state": "running"}')
    world.trigger(
        {
            "all": [
                {"any": [{"not": RUNS}, {"of": {"file": "status.json", "way": "state"}, "is": "failed"}]},
                {"not": {"of": "on_battery", "is": True}},
            ]
        }
    )
    assert world.look() == 0
    world.put("status.json", '{"state": "fai')  # half written: not known, so nothing turns
    assert world.look() == 0
    on_battery[0] = True
    world.look(5)
    world.put("status.json", '{"state": "failed"}')
    assert world.look() == 0
    on_battery[0] = False
    world.restart()
    assert world.look(5) == 1


def _battery(on: list[bool]):
    return lambda *_: _rule_sources.Value(on[0])


def test_money_or_money_and_bills(world):  # case 13
    month = f"{world.now:%Y-%m}"
    spent = f"date,category,amount\n{month}-01,eating out,90\n{month}-02,books,100\n"
    world.put("spending.csv", spent)
    world.put("bills.yaml", "bills:\n" + "  - {to: Tasca, state: open}\n" * 11 + "  - {to: Café, state: paid}\n")
    eating = {**SPENDING, "where": {"date": "$month", "category": "eating out"}}
    bills = {"file": "bills.yaml", "way": "bills", "take": "count", "where": {"state": "open"}}
    said = world.trigger(
        {"any": [{"of": SPENDING, "more": 500}, {"all": [{"of": eating, "more": 100}, {"of": bills, "more": 10}]}]}
    )
    assert "now 190: not so" in said
    assert "now 11: so" in said
    assert world.look() == 0
    world.put("spending.csv", spent + f"{month}-03,Eating out,20\n")
    assert world.look() == 1
    world.restart()
    world.put("spending.csv", spent + f"{month}-03,Eating out,420\n")
    assert world.look() == 0


# Files ----------------------------------------------------------------------------------------------------------------


OPEN = {"file": "todo.md", "take": "open"}


def value(world, spec: dict, *, keep: dict | None = None, **more):
    [kind] = [word for word in spec if word in _rule_sources.WITH_WORDS]
    each = Comparison(of=kind, way="is", value="x", spec=spec)
    return found(world.at_moment(**more), each, keep if keep is not None else {})


def test_what_the_run_writes_itself_does_not_wake_it(world, monkeypatch):
    world.put("todo.md", _boxes(0))
    world.trigger({"of": OPEN, "more": 0}, wake="both")
    world.look()
    own = world.own._carry_out

    def writes(*args):
        ended = own(*args)
        world.put("todo.md", _boxes(0), ago=0)  # this very moment
        return ended

    monkeypatch.setattr(world.own, "_carry_out", writes)
    world.put("todo.md", _boxes(1))
    assert world.look() == 1
    assert [world.look() for _ in range(3)] == [0, 0, 0]
    assert world.shows().changes[0].why == "a run of this Heinzel changed it itself"


def test_a_file_that_something_writes_right_now_is_left_until_it_is_still(world):
    world.put("todo.md", _boxes(1), ago=0.5)
    known = dict[str, tuple]()
    assert "writing into the file" in value(world, OPEN, answers=known).why
    world.wait(seconds=30)
    assert value(world, OPEN, answers=known).value == 1
    for _ in range(4):  # a log that never rests is read after two minutes all the same
        world.wait(seconds=30)
        world.put("todo.md", _boxes(2), ago=0.5)
        assert value(world, OPEN, answers=known).value is None
    world.wait(seconds=30)
    world.put("todo.md", _boxes(3), ago=0.5)
    assert value(world, OPEN, answers=known).value == 3


def test_an_unchanged_file_is_not_read_again_and_a_replaced_one_is(world, monkeypatch):
    world.put("todo.md", _boxes(1))
    read, reads = _rule_files.read_marked, list[str]()
    monkeypatch.setattr(_rule_files, "read_marked", lambda *args: reads.append(args[1]) or read(*args))
    keep, answers = {}, {}
    assert value(world, OPEN, keep=keep, answers=answers).value == 1
    assert value(world, {**OPEN, "take": "done"}, answers=answers).value == 1
    world.wait(minutes=1)
    assert value(world, OPEN, keep=keep).value == 1
    assert reads == ["todo.md"]
    at = world.files / "todo.md"
    info = at.stat()
    world.put("new.md", _boxes(0) + "- [ ] opex\n")
    os.utime(world.files / "new.md", ns=(info.st_atime_ns, info.st_mtime_ns))
    (world.files / "new.md").replace(at)  # the same size and time, and another file
    world.put("todo.md", _boxes(2), top=world.files / "sub")
    assert value(world, OPEN, keep=keep).value == 1
    assert len(reads) == 2


def test_a_file_that_is_gone_or_comes_later_is_not_known(world):
    said = world.trigger({"of": {**OPEN, "file": "later.md"}, "more": 2})
    assert "not known: there is no such file now" in said
    world.look()
    world.put("later.md", _boxes(1))
    assert world.look() == 0
    world.put("later.md", _boxes(5))
    assert world.look() == 1
    (world.files / "later.md").unlink()
    assert world.look() == 0
    assert world.shows().lines[0].part.known is False
    world.put("later.md", _boxes(5))
    assert world.look() == 0


@pytest.mark.parametrize(
    ("of", "why"),
    [
        ({"file": ".env"}, "no hidden file"),
        ({"file": "Files/../../state/x.json", "way": "a"}, "no hidden file"),
        ({"file": "/etc/passwd.txt", "take": "lines"}, "none of the folders"),
        ({"file": "~/Letters/june.md", "take": "lines"}, "none of the folders"),
        ({"file": "film.mov", "take": "count"}, "end in md"),
        ({"file": ""}, "place of one file"),
        ({"file": "todo.md", "lines": 3}, "not with lines"),
        ({"file": "todo.md", "take": "open", "way": "a"}, "Say one of these"),
        ({"file": "todo.md", "has": "a", "heading": "b"}, "Say one of these"),
        ({"file": "todo.md", "way": "price", "take": "sum"}, "no table"),
        ({"file": "todo.md", "take": "lines", "under": ""}, "under is a text"),
        ({"file": "todo.md", "way": "x", "under": "Out"}, "no heading “Out”"),
        ({"file": "a.csv", "take": "open"}, "for Markdown"),
        ({"file": "a.csv", "way": "price", "take": "sum"}, "There are"),
        ({"file": "todo.md", "take": "open", "tool": "x"}, "knows no"),
    ],
)
def test_what_can_not_be_watched_is_refused_with_what_is_right(world, of, why):
    world.put("todo.md", _boxes(1))
    world.put("a.csv", "date,amount\n2027-01-01,1\n")
    with pytest.raises(HeinzelError, match=why):
        world.trigger({"of": of, "more": 1})


@pytest.mark.parametrize(
    ("of", "compared", "why"),
    [
        (OPEN, {"is": "many"}, "can't be compared|a number"),
        (OPEN, {"is": True}, "no yes or no"),
        (OPEN, {"more": "20:00"}, "with a number"),
        ({"file": "todo.md", "has": "open"}, {"more": 1}, "true or false"),
        ({"file": "a.yaml", "way": "status"}, {"more": 1}, "a text and no number|can't be compared"),
    ],
)
def test_a_value_that_can_not_be_compared_so_is_refused(world, of, compared, why):
    world.put("todo.md", _boxes(1))
    world.put("a.yaml", "status: open")
    with pytest.raises(HeinzelError, match=why):
        world.trigger({"of": of, **compared})


def test_words_and_headings_are_true_or_false_in_both_languages(world):
    world.put("todo.md", _boxes(1))
    said = world.trigger(
        {
            "any": [
                {"of": {"file": "todo.md", "has": "Pay the rent", "under": "Todo"}, "is": True},
                {"of": {"file": "todo.md", "heading": "Out"}, "is": True},
            ]
        }
    )
    assert "“Pay the rent” stands in “Files/todo.md” under “Todo”" in said
    german = world.entry().when.rule.said.de
    assert "„Pay the rent“ in „Files/todo.md“ unter „Todo“ steht" in german
    assert "die Überschrift „Out“ in „Files/todo.md“ steht" in german
    world.look()
    world.put("todo.md", _boxes(1) + "\npay  the RENT\n")
    assert world.look() == 1


def test_too_large_hidden_or_led_elsewhere_by_a_link(world):
    world.put("big.csv", b"a\n" + b"1\n" * 500_001)
    assert "larger than 1 MB" in value(world, {"file": "Files/big.csv", "take": "count"}).why
    outside = world.put("secret.md", _boxes(3), top=world.home)
    (world.files / "link.md").symlink_to(outside)
    assert "no such file" in value(world, {"file": "Files/link.md", "take": "open"}).why
    (world.files / "way").symlink_to(world.home)
    assert "no such file" in value(world, {"file": "Files/way/secret.md", "take": "open"}).why


def test_only_in_icloud_is_not_known_and_nothing_is_fetched(world, monkeypatch):
    world.put("todo.md", _boxes(1))
    keep = {}
    assert value(world, OPEN, keep=keep).value == 1
    monkeypatch.setattr(_rule_files, "is_here", lambda _info: False)
    world.wait(minutes=1)
    assert value(world, OPEN, keep=keep).value == 1  # it is the same file still
    world.put("todo.md", _boxes(2))
    assert "only in iCloud" in value(world, OPEN, keep=keep).why


def test_a_folder_that_is_taken_back_is_closed_at_once(world):
    world.put("plan.csv", "who,price\nGreta,12\n", top=world.home / "Garden")
    things = ThingJournal(world.crud, world.session)
    things.give(str(world.home / "Garden"))
    said = world.trigger({"of": {"file": "garden/plan.csv", "way": "price", "take": "sum"}, "more": 100})
    assert "“~/Garden/plan.csv”" in said
    world.look()
    world.put("plan.csv", "who,price\nGreta,120\n", top=world.home / "Garden")
    assert world.look() == 1
    things.take_back(str(world.home / "Garden"))
    world.wait(minutes=1)
    assert world.look() == 0
    assert "none of the folders" in world.shows().lines[0].part.why


def test_a_folder_that_was_moved_is_not_known(world):
    world.put("plan.csv", "who,price\nGreta,12\n", top=world.home / "Garden")
    ThingJournal(world.crud, world.session).give(str(world.home / "Garden"))
    of = {"file": "~/Garden/plan.csv", "way": "price", "take": "sum"}
    assert value(world, of).value == 12
    shutil.move(world.home / "Garden", world.home / "Elsewhere")
    assert "no longer there" in value(world, of).why


def test_a_closed_note_is_not_read_and_an_open_one_is(world, monkeypatch):
    notes = world.files.parent / "Notes"
    path = world.put("own/Plan.md", _boxes(2), top=notes)
    closed = list[Path]()
    monkeypatch.setattr(_rule_files, "closed_notes", lambda _kernel: tuple(closed))
    own, other = ({"file": f"Notes/own/{name}", "take": "open"} for name in ("Plan.md", "plan.md"))
    alike = path.with_name("plan.md").exists()  # on a Mac; elsewhere other letters name another file, and there is none
    assert (value(world, own).value, value(world, other).value) == (2, 2 if alike else None)
    closed.append(path.resolve())
    for of, why in ((own, "note is closed"), (other, "note is closed" if alike else "no such file")):
        assert why in value(world, of).why
        assert why in value(world, of, trial=True).why


def test_a_disk_that_never_answers_holds_nothing_up(world, monkeypatch):
    import threading

    world.put("todo.md", _boxes(1))
    goes_on, own, asked = threading.Event(), _rule_files.opened_below, list[int]()
    monkeypatch.setattr(_rule_files, "_WAIT", 0.05)
    monkeypatch.setattr(
        _rule_files, "opened_below", lambda *way: asked.append(1) or goes_on.wait(scaled(30)) or own(*way)
    )
    for _ in range(3):
        assert "did not answer" in value(world, OPEN).why
    assert len(asked) == 1  # it is not asked again while it hangs
    goes_on.set()


def test_rows_keep_their_ids_while_others_come_and_go(world):
    world.put("mail.csv", "who,text\nA,hello\nB,bye\nA,hello\n")
    each = Comparison(of="", way="is", value="text", spec={"file": "mail.csv", "way": "text"})
    look = world.at_moment()
    _, source = source_of(each)
    kept = source.agreed(look, each)
    before = source.entries(look, kept)
    assert [one.text for one in before] == ["hello", "bye", "hello"]
    assert len({one.id for one in before}) == 3
    world.put("mail.csv", "who,text\nC,new\nA,hello\nB,bye\nA,hello\n")
    after = source.entries(world.at_moment(), kept)
    assert {one.id for one in before} < {one.id for one in after}
    world.put("todo.md", _boxes(2))
    lines = Comparison(of="", way="is", value="text", spec={"file": "todo.md"})
    assert [one.text for one in source.entries(world.at_moment(), lines)] == ["done", "open", "open"]


def test_the_words_of_a_stranger_mark_the_run_and_the_chat(world, monkeypatch):
    marks = list[str]()
    from heinzel.modules.heinzel._job_tools import JobTools

    own = JobTools.repeats_a_stranger
    monkeypatch.setattr(JobTools, "repeats_a_stranger", lambda tools: marks.append("run") or own(tools))
    world.put("p.yaml", "status: open", top=world.home / "Garden")  # who knows who wrote in there
    ThingJournal(world.crud, world.session).give(str(world.home / "Garden"))
    tool = world.tool()
    tool.dispatch(
        "wake_me",
        {
            "do": "add",
            "what": "w",
            "prompt": "p",
            "rule": {"when": {"of": {"file": "garden/p.yaml", "way": "status"}, "is": "blocked"}},
        },
    )
    assert tool._heard_a_stranger()
    assert not world.entry().after_reading  # its own trial makes no card of it
    events = world.crud.repository.control_read(world.session).events
    assert {event.data["kind"] for event in events if event.kind == READ} == {"documents"}
    world.look()
    world.put("p.yaml", "status: blocked", top=world.home / "Garden")
    assert world.look() == 1
    assert marks == ["run"]


OWN_STATUS, GIVEN_STATUS = ({"file": f"{at}p.yaml", "way": "status"} for at in ("", "garden/"))


@pytest.mark.parametrize(
    ("of", "card"),
    [
        (OPEN, False),  # a number
        (OWN_STATUS, False),  # a text in a file of the Heinzels, and hz knows of nobody else's words in it
        ({"tool": "counter_builds", "way": "state"}, False),  # a tool of hz itself
        (GIVEN_STATUS, True),
        ({"tool": "counter_builds", "way": "state", "args": {"of": "strangers"}}, True),
        ({"file": "p.yaml", "way": "nothing"}, False),  # it hears the names that are there, and tries again
        ({"file": "garden/p.yaml", "way": "nothing"}, True),
    ],
)
def test_after_a_trial_alone_the_same_answer_goes_on_at_once(world, monkeypatch, of, card):
    answers = world.answer
    monkeypatch.setattr(world, "answer", lambda read: (answers(read)[0], bool(read.args)))
    world.answers["counter_builds"] = {"state": "passed"}
    world.put("todo.md", _boxes(1))
    world.put("p.yaml", "status: open")
    world.put("p.yaml", "status: open", top=world.home / "Garden")
    ThingJournal(world.crud, world.session).give(str(world.home / "Garden"))
    rights = TurnDataRights(world.user, world.crud.repository, world.session, "turn-1", attended=True)
    tool = world.tool(rights=rights, message="tell me when it is blocked")
    add = {"do": "add", "what": "one", "prompt": "Do it."}
    compared = {"more": 10} if of is OPEN else {"is": "blocked"}
    with contextlib.suppress(NothingThereError):
        tool.dispatch("wake_me", add | {"rule": {"when": {"of": of, **compared}}})
    first = len(world.its.kept(world.session))
    heard = tool.dispatch("wake_me", add | {"what": "another", "at": ["09:00"]})
    assert ("card" in heard) is card
    assert len(world.its.kept(world.session)) == first + (not card)
    assert rights.has_read()  # what it says next may still repeat a private value, so nothing of it leaves hz
    if first and not card:
        mine = world.its.kept(world.session)[0].entry.entry_id
        change = {"do": "change", "entry": mine, "what": "one, but better"}
        assert "card" not in tool.dispatch("wake_me", change)
        assert not any(each.entry.after_reading for each in world.its.kept(world.session))
    rights.note_stranger("page")  # and now it reads a page
    assert "card" in tool.dispatch("wake_me", add | {"what": "a third", "at": ["10:00"]})


def test_a_run_that_hears_of_a_file_keeps_its_words_in(world, monkeypatch):
    own, made = world.own._tools, []
    monkeypatch.setattr(world.own, "_tools", lambda *args: made.append(own(*args)) or made[-1])
    world.put("todo.md", _boxes(1))
    world.trigger({"of": OPEN, "more": 2})
    world.look()
    world.put("todo.md", _boxes(3))
    assert world.look() == 1
    assert made[-1].told_in_private is True


# Tools ----------------------------------------------------------------------------------------------------------------


def test_two_rules_that_ask_the_same_tool_make_one_call(world):
    world.answers["counter_builds"] = {"builds": [{"state": "ok", "failures": 0}]}
    world.trigger(BUILD)
    world.trigger({"of": {"tool": "counter_builds", "way": "builds.0.failures"}, "more": 2}, what="another one")
    world.asked.clear()
    for _ in range(30):
        world.look(0.5)
    assert len(world.asked) in {3, 4}  # fifteen minutes


def test_a_tool_that_fails_is_asked_less_and_less_also_after_a_restart(world):
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    world.trigger(BUILD)
    world.asked.clear()
    world.answers["counter_builds"] = HeinzelError("away")
    at = list[float]()
    for minute in range(0, 240, 5):
        before = len(world.asked)
        world.look(5)
        world.restart()
        if len(world.asked) > before:
            at.append(minute)
    assert [b - a for a, b in pairwise(at)] == [10, 20, 40, 60, 60]
    assert "hz asks it again at" in world.shows().lines[0].part.why


def test_six_hundred_calls_are_enough_for_a_day(world):
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    used = {"tools": {"day": f"{world.now:%Y-%m-%d}", "calls": 600, "failed": {}}}
    of = {"tool": "counter_builds", "way": "builds.0.state", "stamp": "s"}
    assert "goes on tomorrow" in value(world, of, used=used).why
    world.wait(days=1)
    assert value(world, of, used=used).value == "ok"
    assert used["tools"]["calls"] == 1


@pytest.mark.parametrize(
    ("said", "why"),
    [
        (HeinzelError("You have not said that it may always read your mail"), "may always read your mail"),
        ({"complete": False, "builds": [{"state": "ok"}]}, "not complete"),
        ({"builds": []}, "no entry 0"),
        ({"build": "ok"}, "There are"),
    ],
)
def test_a_tool_without_a_value_now_is_refused_when_the_rule_is_set(world, said, why):
    world.answers["counter_builds"] = said
    with pytest.raises(HeinzelError, match=why):
        world.trigger(BUILD)


@pytest.mark.parametrize("name", sorted(_rule_tools.TOO_MUCH))
def test_a_tool_that_does_too_much_is_refused_by_name(world, name):
    with pytest.raises(HeinzelError, match="does not ask"):
        world.trigger({"of": {"tool": f"mcp__hz__{name}", "way": "a"}, "is": "b"})
    assert world.asked == []


def test_a_tool_that_hangs_ends_after_its_time(world, monkeypatch):
    import threading

    goes_on = threading.Event()
    monkeypatch.setattr(_rule_tools, "_ANSWERS_IN", 0.05)
    monkeypatch.setattr(world, "answer", lambda _read: goes_on.wait(scaled(30)) and ({}, False))
    of = {"tool": "slow", "way": "a", "stamp": "s"}
    assert "did not answer" in value(world, of).why
    goes_on.set()


# Programs and variables -----------------------------------------------------------------------------------------------


def test_programs_of_this_user_by_their_name_only(world, monkeypatch):
    monkeypatch.undo()
    look = world.at_moment()
    me = psutil.Process()
    listed = _rule_process._running(look)
    assert me.pid in {one.pid for one in listed}
    assert all(set(one.info) == {"name", "uids", "status"} for one in listed)  # never what it was started with
    assert _rule_process._running(look) is listed


def test_the_use_of_the_mac_by_a_program(world):
    world.programs.add("ffmpeg")
    said = world.trigger({"of": {"program": "ffmpeg", "take": "memory"}, "more": 50})
    assert "now 12.5: not so" in said
    assert "(until below 45)" in said
    said = world.trigger({"of": {"program": "ffmpeg", "take": "count"}, "more": 1}, what="counts them")
    assert "now 1: not so" in said


def test_the_use_of_the_processor_is_counted_between_two_looks(world, monkeypatch):
    clock, used = [0.0], {(1, 1.0): 5.0}
    monkeypatch.setattr(_rule_process, "monotonic", lambda: clock[0])
    monkeypatch.setattr(_rule_process, "_used", lambda _mine: dict(used))
    answers, of = {}, {"program": "ffmpeg", "take": "cpu"}
    assert "just begun" in value(world, of, answers=answers).why
    world.wait(seconds=30)
    clock[0], used[1, 1.0], used[2, 9.0] = 30.0, 20.0, 30.0
    assert value(world, of, answers=answers).value == 150.0


@pytest.mark.parametrize(
    ("when", "why"),
    [
        ({"of": {"program": "/usr/bin/ffmpeg"}, "is": True}, "without a path"),
        ({"of": {"program": "ffmpeg", "take": "arguments"}, "is": "x"}, "one of runs"),
        ({"of": {"program": "ffmpeg"}, "more": 1}, "true or false"),
        ({"of": {"program": "ffmpeg", "take": "cpu"}, "is": 3}, "more or less"),
        ({"of": {"variable": "AWS_ACCESS_KEY_ID"}, "is": "x"}, "looks like a key"),
        ({"of": {"variable": "GH_PAT"}, "is": "x"}, "looks like a key"),
        ({"of": {"variable": "HZ_TEST_PLAIN_A"}, "is": "x"}, "looks like a key"),
        ({"of": {"variable": "HZ_TEST_PLAIN_B"}, "is": "x"}, "looks like a key"),
        ({"of": {"variable": "HZ_TEST_NOT_THERE"}, "is": "x"}, "watch a file or a tool"),
        ({"of": {"variable": "A B"}, "is": "x"}, "name of one variable"),
        ({"of": {"variable": "HZ_TEST_STAGE"}, "is": True}, "a text"),
    ],
)
def test_what_a_program_and_a_variable_do_not_say(world, monkeypatch, when, why):
    monkeypatch.setenv("HZ_TEST_PLAIN_A", "postgres://me:word@db/x")
    monkeypatch.setenv("HZ_TEST_PLAIN_B", "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4zAb3dEf6h")
    monkeypatch.setenv("HZ_TEST_STAGE", "test")
    with pytest.raises(HeinzelError, match=why) as refused:
        world.trigger({**when})
    assert "word" not in str(refused.value)


def test_a_variable_as_hz_was_started_with_it(world, monkeypatch):
    monkeypatch.setenv("HZ_TEST_STAGE", "test")
    said = world.trigger({"of": {"variable": "$HZ_TEST_STAGE"}, "is": "live"})
    assert "the variable HZ_TEST_STAGE of hz is “live”" in said
    world.look()
    monkeypatch.setenv("HZ_TEST_STAGE", "live")
    world.restart()
    assert world.look(5) == 1


def test_an_agent_from_outside_sets_none_of_them(world, monkeypatch):
    world.put("todo.md", _boxes(1))
    monkeypatch.setenv("HZ_TEST_STAGE", "test")
    for module in (_rule_files, _rule_tools, _rule_process):
        monkeypatch.setattr(module, "from_outside", lambda: True)
    for of in (OPEN, {"tool": "x"}, {"program": "x"}, {"variable": "HZ_TEST_STAGE"}):
        with pytest.raises(HeinzelError, match="agent from outside"):
            world.trigger({"of": of, "more": 1})


def test_the_expression_says_all_that_is_asked(world):
    world.answers["counter_builds"] = {"builds": [{"state": "ok"}]}
    world.trigger({"of": {**BUILD["of"], "args": {"most": 3}}, "is": "failed"})
    assert json.dumps({"most": 3}) in world.shows().lines[0].text
