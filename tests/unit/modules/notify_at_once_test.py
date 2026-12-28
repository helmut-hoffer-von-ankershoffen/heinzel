"""A notice that is due now is on the screen within seconds, whoever records it (ADR 0043)."""

import json
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from heinzel import JobInactive, NothingDue, Notice, NoticeKind
from heinzel.modules.system.daemon import DaemonService, DaemonSettings, _nothing_due
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._at_once import JOB
from heinzel.modules.system.notify._channels import DaemonState
from heinzel.modules.system.notify._native import Native
from heinzel.services.core import _start_now
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

BERLIN = ZoneInfo("Europe/Berlin")
SOON = datetime(2026, 10, 21, 16, 0, 3, tzinfo=BERLIN)
"""Three seconds after the slot the service just had for its look at the notices: the next is almost five minutes on."""
POP_UP = "hz-notify-pop-up"


class Clock:
    """Runs on from SOON, or stands still."""

    def __init__(self, *, runs: bool = False) -> None:
        self.now, self.began = SOON, time.monotonic() if runs else None

    def __call__(self) -> datetime:
        return self.now + timedelta(seconds=time.monotonic() - self.began if self.began is not None else 0)


class Screen:
    """What was shown, and when by the clock; without a desktop it refuses."""

    def __init__(self, clock: Clock) -> None:
        self.clock, self.shown, self.desktop = clock, dict[str, datetime](), True

    def __call__(self, command, timeout=None):
        if self.desktop:
            self.shown[command[-2]] = self.clock()
        return subprocess.CompletedProcess(command, int(not self.desktop), "", "" if self.desktop else "no session")


@pytest.fixture
def make(settings) -> Callable[..., NotifyService]:
    def build(clock: Clock, screen: Screen, **values) -> NotifyService:
        """The service as another process has it, on the same store."""
        wanted = NotifySettings.model_validate({"release": False, "doctor": False, **values})
        org = {"working_hours": "09-18", "timezone": "Europe/Berlin"}
        native = Native("notify-send", "/usr/bin/notify-send", detail="", runner=screen)
        service = NotifyService(settings, wanted, org, clock=clock, notifier=native)
        service.watcher, service.problems = lambda: 0, set
        return service

    return build


@pytest.fixture
def at_work(settings) -> Path:
    """The background service is at work, as its heartbeat says; no process of the tests listens for its signal."""
    folder = settings.state_dir / "daemon"
    folder.mkdir(parents=True)
    heartbeat = {"mode": "resident", "last_tick": SOON.isoformat(), "supervisor": {"pid": os.getpid()}}
    (folder / "heartbeat.json").write_text(json.dumps(heartbeat))
    return folder


def tell(service: NotifyService, title: str = "It is 16:00", kind: NoticeKind = NoticeKind.PLUGIN):
    return service.emit(kind, title, "", route="/", command="hz org agenda", key=title)


def settled() -> None:
    """Wait for the threads that pop notices up."""
    for thread in threading.enumerate():
        if thread.name == POP_UP:
            thread.join(scaled(5))
            assert not thread.is_alive()


# With the real scheduler ---------------------------------------------------------------------------------------------


class Look:
    """The child of the service's job for notices: it looks at once, and tells its word as the real one does."""

    pid = 4242

    def __init__(self, service: NotifyService | None, clock: Clock) -> None:
        self._word: bytes | None = None
        if service is None:
            return
        said = service.show_waiting()
        if isinstance(said, NothingDue):
            read, write = os.pipe()
            _nothing_due.tell(write, JOB, said, clock())
            os.close(write)
            self._word = os.read(read, 4096)
            os.close(read)

    def poll(self) -> int:
        return 0

    def terminate(self) -> None: ...
    def kill(self) -> None: ...

    def word(self) -> bytes | None:
        return self._word

    def rss_mb(self) -> None: ...
    def waited_seconds(self) -> None: ...
    def cpu_seconds(self) -> None: ...

    def known_mb(self) -> float:
        return 0.0


@pytest.fixture
def stop():
    """Ends the service of a test as launchd does; the signal does nothing before and after it."""
    before = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    yield lambda: os.kill(os.getpid(), signal.SIGTERM)
    signal.signal(signal.SIGTERM, before)


