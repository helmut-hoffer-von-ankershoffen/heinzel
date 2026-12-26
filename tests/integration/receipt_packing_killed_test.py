"""Packing receipts survives a kill at any step and a disk that refuses at any step: no receipt is ever gone (ADR 0020).

A process of its own packs small copies of one folder again and again, each time in a fork that ends at the next step:
what Python reports to an audit hook before it does it, such as renaming or removing a file. Opening a file to read it
is no step: the folders are the same before the next one.
"""

import json
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel.modules.system.daemon import _packing as packing
from heinzel.modules.system.daemon import _run_receipts as run_receipts
from heinzel.modules.system.daemon._ledger import Ledger, receipt_id
from heinzel.modules.system.daemon._run_receipts import RunReceipts
from heinzel.testing import process_hang

pytestmark = pytest.mark.integration

JOBS = {"example:job": 6, "example:other": 2}
"""The jobs and how many receipts each has, one a day from three days before December on, all of them old."""
NOW = datetime(2026, 12, 24, 5, tzinfo=UTC)
START = datetime(2026, 11, 28, 5, tzinfo=UTC)

ENDS_AT_EACH_STEP = """
import errno, os, shutil, signal, sys
from datetime import datetime
from pathlib import Path
from heinzel import HeinzelError
from heinzel.modules.system.daemon import _packing as packing, _run_receipts as run_receipts

whole, copies, now = Path(sys.argv[1]), Path(sys.argv[2]), datetime.fromisoformat(sys.argv[3])
packing.ENOUGH, packing.FEW, packing.PAUSE = 1, 2, 0
packing._to_disk = os.fsync  # waiting for the disk itself is no step of its own

def pack(place):
    index = place / "daemon" / run_receipts.FILE
    return packing.pack_some(run_receipts.RunReceipts(place / "receipts", index), now)

shutil.copytree(whole, copies / "warm")
pack(copies / "warm")  # loads what it needs, so that no step of a fork is an import
shutil.rmtree(copies / "warm")

def is_step(event, args):
    if event == "open":
        return bool(args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
    return event.startswith(("os.", "fcntl.", "tempfile.", "sqlite3.", "time."))

def ends_at(step, how):
    seen = 0
    def hook(event, args):
        nonlocal seen
        if not is_step(event, args):
            return
        seen += 1
        if seen == step and how == "killed":
            os.kill(os.getpid(), signal.SIGKILL)
        if seen == step:
            raise OSError(errno.ENOSPC, "No space left on device")
    return hook

def ended(step, how):
    place = copies / f"{step:04}-{how}"
    shutil.copytree(whole, place)
    child = os.fork()
    if child == 0:
        sys.addaudithook(ends_at(step, how))
        try:
            pack(place)
        except HeinzelError:
            os._exit(3)
        except BaseException:
            os._exit(4)
        os._exit(0)
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])

step, killed = 0, None
while killed != 0:
    step += 1
    killed = ended(step, "killed")
    print(killed, ended(step, "refused"), flush=True)
"""


@pytest.fixture
def whole(tmp_path) -> Path:
    """The receipts of two jobs in single files, some already packed, and the index of the runs."""
    place = tmp_path / "whole"
    folder = place / "receipts"
    folder.mkdir(parents=True)
    for job, count in JOBS.items():
        prev = None
        for n in range(count):
            at = START + timedelta(days=n)
            stored = {"prev": prev, "job": job, "wake": "schedule", "disposition": "rendered", "as_of": at.isoformat()}
            stored |= {"idempotency_key": f"{job}@{n}", "error": None, "result": {"n": n}}
            prev = receipt_id(stored)
            (folder / f"{at:%Y%m%dT%H%M%S%f}-{prev[:16]}.json").write_text(json.dumps({"id": prev, **stored}))
    return place


def copies_of(folder: Path) -> Counter[str]:
    """How often each receipt is there, by its name and content; read without hz, and only what is in its place."""
    found = Counter(f"{path.name} {json.dumps(json.loads(path.read_text()))}" for path in folder.glob("*.json"))
    for path in (folder / "packed").glob("*/*.jsonl"):
        for line in path.read_bytes().split(b"\n")[1:-2]:
            one = json.loads(line)
            found[f"{one['file']} {json.dumps(one['receipt'])}"] += 1
    return found


