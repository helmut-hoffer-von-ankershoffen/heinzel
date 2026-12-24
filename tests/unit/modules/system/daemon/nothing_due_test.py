"""A job that says nothing is due for a while: what of that is believed, and when it runs all the same (ADR 0169)."""

import json
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import CatchUp, NothingDue
from heinzel.modules.system.daemon import _nothing_due as nothing_due
from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.modules.system.daemon._nothing_due import EARLY, LONGEST, MOST_BYTES, MOST_FILES, VARIABLE, OddError
from heinzel.modules.system.daemon._scheduler import EXIT_INACTIVE, RESIDENT_INACTIVE, Scheduler
from heinzel.modules.system.daemon._task_state import Task
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

JOB = "example:look"
OFTEN = Task(id=JOB, trigger="cron", schedule="*/5 * * * *")
SLOT = timedelta(minutes=5)


@pytest.fixture
def root(tmp_path) -> Path:
    folder = tmp_path / "state"
    (folder / "example").mkdir(parents=True)
    _settle(folder)
    _settle(folder / "example")
    return folder


def _settle(path: Path) -> None:
    """Wait until `path` is old enough to have been there before a run that starts now."""
    while time.time() - path.stat().st_ctime <= scaled(0.01):
        time.sleep(scaled(0.005))


def _starts_now(root: Path) -> datetime:
    """When a run starts whose files come after it: Linux stamps a file with its last tick, up to 10 ms ago."""
    began, tick = datetime.now(UTC), root.parent / "tick"
    while True:
        tick.write_text("")
        if tick.stat().st_ctime >= began.timestamp():
            return began
        time.sleep(scaled(0.001))


@pytest.fixture(autouse=True)
def fine_clock(monkeypatch):
    """The tests' file system tells times finely, so they need not wait two seconds for each file."""
    monkeypatch.setattr(nothing_due, "_JUST_NOW", timedelta(0))


def word(job: str = JOB, until: object = None, unless: object = (), **more: object) -> bytes:
    until = datetime.now(UTC) + timedelta(minutes=30) if until is None else until
    names = [str(path) for path in unless] if isinstance(unless, (tuple, list)) else unless
    said = until.isoformat() if isinstance(until, datetime) else until
    return json.dumps({"job": job, "until": said, "unless": names} | more).encode()


def believed(said: bytes, root: Path, began: datetime | None = None) -> nothing_due.Rest:
    now = datetime.now(UTC)
    return nothing_due.rest_from(said, JOB, (began or now, now), "settings", [root])


# What is believed ----------------------------------------------------------------------------------------------------


def test_a_time_and_a_file_of_hz_are_believed_and_hold_until_shortly_before_that_time(root):
    draft = root / "example" / "drafts.json"
    draft.write_text("[]")
    _settle(draft)
    rest = believed(word(unless=[draft, root / "example" / "not-there-yet"]), root)
    assert rest.holds(rest.since, "settings")
    assert rest.holds(rest.until - EARLY - timedelta(seconds=1), "settings")
    assert not rest.holds(rest.until - EARLY, "settings")


ODD: dict[str, tuple[Callable[[], bytes], str]] = {
    "nothing": (lambda: b"", "not JSON"),
    "no text": (lambda: b"\xff\xfe", "not JSON"),
    "nested": (lambda: b"[" * 5000, "not JSON"),
    "a list": (lambda: b"[]", "another job"),
    "another job": (lambda: word(job="other:look"), "another job"),
    "a word for a time": (lambda: word(until="soon"), "no time"),
    "a number for a time": (lambda: word(until=1_800_000_000), "no time"),
    "no zone": (lambda: word(until="2126-12-24T10:00:00"), "no time"),
    "far ahead": (lambda: word(until="2126-12-24T10:00:00+00:00"), "more than an hour"),
    "over": (lambda: word(until="2020-12-24T10:00:00+00:00"), "is over"),
    "one file, no list": (lambda: word(unless="/etc"), "no short list"),
    "null for the list": (lambda: word(unless=None), "no short list"),
    "no list": (lambda: word().replace(b"unless", b"other"), "no short list"),
    "many files": (lambda: word(unless=[f"/{n}" for n in range(MOST_FILES + 1)]), "no short list"),
    "long": (lambda: word(more="x" * MOST_BYTES), "too long"),
}