def test_a_notice_recorded_right_after_the_look_is_on_the_screen_within_ten_seconds(
    make, make_kernel, settings, tmp_path, stop
):
    """At 16:00:12 a run said it is 16:00, nine seconds after the service had looked: it was shown at 16:05."""
    clock = Clock(runs=True)
    screen, sandbox = Screen(clock), Screen(clock)
    sandbox.desktop = False
    daemon = DaemonService(
        make_kernel(builtins=True),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        platform="darwin",
        clock=clock,
        zone=BERLIN,
        which=lambda name: f"/bin/{name}",
        quiescence_probe=lambda command: pytest.fail(str(command)),
    )
    recorded: list[datetime] = []
    shown = threading.Event()

    def look(job: str, _slot: datetime | None) -> Look:
        child = Look(make(clock, screen) if job == JOB else None, clock)
        if screen.shown:
            shown.set()
        return child

    def record() -> None:
        while _start_now.at_work(settings.state_dir, clock()) is None:
            time.sleep(scaled(0.01))
        time.sleep(scaled(0.2))  # the service sleeps now, as it would for half a minute
        assert tell(make(clock, sandbox)) is not None
        recorded.append(clock())
        shown.wait(scaled(15))
        stop()

    recorder = threading.Thread(target=record)
    recorder.start()
    daemon.serve(foreground=True, spawner=look, drain_seconds=0)
    recorder.join()
    settled()
    assert list(screen.shown) == ["It is 16:00"]
    assert screen.shown["It is 16:00"] - recorded[0] < timedelta(seconds=scaled(10))


# By who records it ---------------------------------------------------------------------------------------------------


