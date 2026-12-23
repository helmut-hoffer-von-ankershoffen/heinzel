"""A wake that ran must not run again because the acknowledgement was refused for a moment."""

import errno
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.kernel import JobInactive
from heinzel.modules.heinzel import _input_wake as wake_module
from heinzel.modules.heinzel._input_cursor import InputCursors, Row

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def test_a_run_wake_whose_acknowledgement_is_refused_does_not_run_again(tmp_path, monkeypatch):
    cursors = InputCursors(tmp_path)
    runs: list[int] = []
    told: list[object] = []
    armed: list[Path | None] = [None]
    failures = {"left": 0}
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def patched(name):
        def read(self, *args, **kwargs):
            if armed[0] == self and failures["left"] > 0:
                failures["left"] -= 1
                raise OSError(errno.EMFILE, "Too many open files", str(self))
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))
    monkeypatch.setattr(wake_module, "tell", lambda *a, **k: told.append(k.get("woken")))
    monkeypatch.setattr(wake_module, "watched", lambda c: {"issues": SimpleNamespace(recheck=None)})
    monkeypatch.setattr(wake_module.time, "sleep", lambda s: None)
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
            armed[0] = cursors._path  # the handles are gone just when the run ends
            failures["left"] = 3
            return SimpleNamespace(model_dump=lambda **k: {})

    contract = SimpleNamespace(
        qualified="me:triage", frontmatter=SimpleNamespace(hz=SimpleNamespace(title="Triage", requirements=dict))
    )
    clock = [T0]
    job = wake_module.input_job(Service(), contract, cursors, lambda: clock[0], timedelta(minutes=5))

    def tick():
        clock[0] += timedelta(minutes=5)
        return job.func()

    tick()  # the first look only sets the baseline
    answer.append(Row("A-2", T0 + timedelta(hours=1), "open"))
    tick()  # A-2 moved: the Heinzel runs once, and the acknowledgement fails every try
    assert len(runs) == 1
    failures["left"] = 0
    assert isinstance(tick(), JobInactive)
    assert len(runs) == 1
    assert len(told) == 1
    assert cursors.pending("me:triage", "issues") == []  # and the acknowledgement was written at the next look
