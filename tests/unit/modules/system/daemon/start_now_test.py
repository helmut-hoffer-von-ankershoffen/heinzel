"""A job somebody asked for starts at once, whatever its slots, its last word and the cap say (ADR 0169)."""

import json
import os
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel.modules.system.daemon._scheduler import MAX_SLEEP, Scheduler
from heinzel.modules.system.daemon._task_state import Task
from heinzel.services.core import _start_now

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

T0 = datetime(2026, 10, 5, 10, 0, 3, tzinfo=UTC)
LOOK = Task(id="example:look", trigger="every", every=timedelta(minutes=5))
LONG = Task(id="example:long", trigger="every", every=timedelta(minutes=1), max_parallel=4, overlap="queue")


class Child:
    def __init__(self) -> None:
        self.pid, self.code = 100, None

    def poll(self) -> int | None:
        return self.code

    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def word(self) -> None: ...
    def rss_mb(self) -> None: ...
    def waited_seconds(self) -> None: ...
    def cpu_seconds(self) -> None: ...

    def known_mb(self) -> float:
        return 0.0


class World:
    """A scheduler over some tasks, its clock and its children."""

    def __init__(self, folder: Path, *tasks: Task, cap: int = 4) -> None:
        self.now, self.started = T0, list[tuple[str, Child]]()
        self.scheduler = Scheduler(
            tasks=tasks,
            spawner=self.spawn,
            clock=lambda: self.now,
            monotonic=self.elapsed,
            zone=UTC,
            version="1.0",
            state_path=folder / "scheduler.json",
            max_children=cap,
        )

    def elapsed(self) -> float:
        return (self.now - T0).total_seconds()

    def spawn(self, task: str, _slot: datetime | None) -> Child:
        self.started.append((task, Child()))
        return self.started[-1][1]

    def after(self, seconds: float) -> list[str]:
        """What starts at a look so much later."""
        self.now += timedelta(seconds=seconds)
        before = len(self.started)
        self.slept = self.scheduler.step()
        return [task for task, _child in self.started[before:]]

    def end(self, code: int = 0) -> None:
        for _task, child in self.started:
            child.code = code if child.code is None else child.code


def test_it_starts_at_once_and_the_next_slot_as_before(tmp_path):
    world = World(tmp_path, LOOK)
    assert world.after(0) == []
    assert world.slept == MAX_SLEEP  # nothing asked: nobody looks more often than before
    world.scheduler.wanted.add(LOOK.id)
    assert world.after(1) == [LOOK.id]
    world.end()
    assert world.after(1) == []
    assert world.after(295) == [LOOK.id]


def test_a_full_house_and_a_queue_do_not_hold_it_back(tmp_path):
    world = World(tmp_path, LONG, LOOK, cap=2)
    world.after(0)
    assert [world.after(60) for _ in range(3)] == [[LONG.id], [LONG.id], []]
    world.scheduler.wanted.add(LOOK.id)
    assert world.after(1) == [LOOK.id]
    assert world.after(1) == []


def test_asked_during_a_run_it_runs_once_more_after_it(tmp_path):
    world = World(tmp_path, LOOK)
    world.after(0)
    world.scheduler.wanted.add(LOOK.id)
    assert world.after(1) == [LOOK.id]
    for _ in range(3):
        world.scheduler.wanted.add(LOOK.id)
        assert world.after(1) == []
    world.end()
    assert world.after(1) == [LOOK.id]
    world.end()
    assert world.after(1) == []


def test_after_a_failure_it_waits_for_the_pause_a_failure_brings(tmp_path):
    world = World(tmp_path, LOOK)
    world.after(0)
    for pause in (1, 2, 4):
        world.scheduler.wanted.add(LOOK.id)
        assert world.after(0) == [LOOK.id]
        world.end(1)
        world.scheduler.wanted.add(LOOK.id)
        assert world.after(0) == []
        assert 0 < world.slept <= pause
        world.now += timedelta(seconds=pause)


def heartbeat(folder: Path, **values: object) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    said = {"mode": "resident", "last_tick": T0.isoformat(), "supervisor": {"pid": os.getpid()}} | values
    (folder / "heartbeat.json").write_text(json.dumps(said))


def test_the_service_hears_it_at_once(tmp_path):
    folder, heard = tmp_path / "daemon", list[int]()
    heartbeat(folder)
    before = signal.signal(signal.SIGCHLD, lambda number, _frame: heard.append(number))
    try:
        _start_now.ask(tmp_path, LOOK.id, T0)
        _start_now.ask(tmp_path, LOOK.id, T0)
    finally:
        signal.signal(signal.SIGCHLD, before)
    assert heard == [signal.SIGCHLD, signal.SIGCHLD]
    assert _start_now.take(folder) == [LOOK.id]
    assert _start_now.take(folder) == []


@pytest.mark.parametrize(
    "values",
    [
        {"mode": "tick"},
        {"stopped_at": T0.isoformat()},
        {"last_tick": (T0 - timedelta(minutes=3)).isoformat()},
        {"last_tick": (T0 + timedelta(minutes=3)).isoformat()},
        {"last_tick": "soon"},
        {"last_tick": "2026-10-05T10:00:03"},
        {"supervisor": None},
        {"supervisor": {"pid": "7"}},
        {"supervisor": {"pid": 1}},
        {"supervisor": {"pid": True}},
    ],
    ids=str,
)
def test_a_service_that_is_not_at_work_gets_no_signal(tmp_path, monkeypatch, values):
    monkeypatch.setattr(os, "kill", lambda *said: pytest.fail(str(said)))
    heartbeat(tmp_path / "daemon", **values)
    _start_now.ask(tmp_path, LOOK.id, T0)
    assert _start_now.asked(tmp_path / "daemon") == [LOOK.id]  # one that starts later finds it


@pytest.mark.parametrize("text", ["", "[]", "{", "\udcff"])
def test_a_heartbeat_that_says_nothing_is_none(tmp_path, text):
    (tmp_path / "daemon").mkdir()
    (tmp_path / "daemon" / "heartbeat.json").write_text(text, errors="surrogateescape")
    assert _start_now.at_work(tmp_path, T0) is None


def test_only_files_count_so_that_nothing_odd_keeps_the_service_awake(tmp_path):
    words = tmp_path / _start_now.FOLDER
    assert _start_now.asked(tmp_path) == []
    (words / "folder").mkdir(parents=True)
    (words / "link").symlink_to(tmp_path / "elsewhere")
    assert _start_now.asked(tmp_path) == _start_now.take(tmp_path) == []