def test_who_records_a_notice_shows_it_and_starts_no_process_for_it(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    service = make(clock, screen)
    tell(service)
    settled()
    assert list(screen.shown) == ["It is 16:00"]
    assert service.due() == []
    assert _start_now.asked(at_work) == []


def test_a_process_that_ends_waits_for_the_pop_up(make, at_work):
    """Marked as shown before it pops up, a notice whose process ended meanwhile would never be seen."""
    clock, goes = Clock(), threading.Event()
    screen, sent = Screen(clock), list[str]()
    service = make(clock, screen)

    def late() -> int:
        goes.wait(scaled(5))
        sent.append("chat")
        return 1

    service.post_chat = late
    job = threading.Thread(target=tell, args=(service,), daemon=True)  # as the background service runs a job
    job.start()
    job.join()
    [thread] = [thread for thread in threading.enumerate() if thread.name == POP_UP]
    assert not thread.daemon
    goes.set()
    settled()
    assert sent == ["chat"]


def test_a_process_without_a_desktop_leaves_it_to_the_service(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    screen.desktop = False
    service = make(clock, screen)
    tell(service)
    settled()
    assert _start_now.asked(at_work) == [JOB]
    assert [notice.title for notice in service.due()] == ["It is 16:00"]
    assert service.store.native_problem() is None  # it says nothing about the service's own desktop
    screen.desktop = True
    assert make(clock, screen).show_waiting() == 1


def test_a_process_without_a_notifier_leaves_it_to_the_service(make, at_work):
    clock = Clock()
    service = make(clock, Screen(clock))
    service._notifier = Native(None, detail="no desktop session")
    tell(service)
    settled()
    assert _start_now.asked(at_work) == [JOB]


def test_a_computer_that_refuses_is_not_asked_by_every_process(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    service = make(clock, screen)
    service.store.native_result(clock(), "not allowed")
    tell(service)
    settled()
    assert screen.shown == {}
    assert _start_now.asked(at_work) == [JOB]  # for chat and your devices


def test_without_the_service_nothing_pops_up_and_its_start_finds_the_word(make, settings):
    clock = Clock()
    screen = Screen(clock)
    tell(make(clock, screen), "Never installed")
    assert not (settings.state_dir / "daemon").exists()
    (settings.state_dir / "daemon").mkdir()
    tell(make(clock, screen), "Stopped")
    settled()
    assert screen.shown == {}
    assert _start_now.asked(settings.state_dir / "daemon") == [JOB]


def test_during_a_pause_it_waits_for_the_end(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    service = make(clock, screen)
    service.daemon = lambda: DaemonState(installed=True, loaded=True, paused=True)
    tell(service)
    settled()
    assert screen.shown == {}
    assert _start_now.asked(at_work) == [JOB]


@pytest.mark.parametrize("values", [{"native": False}, {"quiet": True}])
def test_what_does_not_pop_up_asks_for_nothing(make, at_work, values):
    clock = Clock()
    screen = Screen(clock)
    tell(make(clock, screen, **values))
    settled()
    assert screen.shown == {}
    assert _start_now.asked(at_work) == []


@pytest.mark.parametrize("kind", [NoticeKind.CALENDAR, NoticeKind.TEST])
def test_a_reminder_and_a_test_are_shown_by_who_asked_for_them(make, at_work, kind):
    clock = Clock()
    screen = Screen(clock)
    tell(make(clock, screen), kind=kind)
    settled()
    assert screen.shown == {}
    assert _start_now.asked(at_work) == []


# By the service's job ------------------------------------------------------------------------------------------------


def test_an_app_that_was_just_closed_holds_a_notice_back_for_seconds_only(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    service = make(clock, screen)
    service.watched()
    clock.now += timedelta(seconds=2)
    tell(service)
    settled()
    assert screen.shown == {}
    assert _start_now.asked(at_work) == [JOB]
    job = make(clock, screen)

    def wait(seconds: float) -> None:
        clock.now += timedelta(seconds=seconds)

    job.pause = wait
    assert job.show_waiting() == 1
    assert screen.shown["It is 16:00"] - SOON <= timedelta(seconds=11)


def test_an_app_that_is_open_shows_it_itself(make, at_work):
    clock = Clock()
    screen = Screen(clock)
    service = make(clock, screen)
    service.watched()
    clock.now += timedelta(seconds=1)
    tell(service)
    settled()
    job, waited = make(clock, screen), list[float]()

    def wait(seconds: float) -> None:
        waited.append(seconds)
        clock.now += timedelta(seconds=seconds)
        service.watched()

    job.pause = wait
    assert isinstance(job.show_waiting(), JobInactive)
    assert screen.shown == {}
    assert len(waited) == 1


def test_what_waits_is_shown_before_doctors_look_which_takes_seconds(make):
    clock = Clock()
    screen = Screen(clock)
    tell(make(clock, screen))
    job = make(clock, screen)
    before: list[list[str]] = []

    def look() -> int:
        before.append(list(screen.shown))
        tell(job, "Something is broken", NoticeKind.DOCTOR)
        return 1

    job.watcher = look
    job.settings = job.settings.model_copy(update={"doctor": True})
    assert job.show_waiting() == 2
    assert before == [["It is 16:00"]]
    assert list(screen.shown) == ["It is 16:00", "Something is broken"]


# With a sound ---------------------------------------------------------------------------------------------------------


@pytest.fixture
def arguments(make) -> Callable[..., list[list[str]]]:
    """What the Mac's notifier is started with for one notice; nothing is shown and nothing is heard."""

    def ask(*, quiet_later: bool = False, order: str | None = None, with_sound: bool = False, **settings):
        clock, asked, key = Clock(), [], f"tea-{quiet_later}-{with_sound}"
        service = make(clock, Screen(clock), **settings)
        notifier = SimpleNamespace(name="fixture", clicks=True, post=lambda *_, **more: asked.append(more["sound"]))
        service._notifier = notifier
        service.emit_once(
            NoticeKind.HEINZEL, "Tea", "", route="/", command="hz", key=key, order=order, with_sound=with_sound
        )
        if quiet_later:
            service.settings = service.settings.model_copy(update={"quiet": True})
        service.post_due()
        return asked

    return ask


@pytest.mark.parametrize(
    ("asked", "general", "sounds"),
    [(True, False, True), (False, False, False), (False, True, True), (True, True, True)],
)
def test_a_notice_somebody_asked_a_sound_for_makes_one_though_the_switch_for_all_is_off(
    arguments, asked, general, sounds
):
    assert arguments(with_sound=asked, sound=general) == [sounds]


def test_quiet_mode_wins_over_a_sound(arguments, make):
    assert arguments(with_sound=True, order="tea", quiet=True) == []
    assert arguments(with_sound=True, quiet_later=True) == [False]
    assert arguments(sound=True, quiet_later=True) == [False]
    clock = Clock()
    service = make(clock, Screen(clock))
    service.emit_once(NoticeKind.HEINZEL, "Tea", "", route="/", command="hz", key="coffee", with_sound=True)
    assert [each.with_sound for each in service.due()] == [True]
    service.settings = service.settings.model_copy(update={"quiet": True})
    assert [each.with_sound for each in service.due()] == [False]


def test_a_notice_from_before_has_no_sound_and_one_without_is_written_as_before():
    older = {"id": "n", "kind": "heinzel", "title": "Tea", "body": "", "route": "/", "command": "hz", "key": "tea"}
    notice = Notice.model_validate(older | {"at": SOON, "due": SOON, "popup": True})
    assert not notice.with_sound
    assert "with_sound" not in notice.model_dump(mode="json")