@pytest.mark.parametrize("case", ODD)
def test_an_odd_word_is_not_believed(case, root):
    say, why = ODD[case]
    with pytest.raises(OddError, match=why):
        believed(say(), root)


@pytest.mark.parametrize("name", [None, 7, ["a"], "a\0b"])
def test_a_name_that_is_no_path_is_not_believed(name, root):
    said = {"job": JOB, "until": (datetime.now(UTC) + SLOT).isoformat(), "unless": [name]}
    with pytest.raises(OddError, match="no path"):
        believed(json.dumps(said).encode(), root)


@pytest.mark.parametrize(
    "name", ["relative", "/etc/passwd", "{root}", "{root}/../other", "{root}/example/../x", "{root}x/y"]
)
def test_a_file_outside_of_hz_is_not_believed(name, root):
    with pytest.raises(OddError, match="outside"):
        believed(word(unless=[name.format(root=root)]), root)


def test_a_link_is_never_followed(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_text("x")
    (root / "file").symlink_to(outside / "file")
    (root / "folder").symlink_to(outside)
    (root / "nowhere").symlink_to(outside / "none")
    for name in ("file", "folder", "folder/file", "folder/none", "nowhere"):
        with pytest.raises(OddError, match="link"):
            believed(word(unless=[root / name]), root)


def test_something_that_is_no_file_is_not_believed(root):
    os.mkfifo(root / "pipe")
    with pytest.raises(OddError, match="no file"):
        believed(word(unless=[root / "pipe"]), root)


def test_a_file_that_changed_while_the_job_ran_is_not_believed(root):
    began = _starts_now(root)
    draft = root / "example" / "drafts.json"
    draft.write_text("[]")
    os.utime(draft, (1, 1))  # moved into place with an old time
    with pytest.raises(OddError, match="changed"):
        believed(word(unless=[draft]), root, began)


def test_a_file_that_went_while_the_job_ran_is_not_believed(root):
    draft = root / "example" / "drafts.json"
    draft.write_text("[]")
    _settle(draft)
    began = _starts_now(root)
    draft.unlink()
    with pytest.raises(OddError, match="changed"):
        believed(word(unless=[draft]), root, began)


# How long it holds ---------------------------------------------------------------------------------------------------


def _written(draft: Path) -> None:
    draft.write_text("{}")  # the same size


def _with_an_old_time(draft: Path) -> None:
    before = draft.stat()
    draft.write_text("{}")
    os.utime(draft, ns=(before.st_atime_ns, before.st_mtime_ns))


def _replaced(draft: Path) -> None:
    new = draft.with_name("new")
    new.write_text("[]")
    new.replace(draft)


def _linked(draft: Path) -> None:
    kept = draft.with_name("kept")
    draft.replace(kept)
    draft.symlink_to(kept)


@pytest.mark.parametrize(
    "change", [_written, _with_an_old_time, _replaced, _linked, Path.unlink], ids=lambda change: change.__name__
)
def test_it_ends_when_a_file_changes(change, root):
    draft = root / "example" / "drafts.json"
    draft.write_text("[]")
    _settle(draft)
    rest = believed(word(unless=[draft]), root)
    _settle(draft)
    change(draft)
    assert not rest.holds(rest.since, "settings")


def test_it_ends_when_a_file_or_an_entry_of_a_folder_appears(root):
    drafts = root / "example" / "drafts"
    drafts.mkdir()
    _settle(drafts)
    rest, folder = believed(word(unless=[root / "one.json"]), root), believed(word(unless=[drafts]), root)
    _settle(drafts)
    (root / "one.json").write_text("1")
    (drafts / "two.json").write_text("2")
    assert not rest.holds(rest.since, "settings")
    assert not folder.holds(folder.since, "settings")


def test_it_ends_with_a_change_of_the_settings_and_when_the_clock_goes_back(root):
    rest = believed(word(), root)
    assert not rest.holds(rest.since, "other settings")
    assert not rest.holds(rest.since - timedelta(seconds=1), "settings")


# The scheduler -------------------------------------------------------------------------------------------------------


class Child:
    def __init__(self, said: bytes | None, code: int | None) -> None:
        self.pid, self.said, self.code = 100, said, code

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None: ...

    def kill(self) -> None: ...

    def rss_mb(self) -> float | None:
        return None

    def known_mb(self) -> float:
        return 0.0

    def waited_seconds(self) -> float | None:
        return None

    def cpu_seconds(self) -> float | None:
        return None

    def word(self) -> bytes | None:
        return self.said


class World:
    """A scheduler whose children end at once and say what `says` returns, and a clock that is moved by hand."""

    def __init__(self, root: Path) -> None:
        self.now = datetime.now(UTC).replace(minute=1, second=0, microsecond=0) + timedelta(hours=1)
        self.mono, self.common = 0.0, "settings"
        self.code: int | None = 0
        self.says: Callable[[], bytes | None] = lambda: word(until=self.now + timedelta(hours=1))
        self.runs: list[tuple[str, datetime | None]] = []
        self.children: list[Child] = []
        self.root = root

    def spawn(self, task: str, slot: datetime | None) -> Child:
        self.runs.append((task, slot))
        self.children.append(Child(self.says(), self.code))
        return self.children[-1]

    def scheduler(self, *tasks: Task) -> Scheduler:
        return Scheduler(
            tasks=tasks or (OFTEN,),
            spawner=self.spawn,
            clock=lambda: self.now,
            monotonic=lambda: self.mono,
            zone=UTC,
            version="1.0",
            state_path=self.root.parent / "scheduler.json",
            common=lambda: self.common,
            roots=[self.root],
        )

    def pass_time(self, scheduler: Scheduler, time: timedelta, step: timedelta = timedelta(seconds=30)) -> int:
        """Let `time` go by with a step of the scheduler every `step`; how many runs that brought."""
        before = len(self.runs)
        for _ in range(int(time / step)):
            self.now += step
            self.mono += step.total_seconds()
            scheduler.step()
        return len(self.runs) - before


@pytest.fixture
def world(root) -> World:
    return World(root)


def test_the_slots_go_by_until_something_is_due(world):
    scheduler = world.scheduler()
    scheduler.step()
    assert world.pass_time(scheduler, timedelta(minutes=5)) == 1
    world.says = lambda: None
    assert world.pass_time(scheduler, timedelta(minutes=50)) == 0
    status = scheduler.snapshot()[0]
    assert status.passed == world.runs[0][1] + timedelta(minutes=50)
    assert (status.failing, status.overdue) == (False, False)
    assert world.pass_time(scheduler, timedelta(minutes=10)) == 1
    assert world.runs[1][1] == world.runs[0][1] + timedelta(hours=1)  # an hour later, not the slot after it


def test_a_job_that_says_nothing_runs_at_every_slot(world):
    world.says = lambda: None
    scheduler = world.scheduler()
    scheduler.step()
    assert world.pass_time(scheduler, timedelta(hours=1)) == 12


def test_a_job_whose_word_is_odd_runs_at_every_slot(world):
    world.says = lambda: word(unless=["/etc/passwd"], until=world.now + timedelta(minutes=30))
    scheduler = world.scheduler()
    scheduler.step()
    assert world.pass_time(scheduler, timedelta(hours=1)) == 12


def test_a_change_of_a_file_brings_the_run_at_the_next_slot(world):
    draft = world.root / "example" / "drafts.json"
    world.says = lambda: word(until=world.now + timedelta(hours=1), unless=[draft])
    scheduler = world.scheduler()
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=16))
    assert len(world.runs) == 1
    draft.write_text("[1]")
    assert world.pass_time(scheduler, timedelta(minutes=4)) == 1
    assert world.runs[1][1] == world.runs[0][1] + timedelta(minutes=15)


