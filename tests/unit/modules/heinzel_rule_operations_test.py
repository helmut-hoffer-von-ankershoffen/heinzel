"""The look at a rule, the one toggle, the run right now, the service that looks, and the file of a run (ADR 0264)."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from heinzel import CallIdentity, CurrentUser, HeinzelError
from heinzel.modules.heinzel import _rule_runs, _rules
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._own_ask import _in_words
from heinzel.modules.heinzel._rule_operations import register_rule_operations
from heinzel.modules.heinzel._rule_runs import watch
from heinzel.modules.heinzel._rules import Rules
from heinzel.modules.heinzel._run_files import RunFiles
from tests.unit.modules.heinzel_job_runs_test import ALL
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_rule_world import HOME, LISBON, PORTO, WORK, Dial, World

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FILE = {"of": {"file": "todo.md"}, "more": 10, "back": 7}
NEAR = {"all": [{"of": "near", "at": "home", "is": True}, {"not": FILE}]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = World(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


@pytest.fixture
def call(world):
    """Call one of the operations as `who`, its person in the app unless said otherwise."""
    operations = {}

    def operation(**_said):
        return lambda function: operations.setdefault(function.__name__, function)

    register_rule_operations(SimpleNamespace(operation=operation, job=operation))
    given = {
        "service": world.crud,
        "kernel": world.kernel,
        "current": world.user,
        "chat": world.chat,
        "session_id": world.session,
    }

    def called(name, *, who="web-session", **arguments):
        function = operations[name]
        takes = {key: value for key, value in given.items() if key in function.__annotations__}
        with world.user.using(CallIdentity(world.user.owner(), who, "x", "hz", ALL)):
            return function(**takes, **arguments)

    return called


def test_a_rule_is_shown_with_every_value_its_last_changes_and_when_hz_looks_next(world, call):
    Dial.values_now["todo.md"] = 12
    world.trigger(NEAR)
    world.look()
    Dial.values_now["todo.md"] = 2
    world.look()
    shown = call("show_rule", task_id=world.entry().entry_id)
    assert shown.outcome is True
    assert shown.sentence.en == (
        "when you are at home, and also it is not so that (“todo.md” is more than 10 (until below 7))"
    )
    assert [(line.depth, line.part.value, line.part.holds) for line in shown.lines if line.part] == [
        (0, "yes", True),
        (0, "2", False),
    ]
    assert all(line.part.next_look > line.part.looked_at for line in shown.lines if line.part)
    assert [(each.became, each.woken) for each in shown.changes] == [(True, True)]
    assert "AND NOT file todo.md more 10, back 7" in shown.text


def test_a_card_has_the_same_expression_before_there_is_a_value(world, call):
    Dial.values_now["todo.md"] = 0
    world.trigger(NEAR)
    said = world.entry().when.rule.said
    shown = call("show_rule", task_id=world.entry().entry_id)
    assert said.expression == "\n".join(f"{'  ' * line.depth}{line.text}" for line in shown.lines)
    assert _in_words(world.crud, world.session, world.entry(), 0)["rule"].said == said


def test_an_agent_that_looks_hears_the_same_whether_anybody_is_at_home(world, call):
    world.trigger({"any": [NEAR["all"][0], {"not": FILE}]}, wake="both", times=2)
    task, heard = world.entry().entry_id, []
    Dial.values_now["todo.md"] = 12
    for spot in (LISBON, (40.0, -9.0), LISBON, (40.0, -9.0), None):
        world.map.person = spot
        world.look()
        heard.append(call("show_rule", who="mcp-stdio", task_id=task).model_dump_json())
    assert len(world.prompts) == 2  # it has woken as often as it may
    assert len(set(heard)) == 1
    for word in ("Home", "home", "near", "todo", "12", "does it", "2026-12"):
        assert word not in heard[0].replace(task, "").replace(world.session, "")
    assert '"outcome":null' in heard[0]
    assert "OR NOT a part" in heard[0]
    assert "near at Home" in call("show_rule", task_id=task).text


def test_a_place_that_is_gone_has_no_value_in_the_expression(world, call):
    world.trigger(NEAR["all"][0])
    world.look()
    world.map.places = [WORK]
    world.look()
    shown = call("show_rule", task_id=world.entry().entry_id)
    assert "near at a place that is gone    [not known" in shown.text


def test_circles_that_touch_are_named_when_the_rule_is_set(world):
    either = {"any": [{"of": "near", "at": at, "is": True} for at in ("home", "work")]}
    assert "touch" not in world.trigger(either)
    world.map.places = [HOME, WORK.model_copy(update={"latitude": LISBON[0] + 0.01, "longitude": LISBON[1]})]
    assert "the circles of “Home” and “work” touch" in world.trigger(either, what="does more")


def test_a_run_for_coming_and_leaving_hears_that_a_half_can_be_missing(world):
    world.trigger(NEAR["all"][0], wake="both")
    world.look()
    world.map.person = PORTO
    assert world.look() == 1
    assert "A device can miss a coming or a leaving" in world.prompts[-1]


def test_the_toggle_keeps_the_other_side_and_never_has_both(world, call):
    world.says({"do": "add", "what": "does it", "prompt": "Do it.", "every_minutes": 60})
    task = world.entry().entry_id
    with pytest.raises(HeinzelError, match="never ran on a trigger"):
        call("task_runs_on", task_id=task, side="trigger")
    Dial.values_now["todo.md"] = 0
    changed = call("task_runs_on", task_id=task, side="trigger", rule=json.dumps({"when": FILE}))
    assert (changed.runs_on, world.entry().when.every_minutes) == ("trigger", None)
    assert "[now 0: not so]" in changed.says
    call("task_runs_on", task_id=task, side="schedule")
    assert (world.entry().when.every_minutes, world.entry().when.rule) == (60, None)
    call("task_runs_on", task_id=task, side="trigger")
    assert world.entry().when.rule.when == FILE
    for who in ("mcp-stdio", "self-chat"):
        with pytest.raises(HeinzelError):
            call("task_runs_on", who=who, task_id=task, side="schedule")
    with pytest.raises(HeinzelError, match="A rule is JSON"):
        call("task_runs_on", task_id=task, side="trigger", rule="when it rains")


def ends(world) -> tuple:
    when = world.entry().when
    return when.until and f"{when.until:%Y-%m-%d}", when.count


def in_days(world, days: int) -> str:
    return f"{world.now + timedelta(days=days):%Y-%m-%d}"


@pytest.mark.parametrize("times", [{"at": ["08:00"]}, {"every_minutes": 120, "from": "08:00", "to": "20:00"}])
def test_the_end_of_a_task_goes_along_from_a_trigger_to_times_and_back(world, times):
    Dial.values_now["todo.md"] = 0
    end = in_days(world, 7)
    world.trigger(FILE, until=end, times=5)
    world.says({"do": "change", **times})
    assert world.entry().when.rule is None
    assert ends(world) == (end, 5)
    world.says({"do": "change", "rule": {"when": FILE}})
    assert ends(world) == (end, 5)
    world.wait(days=9)
    assert world.its.one(world.session, world.entry().entry_id).over(world.now)


def test_an_end_that_is_named_or_taken_away_with_the_new_times_counts(world):
    Dial.values_now["todo.md"] = 0
    world.trigger(FILE, until=in_days(world, 7), times=5)
    world.says({"do": "change", "at": ["08:00"], "until": in_days(world, 3)})
    assert ends(world) == (in_days(world, 3), 5)
    world.says({"do": "change", "rule": {"when": FILE}, "until": "", "times": 0})
    assert ends(world) == (None, None)
    world.says({"do": "change", "at": ["09:00"]})
    assert ends(world) == (None, None)


@pytest.mark.parametrize("by_the_toggle", [False, True])
def test_the_end_of_a_trigger_waits_with_its_rule_while_the_task_has_one_moment(world, call, by_the_toggle):
    Dial.values_now["todo.md"] = 0
    end, once = in_days(world, 7), f"{in_days(world, 2)}T08:00"
    if by_the_toggle:
        world.says({"do": "add", "what": "does it", "prompt": "Do it.", "once": once})
        world.says({"do": "change", "rule": {"when": FILE}, "until": end})
        call("task_runs_on", task_id=world.entry().entry_id, side="schedule")
    else:
        world.trigger(FILE, until=end)
        world.says({"do": "change", "once": once})
        world.says({"do": "change", "once": once})  # it asks once whether all else shall end
    assert world.entry().when.once is not None
    assert ends(world) == (None, None)
    if by_the_toggle:
        call("task_runs_on", task_id=world.entry().entry_id, side="trigger")
    else:
        world.says({"do": "change", "at": ["08:00"]})
        assert ends(world) == (None, None), "that was the end of the trigger"
        world.says({"do": "change", "rule": {"when": FILE}})
    assert world.entry().when.rule is not None
    assert ends(world) == (end, None)


def test_a_job_has_the_same_toggle(world, call):
    Dial.values_now["todo.md"] = 0
    world.job()
    call("task_runs_on", task_id="blog", side="trigger", rule=json.dumps({"when": FILE}))
    assert world.journal.jobs(world.session)[0].job.when.rule.when == FILE
    call("task_runs_on", task_id="blog", side="schedule")
    assert world.journal.jobs(world.session)[0].job.when.times == ["08:00"]
    with pytest.raises(HeinzelError, match="no such task"):
        call("task_runs_on", task_id="other", side="schedule")


def test_its_person_runs_an_entry_right_now_whatever_its_trigger_says(world, call):
    Dial.values_now["todo.md"] = 0
    world.trigger(FILE)
    ran = call("run_own_entry_now", entry_id=world.entry().entry_id)
    assert ran.outcome == "done"
    assert "Your person asked for this run right now" in world.prompts[-1]


def test_the_service_looks_at_all_rules_and_asks_for_the_run_of_the_one_that_turned(world, monkeypatch):
    world.kernel.resolve = _with_user(world)
    monkeypatch.setattr(_rule_runs, "switched_on", lambda: True)
    asked = []
    monkeypatch.setattr(_rule_runs._start_now, "ask", lambda _state, job, _now: asked.append(job))
    assert "no task runs on a trigger" in watch(world.kernel, world.crud, sleep=world.fail).result.reason
    Dial.values_now["todo.md"] = 0
    world.trigger(FILE)
    values = iter([0, 12, 12, 12])

    def goes_by(seconds):
        world.wait(seconds=seconds)
        Dial.values_now["todo.md"] = next(values)

    assert watch(world.kernel, world.crud, sleep=goes_by, clock=lambda: world.now, looks=4) is None
    assert asked == [_rule_runs.job_of(world.session)]
    monkeypatch.setattr(_rule_runs, "switched_on", lambda: False)
    assert watch(world.kernel, world.crud, sleep=world.fail, clock=lambda: world.now).result is not None


def test_the_service_starts_anew_after_half_an_hour_and_one_broken_rule_stops_no_other(world, monkeypatch):
    world.kernel.resolve = _with_user(world)
    monkeypatch.setattr(_rule_runs, "switched_on", lambda: True)
    Dial.values_now["todo.md"] = 0
    world.trigger(FILE)
    monkeypatch.setattr(_rule_runs.Rules, "look", lambda *_: 1 / 0)
    slept = []

    def goes_by(seconds):
        slept.append(seconds)
        world.wait(seconds=seconds)

    assert watch(world.kernel, world.crud, sleep=goes_by, clock=lambda: world.now) is None
    assert len(slept) == 60


def _with_user(world):
    own = world.kernel.resolve
    world.fail = lambda _seconds: pytest.fail("it waits, though there is nothing to look at")
    provides = world.kernel.provides
    world.kernel.provides = lambda kind: kind is CurrentUser or provides(kind)
    return lambda kind: world.user if kind is CurrentUser else own(kind)


# The case the whole began with: the minutes of a way, kept in one file ------------------------------------------------


@pytest.fixture
def its_file(world, tmp_path):
    heard = []
    return RunFiles(
        world.kernel,
        world.crud,
        world.session,
        "turn",
        heard=lambda: heard.append(True),
        strangers=lambda: False,
        private=lambda: False,
    )


def test_a_run_keeps_one_file_line_by_line(world, its_file):
    assert "There is no “commute.md”" in its_file.do({"do": "read", "file": "commute.md"})
    its_file.do({"do": "add", "file": "commute.md", "text": "Mon 08:02 left Home"})
    its_file.do({"do": "add", "file": "Files/commute.md", "text": "Mon 08:40 at work, 38 minutes"})
    shown = its_file.do({"do": "read", "file": "commute.md"})
    assert "Mon 08:02 left Home\nMon 08:40 at work, 38 minutes" in shown
    its_file.do({"do": "replace", "file": "commute.md", "old": "38 minutes", "text": "39 minutes"})
    assert "39 minutes" in its_file.do({"do": "read", "file": "commute.md"})
    with pytest.raises(HeinzelError, match="plain text alone"):
        its_file.do({"do": "add", "file": "commute.docx", "text": "x"})
    with pytest.raises(HeinzelError):
        its_file.do({"do": "add", "file": "../commute.md", "text": "x"})


def test_the_way_from_home_to_work_is_one_run_when_it_begins_and_one_when_it_ends(world):  # case 0
    leaves = {"of": "near", "at": "home", "is": False}
    arrives = {"of": "near", "at": "work", "is": True}
    world.trigger(leaves, what="notes the start")
    world.trigger(arrives, what="notes the end")
    world.look()
    began = []
    for spot in ((40.0, -9.0), PORTO, (40.0, -9.0), LISBON):
        world.map.person = spot
        world.look()
        began.append(world.prompts[-1])
    assert len({each for each in began if "near at Home: no" in each}) == 1
    assert sum("near at work: yes" in each for each in dict.fromkeys(began)) == 1


def test_words_of_a_version_without_triggers_are_read_as_ever():
    assert JobWhen.model_validate({"times": ["08:00"]}).rule is None
    assert "rule" not in JobWhen(times=["08:00"]).model_dump(mode="json", exclude_defaults=True)


def test_a_weather_task_logs_and_posts_each_change_once(world, its_file, monkeypatch):
    wakes = world.services[MessageWakes] = MessageWakes(world.kernel, world.crud, world.chat)
    published = []
    monkeypatch.setattr(wakes, "posted", lambda message, **_: published.append(message))
    world.trigger(
        {"of": "weather", "at": "home", "changes": True},
        what="Log the weather",
        prompt="Keep Weather.md and publish each change to #weather using own_file.",
    )
    assert world.look() == 0
    arguments = {"do": "weather", "file": "Weather.md", "topic": "#weather"}
    world.steps = [("own_file", arguments), ("own_file", arguments)]
    world.sky.is_at(LISBON, "rain")
    assert world.look(15) == 1
    assert len(published) == 1, world.heard
    [message] = published
    assert message.topics == ["weather"]
    assert "dry → rain" in message.text
    assert "Home" not in message.text
    assert its_file.do({"do": "read", "file": "Weather.md"}).count(message.text) == 1
    assert message.message_id in MessageJournal(world.crud).facts().written
    assert world.look(15) == 0
    assert len(published) == 1


@pytest.mark.parametrize("file", [None, " ", "Weather.txt"])
def test_weather_needs_a_markdown_filename(its_file, file):
    its_file._observations = ("- noon · dry → rain",)
    args = {"do": "weather"}
    if file is not None:
        args["file"] = file
    with pytest.raises((HeinzelError, ValidationError)):
        its_file.do(args)


def test_delayed_weather_changes_drain_in_order_after_restart(world, its_file, monkeypatch):
    wakes = world.services[MessageWakes] = MessageWakes(world.kernel, world.crud, world.chat)
    published = []
    monkeypatch.setattr(wakes, "posted", lambda message, **_: published.append(message.text))
    world.trigger({"of": "weather", "at": "home", "changes": True}, prompt="Keep Weather.md and post to #weather")
    rules = Rules(world.kernel, world.crud, world.session, world.known)
    rules.look(world.now)
    for index in range(13):
        world.wait(minutes=15)
        world.sky.is_at(LISBON, ("rain", "clear")[index % 2])
        rules.look(world.now)
    world.restart()
    for expected in [10, 13]:
        world.steps = [("own_file", {"do": "weather", "file": "Weather.md", "topic": "#weather"})]
        assert world.look() == 1
        assert len(published) == expected, world.heard
    assert len(set(published)) == 13
    assert published == sorted(published)
    assert all(line in its_file.do({"do": "read", "file": "Weather.md"}) for line in published)


def test_a_failed_weather_post_retries_the_same_file_line_after_restart(world, its_file, monkeypatch):
    wakes = world.services[MessageWakes] = MessageWakes(world.kernel, world.crud, world.chat)
    published = []
    monkeypatch.setattr(wakes, "posted", lambda message, **_: published.append(message.text))
    world.trigger({"of": "weather", "at": "home", "changes": True}, prompt="Keep Weather.md and post to #weather")
    world.look()
    args = {"do": "weather", "file": "Weather.md", "topic": "#weather"}
    world.steps = [("own_file", args)]
    world.sky.is_at(LISBON, "rain")

    def unavailable(*_args, **_kwargs):
        msg = "The journal is temporarily unavailable"
        raise HeinzelError(msg)

    with monkeypatch.context() as patch:
        patch.setattr(MessageJournal, "write", unavailable)
        assert world.look(15) == 1
    assert not published
    world.restart()
    world.steps = [("own_file", args)]
    assert world.look(16) == 1
    [line] = published
    assert its_file.do({"do": "read", "file": "Weather.md"}).count(line) == 1


def test_a_full_weather_queue_pauses_sampling_and_resumes_after_delivery(world, monkeypatch):
    monkeypatch.setattr(_rules, "_WEATHER_BACKLOG", 2)
    world.trigger({"of": "weather", "at": "home", "changes": True})
    rules = Rules(world.kernel, world.crud, world.session, world.known)
    rules.look(world.now)
    for condition in ("rain", "snow", "thunder"):
        world.wait(minutes=15)
        world.sky.is_at(LISBON, condition)
        rules.look(world.now)
    task = rules.memory.read().tasks[world.entry().entry_id]
    assert [change.observation for change in task.waits] == ["dry → rain", "rain → snow"]
    assert task.parts[0].value == "snow"
    assert world.look() == 1
    assert world.look() == 1
    assert "snow → storm" in world.prompts[-1]
