"""The price table's review window gates a release cut, never an installed version (el89)."""

import importlib.util
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel.modules.heinzel import _priced_model
from heinzel.testing import process_hang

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
    assert subprocess.run([*run, "2026-01-02T00:00:00+00:00"], check=False, timeout=process_hang()).returncode == 0
    stale = subprocess.run(
        [*run, "2026-01-04T00:00:00+00:00"], check=False, capture_output=True, text=True, timeout=process_hang()
    )
    assert stale.returncode == 1
    assert "prices as of 2026-01-01" in stale.stderr


def _pages(input_rate="0.4", retires="Jan 14, 2027"):
    model = (
        "- Default snapshot: `gpt-4.1-mini-2025-04-14`\n- 1,047,576 context window\n- 32,768 max output tokens\n"
        f"| Input | ${input_rate} | 1M tokens |\n| Output | $1.6 | 1M tokens |\n"
    )
    deprecations = f"| **{retires}** | GPT-4.1 mini (`gpt-4.1-mini-2025-04-14`) | Deprecated | x | y |\n"
    return {price_freshness.MODEL_PAGE: model, price_freshness.DEPRECATIONS_PAGE: deprecations}


@pytest.mark.parametrize(
    ("pages", "confirmed"),
    [(_pages(), True), (_pages(input_rate="0.5"), False), (_pages(retires="Dec 31, 2026"), False)],
)
def test_the_window_is_renewed_only_when_the_provider_pages_confirm_the_table(tmp_path, pages, confirmed):
    source = tmp_path / "_priced_model.py"
    before = price_freshness.SOURCE.read_text(encoding="utf-8")
    source.write_text(before, encoding="utf-8")
    now = _priced_model.CHECKED + timedelta(days=2)
    found = price_freshness.refresh(source, now, pages.__getitem__)
    assert bool(found) is not confirmed
    if confirmed:
        assert price_freshness.window(source) == (now, now + timedelta(days=30))
    else:
        assert source.read_text(encoding="utf-8") == before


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
    # Stale: renewed from the provider's pages or the cut stops; the renewed table is part of the release.
    block = release[gate : release.index("\nfi\n", gate)]
    assert "scripts/price_freshness.py ||\n" in block
    assert "scripts/price_freshness.py --refresh >&2 ||\n    die " in block
    assert gate < release.index("git add --update")
