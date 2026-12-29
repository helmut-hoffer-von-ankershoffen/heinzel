"""A Heinzel deleted for good leaves its tokens and cost in the usage record, and nothing that says whose (ADR 0148)."""

import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import Config, HeinzelError, Settings, Status, UsageEntry
from heinzel.modules.ai._usage import AiSettings, UsageLedger, report
from heinzel.modules.system.doctor._saved_state import saved_state_checks
from heinzel.services.ai import _usage_gone
from heinzel.services.ai._usage_gone import GONE, forget_usage
from heinzel.services.core._durable_state import reset_refusals

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ADA, NAMESAKE = "hz-01JC0000000000000000000001", "hz-01JC0000000000000000000002"
JOB = {"job": "cake", "job_title": "Ada's cake", "cause": "scheduled"}


def entry(session: str = ADA, turn: str = "turn-1", **more: object) -> UsageEntry:
    said = {"at": datetime.now(UTC), "cause": "chat", "heinzel": "Ada", "input_tokens": 100, "cost_usd": 0.5}
    return UsageEntry.model_validate(said | {"session": session, "turn": turn} | more)


@pytest.fixture
def ledger(settings: Settings) -> UsageLedger:
    made = UsageLedger(settings, Config.empty())
    for each in (entry(), entry(), entry(turn="turn-2", **JOB), entry(NAMESAKE, "turn-3", **JOB)):
        made.record(each)
    return made


def forget(ledger: UsageLedger) -> None:
    forget_usage(ledger.path.parent.parent, ADA)


def sums(ledger: UsageLedger) -> tuple[object, ...]:
    found = report(ledger, AiSettings(), "month", "heinzel")
    rows = [sorted((row.runs, row.tokens, row.cost_usd) for row in rows) for rows in found.breakdowns.values()]
    return (found.today.model_dump(), found.week.model_dump(exclude={"since"}), found.month.model_dump(), rows)


def test_its_numbers_stay_and_the_one_of_the_same_name_keeps_its_lines(ledger):
    before = sums(ledger)
    [others] = [line for line in ledger.path.read_text().splitlines() if NAMESAKE in line]

    forget(ledger)

    assert sums(ledger) == before
    text = ledger.path.read_text()
    assert [line for line in text.splitlines() if "Ada" in line] == [others]
    assert not [each for each in (ADA, "turn-1", "turn-2") if each in text]
    found = report(ledger, AiSettings(), "month", "heinzel").breakdowns
    assert [(row.name, row.runs) for row in found["heinzel"]] == [("deleted Heinzels", 2), ("Ada", 1)]
    assert {(row.name, row.of) for row in found["job"]} == {("deleted jobs", "deleted Heinzels"), ("Ada's cake", "Ada")}
    assert not [each.name for each in ledger.path.parent.iterdir() if each.stat().st_mode & 0o077]
    assert ADA not in (ledger.path.parent / GONE).read_text()


def test_twice_does_no_harm(ledger):
    forget(ledger)
    before = {each.name: each.read_bytes() for each in ledger.path.parent.iterdir()}
    forget(ledger)
    assert {each.name: each.read_bytes() for each in ledger.path.parent.iterdir()} == before


def test_a_line_nobody_can_read_and_one_of_a_newer_hz_stay(ledger):
    odd = [b"[" * 200_000, b'{"at": 5, "odd": "\\ud800"}', b"\xff\xfe", b"", b"[1]", b'{"at": 5,  "session": "other"}']
    newer = {"at": "later", "session": ADA, "heinzel": "Ada", "watts": 3}
    with ledger.path.open("ab") as file:
        file.write(b"\n".join([*odd, json.dumps(newer).encode(), b'{"torn']))

    forget(ledger)

    lines = ledger.path.read_bytes().split(b"\n")
    assert lines[4:10] == odd
    assert json.loads(lines[10]) == {"at": "later", "heinzel": "deleted Heinzels", "watts": 3}
    assert lines[11:] == [b'{"torn']


def test_half_a_line_goes_with_the_name_and_the_whole_one_behind_it_counts(ledger):
    whole = entry(NAMESAKE, "turn-4", heinzel="Bo").model_dump_json(exclude_defaults=True).encode()
    ada, others = (entry(each, "turn-5", **JOB).model_dump_json().encode() for each in (ADA, NAMESAKE))
    in_the_name, in_the_id = ada[: ada.index(b"Ada") + 2], ada[: ada.index(ADA.encode()) + 9]
    others_half = others[: others.index(b"Ada's")]
    before = ledger.path.read_bytes()
    glued = [in_the_name + whole, in_the_id + others_half, ada[:-9] + ada, others_half]
    ledger.path.write_bytes(before + b"\n".join(glued) + b"\n" + ada[:-9])

    forget(ledger)
    ledger.record(entry(NAMESAKE, "turn-6"))

    lines = ledger.path.read_bytes().split(b"\n")
    assert lines[4:6] == [whole, others_half]
    assert json.loads(lines[6])["heinzel"] == "deleted Heinzels"
    assert lines[7] == others_half
    assert json.loads(lines[8])["turn"] == "turn-6"
    assert lines[9:] == [b""]
    assert ADA not in ledger.path.read_text()


