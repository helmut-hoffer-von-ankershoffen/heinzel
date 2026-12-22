"""The published hz users have now updates itself to this tree, and finds everything it still loads afterwards.

That hz loads the rest of its command from the new files. The recorded lists of what it has in memory
(`tests/fixtures/published_resident`) answer the same without a network, in `tests/unit/cross_version_imports_test.py`;
this proves that they are true.
"""

import subprocess

import pytest

from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import needs_uv, unavailable
from tests.integration.replaced_files_real_uv_test import ROOT, environment, python, tree_wheel, update

__all__ = ["environment", "needs_uv", "python"]

pytestmark = [pytest.mark.e2e, pytest.mark.real_system]

PUBLISHED = "0.9.99rc33"


@pytest.fixture
def published(tmp_path, environment):
    """The files of the published release, as uv unpacks them from PyPI."""
    target = tmp_path / "published"
    fetched = subprocess.run(
        ["uv", "pip", "install", "-q", "--no-deps", "--target", str(target), f"heinzel=={PUBLISHED}"],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    if fetched.returncode != 0:
        unavailable(f"uv couldn't fetch hz {PUBLISHED} from PyPI: {fetched.stderr}")
    return target


def test_the_published_hz_finds_what_it_still_loads_in_this_tree(tmp_path, environment, python, published):
    running = tree_wheel(tmp_path, PUBLISHED, published)
    result = update(tmp_path, environment, python, running, tree_wheel(tmp_path, "1.0.0", ROOT / "src"))
    assert result["failed"] == []
    assert "heinzel.modules.system._render" in result["after"]  # recorded at all: it prints its result last
