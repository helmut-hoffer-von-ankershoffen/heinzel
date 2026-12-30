"""The end of a task in every change of its side: named, taken away, passed or kept (ADR 0264, `_rule_ends`)."""

import json
from datetime import timedelta
from itertools import pairwise
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _own_tools
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._own_models import OwnWhen
from heinzel.modules.heinzel._own_operations import register_own_operations
from heinzel.modules.heinzel._own_schema import schema
from heinzel.modules.heinzel._own_view import own_times
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_rule_operations_test import FILE, call, ends, in_days, world
from tests.unit.modules.heinzel_rule_world import Dial

__all__ = ["berlin", "call", "world"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TRIGGER, DAILY, ONCE = {"rule": {"when": FILE}}, {"at": ["08:00"]}, "once"
NEVER = (None, None)


@pytest.fixture(autouse=True)
def quiet(world, monkeypatch):
    Dial.values_now["todo.md"] = 0
    monkeypatch.setattr(_own_tools, "_READ_IT", -1)  # one moment is meant at the first call


def change(world, side, **ends_named):
    """Its Heinzel changes the side."""
    task = world.entry().entry_id
    said = {"once": f"{in_days(world, 2)}T08:00"} if side == ONCE else side
    return world.says({"do": "change", "entry": task, **said, **ends_named})


def there(world, task) -> bool:
    return task in {each.entry_id for each in own_times(world.crud, world.session).entries}


# From a trigger that ends on day 7 or after 5 times: each step is a side and the ends named with it, as days from now;
# then what the task itself says, and what it says once it is on its trigger again.
KEPT, NAMED, GONE = {}, {"until": 3}, {"until": "", "times": 0}
WAYS = [
    # kept
    ([(DAILY, KEPT)], (7, 5), (7, 5)),
    ([(ONCE, KEPT)], NEVER, (7, 5)),
    ([(ONCE, KEPT), (DAILY, KEPT)], NEVER, (7, 5)),
    ([(DAILY, KEPT), (ONCE, KEPT)], NEVER, (7, 5)),
    ([(ONCE, KEPT), (ONCE, KEPT)], NEVER, (7, 5)),
    # named
    ([(DAILY, NAMED)], (3, 5), (3, 5)),
    ([(ONCE, NAMED)], NEVER, (3, 5)),
    ([(ONCE, {"times": 2})], NEVER, (7, 2)),
    ([(ONCE, KEPT), (DAILY, NAMED)], (3, None), (3, 5)),
    ([(ONCE, KEPT), (DAILY, NAMED), (ONCE, KEPT)], NEVER, (3, 5)),
    ([(ONCE, KEPT), ({}, NAMED)], NEVER, (3, 5)),
    # taken away
    ([(DAILY, GONE)], NEVER, NEVER),
    ([(ONCE, GONE)], NEVER, NEVER),
    ([(ONCE, {"until": ""})], NEVER, (None, 5)),
    ([(ONCE, {"times": 0})], NEVER, (7, None)),
    ([(ONCE, KEPT), (DAILY, GONE)], NEVER, NEVER),
    ([(ONCE, KEPT), (DAILY, KEPT), ({}, GONE)], NEVER, NEVER),
    ([(ONCE, KEPT), ({}, GONE)], NEVER, NEVER),
    ([(DAILY, GONE), (ONCE, KEPT)], NEVER, NEVER),
    ([(ONCE, KEPT), (DAILY, NAMED), ({}, GONE)], NEVER, NEVER),
]


def on(world, end) -> tuple:
    until, count = end
    return until and in_days(world, until), count


def named(world, said) -> dict:
    return said | ({"until": in_days(world, said["until"])} if said.get("until") else {})


@pytest.mark.parametrize("by", ["its Heinzel", "the toggle", "the toggle after a restart"])
@pytest.mark.parametrize("way", WAYS)
def test_an_end_counts_waits_or_is_gone(world, call, way, by):
    steps, beside, back = way
    world.trigger(FILE, until=in_days(world, 7), times=5)
    for side, said in steps:
        change(world, side, **named(world, said))
    assert world.entry().when.rule is None
    assert ends(world) == on(world, beside)
    OwnWhen.model_validate_json(world.entry().when.model_dump_json())  # as an older hz reads it, too
    if by == "its Heinzel":
        change(world, TRIGGER)
    else:
        if by != "the toggle":
            world.restart()
        call("task_runs_on", task_id=world.entry().entry_id, side="trigger")
    assert world.entry().when.rule is not None
    assert ends(world) == on(world, back)


@pytest.mark.parametrize(("said", "back"), [(NAMED, (3, 5)), (GONE, NEVER), ({"until": ""}, (None, 5))])
def test_an_end_named_with_the_trigger_itself_counts_before_one_that_waits(world, said, back):
    world.trigger(FILE, until=in_days(world, 7), times=5)
    change(world, ONCE)
    change(world, TRIGGER, **named(world, said))
    assert ends(world) == on(world, back)


@pytest.mark.parametrize("between", [[ONCE], [ONCE, DAILY]])
def test_the_toggle_drops_an_end_that_passed_while_it_waited_and_says_so(world, call, between):
    world.trigger(FILE, until=in_days(world, 2), times=5)
    task = world.entry().entry_id
    world.says({"do": "change", "once": f"{in_days(world, 6)}T08:00"})
    if DAILY in between:
        change(world, DAILY)
    world.wait(days=4)
    assert there(world, task)
    said = call("task_runs_on", task_id=task, side="trigger").says
    assert said.startswith("Its end had passed, so it has none now: on ")
    assert said.count(".") == 1
    assert ends(world) == (None, 5)
    assert there(world, task)
    assert not world.its.one(world.session, task).over(world.now)
    Dial.values_now["todo.md"] = 0
    world.look()
    Dial.values_now["todo.md"] = 12
    assert world.look() == 1


def test_the_toggle_gives_a_task_whose_trigger_has_ended_its_times_without_that_end(world, call):
    world.says({"do": "add", "what": "does it", "prompt": "Do it.", **DAILY})
    change(world, TRIGGER, until=in_days(world, 2))
    task = world.entry().entry_id
    world.wait(days=4)
    assert "Its end had passed" in call("task_runs_on", task_id=task, side="schedule").says
    assert ends(world) == NEVER
    assert there(world, task)


def test_the_toggle_says_that_an_end_waits_and_that_it_counts_again(world, call):
    world.says({"do": "add", "what": "does it", "prompt": "Do it.", "once": f"{in_days(world, 2)}T08:00"})
    change(world, TRIGGER, until=in_days(world, 7), times=5)
    task = world.entry().entry_id
    waits = call("task_runs_on", task_id=task, side="schedule").says
    assert waits.startswith("One moment alone has no end, so its end waits with its trigger: 5 times, until on ")
    assert call("task_runs_on", task_id=task, side="schedule").says == "", "nothing changed"
    assert call("task_runs_on", task_id=task, side="trigger").says.startswith("Its end counts again: 5 times, until on")
    assert ends(world) == (in_days(world, 7), 5)


@pytest.mark.parametrize("passed", ["the moment", "every time before its end"])
def test_the_toggle_leaves_a_task_on_its_trigger_when_its_times_would_never_come(world, call, passed):
    times = {"once": f"{in_days(world, 2)}T08:00"} if passed == "the moment" else {"at": ["08:00"]}
    world.says({"do": "add", "what": "does it", "prompt": "Do it.", **times})
    change(world, TRIGGER)
    task = world.entry().entry_id
    if passed == "the moment":
        world.wait(days=4)
    else:
        change(world, {"until": f"{world.now + timedelta(minutes=20):%Y-%m-%dT%H:%M}+00:00"})
    was = world.entry().when
    with pytest.raises(HeinzelError, match="in the chat"):
        call("task_runs_on", task_id=task, side="schedule")
    assert world.entry().when == was
    assert there(world, task)


@pytest.mark.parametrize("way", ["to times", "to the trigger"])
def test_its_heinzel_hears_how_a_passed_end_is_taken_away(world, way):
    world.trigger(FILE, until=in_days(world, 2))
    task = world.entry().entry_id
    if way == "to the trigger":
        world.says({"do": "change", "once": f"{in_days(world, 6)}T08:00"})
    world.wait(days=4)
    said = {"do": "change", "entry": task, **(DAILY if way == "to times" else TRIGGER)}
    with pytest.raises(HeinzelError, match=r"its end has passed: on .* until empty: then it has no end"):
        world.says(said)
    world.says({**said, "until": ""})
    assert ends(world) == NEVER
    assert there(world, task)


def test_the_tool_says_how_an_end_is_taken_away():
    fields = json.loads(json.dumps(schema({})["schema"]))["properties"]
    assert "empty: it has no end any more" in fields["until"]["description"]
    assert "0: any number" in fields["times"]["description"]
    assert fields["times"]["minimum"] == 0


@pytest.mark.parametrize("side", [DAILY, ONCE])
@pytest.mark.parametrize("said", [KEPT, NAMED, GONE])
def test_undo_brings_back_the_very_end_that_stood_also_one_that_waits(world, side, said):
    world.trigger(FILE, until=in_days(world, 7), times=5)
    stood = [world.entry().when]
    for step in (ONCE, side):
        world.wait(minutes=1)
        change(world, step, **(named(world, said) if step is side else {}))
        stood.append(world.entry().when)
    mine = [each.change_id for each in Changes(world.crud, world.session).seen().changes]
    before = [was for was, now in pairwise(stood) if was != now]  # the same words again are no change
    for change_id, was in zip(mine, reversed(before), strict=False):
        Changes(world.crud, world.session).undo(change_id, [])
        world.restart()
        assert world.entry().when == was


@pytest.mark.parametrize(("times", "back"), [({"at": ["09:00"]}, NEVER), ({"once": "5"}, (7, 5))])
def test_an_entry_written_anew_whole_has_the_end_it_says(world, call, times, back):
    operations = {}

    def operation(**_said):
        return lambda function: operations.setdefault(function.__name__, function)

    register_own_operations(SimpleNamespace(operation=operation, job=operation))
    world.trigger(FILE, until=in_days(world, 7), times=5)
    change(world, ONCE)
    task = world.entry().entry_id
    said = {"once": f"{in_days(world, 5)}T08:00"} if "once" in times else times
    operations["save_own_entry"](
        service=world.crud,
        kernel=world.kernel,
        current=world.user,
        session_id=world.session,
        what="does it",
        prompt="Do it.",
        entry_id=task,
        **said,
    )
    call("task_runs_on", task_id=task, side="trigger")
    assert ends(world) == on(world, back)
