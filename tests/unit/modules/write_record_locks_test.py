"""Read, change and write run under one lock of their own: nothing is lost when two writers meet."""

import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.modules.ai import _usage as usage
from heinzel.modules.system.write import _service as write
from heinzel.modules.system.write._models import AgentWrite
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def _log(tmp_path: Path) -> write.WriteLog:
    log = write.WriteLog(SimpleNamespace(settings=SimpleNamespace(state_dir=tmp_path), lets=lambda _k: []))
    operation = SimpleNamespace(name="post", agents="direct", read_only=False, summary="Post")
    log._asking = lambda: [(f"heinzel-{n}", n, operation) for n in ("alpha", "beta", "gamma")]  # type: ignore[method-assign]
    log.plugin_writes = lambda: None  # type: ignore[method-assign, assignment]
    return log


def _together(*jobs) -> None:
    threads = [threading.Thread(target=job) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_a_withdrawn_right_stays_withdrawn_when_another_plugin_is_allowed_at_once(tmp_path: Path):
    log = _log(tmp_path)
    log.allow("alpha", revoke=False)
    real = log._replace

    def slowly(path: Path, data: bytes) -> None:
        time.sleep(scaled(0.2))  # between the decision and the file: a writer that did not wait has read the old list
        real(path, data)

    log._replace = slowly  # type: ignore[method-assign]
    _together(lambda: log.allow("alpha", revoke=True), lambda: log.allow("gamma", revoke=False))
    assert sorted(log._allowances()) == ["heinzel-gamma"]


def test_no_line_is_lost_when_the_record_of_writes_is_cut_while_others_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(write, "TRIM_BYTES", 100_000)
    monkeypatch.setattr(write, "KEEP", 200)  # the cut drops old lines, never one of the 120 new ones
    log = _log(tmp_path)
    log.salt()
    old = AgentWrite(
        at=datetime.now(UTC), caller="unknown", attended=False, module="m", operation="old", target=None,
        arguments="0" * 16, policy="direct", outcome="ran",
    ).model_dump_json()  # fmt: skip
    count = (100_000 - 20 * len(old)) // (len(old) + 1)
    log._ready()
    log._journal.write_text((old + "\n") * count)
    real = log._replace

    def slowly(path: Path, data: bytes) -> None:
        time.sleep(scaled(0.2))
        real(path, data)

    log._replace = slowly  # type: ignore[method-assign]

    def lines(who: str):
        return lambda: [log.record(None, "m", f"{who}-{n}", {}, policy="direct", outcome="ran") for n in range(40)]

    _together(lines("a"), lines("b"), lines("c"))
    text = log._journal.read_text()
    assert [f"{w}-{n}" for w in "abc" for n in range(40) if f'"{w}-{n}"' not in text] == []


def test_no_run_is_lost_when_the_cost_file_is_cut_while_others_append(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(usage, "LIMIT", 100_000)
    ledger = usage.UsageLedger(SimpleNamespace(state_dir=tmp_path), usage.Config.empty())

    def entry(who: str) -> usage.UsageEntry:
        return usage.UsageEntry(at=datetime.now(UTC), access="api", model="m", cause="chat", heinzel=who, cost_usd=0.01)

    first = entry("old").model_dump_json() + "\n"
    ledger.path.parent.mkdir(parents=True)
    ledger.path.write_text(first * ((100_000 - 20 * len(first)) // len(first)))
    real = ledger._parsed

    def slowly(text: str, since: datetime | None = None) -> list[usage.UsageEntry]:
        time.sleep(scaled(0.2))  # between reading the file and replacing it
        return real(text, since)

    ledger._parsed = slowly  # type: ignore[method-assign]

    def runs(who: str):
        return lambda: [ledger.record(entry(f"{who}-{n}")) for n in range(40)]

    _together(runs("a"), runs("b"), runs("c"))
    text = ledger.path.read_text()
    assert [f"{w}-{n}" for w in "abc" for n in range(40) if f'"{w}-{n}"' not in text] == []