def _settings(world: World, scheduler: Scheduler) -> None:
    del scheduler
    world.common = "other settings"


def _resumed_job(world: World, scheduler: Scheduler) -> None:
    del world
    assert scheduler.resume(JOB)


def _paused_and_resumed(world: World, scheduler: Scheduler) -> None:
    scheduler.paused = True
    world.pass_time(scheduler, timedelta(seconds=30))
    scheduler.paused = False


def _slept(world: World, scheduler: Scheduler) -> None:
    del scheduler
    world.now += timedelta(minutes=2)  # the monotonic clock stood still


@pytest.mark.parametrize("event", [_settings, _resumed_job, _paused_and_resumed, _slept], ids=lambda e: e.__name__)
def test_after_any_of_these_the_job_runs_at_the_next_slot(event, world):
    scheduler = world.scheduler()
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=12))
    assert len(world.runs) == 1
    event(world, scheduler)
    world.pass_time(scheduler, timedelta(minutes=5))
    assert len(world.runs) == 2


@pytest.mark.parametrize("event", [_settings, _resumed_job, _paused_and_resumed, _slept], ids=lambda e: e.__name__)
def test_a_run_from_before_any_of_these_is_not_believed(event, world):
    """It may have looked before the Mac fell asleep."""
    scheduler = world.scheduler()
    world.code = None
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=4, seconds=30))
    (running,) = world.children
    event(world, scheduler)
    running.code = world.code = 0
    world.pass_time(scheduler, timedelta(minutes=5))
    assert len(world.runs) == 2


