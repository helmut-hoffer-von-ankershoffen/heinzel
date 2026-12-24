"""A run reads the few receipts it needs, however many there are, and misses no damage it could see (ADR 0020)."""

import json
import sqlite3
import sys
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon import _ledger as ledger
from heinzel.modules.system.daemon import _run_receipts as run_receipts
from heinzel.modules.system.daemon._ledger import Ledger, receipt_id
from heinzel.modules.system.daemon._models import Disposition, Wake
from heinzel.modules.system.daemon._run_receipts import RunReceipts

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

JOB, OTHER = "example:job", "example:other"
OPENED = 2
"""What a run opens of the receipts: the job's newest one, and the new one to write it."""
T0 = datetime(2026, 12, 24, 5, tzinfo=UTC)
_OPENED: list[str] | None = None


def _hear(event: str, args: tuple[object, ...]) -> None:
    if _OPENED is not None and event == "open" and isinstance(args[0], (str, Path)):
        _OPENED.append(str(args[0]))


@pytest.fixture(scope="session", autouse=True)
def _listening() -> None:
    sys.addaudithook(_hear)  # stays for the process; it hears only within `opened`


@contextmanager
def opened(folder: Path) -> Generator[list[str]]:
    """The files opened below `folder` within the block, by a process that read none of them before."""
    global _OPENED  # noqa: PLW0603 - an audit hook can't be taken away again
    found: list[str] = []
    ledger._parsed.cache_clear()
    _OPENED = everything = []
    try:
        yield found
    finally:
        _OPENED = None
        found += [name for name in everything if name.startswith(f"{folder}/")]


@pytest.fixture
def folder(tmp_path) -> Path:
    return tmp_path / "receipts"


@pytest.fixture
def index(tmp_path) -> Path:
    return tmp_path / "daemon" / run_receipts.FILE


@pytest.fixture
def run(folder, index):
    """One run: a process of its own, with its slot `n`; how it went."""

    def one(n: int, job: str = JOB, check: str = "", at: datetime | None = None) -> str:
        receipts = RunReceipts(folder, index, check)
        if receipts.rendered(job, f"{job}@{n}"):
            return "rendered before"
        write(receipts, n, job, at)
        return "ran"

    return one


def write(receipts: Ledger, n: int, job: str = JOB, at: datetime | None = None, ended=Disposition.RENDERED) -> str:
    slot = T0 + timedelta(minutes=5 * n)
    return receipts.append(
        job=job,
        wake=Wake.SCHEDULE,
        disposition=ended,
        as_of=slot,
        idempotency_key=f"{job}@{n}",
        error=None,
        written_at=at or slot,
        result={"n": n},
    ).id


def many(folder: Path, count: int, job: str = OTHER) -> None:
    """`count` receipts of `job` as hz writes them, without waiting for the disk."""
    folder.mkdir(parents=True, exist_ok=True)
    prev = None
    for n in range(count):
        at = T0 - timedelta(days=40) + timedelta(seconds=n)
        stored = {"prev": prev, "job": job, "wake": "schedule", "disposition": "rendered", "as_of": at.isoformat()}
        stored |= {"idempotency_key": f"{job}@old-{n}", "error": None, "result": None}
        prev = receipt_id(stored)
        (folder / f"{at:%Y%m%dT%H%M%S%f}-{prev[:16]}.json").write_text(json.dumps({"id": prev, **stored}))


def files_of(folder: Path, job: str = JOB) -> list[Path]:
    return [path for path in sorted(folder.glob("*.json")) if json.loads(path.read_text())["job"] == job]


def damage(path: Path) -> str:
    text = path.read_text()
    path.write_text(text.replace('"error": null', '"error": "changed by hand"'))
    return text


