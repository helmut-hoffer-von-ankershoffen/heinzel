"""A running service takes up the jobs that were approved after its start, and lets go of those taken away."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import JobLet, Module
from heinzel.kernel import CompiledJobs
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._job_list import EVERY
from heinzel.services.core import _jobs_changed

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

T0 = datetime(2026, 10, 5, 10, 0, 30, tzinfo=ZoneInfo("Europe/Berlin"))


class Child:
    pid = 200

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 0

    kill = terminate

    def rss_mb(self):
        return 12.5

    known_mb = rss_mb

    def waited_seconds(self):
        return None

    cpu_seconds = word = waited_seconds


class World:
    """A service, a clock that goes on ten seconds a loop, and jobs that are made from data."""

    def __init__(self, make_kernel, settings, tmp_path):
        self.jobs, self.started, self.now, self.reads = [], [], T0, 0
        self.children, self.broken = [], False
        module = Module("example", "Jobs from data.")

        def compiled() -> CompiledJobs:
            self.reads += 1
            if self.broken:
                msg = "unreadable"
                raise ValueError(msg)
            return CompiledJobs(jobs=tuple(self.jobs))

        module.service(CompiledJobs, compiled)
        self.service = DaemonService(
            make_kernel(example=module),
            settings,
            DaemonSettings(unit_dir=tmp_path / "units"),
            platform="darwin",
            which=lambda name: f"/bin/{name}",
            quiescence_probe=lambda command: pytest.fail(str(command)),
            clock=lambda: self.now,
            zone=T0.tzinfo,
        )

    def job(self, name, **when):
        return JobLet(name=name, func=lambda: None, summary="One of them.", **when)

    def told(self, *jobs):
        self.jobs = list(jobs)
        _jobs_changed.tell(self.service.state_dir.parent)

    def end(self):
        """The first run ends."""
        self.children[0].terminate()

    def run(self, loops, **then):
        """Loop, and do what stands in `then` after a loop: `after_2=...`."""
        done = 0

        def sleep(_seconds):
            nonlocal done
            done += 1
            self.now += timedelta(seconds=10)
            if (act := then.get(f"after_{done}")) is not None:
                act()

        def spawner(task, slot):
            self.started.append((task.removeprefix("example:"), slot))
            self.children.append(Child())
            return self.children[-1]

        self.service.serve(foreground=True, spawner=spawner, sleep=sleep, loops=loops, drain_seconds=0)
        return [name for name, _ in self.started]


@pytest.fixture
def world(make_kernel, settings, tmp_path):
    return World(make_kernel, settings, tmp_path)


def test_a_job_that_is_approved_while_the_service_runs_starts_at_its_next_time(world):
    minutely = world.job("new", schedule="* * * * *")
    assert world.run(3) == []
    assert world.run(12, after_2=lambda: world.told(minutely)) == ["new"]
    assert world.started[0][1] == T0.replace(minute=1, second=0) + timedelta(minutes=1)


def test_a_job_that_is_taken_away_starts_no_more_and_its_run_ends_as_before(world):
    world.jobs = [world.job("gone", schedule="* * * * *")]
    assert world.run(30, after_5=world.told, after_9=world.end) == ["gone"]  # its end falls on its next time
    assert world.children[0].code == 0


def test_without_a_word_the_jobs_are_read_again_only_after_a_while(world):
    world.run(20)
    before = world.reads
    world.run(20)
    assert world.reads == before + 1  # its start
    world.jobs = [world.job("found", schedule="* * * * *")]
    world.reads = 0
    world.run(int(EVERY.total_seconds() / 10) + 15)
    assert "found" in [name for name, _ in world.started]


def test_jobs_that_can_not_be_read_now_stay_as_they_are(world):
    world.jobs = [world.job("kept", schedule="* * * * *")]

    def breaks():
        world.broken = True
        world.told(*world.jobs)

    names = world.run(20, after_1=breaks, after_6=world.end)
    assert names.count("kept") > 1
