"""Old receipts go into a pack for each job and month, and no receipt and no link of a chain is lost (ADR 0020)."""

import errno
import fcntl
import json
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable, Generator
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import HeinzelError, JobInactive, Module, Status, __version__
from heinzel.kernel.ai._features import RETIRED_FEATURES, feature_catalog
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon import _ledger as ledger_module
from heinzel.modules.system.daemon import _packing as packing
from heinzel.modules.system.daemon import _receipt_packs as receipt_packs
from heinzel.modules.system.daemon import _run_receipts as run_receipts
from heinzel.modules.system.daemon import module as daemon_module
from heinzel.modules.system.daemon._ledger import Ledger, receipt_id
from heinzel.modules.system.daemon._models import Disposition, Wake
from heinzel.modules.system.daemon._run_receipts import RunReceipts
from heinzel.modules.system.daemon._runtime import lock
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

JOB, OTHER = "example:job", "example:other"
NOW = datetime(2026, 12, 24, 5, tzinfo=UTC)
START = datetime(2026, 11, 29, 5, tzinfo=UTC)
"""The first receipt: with one every eight hours, a chain has six in November and 75 in all until `NOW`."""
EVERY = timedelta(hours=8)
COUNT = 75
OLD = 66
"""How many of them are older than three days."""
PACKING = "system.daemon:pack-receipts"


@pytest.fixture(autouse=True)
def _small_steps(monkeypatch) -> None:
    monkeypatch.setattr(packing, "ENOUGH", 1)
    monkeypatch.setattr(packing, "PAUSE", 0)


@pytest.fixture
def pack_without_disk_wait(monkeypatch) -> None:
    """Skip the pack's hardware flush in tests of grouping, size or scanning."""
    monkeypatch.setattr(packing, "_to_disk", lambda descriptor: None)


@pytest.fixture
def folder(settings) -> Path:
    return settings.data_dir / "receipts"


@pytest.fixture
def receipts(folder, settings) -> RunReceipts:
    """The receipts of two jobs, with an index as the runs keep it."""
    for job in (JOB, OTHER):
        write(folder, job, [START + EVERY * n for n in range(COUNT)])
    found = RunReceipts(folder, settings.state_dir / "daemon" / run_receipts.FILE)
    assert found.rendered(JOB, f"{JOB}@0")
    return found


def write(  # noqa: PLR0913 - what makes up a chain
    folder: Path,
    job: str,
    times: list[datetime],
    prev: str | None = None,
    first: int = 0,
    *,
    said: str = "a\u2028b\x85c\nd é",
) -> list[Path]:
    """Receipts of `job` written at `times`, as hz writes them, each with a field of a later version."""
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for n, at in enumerate(times, first):
        stored = {"prev": prev, "job": job, "wake": "schedule", "disposition": "rendered", "as_of": at.isoformat()}
        stored |= {"idempotency_key": f"{job}@{n}", "error": None, "result": {"n": n, "said": said}}
        stored |= {"cost": 0.1 + n}
        prev = receipt_id(stored)
        paths.append(folder / f"{at:%Y%m%dT%H%M%S%f}-{prev[:16]}.json")
        paths[-1].write_text(json.dumps({"id": prev, **stored}, indent=2, ensure_ascii=False) + "\n")
    return paths


def singles(folder: Path, job: str | None = None) -> dict[str, dict[str, object]]:
    """What is in the single files, by their names; read without hz."""
    found = {path.name: json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))}
    return {name: one for name, one in found.items() if job in {None, one["job"]}}


def packed(folder: Path, job: str | None = None) -> dict[str, dict[str, object]]:
    """What is in the packs, by the names the files had; read without hz."""
    found: dict[str, dict[str, object]] = {}
    for path in packs(folder):
        for line in path.read_bytes().split(b"\n")[1:-2]:
            one = json.loads(line)
            assert one["file"] not in found
            found[one["file"]] = one["receipt"]
    return {name: one for name, one in found.items() if job in {None, one["job"]}}


def packs(folder: Path, job: str | None = None) -> list[Path]:
    found = sorted((folder / "packed").glob("*/*.jsonl"))
    return [path for path in found if job is None or path.parent == receipt_packs.folder_of(folder, job)]


def pack_all(receipts: RunReceipts, now: datetime = NOW) -> list[int]:
    """Round after round until nothing is left to pack; how many files went in each."""
    rounds = [packing.pack_some(receipts, now)]
    while rounds[-1]:
        rounds.append(packing.pack_some(receipts, now))
    return rounds


def run(receipts: RunReceipts, n: int, job: str = JOB, check: str = "") -> str:
    """One run in a process of its own."""
    fresh = RunReceipts(receipts.directory, receipts.index, check)
    if fresh.rendered(job, f"{job}@{n}"):
        return "rendered before"
    fresh.append(
        job=job,
        wake=Wake.SCHEDULE,
        disposition=Disposition.RENDERED,
        as_of=NOW + timedelta(minutes=n),
        idempotency_key=f"{job}@{n}",
        error=None,
        written_at=NOW + timedelta(minutes=n),
    )
    return "ran"


def last_id(paths: list[Path]) -> str:
    return str(json.loads(paths[-1].read_text())["id"])


def resealed(path: Path, change: Callable[[list[bytes]], object]) -> None:
    """Change the lines of a pack and make its last line anew, as no accident does."""
    lines = path.read_bytes().split(b"\n")[:-2]
    change(lines)
    body = b"\n".join([*lines, b""])
    path.write_bytes(body + receipt_packs.seal(body))


def other_content(lines: list[bytes]) -> None:
    one = json.loads(lines[2])
    one["receipt"]["result"] = "changed"
    lines[2] = json.dumps(one, ensure_ascii=False, separators=(",", ":")).encode()


def one_less(lines: list[bytes], at: int = 2) -> None:
    """Take a receipt out, and say in the first line that there is one less."""
    del lines[at]
    other_number(lines, -1)


def other_number(lines: list[bytes], more: int = 1) -> None:
    head = receipt_packs.Head.model_validate_json(lines[0])
    lines[0] = head.model_copy(update={"count": head.count + more}).model_dump_json().encode()


def reads_all(receipts: RunReceipts, monkeypatch) -> list[str]:
    """What the next runs say when they check all receipts, and when they make the index anew from them."""
    said: list[str] = []
    real, check = RunReceipts._read_all, RunReceipts._all_whole

    def noted(self: RunReceipts, db: sqlite3.Connection, checked: str) -> None:
        said.append("read all")
        real(self, db, checked)

    def looked(self: RunReceipts, db: sqlite3.Connection, start: str) -> bool:
        said.append("checked all")
        return check(self, db, start)

    monkeypatch.setattr(RunReceipts, "_read_all", noted)
    monkeypatch.setattr(RunReceipts, "_all_whole", looked)
    return said


# What is packed -------------------------------------------------------------------------------------------------------