def test_what_a_run_opens_does_not_grow_with_the_receipts(folder, run):
    many(folder, 5000)
    for n in range(3):
        run(n)
    with opened(folder) as after_5000:
        assert run(3) == "ran"
    many(folder, 1, "example:third")
    for path in folder.glob("*.json"):
        if json.loads(path.read_text())["job"] == OTHER:
            path.unlink()
    run(4)  # makes the index anew
    with opened(folder) as after_a_few:
        assert run(5) == "ran"
    assert len(after_5000) == len(after_a_few) == OPENED


def test_a_key_rendered_long_ago_is_found(folder, run):
    many(folder, 300, JOB)
    receipts = RunReceipts(folder, folder.parent / "daemon" / run_receipts.FILE)
    assert receipts.rendered(JOB, f"{JOB}@old-0")
    assert not receipts.rendered(JOB, f"{JOB}@old-300")
    assert not receipts.rendered(OTHER, f"{JOB}@old-0")
    assert [run(1), run(1)] == ["ran", "rendered before"]


def test_only_a_rendered_run_counts_as_rendered(folder, index):
    receipts = RunReceipts(folder, index)
    write(receipts, 1, ended=Disposition.FAILED)
    write(receipts, 2, ended=Disposition.SKIPPED)
    assert not receipts.rendered(JOB, f"{JOB}@1")
    assert not receipts.rendered(JOB, f"{JOB}@2")
    write(receipts, 1)
    assert receipts.rendered(JOB, f"{JOB}@1")


def test_an_older_hz_and_this_one_go_on_with_one_chain(folder, index, run):
    """After a rollback the older hz knows no index; after the next update its receipts are read first."""
    for turn in range(4):
        for n in range(3):
            run(10 * turn + n)
            write(Ledger(folder), 10 * turn + n + 3, OTHER)
            write(Ledger(folder), 10 * turn + n + 5)
    assert Ledger(folder).broken() == {}
    assert len(Ledger(folder).chain(JOB)) == 24
    assert run(37) == "rendered before"  # by the older one
    assert index.exists()


def test_receipts_newer_than_the_index_are_read_and_nothing_else(folder, run):
    many(folder, 50)
    run(0)
    for n in (1, 2):
        write(Ledger(folder), n, OTHER + "-new")
    with opened(folder) as files:
        run(3)
    assert len(files) == OPENED + 2


def test_a_clock_that_went_back_costs_no_second_reading(folder, run):
    many(folder, 50)
    run(0)
    run(1, at=T0 - timedelta(days=90))
    with opened(folder) as files:
        run(2)
    assert len(files) == OPENED
    assert len(Ledger(folder).chain(JOB)) == 3


# Damage --------------------------------------------------------------------------------------------------------------


def test_a_damaged_newest_receipt_stops_its_job_until_it_is_restored(folder, run):
    for n in range(3):
        run(n)
        run(n, OTHER)
    newest = files_of(folder)[-1]
    before = damage(newest)
    for _ in range(2):
        with pytest.raises(HeinzelError, match="was changed after it was written"):
            run(3)
    assert run(3, OTHER) == "ran"  # its own damage only
    newest.write_text(before)
    assert run(3) == "ran"
    assert Ledger(folder).broken() == {}


@pytest.mark.parametrize("who", ["the first run after a start", "the doctor"])
def test_damage_further_back_is_found_by_who_reads_all(who, folder, index, run):
    for n in range(4):
        run(n, check="start 1")
    old = files_of(folder)[1]
    before = damage(old)
    assert run(4, check="start 1") == "ran"  # it reads the newest one only
    check = "start 1"
    if who == "the doctor":
        RunReceipts(folder, index).found_broken(Ledger(folder).broken())
    else:
        check = "start 2"
        run(5, OTHER, check)  # another job is first
    for _ in range(2):
        with pytest.raises(HeinzelError, match="was changed after it was written"):
            run(5, check=check)
    old.write_text(before)
    assert run(5, check=check) == "ran"


