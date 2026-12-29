"""An update of hz waits for a Heinzel at work in a folder, and never for ever (ADR 0224)."""

import json

import pytest

from heinzel.services.core._private_control import private_write
from heinzel.services.core._runs_at_work import FOLDER, MOST, RunsAtWork, at_work_until

pytestmark = pytest.mark.unit

NOW = 1_800_000_000.0
HOUR = 3600.0


@pytest.fixture
def goes_on(tmp_path):
    """Write down a run that goes on until then."""

    def write(name, until):
        private_write(tmp_path / FOLDER / f"{name}.json", json.dumps({"run": name, "until": until}))

    return write


def test_nothing_at_work_holds_nothing_up(tmp_path):
    assert RunsAtWork(tmp_path).hold(NOW) is False


def test_a_run_holds_an_update_up_until_its_time_is_over(tmp_path, goes_on):
    goes_on("one", NOW + HOUR)
    goes_on("two", NOW + 2 * HOUR)
    runs = RunsAtWork(tmp_path)
    assert at_work_until(tmp_path, NOW) == NOW + 2 * HOUR
    assert [runs.hold(NOW + hours * HOUR) for hours in (0, 1.9, 2.1)] == [True, True, False]


def test_an_ordinary_run_and_a_file_nobody_can_read_hold_nothing_up(tmp_path, goes_on):
    goes_on("ordinary", None)
    goes_on("words", "tomorrow")
    private_write(tmp_path / FOLDER / "list.json", "[1]")
    private_write(tmp_path / FOLDER / "torn.json", '{"until"')
    assert RunsAtWork(tmp_path).hold(NOW) is False


def test_a_time_no_run_can_have_holds_nothing_up(tmp_path, goes_on):
    goes_on("moved-clock", NOW + MOST + 1)
    assert RunsAtWork(tmp_path).hold(NOW) is False


def test_runs_that_follow_one_another_hold_it_up_for_three_hours_in_all(tmp_path, goes_on):
    runs = RunsAtWork(tmp_path)
    held = []
    for hour in range(12):
        goes_on("next", NOW + (hour + 1.5) * HOUR)
        held.append(runs.hold(NOW + hour * HOUR))
    assert held == [True] * 3 + [False] * 9
    (tmp_path / FOLDER / "next.json").unlink()
    assert runs.hold(NOW + 12 * HOUR) is False
    goes_on("later", NOW + 14 * HOUR)
    assert runs.hold(NOW + 13 * HOUR) is True
