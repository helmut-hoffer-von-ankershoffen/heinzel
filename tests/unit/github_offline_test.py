"""No test, and no `hz` a browser test starts, spends the anonymous GitHub requests of the address it runs behind."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.heads import _desktop_release
from heinzel.modules.system import _github
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _direct(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):  # a proxy looks the name up itself
        monkeypatch.delenv(name, raising=False)


def test_a_test_that_asks_github_for_real_is_refused_and_named():
    with pytest.raises(OSError, match=r"is_refused_and_named asked api\.github\.com"):
        _github.get_json(f"{_github.GITHUB_API}/rate_limit", None, 1.0)


def test_the_mac_apps_own_reader_is_refused_too(monkeypatch):
    monkeypatch.setattr(_desktop_release.time, "sleep", lambda _seconds: None)
    with pytest.raises(Exception, match="GitHub") as refused:
        _desktop_release._api("branches/main")
    assert "the suite stays offline" in str(refused.value.__cause__ or refused.value.__context__)


def test_a_process_with_the_fixture_on_its_path_is_refused():
    asked = "import urllib.request as u; u.urlopen('https://api.github.com/rate_limit', timeout=1)"
    env = os.environ | {"PYTHONPATH": str(REPO / "tests/fixtures/github_offline")}
    done = subprocess.run(
        [sys.executable, "-c", asked], env=env, capture_output=True, text=True, check=False, timeout=scaled(20)
    )
    assert done.returncode == 1
    assert "the suite stays offline: an hz started by a test asked api.github.com" in done.stderr