@pytest.mark.parametrize("behind", ["{", '{"', '{"a', '{"at'])
def test_two_half_lines_glued_to_each_other_keep_no_name(ledger, behind):
    line = entry().model_dump_json()
    with ledger.path.open("a") as file:
        file.write(line[: line.index(ADA) + 6] + behind + "\n")

    forget(ledger)

    assert [each for each in ledger.path.read_text().splitlines() if "Ada" in each and NAMESAKE not in each] == []


def test_the_next_line_is_not_added_to_half_a_one(ledger):
    with ledger.path.open("ab") as file:
        file.write(b'{"at":"2026')
    ledger.record(entry(turn="turn-9"))
    assert ledger.entries()[-1].turn == "turn-9"
    assert len(ledger.entries()) == 5


def test_half_a_character_in_its_own_line_does_not_stop_the_deletion(ledger):
    with ledger.path.open("ab") as file:
        file.write(b'{"session":"' + ADA.encode() + b'","odd":"\\ud800"}\n')
    forget(ledger)
    assert ledger.path.read_bytes().splitlines()[-1] == b'{"odd":"\\ud800","heinzel":"deleted Heinzels"}'


def test_an_answer_that_ends_after_the_deletion_does_not_bring_the_name_back(ledger):
    forget(ledger)
    ledger.record(entry(turn="turn-9", **JOB))
    text = ledger.path.read_text()
    assert len(text.splitlines()) == 5
    assert not [each for each in (ADA, "turn-9") if each in text]
    assert text.count("Ada's cake") == 1


def test_a_line_is_kept_without_its_name_while_nobody_can_tell_who_is_deleted(ledger, caplog):
    reset_refusals()
    (ledger.path.parent / GONE).mkdir()
    for _ in range(2):
        ledger.record(entry(NAMESAKE, "turn-9"))
        assert "deleted Heinzels" in ledger.path.read_text().splitlines()[-1]
    assert [each.getMessage() for each in caplog.records].count("state.read.refused") == 1


def test_the_doctor_names_the_list_of_the_deleted_when_it_is_closed(ledger):
    forget(ledger)
    folder = ledger.path.parent
    assert saved_state_checks(folder) == []
    (folder / GONE).chmod(0)
    [check] = saved_state_checks(folder)
    assert check.status is Status.DEGRADED
    assert GONE in check.detail


def test_no_line_written_meanwhile_is_lost(ledger):
    def writes(who: int) -> None:
        for number in range(40):
            ledger.record(entry(f"other-{who}", f"turn-{who}-{number}"))

    threads = [threading.Thread(target=writes, args=(who,)) for who in range(3)]
    for thread in threads:
        thread.start()
    while any(thread.is_alive() for thread in threads):
        (ledger.path.parent / GONE).unlink(missing_ok=True)
        ledger.record(entry())
        forget(ledger)
    text = ledger.path.read_text()
    assert [f"turn-{who}-{n}" for who in range(3) for n in range(40) if f'"turn-{who}-{n}"' not in text] == []
    assert ADA not in text


def test_a_disk_that_refuses_leaves_the_record_as_it_was(ledger, monkeypatch):
    before = ledger.path.read_bytes()
    real = Path.replace

    def refuse(self: Path, target: Path) -> Path:
        if Path(target) == ledger.path:
            raise OSError
        return real(self, target)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "replace", refuse)
        with pytest.raises(OSError, match=r"^$"):
            forget(ledger)
    assert ledger.path.read_bytes() == before
    assert not list(ledger.path.parent.glob(".usage-*"))

    left = ledger.path.parent / ".usage-ab12.jsonl"  # hz ended while it wrote the record anew
    left.write_bytes(before)
    forget(ledger)
    assert not left.exists()
    assert ADA not in ledger.path.read_text()


def test_a_record_that_cannot_be_read_now_is_tried_again(ledger):
    ledger.path.rename(kept := ledger.path.with_name("kept"))
    ledger.path.mkdir()
    with pytest.raises(HeinzelError, match="can't be read right now"):
        forget(ledger)
    ledger.path.rmdir()
    kept.rename(ledger.path)
    forget(ledger)
    assert ADA not in ledger.path.read_text()


def test_the_lock_is_the_one_of_the_writers(ledger, monkeypatch):
    monkeypatch.setattr("heinzel.services.core._durable_state.LOCK_SECONDS", 0.05)
    with _usage_gone.usage_lock(ledger.path.parent), pytest.raises(HeinzelError, match="in use by another hz process"):
        forget(ledger)


def test_one_that_never_used_anything_is_forgotten_all_the_same(tmp_path):
    forget_usage(tmp_path, ADA)
    assert [each.name for each in sorted((tmp_path / "ai").iterdir())] == ["usage.gone", "usage.lock"]