def test_another_supervisor_asks_again(world):
    scheduler = world.scheduler()
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=12))
    after = world.scheduler()
    assert after.snapshot()[0].passed is not None  # the doctor still knows why no run went for it
    assert world.pass_time(after, timedelta(minutes=5)) == 1


def test_a_failed_run_is_not_believed(world):
    world.code = 1
    scheduler = world.scheduler()
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=15))
    assert len(world.runs) == 3


def test_a_job_that_makes_up_for_every_slot_gets_every_slot(world):
    scheduler = world.scheduler(Task(id=JOB, trigger="cron", schedule="*/5 * * * *", catch_up=CatchUp.ALL))
    scheduler.step()
    assert world.pass_time(scheduler, timedelta(minutes=30)) == 6


def test_what_changes_in_the_settings_while_the_job_runs_ends_the_rest(world):
    def says() -> bytes:
        world.common = "changed during the run"
        return word(until=world.now + timedelta(hours=1))

    world.says = says
    scheduler = world.scheduler()
    scheduler.step()
    world.pass_time(scheduler, timedelta(minutes=5))
    world.says = lambda: None
    assert world.pass_time(scheduler, timedelta(minutes=5)) == 1


def test_a_resident_job_that_is_switched_off_starts_once_an_hour(world):
    resident = Task(id=JOB, trigger="resident")
    world.code = EXIT_INACTIVE
    scheduler = world.scheduler(resident)
    scheduler.step()
    assert world.runs == [(JOB, None)]
    assert world.pass_time(scheduler, timedelta(minutes=58)) == 0
    assert not scheduler.snapshot()[0].overdue
    assert world.pass_time(scheduler, timedelta(minutes=2) + RESIDENT_INACTIVE) == 1
    world.common = "switched on"
    assert world.pass_time(scheduler, RESIDENT_INACTIVE) == 1


def test_a_resident_job_that_worked_starts_again_whatever_it_says(world):
    scheduler = world.scheduler(Task(id=JOB, trigger="resident"))
    scheduler.step()
    assert world.pass_time(scheduler, timedelta(minutes=2)) == 4


# The pipe ------------------------------------------------------------------------------------------------------------


def _child(code: str, tmp_path: Path) -> bytes | None:
    script = tmp_path / "child.py"
    script.write_text(f"import json, os, subprocess, sys\nto = int(os.environ.get({VARIABLE!r}, -1))\n{code}\n")
    child = ProcessSpawner(command=(sys.executable, str(script)))("example:look", None)
    deadline = time.monotonic() + scaled(20)
    while child.poll() is None and time.monotonic() < deadline:
        time.sleep(scaled(0.01))
    assert child.poll() is not None
    return child.word()


