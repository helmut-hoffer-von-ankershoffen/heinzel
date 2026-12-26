"""The background service's job that shows waiting notices: what pops up, and until when it needn't start again."""

import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from heinzel import Check, JobInactive, Module, NothingDue, NoticeKind, Status
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._channels import DaemonState
from heinzel.modules.system.notify._macos import NotifierApp
from heinzel.modules.system.notify._native import HEINZEL, Native
from heinzel.modules.system.notify._waiting import LOOK_AGAIN
from heinzel.modules.system.notify._watch import looks
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

NOON = datetime(2026, 10, 21, 12, 0, tzinfo=ZoneInfo("Europe/Berlin"))  # a Wednesday, working
HOUR = timedelta(hours=1)


class Clock:
    now = NOON

    def __call__(self) -> datetime:
        return self.now


class Mac:
    """A notifier that shows notices, or refuses them as macOS does until you allow them."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.refuses = False
        self.slow = False

    def __call__(self, command, timeout=None):
        self.asked.append(command[-2])
        if self.slow:
            return subprocess.CompletedProcess(command, 124, "", "notify-send timed out after 10s")
        return subprocess.CompletedProcess(command, int(self.refuses), "", "not allowed" if self.refuses else "")


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def mac() -> Mac:
    return Mac()


@pytest.fixture
def make(settings, clock, mac):
    def build(**values) -> NotifyService:
        """The service as a new process of the job has it, on the same store."""
        service = NotifyService(
            settings,
            NotifySettings.model_validate({"release": False, **values}),
            {"working_hours": "09-18", "timezone": "Europe/Berlin"},
            clock=clock,
            notifier=Native("notify-send", "/usr/bin/notify-send", detail="", runner=mac),
        )
        service.watcher = lambda: 0
        service.problems = set
        service.pause = lambda seconds: setattr(clock, "now", clock.now + timedelta(seconds=seconds))
        return service

    return build


def tell(service: NotifyService, title: str, **values):
    return service.emit(NoticeKind.PLUGIN, title, "", route="/", command="hz org agenda", key=title, **values)


def test_a_waiting_notice_pops_up_and_then_nothing_is_due_for_an_hour(make, clock, mac):
    tell(make(), "One")
    assert make().show_waiting() == 1
    assert mac.asked == ["One"]
    clock.now += timedelta(minutes=5)
    rest = make().show_waiting()
    assert isinstance(rest, NothingDue)
    assert isinstance(rest.result, JobInactive)
    assert rest.until == NOON + HOUR  # when doctor is asked again
    assert [path.name for path in rest.unless] == ["notices.json", "native.json"]
    assert mac.asked == ["One"]
    tell(make(), "Two")  # changes the list, which ends the rest
    assert make().show_waiting() == 1
    assert mac.asked == ["One", "Two"]


def test_the_rest_ends_when_a_notice_comes_due(make, clock, mac):
    clock.now = NOON.replace(hour=8, minute=30)
    tell(make(), "At nine")  # working hours begin then
    rest = make().show_waiting()
    assert isinstance(rest, NothingDue)
    assert rest.until == NOON.replace(hour=9)
    clock.now = NOON.replace(hour=9)
    assert make().show_waiting() == 1
    assert mac.asked == ["At nine"]


def test_a_computer_that_refuses_is_asked_once_an_hour_and_not_for_every_notice(make, clock, mac):
    mac.refuses = True
    tell(make(), "One")
    assert isinstance(make().show_waiting(), JobInactive)
    clock.now += timedelta(minutes=5)
    tell(make(), "Two")
    rest = make().show_waiting()
    assert isinstance(rest, NothingDue)
    assert "refuses" in rest.result.reason
    assert rest.until == NOON + HOUR
    assert mac.asked == ["One"]
    clock.now, mac.refuses = NOON + HOUR, False
    assert make().show_waiting() == 2
    assert mac.asked == ["One", "One", "Two"]


def test_an_end_while_one_pops_up_costs_no_other_its_pop_up(make, mac, monkeypatch):
    """An update or a shutdown ends the job's process at any moment."""

    class EndedError(BaseException):
        pass

    def ends(*_args, **_values):
        raise EndedError

    for title in ("One", "Two", "Three"):
        tell(make(), title)
    service = make()
    monkeypatch.setattr(service, "_notifier", Native("notify-send", "/usr/bin/notify-send", detail="", runner=ends))
    with pytest.raises(EndedError):
        service.show_waiting()
    assert make().show_waiting() == 2
    assert mac.asked == ["Two", "Three"]


def test_a_notifier_that_took_too_long_once_is_asked_again_at_the_next_slot(make, clock, mac):
    mac.slow = True
    tell(make(), "One", urgent=True)
    said = make().show_waiting()
    assert isinstance(said, JobInactive)
    assert "did not show them" in said.reason
    clock.now, mac.slow = NOON + timedelta(minutes=5), False
    assert make().show_waiting() == 1


def test_a_mac_too_busy_to_start_heinzel_notifier_refused_nothing(make, clock, tmp_path):
    """The app gets to say nothing then: that is no answer to macOS's question whether to allow it."""
    says: list[str] = []

    def opens(command, timeout=None):
        if "--stdout" in command and says:
            out = Path(command[command.index("--stdout") + 1])
            out.write_text("authorized" if "--status" in command else says[0], encoding="utf-8")
        return subprocess.CompletedProcess(command, 0 if says else 124, "", "")

    def job() -> NotifyService:
        service = make()
        app = NotifierApp(tmp_path / "home", bundled=tmp_path / "none", runner=opens, build_script=None)
        app.path.mkdir(parents=True, exist_ok=True)
        service._notifier = Native(HEINZEL, "open", detail="", app=app)
        return service

    tell(make(), "One", urgent=True)
    assert not isinstance(job().show_waiting(), int | NothingDue)
    clock.now += timedelta(minutes=5)
    says.append("denied")
    job().show_waiting()
    clock.now += timedelta(minutes=5)
    assert isinstance(job().show_waiting(), NothingDue)  # that was a refusal
    clock.now += HOUR
    says[0] = "posted"
    assert job().show_waiting() == 1