def test_old_receipts_go_into_a_file_for_each_job_and_month(folder, receipts):
    before = singles(folder)
    chains = {job: [r.id for r in Ledger(folder).chain(job)] for job in (JOB, OTHER)}
    pack_all(receipts)
    assert [path.name[:7] for path in packs(folder, JOB)] == ["2026-11", "2026-12"]
    assert len(packs(folder)) == 4
    assert {path.stat().st_mode & 0o777 for path in packs(folder)} == {0o600}
    assert {path.parent.stat().st_mode & 0o777 for path in packs(folder)} == {0o700}
    assert packed(folder) | singles(folder) == before  # every field, and the name with the time it was written
    assert not packed(folder).keys() & singles(folder).keys()
    kept = [name for name in before if name >= f"{NOW - packing.KEEP:%Y%m%dT}"]
    assert set(kept) <= singles(folder).keys()
    assert len(singles(folder)) == 2 * (COUNT - OLD + 1)  # the last old one waits until one that follows it is old too
    fresh = Ledger(folder)
    assert fresh.broken() == {}
    assert {job: [r.id for r in fresh.chain(job)] for job in fresh.jobs()} == chains


def test_a_pack_carries_the_last_id_on(folder, receipts):
    pack_all(receipts)
    chain = [r.id for r in Ledger(folder).chain(JOB)]
    first, second = (json.loads(path.read_bytes().split(b"\n")[0]) for path in packs(folder, JOB))
    assert (first["prev"], first["last"], first["count"]) == (None, chain[5], 6)
    assert (second["prev"], second["last"], second["count"]) == (chain[5], chain[OLD - 2], OLD - 7)
    assert next(iter(singles(folder, JOB).values()))["prev"] == second["last"]


@pytest.mark.usefixtures("pack_without_disk_wait")
def test_a_month_that_goes_on_stays_one_file(folder, receipts):
    before = singles(folder)
    for days in range(14, -1, -1):
        pack_all(receipts, NOW - timedelta(days=days))
    assert len(packs(folder)) == 4
    assert packed(folder) | singles(folder) == before
    assert Ledger(folder).broken() == {}


def test_the_newest_receipt_of_a_job_that_stopped_keeps_its_file(folder, receipts):
    pack_all(receipts, NOW + timedelta(days=400))
    assert len(singles(folder, JOB)) == 1
    assert Ledger(folder).last(JOB).idempotency_key == f"{JOB}@{COUNT - 1}"
    assert [run(receipts, 1000), run(receipts, 1000)] == ["ran", "rendered before"]


def test_a_round_packs_a_bounded_number_and_only_when_it_is_worth_it(folder, receipts, monkeypatch):
    monkeypatch.setattr(packing, "ENOUGH", 2 * OLD + 1)
    assert packing.pack_some(receipts, NOW) == 0
    assert not (folder / "packed").exists()
    monkeypatch.setattr(packing, "ENOUGH", 2 * OLD)
    monkeypatch.setattr(packing, "AT_ONCE", 20)
    assert 0 < packing.pack_some(receipts, NOW) <= 20
    assert len(packed(folder)) <= 20
    assert len(singles(folder)) >= 2 * COUNT - 20


@pytest.mark.usefixtures("pack_without_disk_wait")
def test_a_full_pack_is_followed_by_another_one(folder, receipts, monkeypatch):
    before = singles(folder)
    monkeypatch.setattr(packing, "FULL", 3000)
    pack_all(receipts)
    assert len(packs(folder, JOB)) > 4
    assert all(path.stat().st_size < 3 * 3000 for path in packs(folder))
    assert packed(folder) | singles(folder) == before
    assert Ledger(folder).broken() == {}


@pytest.mark.usefixtures("pack_without_disk_wait")
def test_a_round_reads_only_the_packs_it_goes_on_with_however_many_there_are(folder, tmp_path, monkeypatch):
    write(folder, JOB, [NOW - timedelta(days=700) + timedelta(days=2) * n for n in range(350)])
    receipts = RunReceipts(folder, tmp_path / run_receipts.FILE)
    before = singles(folder)
    pack_all(receipts, NOW - timedelta(days=9))
    assert len(packs(folder)) == 24
    receipt_packs._looked_at.cache_clear()  # each round is a process of its own
    read, whole = set[Path](), Path.read_bytes
    with monkeypatch.context() as watched:
        watched.setattr(Path, "read_bytes", lambda path: (read.add(path), whole(path))[1])
        assert packing.pack_some(receipts, NOW) == 5
    assert {path.name[:7] for path in read if path.suffix == receipt_packs.SUFFIX} == {"2026-12"}
    assert packed(folder) | singles(folder) == before
    assert Ledger(folder).broken() == {}


def test_the_last_pack_is_checked_as_a_whole_before_a_new_month_follows_it(folder, tmp_path):
    write(folder, JOB, [datetime(2026, 11, 1, tzinfo=UTC) + timedelta(days=1) * n for n in range(50)])
    receipts = RunReceipts(folder, tmp_path / run_receipts.FILE)
    pack_all(receipts, datetime(2026, 12, 4, tzinfo=UTC))
    [last], before = packs(folder), singles(folder)
    data = last.read_bytes()
    last.write_bytes(data.replace(b'"error":null', b'"error":true', 1))
    receipt_packs._looked_at.cache_clear()
    assert packing.pack_some(receipts, NOW) == 0
    assert singles(folder) == before
    last.write_bytes(data)
    assert packing.pack_some(receipts, NOW) > 0
    assert Ledger(folder).broken() == {}


def test_receipts_written_while_the_clock_was_wrong_are_packed_too(folder, tmp_path, monkeypatch):
    monkeypatch.setattr(packing, "AT_ONCE", 10)
    times = [START + EVERY * n for n in range(20)]
    times += [START - timedelta(days=300) + EVERY * n for n in range(15)]  # they follow the first 20 and sort before
    times += [START + EVERY * n for n in range(20, 40)]
    write(folder, JOB, times)
    before = singles(folder)
    rounds = pack_all(RunReceipts(folder, tmp_path / run_receipts.FILE))
    assert max(rounds) == 10  # it looked at more, and packed no more
    assert len(singles(folder)) == 1
    assert packed(folder) | singles(folder) == before
    assert Ledger(folder).broken() == {}


def test_a_receipt_from_a_clock_that_was_ahead_is_packed_with_those_that_follow_it(folder, tmp_path):
    first = write(folder, JOB, [NOW - timedelta(days=30) + EVERY * n for n in range(30)])
    ahead = write(folder, JOB, [NOW + timedelta(days=345 + n) for n in range(2)], last_id(first), first=30)
    later = write(folder, JOB, [NOW - timedelta(days=20) + EVERY * n for n in range(60)], last_id(ahead), first=32)
    before = singles(folder)
    receipts = RunReceipts(folder, tmp_path / run_receipts.FILE)
    assert run(receipts, 0) == "rendered before"
    pack_all(receipts)
    young = {path.name for path in later if path.name >= f"{NOW - packing.KEEP:%Y%m%dT}"}
    assert len(singles(folder)) == len(young) + 1
    assert young <= singles(folder).keys()
    assert packed(folder) | singles(folder) == before
    assert [run(receipts, 31), run(receipts, 1000)] == ["rendered before", "ran"]
    assert Ledger(folder).broken() == {}