def _open() -> int:
    return len(list(Path("/dev/fd").iterdir()))


def test_a_real_child_tells_its_word_and_no_descriptor_is_left(tmp_path):
    before = _open()
    assert _child("os.write(to, b'said')", tmp_path) == b"said"
    assert _child("pass", tmp_path) is None
    assert len(_child("os.write(to, b'x' * 60000)", tmp_path) or b"") == MOST_BYTES + 1
    assert _open() == before


def test_a_descendant_that_goes_on_does_not_hold_the_supervisor(tmp_path):
    code = "subprocess.Popen(['/bin/sleep', '5'], pass_fds=(to,), start_new_session=True)"
    began = time.monotonic()
    assert _child(code, tmp_path) is None
    assert time.monotonic() - began < scaled(4)


def test_a_child_that_can_not_start_leaves_no_descriptor(tmp_path):
    before = _open()
    with pytest.raises(OSError, match="No such file"):
        ProcessSpawner(command=(str(tmp_path / "none"),))("example:look", None)
    assert _open() == before


def test_the_child_finds_the_pipe_once_and_nothing_else(tmp_path):
    reading, writing = os.pipe()
    try:
        environment = {VARIABLE: str(writing)}
        assert nothing_due.told_to(environment) == writing
        assert environment == {}
        assert nothing_due.told_to(environment) is None
        with (tmp_path / "file").open("w") as file:
            assert nothing_due.told_to({VARIABLE: str(file.fileno())}) is None
        for odd in ("", "x", "-1", "99999", "9" * 40):
            assert nothing_due.told_to({VARIABLE: odd}) is None
    finally:
        os.close(reading)
        os.close(writing)


def _told(answer: NothingDue) -> dict[str, object] | None:
    reading, writing = os.pipe()
    try:
        nothing_due.tell(writing, JOB, answer, datetime(2026, 12, 24, 10, tzinfo=UTC))
        os.set_blocking(reading, False)
        try:
            return json.loads(os.read(reading, MOST_BYTES))
        except BlockingIOError:
            return None
    finally:
        os.close(reading)
        os.close(writing)


def test_the_child_tells_at_most_an_hour_and_never_a_time_without_a_zone(tmp_path):
    hour = "2026-12-24T11:00:00+00:00"
    assert _told(NothingDue(unless=(tmp_path / "a",))) == {"job": JOB, "until": hour, "unless": [str(tmp_path / "a")]}
    assert _told(NothingDue(until=datetime(2026, 12, 25, tzinfo=UTC))) == {"job": JOB, "until": hour, "unless": []}
    soon = datetime(2026, 12, 24, 10, 15, tzinfo=UTC)
    assert _told(NothingDue(until=soon)) == {"job": JOB, "until": soon.isoformat(), "unless": []}
    assert _told(NothingDue(until=datetime(2026, 12, 24, 10, 15))) is None  # noqa: DTZ001 - the mistake it is about
    assert timedelta(hours=1) == LONGEST


@pytest.mark.parametrize(
    "answer",
    [{"until": "soon"}, {"until": 300}, {"until": SLOT}, {"until": datetime.now(UTC).date()}, {"unless": None}],
    ids=["text", "seconds", "a duration", "a day", "no files"],
)
def test_an_answer_of_the_wrong_kind_tells_nothing_and_fails_no_run(answer):
    listening, telling = os.pipe()
    nothing_due.tell(telling, JOB, NothingDue(**answer), datetime.now(UTC))
    os.close(telling)
    with os.fdopen(listening, "rb") as told:
        assert told.read() == b""


def test_telling_nobody_is_no_error():
    reading, writing = os.pipe()
    os.close(reading)
    try:
        nothing_due.tell(writing, JOB, NothingDue(), datetime.now(UTC))
    finally:
        os.close(writing)


def test_a_program_the_job_starts_does_not_inherit_the_pipe(tmp_path):
    code = (
        "done = subprocess.run([sys.executable, '-c', f'import os; os.fstat({to})'], capture_output=True)\n"
        "os.write(to, b'kept' if done.returncode else b'inherited')"
    )
    assert _child(code, tmp_path) == b"kept"
