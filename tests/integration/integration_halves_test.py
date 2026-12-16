"""CI runs the integration level as two pytest sessions; together they must run every test exactly once."""

import itertools
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests import conftest

pytestmark = pytest.mark.integration

_ROOT = Path(__file__).resolve().parents[2]


def _collect_all() -> dict[int, list[str]]:
    """Collect halves 1, 2 and the whole level (0) side by side: three imports of the level, one wait."""
    base = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", "-n", "0"]
    base += ["-m", "(integration) and not perf"]
    runs = {
        half: subprocess.Popen(
            [*base, f"--integration-half={half}"], cwd=_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for half in (0, 1, 2)
    }
    collected = {}
    for half, process in runs.items():
        out, err = process.communicate(timeout=scaled(50))
        assert process.returncode == 0, out[-2000:] + err[-2000:]
        collected[half] = [line for line in out.splitlines() if "::" in line]
    return collected


def _loads(placed: dict[str, int]) -> dict[int, float]:
    loads: dict[int, float] = {}
    for name, shard in placed.items():
        cost = conftest._HEAVY_INTEGRATION_FILES.get(name, conftest._INTEGRATION_FILE_SECONDS)
        loads[shard] = loads.get(shard, 0.0) + cost
    return loads


@pytest.mark.parametrize("shards", [2, 4])
def test_every_integration_file_runs_in_one_session_and_the_sessions_cost_the_same(shards):
    files = conftest.integration_files()
    placed = {name: conftest.integration_half(name, shards) for name in files}
    assert set(placed.values()) == set(range(1, shards + 1))
    loads = _loads(placed)
    assert max(loads.values()) - min(loads.values()) <= 2 * conftest._INTEGRATION_FILE_SECONDS, loads
    assert "integration/draft_workflow_test.py" in placed
    assert "unit/modules/user_chat_test.py" in placed  # the legacy-placed integration files are cut too


def test_the_heaviest_files_sit_in_different_halves():
    heavy = sorted(conftest._HEAVY_INTEGRATION_FILES, key=conftest._HEAVY_INTEGRATION_FILES.get, reverse=True)
    assert set(heavy) <= set(conftest.integration_files())  # a renamed heavy file must be renamed here too
    assert [conftest.integration_half(name) for name in heavy[:2]] == [1, 2]


@pytest.mark.parametrize("shards", [2, 4])
def test_neighbouring_files_of_one_feature_still_spread_over_the_sessions(shards):
    light = [name for name in conftest.integration_files() if name not in conftest._HEAVY_INTEGRATION_FILES]
    sequence = [conftest.integration_half(name, shards) for name in light]
    longest = max(len(list(run)) for _, run in itertools.groupby(sequence))
    assert longest <= 2


@pytest.mark.parametrize("shards", [2, 4])
def test_a_new_file_moves_no_heavy_file_and_keeps_the_sessions_level(shards):
    """Bead z48yp: one added file used to flip every later file, the heaviest included, into the other session."""
    files = conftest.integration_files()
    before = conftest.partition_integration_files(files, shards)
    for added in ("integration/a_new_test.py", "integration/m_new_test.py", "integration/zz_new_test.py"):
        after = conftest.partition_integration_files(sorted([*files, added]), shards)
        assert {name: after[name] for name in conftest._HEAVY_INTEGRATION_FILES} == {
            name: before[name] for name in conftest._HEAVY_INTEGRATION_FILES
        }
        loads = _loads(after)
        assert max(loads.values()) - min(loads.values()) <= 2 * conftest._INTEGRATION_FILE_SECONDS, loads


@pytest.mark.timeout(60)
def test_real_collection_of_both_halves_is_disjoint_and_equals_the_whole_level():
    collected = _collect_all()
    first, second, whole = collected[1], collected[2], collected[0]
    assert first
    assert second
    assert not set(first) & set(second)
    assert sorted(first + second) == sorted(whole)
    assert len(whole) == len(set(whole))