@pytest.mark.parametrize("more", [0, 2])
def test_how_old_a_receipt_is_that_only_others_from_the_same_clock_follow_nobody_knows(more, folder, tmp_path):
    first = write(folder, JOB, [NOW - timedelta(days=30) + EVERY * n for n in range(30)])
    ahead = write(folder, JOB, [NOW + timedelta(days=345 + n) for n in range(3)], last_id(first), first=30)
    young = [NOW - timedelta(days=2) + EVERY * n for n in range(more)]
    write(folder, JOB, young, last_id(ahead), first=33)
    pack_all(RunReceipts(folder, tmp_path / run_receipts.FILE))
    assert len(packed(folder)) == 30
    assert len(singles(folder)) == 3 + more
    assert Ledger(folder).broken() == {}


@pytest.mark.parametrize("look", [3, 10])
def test_many_receipts_from_a_clock_that_was_ahead_are_packed_a_few_at_a_time(look, folder, tmp_path, monkeypatch):
    monkeypatch.setattr(packing, "AT_ONCE", look)
    times = [NOW + timedelta(days=300) + EVERY * n for n in range(25)] + [START + EVERY * n for n in range(40)]
    write(folder, JOB, times)
    before = singles(folder)
    rounds = pack_all(RunReceipts(folder, tmp_path / run_receipts.FILE))
    assert max(rounds) == look
    assert len(singles(folder)) == 1
    assert packed(folder) | singles(folder) == before
    assert Ledger(folder).broken() == {}


def test_a_clock_that_jumps_between_two_rounds_loses_nothing(folder, receipts):
    before = singles(folder)
    for days in (-20, 40, -30, 0, 400, -5, 0, 1):
        packing.pack_some(receipts, NOW + timedelta(days=days))
        assert packed(folder) | singles(folder) == before
        assert Ledger(folder).broken() == {}
        assert run(receipts, 1) == "rendered before"


def test_a_file_that_is_named_otherwise_stays_where_it_is(folder, receipts):
    (folder / "20261129T-note.json").write_text("{}")
    pack_all(receipts)
    assert (folder / "20261129T-note.json").exists()


# The runs -------------------------------------------------------------------------------------------------------------


def test_a_run_knows_what_is_packed_and_goes_on_with_the_chain(folder, receipts, monkeypatch):
    said = reads_all(receipts, monkeypatch)
    pack_all(receipts)
    assert run(receipts, 0) == "rendered before"  # packed
    assert run(receipts, 1000) == "ran"
    assert said == []  # the index still says how many files there are
    receipts.index.unlink()
    assert run(receipts, 0) == "rendered before"  # read from the packs
    assert run(receipts, 1001, check="a start") == "ran"
    assert said == ["read all", "checked all"]
    assert Ledger(folder).broken() == {}
    assert len(Ledger(folder).chain(JOB)) == COUNT + 2


def test_without_an_index_the_packs_are_asked(folder, receipts):
    pack_all(receipts, NOW + timedelta(days=400))
    fresh = Ledger(folder)
    assert fresh.rendered(JOB, f"{JOB}@0")
    assert not fresh.rendered(JOB, f"{OTHER}@0")
    assert fresh.last(JOB, Wake.MANUAL) is None
    assert fresh.last(JOB, Wake.SCHEDULE).idempotency_key == f"{JOB}@{COUNT - 1}"
    assert fresh.chain("example:none") == []