def test_what_the_hours_limit_holds_back_pops_up_when_the_hour_is_over(make, clock):
    nine = NOON.replace(hour=9)
    clock.now = NOON.replace(hour=8)
    for title in ("One", "Two", "Three"):
        tell(make(), title)  # all come due at nine
    for early, shows in ((30, False), (0, True), (-30, False)):  # doctor's hour begins at half past
        clock.now = nine - timedelta(minutes=early)
        assert isinstance(make(per_hour=2).show_waiting(), int) == shows
    clock.now = nine + timedelta(minutes=35)
    rest = make(per_hour=2).show_waiting()
    assert isinstance(rest, NothingDue)
    assert rest.until == nine + HOUR


@pytest.mark.parametrize("refuses", [False, True])
def test_chat_gets_its_notices_before_the_process_ends(make, clock, mac, refuses):
    """The sender is a daemon thread: the end of the job's process would cut it off, also when the Mac refuses."""
    sent: list[bool] = []
    mac.refuses = refuses
    tell(make(), "One")
    make().show_waiting()
    clock.now += timedelta(minutes=5)
    service, begun = make(), threading.Event()

    def slowly() -> int:
        begun.set()
        threading.Event().wait(scaled(0.2))
        sent.append(True)
        return 1

    service.post_chat = slowly
    service.show_waiting()
    assert begun.is_set()
    assert sent == [True]


def test_while_an_app_shows_notices_the_job_looks_again_at_its_next_slot(make, clock, mac):
    service = make()
    tell(service, "One")
    service.watched()
    job = make()
    job.pause = lambda _seconds: service.watched()  # it says so again, as an open app does every two seconds
    clock.now += timedelta(seconds=1)
    assert isinstance(job.show_waiting(), JobInactive)
    assert mac.asked == []


def test_switched_off_pop_ups_leave_nothing_to_wait_for(make, mac):
    tell(make(), "One")
    assert isinstance(make(native=False).show_waiting(), NothingDue)
    assert mac.asked == []


def test_a_pause_while_doctor_looks_keeps_the_notice_for_the_resume(make, mac):
    service, paused = make(), []
    service.daemon = lambda: DaemonState(installed=True, loaded=True, paused=bool(paused))

    def look() -> int:
        tell(service, "Doctor found something")
        paused.append(True)
        return 1

    service.watcher = look
    assert isinstance(service.show_waiting(), JobInactive)  # no rest: the one notice may pop up right after it
    assert mac.asked == []
    paused.clear()
    assert service.show_waiting() == 1


@pytest.fixture
def doctor(make_kernel):
    """A kernel whose doctor finds one check down, and how often it was asked."""
    from heinzel.modules.system.doctor import module as doctor_module

    sample, asked = Module("sample", "Sample health provider."), []

    @sample.health
    def health() -> list[Check]:
        """Count the calls."""
        asked.append(True)
        return [Check(name="network", status=Status.DOWN, detail="no route")]

    return make_kernel(system__doctor=doctor_module, sample=sample), asked


def test_a_look_that_finds_something_asks_doctor_once(make, clock, mac, doctor):
    kernel, asked = doctor
    service = make(doctor=True)
    service.watcher, service.problems = looks(kernel, service)
    first = service.show_waiting()  # it may pass by itself: nobody is told before it has stood for a minute
    assert isinstance(first, NothingDue)
    assert first.until == clock.now + LOOK_AGAIN  # not an hour
    assert len(asked) == 1
    clock.now += LOOK_AGAIN
    assert service.show_waiting() == 1
    assert len(asked) == 2
    clock.now += HOUR
    service.show_waiting()
    assert len(asked) == 3


def test_what_passes_within_a_minute_is_told_nobody(make, clock, make_kernel):
    """After an update the services start again: for some seconds a check fails, and then all is well."""
    from heinzel.modules.system.doctor import doctor as run_doctor

    sample, found = Module("sample", "Sample health provider."), [Status.DEGRADED]

    @sample.health
    def health() -> list[Check]:
        """What the test says."""
        return [Check(name="service", status=found[0], detail="restarting")]

    own = Module("doctor", "The real doctor, over this one check and none of this computer's.")
    own.operation()(run_doctor)
    service = make(doctor=True)
    service.watcher, service.problems = looks(make_kernel(system__doctor=own, sample=sample), service)
    for status, wait in ((Status.DEGRADED, LOOK_AGAIN), (Status.UP, HOUR), (Status.DEGRADED, HOUR)):
        found[0] = status  # the last one comes back later, and begins anew
        assert isinstance(service.show_waiting(), NothingDue)
        assert service.listing(50).notices == []
        clock.now += wait


def test_a_new_process_within_the_hour_does_not_ask_doctor_again(make, clock, doctor):
    """The notice that waits for a check is there after the second look, and only the next hour asks again."""
    kernel, asked = doctor
    for minutes, times in ((0, 1), (1, 2), (5, 2), (55, 2), (61, 3)):
        clock.now = NOON + timedelta(minutes=minutes)
        service = make(doctor=True)
        service.watcher, service.problems = looks(kernel, service)
        service.show_waiting()
        assert len(asked) == times
