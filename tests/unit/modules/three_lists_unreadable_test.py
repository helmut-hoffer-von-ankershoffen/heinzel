"""The record of `hz setup`, the daemon's schedule and the marks of model tests: one failed read loses none."""

import errno
import json
from pathlib import Path

import pytest

from heinzel.heads.cli._journey import SetupState
from heinzel.kernel import AiModelsSource, ModelOffer
from heinzel.kernel.ai._ai_models import list_offers, mark_answered
from heinzel.modules.system.daemon._scheduler import Scheduler
from heinzel.modules.system.daemon._task_state import Task
from heinzel.services.core._durable_state import StateUnreadableError, reset_refusals
from heinzel.services.session._self_chat_ledger import SelfChatLedger

pytestmark = pytest.mark.unit


@pytest.fixture
def failing(monkeypatch):
    """Make reads of one path fail with no free file handles, while `armed` holds it."""
    armed: list[Path] = []
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def patched(name):
        def read(self, *args, **kwargs):
            if self in armed:
                raise OSError(errno.EMFILE, "Too many open files", str(self))
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))
    monkeypatch.setattr("os.open", _guarded_open(armed))
    reset_refusals()
    return armed


def _guarded_open(armed):
    import os

    real = os.open

    def opened(path, *args, **kwargs):
        if Path(path) in armed:
            raise OSError(errno.EMFILE, "Too many open files", str(path))
        return real(path, *args, **kwargs)

    return opened


def test_a_failed_read_keeps_the_finished_steps_of_setup(tmp_path, failing):
    state = SetupState.load(tmp_path)
    for step in ("alpha", "beta", "gamma"):
        state.record(step, "done", {f"{step}.name": "x"})
    failing.append(tmp_path / "setup.json")
    with pytest.raises(StateUnreadableError, match="can't be read now"):  # base: one more step wiped all three
        SetupState.load(tmp_path)
    failing.clear()
    assert sorted(SetupState.load(tmp_path).steps) == ["alpha", "beta", "gamma"]


def test_a_setup_record_that_does_not_fit_is_kept_beside_and_setup_starts_over(tmp_path):
    (tmp_path / "setup.json").write_text('{"steps": {"alpha": 3}}', encoding="utf-8")
    assert SetupState.load(tmp_path).steps == {}
    assert any(tmp_path.glob("setup.json.damaged-*"))


def test_the_marks_of_model_tests_survive_one_failed_read(tmp_path, failing):
    folder = tmp_path / "ai"
    folder.mkdir()
    marks = folder / "acme.unanswered.json"
    found = AiModelsSource(
        "acme",
        "acme",
        "heinzel-acme",
        "1.0.0",
        _Models(),
        folder / "acme.json",
        marks,  # type: ignore[arg-type]
    )
    for model in ("a", "b", "c"):
        mark_answered(found, model, answered=False)
    assert sorted(json.loads(marks.read_text())) == ["a", "b", "c"]
    failing.append(marks)
    mark_answered(found, "d", answered=False)  # never raises; the marks stay as they are
    failing.clear()
    assert sorted(json.loads(marks.read_text())) == ["a", "b", "c"]
    assert {offer.id for offer in list_offers(found, raw=False)[0]} >= {"a"}


class _Models:
    def models(self):
        return [ModelOffer(id=name) for name in "abcd"]


def test_a_schedule_that_can_not_be_read_at_the_start_is_never_written_over(tmp_path, failing):
    path = tmp_path / "scheduler.json"
    task = Task(id="example:minutely", trigger="cron", schedule="* * * * *")
    path.write_text(json.dumps({"version": 1, "tasks": {task.id: {"failures": 4, "timeouts": 0}}}), encoding="utf-8")
    before = path.stat().st_mtime_ns
    failing.append(path)
    scheduler = Scheduler(
        tasks=(task,), spawner=None, clock=None, monotonic=None, zone=None, version="1.0", state_path=path
    )  # type: ignore[arg-type]  # the daemon starts: no crash
    scheduler.save()  # a tick saves: still nothing is written over the file
    assert path.stat().st_mtime_ns == before
    failing.clear()
    scheduler.save()
    assert json.loads(path.read_text())["tasks"][task.id]["failures"] == 4


def test_a_quarantine_of_another_version_is_lifted_after_a_late_read_too(tmp_path, failing):
    path = tmp_path / "scheduler.json"
    task = Task(id="example:minutely", trigger="cron", schedule="* * * * *")
    stored = {"version": 1, "tasks": {task.id: {"quarantined": "0.9.0", "failures": 4, "timeouts": 3}}}
    path.write_text(json.dumps(stored), encoding="utf-8")
    failing.append(path)
    scheduler = Scheduler(
        tasks=(task,), spawner=None, clock=None, monotonic=None, zone=None, version="1.0", state_path=path
    )  # type: ignore[arg-type]
    failing.clear()
    scheduler._adopt_stored()
    assert scheduler.states[task.id].quarantined is None  # base: it stayed, and the task never started again


def test_a_schedule_of_a_newer_format_is_left_alone(tmp_path, caplog):
    path = tmp_path / "scheduler.json"
    task = Task(id="example:minutely", trigger="cron", schedule="* * * * *")
    written = json.dumps({"version": 2, "tasks": {task.id: {"failures": "many"}}, "lanes": [1]})
    path.write_text(written, encoding="utf-8")
    reset_refusals()
    scheduler = Scheduler(
        tasks=(task,), spawner=None, clock=None, monotonic=None, zone=None, version="1.0", state_path=path
    )  # type: ignore[arg-type]
    assert scheduler.states[task.id].failures == 0  # not used
    scheduler.save()
    scheduler.save()
    assert path.read_text(encoding="utf-8") == written
    assert [entry.name for entry in tmp_path.iterdir()] == ["scheduler.json"]
    assert len([record for record in caplog.records if "newer hz" in getattr(record, "reason", "")]) == 1


def test_a_saved_list_keeps_the_parts_and_entries_of_a_newer_hz(tmp_path):
    ledger = SelfChatLedger(tmp_path, "push", ("devices", "sent"))
    with ledger.locked() as state:
        state["devices"]["phone"] = "a"
    data = json.loads(ledger.path.read_text(encoding="utf-8"))
    data["watches"] = {"w": {"face": [1, None]}}
    data["devices"]["glasses"] = {"token": "b"}
    ledger.path.write_text(json.dumps(data), encoding="utf-8")
    with ledger.locked() as state:
        assert state == {"devices": {"phone": "a"}, "sent": {}}  # not used
        state["sent"]["n1"] = "1"
    assert json.loads(ledger.path.read_text(encoding="utf-8")) == {**data, "sent": {"n1": "1"}}
    with ledger.locked() as state:
        state["devices"]["glasses"] = "c"  # said here: it counts
    assert json.loads(ledger.path.read_text(encoding="utf-8"))["devices"] == {"phone": "a", "glasses": "c"}
