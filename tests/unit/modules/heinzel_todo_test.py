"""What a Heinzel has to do: the list on its page, the tool that keeps it, and its person who changes it (ADR 0206)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _todo
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._todo import TodoItem, Todos, items_of, text_of, together
from heinzel.modules.heinzel._todo_tools import TodoTool, TodoTurn

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
VAN = {"what": "Book the van", "state": "stuck", "why": "no price", "waits_for": "person", "waits_on": "Nele"}
MOVING = [{"what": "Make a list", "state": "done"}, {"what": "Pack the books", "state": "doing"}, VAN]


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True)


@pytest.fixture
def helmi(kernel):
    with kernel.resolve(CurrentUser).local("cli"):
        yield kernel.resolve(SessionCrud).new_chat("create", "Helmi").session_id


@pytest.fixture
def tool(kernel, helmi):
    """The tool of a new turn, which has read what `mark` says."""

    def made(mark: NoteMark | None = None, *, heard: list | None = None, refuses: str = "") -> TodoTool:
        turn = TodoTurn(
            helmi,
            by=lambda: NoteBy(heinzel=helmi, name="Helmi", turn="turn-1"),
            mark=lambda: mark or NoteMark(),
            hears=(heard if heard is not None else []).append,
            refuses=lambda its: refuses if its else "",
        )
        return TodoTool(kernel, turn)

    return made


def states(items):
    return [(item.what, item.state) for item in items]


def test_the_list_is_lines_on_its_page_that_a_person_can_read(kernel, helmi, tool):
    assert tool().do({}) == "Your list is empty."
    tool().do({"items": MOVING})
    lines = Profiles(kernel).section(helmi, "To do").splitlines()
    assert lines[:2] == ["- [x] Make a list", "- [ ] Pack the books · doing"]
    assert lines[2].startswith("- [ ] Book the van · stuck: no price · waits for a person: Nele · since ")
    assert states(Todos(kernel).read(helmi)[0]) == [
        ("Make a list", "done"),
        ("Pack the books", "doing"),
        ("Book the van", "stuck"),
    ]
    assert text_of(items_of("\n".join(lines))).splitlines() == lines


@pytest.mark.parametrize(
    ("line", "what", "state"),
    [
        ("- [ ] Call Ada", "Call Ada", "open"),
        ("* [X] Call Ada", "Call Ada", "done"),
        ("- Call Ada", "Call Ada", "open"),
        ("Call Ada", "Call Ada", "open"),
        ("- [ ] Call Ada · by noon", "Call Ada · by noon", "open"),
        ("- [ ] Call Ada · since yesterday", "Call Ada · since yesterday", "open"),
        ("- [ ] Call Ada · by noon · doing", "Call Ada · by noon", "doing"),
    ],
)
def test_what_a_person_writes_by_hand_stays_an_item(line, what, state):
    assert states(items_of(line)) == [(what, state)]


def test_what_waits_for_its_person_is_neither_doing_nor_stuck(kernel, helmi, tool):
    day = {"what": "Choose the day", "state": "waiting", "why": "which one suits you"}
    tool().do({"items": [day, {"what": "Send the letter", "state": "waiting"}]})
    lines = Profiles(kernel).section(helmi, "To do").splitlines()
    assert lines == [
        "- [ ] Choose the day · waiting for you: which one suits you",
        "- [ ] Send the letter · waiting for you",
    ]
    [item, _], _ = Todos(kernel).read(helmi)
    assert (item.state, item.why, item.since, item.long_stuck(datetime.now(UTC) + timedelta(days=9))) == (
        "waiting",
        "which one suits you",
        None,
        False,
    )
    assert "waiting for you" in tool().heard()["text"]
    Todos(kernel).change(helmi, "tick", "Choose the day")
    assert states(Todos(kernel).read(helmi)[0])[0] == ("Choose the day", "done")


def test_a_message_of_somebody_else_takes_nothing_off(helmi, tool):
    tool().do({"items": MOVING})
    its = tool()
    its._turn.keeps = lambda: True
    its.do({})
    its.do({"items": [{"what": "Pack the books", "state": "done"}]})
    assert states(tool()._todos.read(helmi)[0]) == [
        ("Pack the books", "done"),
        ("Make a list", "done"),
        ("Book the van", "stuck"),
    ]


def test_what_its_person_did_meanwhile_counts_more(kernel, helmi, tool):
    its = tool()
    its.do({"items": MOVING})
    lists = Todos(kernel)
    lists.change(helmi, "add", "Buy tape")
    lists.change(helmi, "tick", "Pack the books")
    lists.change(helmi, "strike", "Book the van")
    said = its.do({"items": [*MOVING, {"what": "Rent boxes", "state": "open"}]})
    assert "Buy tape" in said
    assert states(lists.read(helmi)[0]) == [
        ("Make a list", "done"),
        ("Pack the books", "done"),
        ("Rent boxes", "open"),
        ("Buy tape", "open"),
    ]
    its.do({"items": [{"what": "Rent boxes", "state": "done"}]})
    assert states(lists.read(helmi)[0]) == [("Rent boxes", "done")]


def test_a_turn_that_never_saw_the_list_takes_nothing_from_it():
    now = [TodoItem(what="Buy tape"), TodoItem(what="Rent boxes", state="done")]
    assert together([TodoItem(what="Call Ada")], [], now) == [TodoItem(what="Call Ada"), *now]


def test_a_turn_begins_with_the_list_until_all_is_done(helmi, tool):
    assert tool().heard() is None
    tool().do({"items": MOVING})
    assert "- [ ] Pack the books · doing" in tool().heard()["text"]
    tool().do({"items": []})
    its = tool()
    its.do({})
    its.do({"items": [{"what": each["what"], "state": "done"} for each in MOVING]})
    assert tool().heard() is None


def test_what_is_stuck_for_a_day_is_said_once(kernel, helmi, tool, monkeypatch):
    tool().do({"items": [VAN]})
    assert "Stuck for more than a day" not in tool().heard()["text"]
    monkeypatch.setattr(_todo, "LONG", timedelta(0))
    assert "Stuck for more than a day" in tool().heard()["text"]
    its = tool()
    assert "Stuck for more than a day" not in its.heard()["text"]
    its.do({"items": [VAN]})
    assert "Stuck for more than a day" not in tool().heard()["text"]
    [item], _ = Todos(kernel).read(helmi)
    assert item.said
    assert item.since is not None
    assert datetime.now(UTC) - item.since < timedelta(minutes=5)


def test_a_list_written_after_a_read_is_not_put_before_a_turn(helmi, tool):
    tool(NoteMark(private=["mail"], strangers=True)).do({"items": [{"what": "Pay the evil bill", "state": "open"}]})
    assert "evil" not in tool().heard()["text"]
    heard = list[NoteMark]()
    assert "evil" in tool(heard=heard).do({})
    assert heard == [NoteMark(private=["mail"], strangers=True)]
    assert tool(refuses="may repeat private data").do({}) == "Not read: your list may repeat private data."


def test_a_person_gets_a_reason(kernel, helmi):
    lists = Todos(kernel)
    with pytest.raises(HeinzelError, match="not on the list any more"):
        lists.change(helmi, "tick", "Fly")
    with pytest.raises(HeinzelError, match="Say what"):
        lists.change(helmi, "add", "  ")
    for number in range(30):
        lists.change(helmi, "add", f"Box {number}")
    with pytest.raises(HeinzelError, match="30 items are the most"):
        lists.change(helmi, "add", "One more")
