"""A wake that ran must not run again because the acknowledgement was refused for a moment."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel.kernel import JobInactive
from heinzel.modules.heinzel import _input_wake as wake_module
from heinzel.modules.heinzel._input_cursor import InputCursors, Row

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 1, tzinfo=UTC)


@pytest.mark.parametrize("ends", [False, True])
def test_a_run_wake_whose_acknowledgement_is_refused_does_not_run_again(tmp_path, monkeypatch, failing, ends):
    """Neither in this process nor, as in the daemon, in the next one: there each run is a process of its own."""
    cursors = InputCursors(tmp_path)
    runs: list[int] = []
    told: list[object] = []
    monkeypatch.setattr(wake_module, "tell", lambda *a, **k: told.append(k.get("woken")))
    monkeypatch.setattr(wake_module, "watched", lambda c: {"issues": SimpleNamespace(recheck=None)})
    answer = [Row("A-1", T0, "open")]
    monkeypatch.setattr(wake_module, "rows", lambda a: list(answer))

    class Service:
        kernel = None

        def job_name(self, contract):
            return "me-triage"

        def fetch(self, *args):
            return answer

        def render(self, contract, scheduled):
            runs.append(1)
            # The handles are gone just when the run ends: until the process ends too, or for as long as it tries.
            failing(cursors.path, "EMFILE", -1 if ends else 3)
            return SimpleNamespace(model_dump=lambda **k: {})

    contract = SimpleNamespace(
        qualified="me:triage", frontmatter=SimpleNamespace(hz=SimpleNamespace(title="Triage", requirements=dict))
    )
    clock = [T0]

    def started(cursors):
        return wake_module.input_job(Service(), contract, cursors, lambda: clock[0], timedelta(minutes=5))

    job = [started(cursors)]

    def tick():
        clock[0] += timedelta(minutes=5)
        return job[0].func()

    tick()  # the first look only sets the baseline
    answer.append(Row("A-2", T0 + timedelta(hours=1), "open"))
    tick()  # A-2 moved: the Heinzel runs once, and the acknowledgement fails every try
    assert len(runs) == 1
    failing.off()
    if ends:
        cursors = InputCursors(tmp_path)
        job[0] = started(cursors)
    assert isinstance(tick(), JobInactive)
    assert len(runs) == 1
    assert len(told) == 1
    assert cursors.pending("me:triage", "issues") == []  # and the acknowledgement was written at the next look


def test_nothing_runs_while_it_could_not_be_noted_afterwards(tmp_path, monkeypatch):
    """A wake is only run once what was run can be noted without reading anything."""
    cursors = InputCursors(tmp_path)
    runs: list[int] = []
    contract = SimpleNamespace(
        qualified="me:triage", frontmatter=SimpleNamespace(hz=SimpleNamespace(title="Triage", requirements=dict))
    )
    service = SimpleNamespace(kernel=None, job_name=lambda c: "me-triage", render=lambda *a, **k: runs.append(1))
    monkeypatch.setattr(wake_module, "looked", lambda *a: {"A-2": SimpleNamespace(key="A-2")})
    job = wake_module.input_job(service, contract, cursors, lambda: T0, timedelta(minutes=5))
    (tmp_path / "input-cursors.done").mkdir()  # can't be opened
    assert isinstance(job.func(), JobInactive)
    assert runs == []