def test_a_run_never_waits_for_a_pack_and_only_shortly_for_files_that_go(folder, receipts, monkeypatch):
    """What a run needs for its receipt is free while packs are written, and held for a few files at a time."""
    monkeypatch.setattr(packing, "FEW", 7)
    written, removed = 0, list[int]()
    read_back, remove = packing._read_back, RunReceipts.remove

    def another_run_now(*args: object) -> None:
        nonlocal written
        written += 1
        with closing(sqlite3.connect(receipts.index, timeout=scaled(0), isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("ROLLBACK")
        assert run(receipts, 1000 + written) == "ran"
        read_back(*args)

    def noted(self: RunReceipts, files: tuple[str, ...]) -> bool:
        removed.append(len(files))
        return remove(self, files)

    monkeypatch.setattr(packing, "_read_back", another_run_now)
    monkeypatch.setattr(RunReceipts, "remove", noted)
    said = reads_all(receipts, monkeypatch)
    pack_all(receipts)
    assert written == 4
    assert max(removed) == 7
    assert said == []
    assert Ledger(folder).broken() == {}
    assert len(Ledger(folder).chain(JOB)) == COUNT + 4


def test_files_stay_beside_their_pack_while_a_run_holds_the_index(folder, receipts, monkeypatch):
    before = singles(folder)
    monkeypatch.setattr(run_receipts, "A_MOMENT", 0.0)
    with closing(sqlite3.connect(receipts.index, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        assert packing.pack_some(receipts, NOW) == 0
        other.execute("ROLLBACK")
    assert singles(folder) == before
    twice = packed(folder)
    assert twice
    assert twice.items() <= before.items()
    fresh = Ledger(folder)
    assert fresh.broken() == {}
    assert len(fresh.chain(JOB)) == COUNT  # a receipt that is there twice counts once
    assert run(receipts, 1000, check="a start") == "ran"
    pack_all(receipts)
    assert before.items() <= (packed(folder) | singles(folder)).items()
    assert not packed(folder).keys() & singles(folder).keys()


def test_who_reads_while_receipts_are_packed_sees_no_hole(folder, receipts, monkeypatch):
    real = ledger_module._entries

    def packed_meanwhile(directory: Path):
        found = real(directory)
        monkeypatch.setattr(ledger_module, "_entries", real)
        pack_all(receipts)
        return found

    monkeypatch.setattr(ledger_module, "_entries", packed_meanwhile)
    fresh = Ledger(folder)
    assert fresh.broken() == {}
    assert packs(folder)
    assert fresh.unreadable == []
    assert len(fresh.chain(JOB)) == len(fresh.chain(OTHER)) == COUNT


def test_who_reads_while_a_whole_round_goes_reads_each_pack_once_for_all_files_that_went(folder, receipts, monkeypatch):
    real, began, reads = Ledger._read, list[bool](), list[Path]()
    listed, opened = Ledger(folder), receipt_packs._opened

    def packed_meanwhile(self: Ledger, entry: os.DirEntry[str], by_job: dict[str, list[object]]) -> None:
        if not began:
            began.append(True)
            pack_all(receipts)
            monkeypatch.setattr(receipt_packs, "_opened", lambda path, job: (reads.append(path), opened(path, job))[1])
        real(self, entry, by_job)

    monkeypatch.setattr(Ledger, "_read", packed_meanwhile)
    assert listed.broken() == {}
    assert listed.unreadable == []
    assert len(packed(folder)) > 100
    assert len(reads) <= 3 * len(packs(folder))


def misses(monkeypatch, *looks: str | None) -> list[Path]:
    """Each look at the folder misses the file named for it, as one can that is made while receipts are written."""
    listings, real = list[Path](), ledger_module._entries

    def missing_one(directory: Path) -> list[os.DirEntry[str]]:
        late = looks[len(listings)] if len(listings) < len(looks) else None
        listings.append(directory)
        return [entry for entry in real(directory) if entry.name != late]

    monkeypatch.setattr(ledger_module, "_entries", missing_one)
    return listings


@pytest.mark.parametrize("some_are_packed", [False, True])
def test_a_look_that_misses_a_receipt_written_meanwhile_calls_nothing_damaged(
    some_are_packed, folder, receipts, monkeypatch
):
    if some_are_packed:
        pack_all(receipts)
    whole = Ledger(folder)
    assert whole.broken() == {}
    listings = misses(monkeypatch, sorted(singles(folder, JOB))[-2])
    look = Ledger(folder)
    assert look.broken() == {}
    assert len(listings) == 2
    assert [one.id for one in look.chain(JOB)] == [one.id for one in whole.chain(JOB)]
    assert (look.count, look.newest, look.files, look.unreadable) == (whole.count, whole.newest, whole.files, [])


def test_a_second_look_that_misses_one_of_another_job_calls_that_job_not_damaged_either(folder, receipts, monkeypatch):
    listings = misses(monkeypatch, sorted(singles(folder, JOB))[-2], sorted(singles(folder, OTHER))[-2])
    look = Ledger(folder)
    assert look.broken() == {}
    assert len(listings) == 3
    assert len(look.chain(JOB)) == len(look.chain(OTHER)) == COUNT


@pytest.mark.parametrize("what", ["a lost file", "a changed file", "a damaged pack"])
def test_what_is_damaged_is_named_after_two_looks(what, folder, receipts, monkeypatch):
    pack_all(receipts)
    name = sorted(singles(folder, JOB))[-2]
    if what == "a lost file":
        (folder / name).unlink()
    elif what == "a changed file":
        (folder / name).write_text(json.dumps(singles(folder)[name] | {"error": "by hand"}))
    else:
        packs(folder, JOB)[0].write_bytes(b"")
    listings = misses(monkeypatch)
    look = Ledger(folder)
    assert look.broken().keys() == {JOB}
    assert look.jobs() == [OTHER]
    assert look.count == len(singles(folder))
    assert len(listings) == 2


def test_looks_that_never_agree_come_to_an_end_and_say_what_the_last_one_found(folder, receipts, monkeypatch):
    late = [sorted(singles(folder, job))[-2] for job in (JOB, OTHER)]
    listings = misses(monkeypatch, *late * 10)
    assert len(Ledger(folder).broken()) == 1
    assert len(listings) == ledger_module.LOOKS


def test_the_first_receipt_of_all_is_known_after_it_was_written(tmp_path):
    ledger = Ledger(tmp_path / "receipts")
    assert ledger.jobs() == []
    first = ledger.append(
        job=JOB,
        wake=Wake.SCHEDULE,
        disposition=Disposition.RENDERED,
        as_of=NOW,
        idempotency_key=f"{JOB}@0",
        error=None,
        written_at=NOW,
    )
    assert ledger.last(JOB) == first
    assert ledger.jobs() == [JOB]


def test_whole_receipts_are_looked_at_once(folder, receipts, monkeypatch):
    listings = misses(monkeypatch)
    assert Ledger(folder).broken() == {}
    assert len(listings) == 1


def test_a_file_that_is_gone_or_leads_nowhere_and_is_in_no_pack_is_named(folder, receipts, monkeypatch):
    nowhere = folder / "20261230T000000000000-0123456789abcdef.json"
    nowhere.symlink_to(folder / "nothing here")
    without_packs = Ledger(folder)
    assert without_packs.broken() == {}
    assert without_packs.unreadable == [nowhere.name]
    pack_all(receipts)
    lost = [path for path in sorted(folder.glob("*.json")) if path != nowhere][-1]
    real = ledger_module._entries

    def lost_meanwhile(directory: Path):
        found = real(directory)
        lost.unlink(missing_ok=True)
        return found

    monkeypatch.setattr(ledger_module, "_entries", lost_meanwhile)
    with_packs = Ledger(folder)
    with_packs.broken()
    assert with_packs.unreadable == [lost.name, nowhere.name]


def test_a_pack_that_grew_since_it_was_looked_at_gives_what_it_held(folder, receipts):
    pack_all(receipts, NOW - timedelta(days=10))
    looked = Ledger(folder)
    assert looked.broken() == {}
    pack_all(receipts)
    assert len(looked.chain(JOB)) == len({r.id for r in looked.chain(JOB)}) == COUNT


# Two at once, the disk ------------------------------------------------------------------------------------------------


def test_a_second_hz_does_not_pack_meanwhile(folder, receipts, monkeypatch):
    before, answers = singles(folder), list[int]()
    pack_all(receipts, NOW - timedelta(days=10))
    read_back = packing._read_back

    def second(*args: object) -> None:
        monkeypatch.setattr(packing, "_read_back", read_back)
        answers.append(packing.pack_some(RunReceipts(folder, receipts.index), NOW))  # with an older look at the pack
        read_back(*args)

    monkeypatch.setattr(packing, "_read_back", second)
    monkeypatch.setattr(packing, "AT_ONCE", 5)
    assert packing.pack_some(receipts, NOW)
    assert answers == [0]
    assert packed(folder) | singles(folder) == before


@pytest.mark.real_disk_syncs
def test_a_pack_is_flushed_and_read_back_before_it_counts_and_before_a_file_goes(folder, receipts, monkeypatch):
    steps = list[tuple[str, int, int]]()
    to_disk, read_back, remove = packing._to_disk, packing._read_back, RunReceipts.remove

    def flushed(descriptor: int) -> None:
        steps.append(("flushed", len(packs(folder)), len(singles(folder))))
        to_disk(descriptor)

    def read(*args: object) -> None:
        steps.append(("read back", len(packs(folder)), len(singles(folder))))
        read_back(*args)

    def removed(self: RunReceipts, files: tuple[str, ...]) -> bool:
        steps.append(("removing", len(packs(folder)), len(singles(folder))))
        return remove(self, files)

    monkeypatch.setattr(packing, "AT_ONCE", 6)
    monkeypatch.setattr(packing, "_to_disk", flushed)
    monkeypatch.setattr(packing, "_read_back", read)
    monkeypatch.setattr(RunReceipts, "remove", removed)
    assert packing.pack_some(receipts, NOW)
    assert steps[:3] == [("flushed", 0, 2 * COUNT), ("read back", 0, 2 * COUNT), ("removing", 1, 2 * COUNT)]


@pytest.mark.real_disk_syncs
@pytest.mark.parametrize("at", [40, 700, -300, -20])
def test_what_does_not_read_back_as_written_replaces_nothing(at, folder, receipts, monkeypatch):
    pack_all(receipts, NOW - timedelta(days=10))
    before, files = packed(folder) | singles(folder), {path: path.read_bytes() for path in folder.rglob("*.json*")}
    to_disk = packing._to_disk

    def other_bytes(descriptor: int) -> None:
        to_disk(descriptor)
        [path] = (folder / "packed").glob("*/.*.jsonl.*")
        data = bytearray(path.read_bytes())
        data[at] ^= 1
        path.write_bytes(data)

    with monkeypatch.context() as broken_disk:
        broken_disk.setattr(packing, "_to_disk", other_bytes)
        with pytest.raises(HeinzelError, match=r"can't be packed now.*All of them are still there"):
            packing.pack_some(receipts, NOW)
    assert {path: path.read_bytes() for path in folder.rglob("*.json*")} == files
    pack_all(receipts)
    assert packed(folder) | singles(folder) == before


@pytest.mark.real_disk_syncs
def test_a_full_disk_is_said_and_costs_nothing(folder, receipts, monkeypatch):
    before = singles(folder)

    def full(_descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(packing, "_to_disk", full)
    with pytest.raises(HeinzelError, match="No space left on device"):
        packing.pack_some(receipts, NOW)
    assert singles(folder) == before
    assert not [path for path in (folder / "packed").rglob("*") if path.is_file() and path.name != packing.LOCK]


@pytest.mark.real_disk_syncs
@pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac has F_FULLFSYNC")
@pytest.mark.parametrize("why", [errno.EIO, errno.ENOSPC, errno.ENOTSUP, errno.EINVAL, errno.ENOTTY])
def test_only_a_disk_that_knows_no_full_flush_may_refuse_it(why, folder, receipts, monkeypatch):
    before, real = singles(folder), fcntl.fcntl

    def refuses(descriptor: int, command: int, *args: int) -> object:
        if command == fcntl.F_FULLFSYNC:
            raise OSError(why, os.strerror(why))
        return real(descriptor, command, *args)

    monkeypatch.setattr(fcntl, "fcntl", refuses)
    if why in {errno.EIO, errno.ENOSPC}:
        with pytest.raises(HeinzelError, match=os.strerror(why)):
            packing.pack_some(receipts, NOW)
        assert singles(folder) == before
    else:
        assert packing.pack_some(receipts, NOW)


@pytest.mark.real_disk_syncs
def test_the_disk_and_the_folders_are_flushed_before_a_file_goes(folder, receipts, monkeypatch):
    steps = list[str]()
    real, sync, remove = fcntl.fcntl, packing.fsync_dir, RunReceipts.remove

    def flushed(descriptor: int, command: int, *args: int) -> object:
        if command == getattr(fcntl, "F_FULLFSYNC", None):
            steps.append("disk")
            return 0
        return real(descriptor, command, *args)

    def flushed_folder(path: Path) -> None:
        steps.append(path.name)
        sync(path)

    def removed(self: RunReceipts, files: tuple[str, ...]) -> bool:
        steps.append("remove")
        return remove(self, files)

    monkeypatch.setattr(fcntl, "fcntl", flushed)
    monkeypatch.setattr(packing, "fsync_dir", flushed_folder)
    monkeypatch.setattr(RunReceipts, "remove", removed)
    assert packing.pack_some(receipts, NOW)
    disk = ["disk"] if sys.platform == "darwin" else []
    folders = [receipt_packs.folder_of(folder, JOB).name, "packed", "receipts"]
    assert steps[: steps.index("remove")] == [*disk, *folders]


def test_a_file_that_cannot_be_removed_is_named(folder, receipts, monkeypatch):
    before, stuck, real = singles(folder), next(iter(singles(folder, JOB))), Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path.name == stuck:
            raise PermissionError(errno.EPERM, "Operation not permitted", str(path))
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(HeinzelError, match=f"Operation not permitted.*{stuck}"):
        packing.pack_some(receipts, NOW)
    assert packed(folder) | singles(folder) == before
    assert len(singles(folder, OTHER)) < COUNT


@pytest.mark.parametrize("change", [other_content, one_less], ids=["its id", "its link"])
def test_a_pack_that_changes_before_it_grows_is_found_by(change, folder, receipts, monkeypatch):
    pack_all(receipts, NOW - timedelta(days=5))
    path, real = packs(folder, JOB)[-1], packing.packs_of
    there = list[bytes]()

    def changed_after_the_look(directory: Path, job: str, *months: set[str]) -> list[receipt_packs.Pack]:
        found = real(directory, job, *months)
        if job == JOB and not there:
            resealed(path, change)
            there.append(path.read_bytes())
        return found

    monkeypatch.setattr(packing, "packs_of", changed_after_the_look)
    before = singles(folder, JOB)
    with pytest.raises(HeinzelError, match="doesn't read back"):
        packing.pack_some(receipts, NOW)
    assert [path.read_bytes()] == there
    assert singles(folder, JOB) == before


@pytest.mark.parametrize("job", ["", ".", ".."])
def test_a_name_that_is_no_folder_puts_no_pack_elsewhere(job, folder, receipts):
    write(folder, job, [START + EVERY * n for n in range(4)])
    pack_all(receipts)
    assert len(singles(folder, job)) == 4
    assert {path.parent.name for path in folder.rglob("*.jsonl")} == {"example%3Ajob", "example%3Aother"}


def test_a_receipt_too_large_for_a_pack_keeps_its_file_and_so_do_those_after_it(folder, receipts, monkeypatch):
    monkeypatch.setattr(packing, "LONGEST_LINE", 2000)
    job, times = "example:large", [START + EVERY * n for n in range(9)]
    small = write(folder, job, times[:4])
    large = write(folder, job, times[4:5], prev=last_id(small), first=4, said="x" * 2000)
    after = write(folder, job, times[5:], prev=last_id(large), first=5)
    pack_all(receipts)
    assert list(packed(folder, job)) == [path.name for path in small[:3]]
    assert list(singles(folder, job)) == [path.name for path in (small[3], *large, *after)]
    assert Ledger(folder).broken() == {}


# Damage ---------------------------------------------------------------------------------------------------------------


def changed(place: Callable[[bytes], int]) -> Callable[[Path], None]:
    def change(path: Path) -> None:
        data = bytearray(path.read_bytes())
        data[place(bytes(data))] ^= 1
        path.write_bytes(data)

    return change


DAMAGE = {
    "the first line": changed(lambda data: data.index(b'"count"') + 9),
    "a receipt": changed(lambda data: data.index(b'"cost"') + 7),
    "the time in a file's name": changed(lambda data: data.index(b'"file":"') + 12),
    "the last line": changed(lambda data: len(data) - 20),
    "a line lost": lambda path: path.write_bytes(b"\n".join([*path.read_bytes().split(b"\n")[:2], b""])),
    "the end lost": lambda path: path.write_bytes(path.read_bytes()[:-400]),
    "empty": lambda path: path.write_bytes(b""),
    "no text": lambda path: path.write_bytes(b"\xff\x00" * 500),
    "a line added": lambda path: path.write_bytes(path.read_bytes() + b"{}\n"),
    "gone": Path.unlink,
    "another job's": lambda path: shutil.copy(packs(path.parents[2], OTHER)[0], path),
    "fewer lines than it says": lambda path: resealed(path, lambda lines: lines.pop(2)),
    "a receipt with another id": lambda path: resealed(path, other_content),
    "a receipt less": lambda path: resealed(path, one_less),
    "the last receipt less": lambda path: resealed(path, lambda lines: one_less(lines, -1)),
    "another number of receipts": lambda path: resealed(path, other_number),
}


@pytest.mark.parametrize("which", [0, 1], ids=["first pack", "last pack"])
@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE.keys())
def test_a_damaged_pack_stops_its_job_until_it_is_restored(damage, which, folder, receipts):
    pack_all(receipts)
    path = packs(folder, JOB)[which]
    before = path.read_bytes()
    damage(path)
    broken = Ledger(folder).broken()
    assert broken.keys() == {JOB}
    assert str(path.parent) in broken[JOB]
    assert "Restore the" in broken[JOB]
    with pytest.raises(HeinzelError, match="estore the"):
        run(receipts, 1000, check="a start")  # the first run after a start reads all
    assert run(receipts, 1000, OTHER) == "ran"
    path.write_bytes(before)
    assert Ledger(folder).broken() == {}
    assert run(receipts, 1000) == "ran"


def far_too_large(path: Path) -> None:
    with path.open("ab") as handle:
        handle.truncate(20 * packing.FULL)


def a_pipe(path: Path) -> None:
    path.unlink()
    os.mkfifo(path)


@pytest.mark.parametrize("change", [far_too_large, a_pipe])
def test_what_hz_cannot_have_written_is_not_even_read(change, folder, receipts, monkeypatch):
    pack_all(receipts)
    path, read = packs(folder, JOB)[0], Path.read_bytes
    change(path)
    monkeypatch.setattr(Path, "read_bytes", lambda p: pytest.fail("read") if p == path else read(p))
    assert Ledger(folder).broken().keys() == {JOB}


@contextmanager
def no_receipt_of_a_pack_is_read(monkeypatch) -> Generator[None]:
    """A process that read nothing yet, and may not read a pack receipt by receipt."""
    receipt_packs._looked_at.cache_clear()
    with monkeypatch.context() as watched:
        watched.setattr(receipt_packs, "_packed", lambda _line: pytest.fail("a receipt in a pack was read"))
        yield


def test_a_look_reads_no_receipt_of_a_pack_that_was_checked_before(folder, receipts, monkeypatch):
    pack_all(receipts)
    with no_receipt_of_a_pack_is_read(monkeypatch):
        assert Ledger(folder).broken() == {}
        assert Ledger(folder).last(JOB).idempotency_key == f"{JOB}@{COUNT - 1}"
    assert len(Ledger(folder).chain(JOB)) == COUNT


def test_neither_does_a_start_and_its_runs_still_know_what_is_packed(folder, receipts, monkeypatch):
    pack_all(receipts)
    with no_receipt_of_a_pack_is_read(monkeypatch):
        assert run(receipts, 0, check="a start") == "rendered before"
        assert run(receipts, 1000, check="a start") == "ran"
    assert Ledger(folder).broken() == {}


def test_a_start_that_finds_an_index_of_other_receipts_makes_it_anew(folder, receipts, monkeypatch):
    pack_all(receipts)
    with closing(sqlite3.connect(receipts.index)) as db, db:
        db.execute("UPDATE heads SET id = 'another' WHERE job = ?", (OTHER,))
        db.execute("DELETE FROM rendered WHERE job = ?", (OTHER,))
    said = reads_all(receipts, monkeypatch)
    assert run(receipts, 1000, check="a start") == "ran"
    assert said == ["checked all", "read all"]
    assert run(receipts, 0, OTHER) == "rendered before"


@pytest.mark.parametrize("said", [None, "", "{}", "[1, null]", '"x"', "\x00", "[" * 200_000], ids=range(7))
def test_a_note_of_what_was_checked_that_is_lost_or_senseless_costs_only_time(said, folder, receipts, monkeypatch):
    pack_all(receipts, NOW - timedelta(days=5))
    note, path = folder / "packed" / receipt_packs.CHECKED, packs(folder, JOB)[0]
    assert len(json.loads(note.read_text())) == len(packs(folder))
    note.unlink() if said is None else note.write_text(said)
    whole = path.read_bytes()
    resealed(path, other_content)
    assert Ledger(folder).broken().keys() == {JOB}
    path.write_bytes(whole)
    assert Ledger(folder).broken() == {}
    pack_all(receipts)  # the packs it doesn't know are checked once more, and noted
    with no_receipt_of_a_pack_is_read(monkeypatch):
        assert Ledger(folder).broken() == {}


def test_only_a_pack_whose_receipts_are_whole_is_noted(folder, receipts):
    pack_all(receipts, NOW - timedelta(days=5))
    first, last = packs(folder, JOB)
    (folder / "packed" / receipt_packs.CHECKED).unlink()
    resealed(first, other_content)
    pack_all(receipts)
    assert len(json.loads((folder / "packed" / receipt_packs.CHECKED).read_text())) == len(packs(folder)) - 1
    assert Ledger(folder).broken().keys() == {JOB}
    assert last.exists()


def test_a_file_that_cannot_go_keeps_no_pack_from_being_noted(folder, receipts, monkeypatch):
    stuck, real = next(iter(singles(folder, OTHER))), Path.unlink

    def unlink(path: Path, missing_ok: bool = False) -> None:
        if path.name == stuck:
            raise PermissionError(errno.EPERM, "Operation not permitted", str(path))
        real(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    for _ in range(2):
        with pytest.raises(HeinzelError, match="Operation not permitted"):
            packing.pack_some(receipts, NOW)
    assert {receipt_packs.sum_of(path) for path in packs(folder)} == receipt_packs.checked(folder)


def test_a_note_that_cannot_be_written_stops_no_packing(folder, receipts, monkeypatch):
    def full(path: Path, _text: str) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", str(path))

    monkeypatch.setattr(packing, "write_private", full)
    assert packing.pack_some(receipts, NOW) > 0
    assert Ledger(folder).broken() == {}


@pytest.mark.real_disk_syncs
def test_a_note_cut_off_while_written_leaves_the_old_one_whole(folder, tmp_path, monkeypatch):
    note = tmp_path / "daemon" / packing.SINCE
    ahead = json.dumps({"since": (NOW + timedelta(days=1)).isoformat()}) + "\n"
    note.parent.mkdir(mode=0o700)
    note.write_text(ahead)

    def full(_descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", full)
        with pytest.raises(HeinzelError, match="No space left on device"):
            packing.older_hz(folder, note.parent, {}, NOW, running=False)
    assert note.read_text() == ahead
    assert list(note.parent.iterdir()) == [note]  # no half-written copy stays behind


def test_a_changed_byte_in_a_pack_that_was_checked_is_found(folder, tmp_path):
    write(folder, JOB, [START + EVERY * n for n in range(4)])
    pack_all(RunReceipts(folder, tmp_path / run_receipts.FILE))
    [path] = packs(folder)
    data = path.read_bytes()
    for at in range(0, len(data), 13):
        path.write_bytes(data[:at] + bytes([data[at] ^ 1]) + data[at + 1 :])
        assert Ledger(folder).broken().keys() == {JOB}
    path.write_bytes(data)
    assert Ledger(folder).broken() == {}


def test_every_byte_of_a_pack_counts(folder, tmp_path):
    write(folder, JOB, [START + EVERY * n for n in range(4)])
    pack_all(RunReceipts(folder, tmp_path / run_receipts.FILE))
    [path] = packs(folder)
    data = path.read_bytes()
    for at in range(len(data)):
        path.write_bytes(data[:at] + bytes([data[at] ^ 1]) + data[at + 1 :])
        with pytest.raises(HeinzelError):
            receipt_packs.opened(path, JOB)


def test_the_way_out_starts_the_chain_again(folder, receipts):
    pack_all(receipts)
    path = packs(folder, JOB)[0]
    path.write_bytes(b"")
    assert f"move {path.parent} and the job's other receipts out of {folder}" in Ledger(folder).broken()[JOB]
    path.parent.rename(folder.parent / "aside")
    for name in singles(folder, JOB):
        (folder / name).unlink()
    assert run(receipts, 0) == "ran"
    assert Ledger(folder).chain(JOB)[0].prev is None
    assert Ledger(folder).broken() == {}


def test_a_pack_of_a_newer_hz_is_not_called_damaged(folder, receipts):
    pack_all(receipts)
    path = packs(folder, JOB)[0]
    path.write_bytes(path.read_bytes().replace(b'"format":1', b'"format":2'))
    assert "of a newer hz. Update hz" in Ledger(folder).broken()[JOB]


def test_a_pack_that_begins_with_brackets_without_end_is_only_damaged(folder, receipts):
    pack_all(receipts)
    packs(folder, JOB)[0].write_text("[" * 200_000)
    assert Ledger(folder).broken().keys() == {JOB}
    pack_all(receipts)


def test_a_pack_that_cannot_be_read_for_a_moment_is_not_remembered_as_damaged(folder, receipts, monkeypatch):
    pack_all(receipts)
    receipt_packs._looked_at.cache_clear()  # as in another process
    real = Path.read_bytes

    def no_handles(path: Path) -> bytes:
        if path.suffix == receipt_packs.SUFFIX:
            raise OSError(errno.EMFILE, "Too many open files")
        return real(path)

    with monkeypatch.context() as busy:
        busy.setattr(Path, "read_bytes", no_handles)
        assert "can't be read now: Too many open files" in Ledger(folder).broken()[JOB]
    assert Ledger(folder).broken() == {}


@pytest.mark.parametrize("what", ["a pack", "a receipt", "a fork"])
def test_receipts_that_are_damaged_are_not_packed_and_the_other_jobs_are(what, folder, receipts):
    pack_all(receipts, NOW - timedelta(days=10))
    first = next(iter(singles(folder, JOB)))
    if what == "a pack":
        packs(folder, JOB)[0].write_bytes(b"")
    elif what == "a receipt":
        (folder / first).write_text((folder / first).read_text().replace('"error": null', '"error": "by hand"'))
    else:
        write(folder, JOB, [START], prev=json.loads((folder / first).read_text())["prev"], first=900)
    before, at = singles(folder, JOB), len(packed(folder, OTHER))
    pack_all(receipts)
    assert singles(folder, JOB) == before  # the chain ends there
    assert len(packed(folder, OTHER)) > at
    assert Ledger(folder).broken().keys() == {JOB}


# The job --------------------------------------------------------------------------------------------------------------


@pytest.fixture
def service(make_kernel, settings, tmp_path) -> DaemonService:
    """The service on a Mac where an hz that reads packs has run for a week; its receipts are those of `receipts`."""
    example = Module("example", "Jobs for tests.")
    for name in ("job", "other"):
        example.job(schedule="0 * * * *", name=name)(_nothing)
    made = DaemonService(
        make_kernel(example=example, system=Module("system", "System."), system__daemon=daemon_module),
        settings,
        DaemonSettings(unit_dir=tmp_path / "units"),
        platform="darwin",
        clock=lambda: NOW,
        zone=UTC,
        which=lambda name: f"/bin/{name}",
        quiescence_probe=lambda command: pytest.fail(str(command)),
    )
    reads_packs_since(made, NOW - timedelta(days=7))
    return made


def _nothing() -> None:
    """Do nothing."""


def reads_packs_since(service: DaemonService, since: datetime) -> None:
    service.state_dir.mkdir(parents=True, exist_ok=True)
    (service.state_dir / packing.SINCE).write_text(json.dumps({"since": since.isoformat()}))


def runs(
    service: DaemonService,
    version: str = __version__,
    since: datetime = NOW - timedelta(hours=2),
    last: datetime = NOW,
    **more: str,
) -> None:
    """The last sign of life of a background service of that version."""
    supervisor = {"pid": 1, "since": since.isoformat(), "version": version}
    beat = {"mode": "resident", "last_tick": last.isoformat(), "supervisor": supervisor, "tasks": [], **more}
    service.state_dir.mkdir(parents=True, exist_ok=True)
    (service.state_dir / "heartbeat.json").write_text(json.dumps(beat))


def test_packing_is_a_job_that_needs_no_switch(service, folder, receipts):
    assert PACKING in {job.job for job in service.jobs()} & {task.id for task in service.tasks()}
    assert "pack_receipts" not in feature_catalog()
    assert "pack_receipts" in RETIRED_FEATURES  # who had switched it on sees no complaint


def test_the_job_packs_and_its_receipt_says_how_many(service, folder, receipts, monkeypatch):
    real = packing.pack_some
    monkeypatch.setattr(packing, "pack_some", lambda receipts, _now: real(receipts, NOW))
    before = singles(folder)
    done = service.run_job(PACKING, NOW)
    assert done.disposition is Disposition.RENDERED
    assert Ledger(folder).last(PACKING).result == {"packed": len(packed(folder))}
    assert packed(folder).items() <= before.items()
    assert service.pack_receipts() == JobInactive(reason="Few receipts are old enough to be packed.")


@pytest.mark.parametrize(("minutes", "packs_now"), [(0, False), (14, False), (16, True), (-600, True)])
def test_the_service_does_not_pack_while_it_starts(minutes, packs_now, service, folder, receipts):
    runs(service, since=NOW - timedelta(minutes=minutes))  # in the future: the clock was wrong when it started
    assert isinstance(service.pack_receipts(), JobInactive) is not packs_now
    assert bool(packs(folder)) is packs_now


def test_the_first_hz_that_reads_packs_packs_after_a_week(service, folder, receipts):
    """Until then one may go back to the hz before it, which takes packed receipts for lost ones and stops the jobs."""
    note = service.state_dir / packing.SINCE
    note.unlink()
    assert isinstance(service.pack_receipts(), JobInactive)
    assert json.loads(note.read_text()) == {"since": NOW.isoformat()}
    for since, packs_now in ((NOW - timedelta(days=6, hours=23), False), (NOW - timedelta(days=7), True)):
        reads_packs_since(service, since)
        assert isinstance(service.pack_receipts(), JobInactive) is not packs_now
        assert bool(packs(folder)) is packs_now


@pytest.mark.parametrize(
    "said", ["", "[]", '{"since": 5}', '{"since": "soon"}', '{"since": "2027-01-01T00:00:00+00:00"}']
)
def test_a_time_that_makes_no_sense_starts_the_week_anew(said, service, folder, receipts):
    (service.state_dir / packing.SINCE).write_text(said)
    assert isinstance(service.pack_receipts(), JobInactive)
    assert json.loads((service.state_dir / packing.SINCE).read_text()) == {"since": NOW.isoformat()}
    assert packs(folder) == []


def test_a_time_that_cannot_be_read_for_a_moment_is_left_alone(service, folder, receipts, monkeypatch):
    note, real = service.state_dir / packing.SINCE, Path.read_bytes
    before = note.read_bytes()

    def no_handles(path: Path) -> bytes:
        if path == note:
            raise OSError(errno.EMFILE, "Too many open files")
        return real(path)

    with monkeypatch.context() as busy:
        busy.setattr(Path, "read_bytes", no_handles)
        busy.setattr(Path, "read_text", lambda path, **_: no_handles(path).decode())
        with pytest.raises(HeinzelError, match="can't be read now"):
            service.pack_receipts()
    assert note.read_bytes() == before  # the week goes on
    assert packs(folder) == []
    assert service.pack_receipts() == {"packed": 2 * (OLD - 1)}


def test_nothing_is_packed_while_another_hz_is_in_memory(service, folder, receipts):
    runs(service, version="0.9.98")  # its files are replaced; it reads receipts with what it holds in memory
    assert isinstance(service.pack_receipts(), JobInactive)
    assert packs(folder) == []
    runs(service)
    assert service.pack_receipts() == {"packed": len(packed(folder))}


@pytest.mark.parametrize("last", [NOW, NOW - timedelta(minutes=3), NOW + timedelta(minutes=5)])
@pytest.mark.parametrize("version", ["0.9.98", __version__])
def test_the_lock_of_the_service_counts_when_its_sign_of_life_is_late_or_the_clock_went_back(
    version, last, service, folder, receipts
):
    runs(service, version=version, last=last)
    with lock(service.state_dir / "supervisor.lock") as held:
        assert held
        assert isinstance(service.pack_receipts(), JobInactive) is (version != __version__)
    assert bool(packs(folder)) is (version == __version__)
    assert (service.state_dir / packing.SINCE).exists()


@pytest.mark.parametrize("said", [None, {}, {"stopped_at": NOW.isoformat()}])
def test_a_service_that_has_not_said_yet_which_hz_it_runs_is_waited_for(said, service, folder, receipts):
    runs(service)
    beat = service.state_dir / "heartbeat.json"
    beat.unlink() if said is None else beat.write_text(json.dumps(said and {**json.loads(beat.read_text()), **said}))
    with lock(service.state_dir / "supervisor.lock") as held:
        assert held
        assert isinstance(service.pack_receipts(), JobInactive)
    assert packs(folder) == []
    assert service.pack_receipts() == {"packed": len(packed(folder))}


@pytest.mark.parametrize(
    ("version", "packs_now"),
    [("0.9.98", False), ("0.9.99rc74", False), ("no version", False), ("0.9.99rc75", True), ("0.9.100", True)],
)
@pytest.mark.parametrize("starts", [True, False])
@pytest.mark.usefixtures("receipts")
def test_the_week_begins_anew_after_an_hz_that_reads_no_packs_was_there_again(
    starts, version, packs_now, service, folder
):
    """Whoever went back once may do so again. Between versions that read packs, as on Dev, the week goes on."""
    ended = NOW - timedelta(minutes=30)
    runs(service, version=version, last=ended, stopped_at=ended.isoformat())
    if starts:  # its own sign of life takes the place of the last one
        service.serve(foreground=True, spawner=_no_child, sleep=lambda _seconds: None, loops=1, drain_seconds=0)
        beat = json.loads((service.state_dir / "heartbeat.json").read_text())
        assert beat["supervisor"]["version"] == __version__
    assert isinstance(service.pack_receipts(), JobInactive) is not packs_now
    assert bool(packs(folder)) is packs_now


@pytest.mark.parametrize(
    ("version", "packs_now"), [("0.9.98", False), ("no version", False), ("0.9.99rc75", True), (__version__, True)]
)
@pytest.mark.parametrize("ticks", [True, False])
@pytest.mark.usefixtures("receipts")
def test_the_week_begins_anew_also_where_no_service_stays_and_each_tick_is_started(
    ticks, version, packs_now, service, folder
):
    """Such a tick says its version beside its time, and the next one writes over it."""
    ended = (NOW - timedelta(minutes=30)).isoformat()
    beat = {
        "last_tick": ended,
        "completed_at": ended,
        "source": "scheduled",
        "outcome": "completed",
        "version": version,
    }
    (service.state_dir / "heartbeat.json").write_text(json.dumps(beat))
    if ticks:
        service.tick(job="example:job")
        assert json.loads((service.state_dir / "heartbeat.json").read_text())["last_tick"] == NOW.isoformat()
    assert isinstance(service.pack_receipts(), JobInactive) is not packs_now
    assert bool(packs(folder)) is packs_now


def test_a_running_service_is_not_taken_for_the_hz_whose_tick_wrote_last(service, folder, receipts):
    """What a tick says of its own version says nothing about the service that holds the lock."""
    (service.state_dir / "heartbeat.json").write_text(
        json.dumps({"last_tick": NOW.isoformat(), "version": __version__})
    )
    with lock(service.state_dir / "supervisor.lock") as held:
        assert held
        assert isinstance(service.pack_receipts(), JobInactive)
    assert packs(folder) == []


def _no_child(task: str, slot: datetime | None) -> None:
    msg = f"no room for {task} at {slot}"
    raise OSError(errno.EAGAIN, msg)


def test_a_full_disk_at_the_first_look_is_said_in_plain_words(service, folder, receipts, monkeypatch):
    (service.state_dir / packing.SINCE).unlink()

    def full(path: Path, _text: str) -> None:
        raise OSError(errno.ENOSPC, "No space left on device", str(path))

    monkeypatch.setattr(packing, "write_private", full)
    with pytest.raises(HeinzelError, match=r"can't be packed now: No space left on device .* tries again"):
        service.pack_receipts()


def test_nothing_is_packed_while_an_update_can_still_go_back(service, folder, receipts, settings):
    copy = settings.state_dir / "auto-update" / "before-update"
    copy.mkdir(parents=True)
    assert isinstance(service.pack_receipts(), JobInactive)
    assert packs(folder) == []
    copy.rmdir()
    assert service.pack_receipts() == {"packed": len(packed(folder))}


def test_where_receipts_are_packed_already_nothing_is_waited_for(service, folder, receipts):
    """Who had switched it on as a preview goes on at once: an older hz could not read those either."""
    pack_all(receipts, NOW - timedelta(days=5))
    before = len(packed(folder))
    (service.state_dir / packing.SINCE).unlink()
    assert service.pack_receipts() == {"packed": len(packed(folder)) - before}
    assert len(packed(folder)) > before


def test_a_damaged_pack_is_a_finding_and_the_job_list_says_what_to_do(service, folder, receipts):
    pack_all(receipts)
    path = packs(folder, JOB)[0]
    path.write_bytes(b"")
    found = service
    problems = {job.job: job.problem for job in found.jobs()}
    assert str(path) in problems[JOB]
    assert "Restore the file from a backup, or move" in problems[JOB]
    assert problems[OTHER] is None
    [check] = [check for check in found.health() if check.name == "jobs"]
    assert (check.status, check.detail) == (Status.DEGRADED, f"failing: {JOB}")
