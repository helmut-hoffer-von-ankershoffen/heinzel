"""No answer to an agent says that a task on a trigger ran, for that says when somebody came or left (ADR 0264)."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, Config, Notifications, Settings
from heinzel.modules.ai import usage
from heinzel.modules.ai._usage import AiSettings, UsageLedger
from heinzel.modules.heinzel import _job_limit, _outside_runs
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._own_operations import register_own_operations
from heinzel.modules.system import daemon
from heinzel.modules.system.daemon._models import JobInfo, LogLine, TaskInfo
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.notify import NotifyService, NotifySettings, list_
from heinzel.modules.system.notify._native import Native
from heinzel.testing.transports import RestHarness
from tests.unit.modules.heinzel_job_runs_test import ALL
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_place_rules_test import SINTRA, Lisbon, near
from tests.unit.modules.made_up_devices import CASCAIS

__all__ = ["berlin"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
TITLE = "notes when you come to the Garden"


class Told(Lisbon):
    """The same world with the real notices and the real cost file, and an agent that asks over MCP."""

    def __init__(self, tmp_path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch)
        self.settings = Settings(state_dir=tmp_path / "state", data_dir=tmp_path / "data")
        self.real = NotifyService(
            self.settings, NotifySettings(), {}, clock=lambda: self.now, notifier=Native(None, detail="none here")
        )
        self.real.push_in_background = False
        self.services[Notifications] = self.real
        self.ledger = UsageLedger(self.settings, Config.empty())
        self.chat._usage = self.ledger.record
        self.operations = {}
        keep = SimpleNamespace(operation=lambda **_: lambda each: self.operations.setdefault(each.__name__, each))
        register_own_operations(keep)

    def agent(self):
        return self.user.using(CallIdentity(self.user.owner(), "mcp-stdio", "x", "hz", ALL))

    def comes_and_goes(self) -> None:
        assert self.moves(CASCAIS) == 1
        assert self.moves(SINTRA) == 1

    def spent(self):
        return usage(self.ledger, AiSettings(), self.user, "month", "job")

    def answers(self) -> dict[str, str]:
        """What every such answer says, as text."""
        with self.agent():
            chat = self.crud.snapshot(self.session)
            [listed] = self.crud.listing().sessions
            return {
                "session": chat.model_dump_json(),
                "sessions": listed.model_dump_json(),
                "terminal": repr(self.crud.recent_history(self.session)),
                "own-schedule": self.operations["own_schedule"](self.crud, self.user, self.session).model_dump_json(),
                "notices": list_(self.real, self.user).model_dump_json(),
                "costs": self.spent().model_copy(update={"today": None, "week": None, "month": None}).model_dump_json(),
                "totals": repr([(each.runs, each.tokens) for each in (self.spent().today, self.spent().month)]),
            }


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = Told(tmp_path, monkeypatch)
    made.set("home")
    made.set("Garden", CASCAIS)
    made.phone.goes(SINTRA)
    with made.user.local("web-session"):
        yield made


def test_an_agent_reads_the_same_before_a_crossing_after_it_and_after_the_task_is_gone(world):
    world.trigger(near("Garden"), wake="both", what=TITLE, tell="every-time")
    world.begins()
    before = world.answers()
    world.comes_and_goes()
    after = world.answers()
    assert after == before
    assert "Garden" not in "".join(after.values())
    messages = [each.text for each in world.crud.snapshot(world.session).messages]
    assert sum(TITLE[1:] in each for each in messages) == 2  # its person reads it all
    whole = world.operations["own_schedule"](world.crud, world.user, world.session)
    assert (whole.today, whole.entries[0].done) == (2, 2)
    world.its.drop_entry(world.session, world.entry().entry_id)
    gone = world.answers()
    assert {name: gone[name] for name in ("terminal", "notices", "costs", "totals")} == {
        name: before[name] for name in ("terminal", "notices", "costs", "totals")
    }
    with world.agent():
        assert world.crud.snapshot(world.session).model_dump_json() != ""
        own = world.operations["own_schedule"](world.crud, world.user, world.session)
        assert "Garden" not in world.crud.snapshot(world.session).model_dump_json()
    assert (own.today, own.last_run, own.works) == (0, "", False)


def test_the_same_holds_for_a_job_on_a_trigger(world):
    world.trigger(near("Garden"), wake="both")
    rule = world.entry().when.rule
    world.its.drop_entry(world.session, world.entry().entry_id)
    world.job(title="Notes at the Garden", when=JobWhen(rule=rule), tell="every-time")
    world.begins()
    before = world.answers()
    world.comes_and_goes()
    assert world.answers() == before
    world.job(title="Notes at the Garden", when=JobWhen(times=["08:00"]))  # it is on no trigger any more
    after = world.answers()
    assert [after[name] for name in ("terminal", "notices", "costs")] == [
        before[name] for name in ("terminal", "notices", "costs")
    ]


def test_a_notice_of_a_task_on_a_trigger_has_the_name_of_its_heinzel_and_the_words_for_its_person(world):
    world.trigger(near("Garden"), what=TITLE, tell="every-time")
    world.begins()
    assert world.moves(CASCAIS) == 1
    [notice] = list_(world.real, world.user).notices
    assert (notice.title, notice.body) == (notice.helper.name, "All pages answer.")
    assert "Garden" not in notice.model_dump_json()
    assert "Garden" not in world.ledger.path.read_text()
    [row] = world.spent().breakdowns["job"]
    assert (row.name, row.runs) == ("A task on a trigger", 1)


def test_a_task_on_a_schedule_is_still_told_to_an_agent(world):
    world.says({"do": "add", "what": "looks", "prompt": "Look.", "every_minutes": 60, "tell": "every-time"})
    world.wait(minutes=60)
    world.tick()
    heard = world.answers()
    assert '"done":1' in heard["own-schedule"]
    assert "All pages answer." in heard["notices"]
    assert '"name":"Looks"' in heard["costs"]


def test_the_service_tells_an_agent_not_when_a_heinzel_was_woken(world):
    at = world.now
    more = {"summary": "", "schedule": "", "scope": "personal", "timeout_seconds": 1, "retries": 0}
    jobs = [
        JobInfo(job=name, catch_up="latest", next_run=at, last_disposition="rendered", last_as_of=at, tried=at, **more)
        for name in ("heinzel:own-abc", "org:meetings")
    ]
    lines = [
        LogLine(at=at, level="INFO", message="done", job="heinzel:own-abc"),
        LogLine(at=at, level="INFO", message="posted 1 notice(s)"),
        LogLine(at=at, level="INFO", message="done", job="org:meetings"),
    ]
    status = daemon.DaemonStatus.model_construct(
        installed=False, overdue=[], tasks=[TaskInfo(id=each.job, trigger="every", last=at) for each in jobs]
    )
    service = SimpleNamespace(
        jobs=lambda: jobs, logs=lambda _: lines, status=lambda **_: status, state_dir=world.settings.state_dir
    )
    assert daemon.jobs(service, world.user) == jobs
    with world.agent():
        own, other = daemon.jobs(service, world.user)
        assert (own.job, own.last_as_of, own.tried, own.next_run) == ("heinzel:own-abc", None, None, None)
        assert other == jobs[1]
        assert [each.job for each in daemon.logs(service, world.user, 5)] == ["org:meetings"]
        assert [each.id for each in daemon.status(service, world.user).tasks] == ["org:meetings"]


def test_the_open_rest_server_tells_nobody_when_a_heinzel_was_woken(make_kernel, monkeypatch):
    """At `hz system serve api` nobody signs in, so whoever asks there hears what an agent hears."""
    came = datetime.fromisoformat("2026-12-29T11:06:00Z")
    more = {"summary": "", "schedule": "", "scope": "personal", "timeout_seconds": 1, "retries": 0}
    ran = [
        JobInfo(
            job="heinzel:own-abc", catch_up="latest", next_run=came, last_as_of=at, last_disposition="rendered", **more
        )
        for at in (came - timedelta(hours=1), came)
    ]
    now = [ran[0]]
    monkeypatch.setattr(DaemonService, "jobs", lambda *_, **__: list(now))
    monkeypatch.setattr(
        DaemonService, "logs", lambda *_: [LogLine(at=now[0].last_as_of, level="INFO", message="done", job=now[0].job)]
    )
    status = DaemonService.status

    def with_the_task(service, **said):
        its = TaskInfo(id=now[0].job, trigger="every", last=now[0].last_as_of)
        return status(service, **said).model_copy(update={"tasks": [its], "overdue": [now[0].job]})

    monkeypatch.setattr(DaemonService, "status", with_the_task)

    def heard(client) -> list[str]:
        return [client.get(f"/system/daemon/{each}").text for each in ("jobs", "logs", "status")]

    with RestHarness(make_kernel(builtins=True)).client() as client:
        before = heard(client)
        now[:] = [ran[1]]
        assert heard(client) == before
    assert "own-abc" in before[0]
    assert "2026-12-29" not in "".join(before)


def test_that_the_day_is_used_up_and_that_it_is_busy_is_no_word_for_an_agent(world):
    world.trigger(near("Garden"), wake="both")
    world.begins()
    before, busy = world.answers()["notices"], []
    tasks = _outside_runs.OutsideTasks(world.kernel, world.crud, world.chat)
    own = world.model
    world.model = lambda *said: (
        busy.append((tasks._answers_now(world.session), tasks.is_busy(world.session))) or own(*said)
    )
    assert world.moves(CASCAIS) == 1
    _job_limit.keep_use(world.crud, world.session, "own-1", "run-1", 5.0)
    _job_limit.tell_if_held(world.crud, world.session, lambda: world.real)
    assert any(each.title.endswith("pauses until tomorrow") for each in list_(world.real, world.user).notices)
    assert world.answers()["notices"] == before
    assert set(busy) == {(True, False)}


def test_the_rounded_point_of_a_device_goes_after_a_day_and_soon_without_any_place(world):
    file, key = world.places._file, world.phone.key
    assert file.read(world.now).tellers[key].fix is not None
    assert file.read(world.now + timedelta(hours=25)).tellers[key].fix is None
    for each in list(world.places.all()):
        world.places.forget(each.id)
    world.wait(minutes=31)
    world.places.needs({}, {}, None)
    assert file.read(world.now).tellers[key].fix is None
    assert str(SINTRA[1]) not in file._path.read_text()
