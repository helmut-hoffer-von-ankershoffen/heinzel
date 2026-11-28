"""Input wakes on tracker.issues_updated: durable cursor, dedupe, no duplicate after a restart (ADR 0021, 4p8.10)."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.modules.heinzel import _input_cursor as cursors
from heinzel.modules.heinzel._input_cursor import InputCursors, Row

pytestmark = pytest.mark.unit

T0 = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
CONTRACT, INPUT = "me/bead-watch", "beads"


def row(key, minutes, state="open"):
    return Row(key, T0 + timedelta(minutes=minutes), state)


class FakeTracker:
    """Rows oldest first, as `issues_updated` answers."""

    def __init__(self, *rows):
        self.rows = list(rows)

    def issues_updated(self):
        return sorted(self.rows, key=lambda r: r.updated_at)


def test_the_first_look_only_sets_the_cursor(tmp_path):
    store = InputCursors(tmp_path)
    assert store.look(CONTRACT, INPUT, [row("A-1", 0), row("A-2", 1)], T0) == []
    saved = json.loads((tmp_path / cursors.FILENAME).read_text())
    assert saved[CONTRACT][INPUT]["cursor"]["at"] == (T0 + timedelta(minutes=1)).isoformat()
    assert (tmp_path / cursors.FILENAME).stat().st_mode & 0o777 == 0o600


def test_two_looks_with_one_change_give_one_wake(tmp_path):
    tracker = FakeTracker(row("A-1", 0), row("A-2", 1))
    store = InputCursors(tmp_path)
    store.look(CONTRACT, INPUT, tracker.issues_updated(), T0)
    tracker.rows[0] = row("A-1", 5, "in_progress")
    wakes = store.look(CONTRACT, INPUT, tracker.issues_updated(), T0 + timedelta(minutes=5))
    assert [(w.key, w.state, w.cause) for w in wakes] == [("A-1", "in_progress", "input")]
    assert wakes[0].dedupe == f"{CONTRACT}|A-1|{(T0 + timedelta(minutes=5)).isoformat()}"
    store.acknowledge(wakes[0])
    assert store.look(CONTRACT, INPUT, tracker.issues_updated(), T0 + timedelta(minutes=10)) == []


def test_a_restart_mid_look_repeats_no_wake_and_loses_none(tmp_path):
    tracker = FakeTracker(row("A-1", 0))
    InputCursors(tmp_path).look(CONTRACT, INPUT, tracker.issues_updated(), T0)
    tracker.rows.append(row("A-2", 3, "done"))
    first = InputCursors(tmp_path).look(CONTRACT, INPUT, tracker.issues_updated(), T0 + timedelta(minutes=5))
    # The process stops before handing the wake on: a new process finds it pending, once.
    again = InputCursors(tmp_path).look(CONTRACT, INPUT, tracker.issues_updated(), T0 + timedelta(minutes=10))
    assert [w.key for w in first] == [w.key for w in again] == ["A-2"]
    InputCursors(tmp_path).acknowledge(again[0])
    assert InputCursors(tmp_path).look(CONTRACT, INPUT, tracker.issues_updated(), T0 + timedelta(minutes=15)) == []


def test_a_state_change_at_the_cursors_instant_still_wakes(tmp_path):
    store = InputCursors(tmp_path)
    store.look(CONTRACT, INPUT, [row("A-1", 1, "open")], T0)
    wakes = store.look(CONTRACT, INPUT, [row("A-1", 1, "blocked"), row("A-3", 1)], T0)
    assert sorted((w.key, w.state) for w in wakes) == [("A-1", "blocked"), ("A-3", "open")]


def test_a_narrower_read_never_moves_the_cursor_back(tmp_path):
    store = InputCursors(tmp_path)
    store.look(CONTRACT, INPUT, [row("A-1", 10)], T0)
    assert store.look(CONTRACT, INPUT, [row("A-0", 2)], T0) == []
    saved = json.loads((tmp_path / cursors.FILENAME).read_text())
    assert saved[CONTRACT][INPUT]["cursor"]["at"] == (T0 + timedelta(minutes=10)).isoformat()


def test_contracts_and_inputs_keep_their_own_cursors(tmp_path):
    store = InputCursors(tmp_path)
    store.look(CONTRACT, INPUT, [row("A-1", 0)], T0)
    store.look("me/other", INPUT, [row("A-1", 0)], T0)
    assert [w.contract for w in store.look(CONTRACT, INPUT, [row("A-1", 1)], T0)] == [CONTRACT]
    assert [w.contract for w in store.look("me/other", INPUT, [row("A-1", 1)], T0)] == ["me/other"]


def test_recheck_decides_when_to_look(tmp_path):
    store = InputCursors(tmp_path)
    assert store.due(CONTRACT, INPUT, timedelta(minutes=5), T0)
    store.look(CONTRACT, INPUT, [], T0)
    assert not store.due(CONTRACT, INPUT, timedelta(minutes=5), T0 + timedelta(minutes=4))
    assert store.due(CONTRACT, INPUT, timedelta(minutes=5), T0 + timedelta(minutes=5))
    assert store.due(CONTRACT, INPUT, None, T0)


@pytest.mark.parametrize(("value", "ok"), [("5m", True), ("7d", True), ("4m", False), ("8d", False), (5, False)])
def test_recheck_is_5m_to_7d(value, ok):
    if ok:
        assert cursors.parse_recheck(value) >= cursors.RECHECK_MIN
    else:
        with pytest.raises(ValueError, match=r"recheck|Duration"):
            cursors.parse_recheck(value)


def test_an_unreadable_state_file_starts_afresh_without_waking(tmp_path):
    (tmp_path / cursors.FILENAME).write_text("{not json")
    assert InputCursors(tmp_path).look(CONTRACT, INPUT, [row("A-1", 0)], T0) == []
