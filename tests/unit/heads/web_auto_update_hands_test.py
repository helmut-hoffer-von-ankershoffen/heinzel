"""An automatic update waits for a Heinzel at work in a folder (ADR 0224)."""

import json
import time

import pytest

from heinzel.services.core._private_control import private_write
from heinzel.services.core._runs_at_work import AT_WORK, FOLDER
from tests.unit.heads.web_auto_update_test import advance, updater

pytestmark = pytest.mark.unit


def test_a_heinzel_at_work_in_a_folder_holds_the_countdown_until_it_is_done(make_kernel, tmp_path):
    made, clock, calls, _ = updater(make_kernel, tmp_path)
    run = tmp_path / "state" / FOLDER / "run-1.json"
    private_write(run, json.dumps({"until": time.time() + 3600}))
    advance(made, clock, 5 * 60)
    for _ in range(10):
        advance(made, clock, 60)
    assert calls == {"restart": 0, "update": 0}
    assert made.waiting_for() == [AT_WORK]
    run.unlink()
    advance(made, clock, 1)
    advance(made, clock, 30)
    assert calls == {"restart": 1, "update": 1}
