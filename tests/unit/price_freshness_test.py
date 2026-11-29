"""The price table's review window gates a release cut, never an installed version (el89)."""

import importlib.util
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel.modules.heinzel import _priced_model
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "price_freshness.py"
spec = importlib.util.spec_from_file_location("price_freshness", SCRIPT)
assert spec
assert spec.loader
price_freshness = importlib.util.module_from_spec(spec)
spec.loader.exec_module(price_freshness)


def test_reads_the_shipped_window_without_importing_product_code():
    assert price_freshness.window(price_freshness.SOURCE) == (_priced_model.CHECKED, _priced_model.FRESH_UNTIL)


def test_a_fresh_table_passes_and_a_stale_one_blocks_the_release_with_the_refresh_steps():
    checked, until = price_freshness.window(price_freshness.SOURCE)
    assert price_freshness.problem(checked, until, until - timedelta(seconds=1)) is None
    stale = price_freshness.problem(checked, until, until)
    assert stale is not None
    assert f"{checked:%Y-%m-%d}" in stale
    assert "_priced_model.py" in stale
    assert price_freshness.problem(checked, until, checked - timedelta(seconds=1)) is not None


def test_cli_exit_code_follows_the_window(tmp_path):
    source = tmp_path / "_priced_model.py"
    source.write_text(
        "from datetime import UTC, datetime\n"
        "CHECKED = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)\n"
        "FRESH_UNTIL = datetime(2026, 1, 4, 0, 0, tzinfo=UTC)\n",
        encoding="utf-8",
    )
    run = [sys.executable, "-I", str(SCRIPT), "--source", str(source), "--now"]
    assert subprocess.run([*run, "2026-01-02T00:00:00+00:00"], check=False, timeout=scaled(10)).returncode == 0
    stale = subprocess.run(
        [*run, "2026-01-04T00:00:00+00:00"], check=False, capture_output=True, text=True, timeout=scaled(10)
    )
    assert stale.returncode == 1
    assert "prices as of 2026-01-01" in stale.stderr


def test_a_malformed_table_is_refused(tmp_path):
    source = tmp_path / "_priced_model.py"
    source.write_text("CHECKED = 1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="CHECKED and FRESH_UNTIL"):
        price_freshness.window(source)


def test_release_script_runs_the_gate_for_core_only():
    release = (ROOT / "scripts" / "release.sh").read_text(encoding="utf-8")
    gate = release.index("scripts/price_freshness.py")
    assert release.rfind('if [[ "${project%% *}" == "heinzel" ]]; then', 0, gate) != -1
    assert gate < release.index('git switch --quiet --create "release/$tag"')