def receipts_of(place: Path) -> RunReceipts:
    return RunReceipts(place / "receipts", place / "daemon" / run_receipts.FILE)


def state_of(place: Path) -> frozenset[tuple[str, bytes]]:
    """Every file with its content; a file that is half written has another name each time."""
    files = (path for path in place.rglob("*") if path.is_file())
    return frozenset((str(path.relative_to(place)).partition(".jsonl.")[0], path.read_bytes()) for path in files)


def ends(whole: Path, copies: Path) -> tuple[list[int], list[int]]:
    """How the packing of a copy ended, killed at the first step, the second and so on, and refused there."""
    copies.mkdir()
    command = [sys.executable, "-c", ENDS_AT_EACH_STEP, whole, copies, NOW.isoformat()]
    done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=process_hang())
    assert done.returncode == 0, done.stderr
    killed, refused = zip(*(map(int, line.split()) for line in done.stdout.splitlines()), strict=True)
    return list(killed), list(refused)


def assert_nothing_lost(place: Path, before: Counter[str], monkeypatch: pytest.MonkeyPatch) -> None:
    """Every receipt is there once or twice, each reader finds one whole chain, and the next rounds finish the work."""
    folder = place / "receipts"
    there = copies_of(folder)
    assert there.keys() == before.keys(), place.name
    assert set(there.values()) <= {1, 2}, place.name
    chains = {job: [f"{job}@{n}" for n in range(count)] for job, count in JOBS.items()}
    fresh = Ledger(folder)
    assert fresh.broken() == {}, place.name
    assert {job: [one.idempotency_key for one in fresh.chain(job)] for job in JOBS} == chains, place.name
    receipts = receipts_of(place)
    assert all(receipts.rendered(job, key) for job in JOBS for key in (chains[job][0], chains[job][-1])), place.name
    with monkeypatch.context() as small:
        small.setattr(packing, "ENOUGH", 1)
        small.setattr(packing, "PAUSE", 0)
        small.setattr(packing, "_to_disk", lambda _descriptor: None)
        small.setattr(packing, "fsync_dir", lambda _folder: None)
        while packing.pack_some(receipts_of(place), NOW):
            pass
    assert copies_of(folder) == before, place.name  # each once
    assert len(list(folder.glob("*.json"))) == len(JOBS), place.name
    files = {path.name for path in (folder / "packed").rglob("*") if path.is_file()}
    assert all(name in {packing.LOCK, packing.CHECKED} or name.endswith(".jsonl") for name in files), place.name
    assert Ledger(folder).broken() == {}, place.name


@pytest.mark.parametrize("packed_before", [False, True], ids=["nothing packed", "a pack that grows"])
def test_no_receipt_is_lost_wherever_the_packing_ends(packed_before, whole, tmp_path, monkeypatch):
    before = copies_of(whole / "receipts")
    receipts = receipts_of(whole)
    if packed_before:
        with monkeypatch.context() as some:
            some.setattr(packing, "ENOUGH", 1)
            some.setattr(packing, "PAUSE", 0)
            assert packing.pack_some(receipts, START + timedelta(days=6))  # two of November
    assert receipts.rendered("example:job", "example:job@0")
    killed, refused = ends(whole, tmp_path / "copies")
    assert set(killed[:-1]) == {-9}
    assert killed[-1] == 0
    assert len(killed) > 30
    assert set(refused) == {0, 3}  # the refusal was said, or did no harm: never another error
    assert refused.count(3) > 20
    twice = set()
    for place in {state_of(place): place for place in sorted((tmp_path / "copies").iterdir())}.values():
        there = copies_of(place / "receipts")
        twice.add(there.total() - len(there))
        assert_nothing_lost(place, before, monkeypatch)
    assert twice >= {0, 1, 2}  # it also ended while files were on their way out