def test_all_are_read_once_for_each_start_of_the_service(folder, run):
    many(folder, 40)
    read = []
    for n, check in enumerate(["start 1", "start 1", "", "start 2", "", "start 2"]):
        with opened(folder) as files:
            run(n, check=check)
        read.append(len(files) > 40)
    assert read == [True, False, False, True, False, False]


def test_a_receipt_that_does_not_follow_the_newest_stops_the_job(folder, run):
    for n in range(3):
        run(n)
    first = json.loads(files_of(folder)[0].read_text())
    fork = {key: value for key, value in first.items() if key != "id"} | {"prev": first["id"], "result": None}
    name = f"{T0 + timedelta(days=1):%Y%m%dT%H%M%S%f}-{receipt_id(fork)[:16]}.json"
    (folder / name).write_text(json.dumps({"id": receipt_id(fork), **fork}))
    with pytest.raises(HeinzelError, match="is broken: 4 receipts"):
        run(3)
    (folder / name).unlink()
    assert run(3) == "ran"


def test_lost_receipts_are_noticed_as_before(folder, run):
    for n in range(4):
        run(n)
    second = files_of(folder)[1]
    second.unlink()
    with pytest.raises(HeinzelError, match="is broken: 3 receipts"):
        run(4)
    for path in files_of(folder):
        path.rename(folder.parent / path.name)
    assert run(1) == "ran"  # moved aside, as the message says: its chain starts again
    assert len(Ledger(folder).chain(JOB)) == 1


def test_a_file_that_is_no_receipt_is_ignored_and_read_once(folder, run):
    run(0)
    (folder / "zz-note.json").write_text("not JSON")
    (folder / "zz-other.json").write_text("{}")
    assert run(1) == "ran"
    with opened(folder) as files:
        assert run(2) == "ran"
    assert not [name for name in files if "zz-" in name]


# The index ------------------------------------------------------------------------------------------------------------


def test_a_lost_or_damaged_index_is_made_anew(folder, index, run):
    many(folder, 30)
    run(0)
    index.write_bytes(b"no database at all" * 100)
    assert run(1) == "ran"
    assert run(2) == "ran"
    with opened(folder) as files:
        assert run(2) == "rendered before"
    assert len(files) == 1
    index.unlink()
    assert run(1) == "rendered before"
    assert index.stat().st_mode & 0o777 == 0o600
    assert len(Ledger(folder).chain(JOB)) == 3


def test_an_index_that_is_held_too_long_is_left_alone_and_done_without(folder, index, run, monkeypatch):
    run(0)
    before = index.stat().st_ino
    monkeypatch.setattr(RunReceipts._locked.__wrapped__, "__defaults__", (0.0,))
    with closing(sqlite3.connect(index, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        assert run(0) == "rendered before"
        assert run(1) == "ran"
        other.execute("ROLLBACK")
    assert index.stat().st_ino == before
    assert run(1) == "rendered before"


def test_an_index_that_fails_after_the_receipt_was_written_leaves_one_receipt(folder, index, run, monkeypatch):
    run(0)

    def full(*_args: object) -> None:
        msg = "database or disk is full"
        raise sqlite3.OperationalError(msg)

    with monkeypatch.context() as failing:
        failing.setattr(run_receipts, "_note", full)
        assert write(RunReceipts(folder, index), 1) == Ledger(folder).last(JOB).id
    assert len(files_of(folder)) == 2
    assert [run(1), run(2)] == ["rendered before", "ran"]


def test_a_receipt_written_just_before_the_process_was_killed_is_found(folder, index, run):
    run(0)
    kept = index.read_bytes()
    run(1)
    index.write_bytes(kept)  # the receipt is there, the index doesn't know it
    assert [run(1), run(2)] == ["rendered before", "ran"]
    assert Ledger(folder).broken() == {}


def test_runs_at_the_same_time_make_one_chain(folder, run):
    with ThreadPoolExecutor(4) as pool:
        assert set(pool.map(run, range(24))) == {"ran"}
    assert Ledger(folder).broken() == {}
    assert len(Ledger(folder).chain(JOB)) == 24
