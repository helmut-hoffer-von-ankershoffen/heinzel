"""No test, and no `hz` a browser test starts, spends the anonymous GitHub requests of the address it runs behind."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.heads import _desktop_release
from heinzel.modules.system import _channel_file, _github
from heinzel.testing import process_hang, scaled
from tests._installed_plugins import Site
from tests.unit.conftest import no_real_gh

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _direct(monkeypatch):
    for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):  # a proxy looks the name up itself
        monkeypatch.delenv(name, raising=False)


def test_a_test_that_asks_github_for_real_is_refused_and_named():
    with pytest.raises(OSError, match=r"is_refused_and_named asked api\.github\.com"):
        _github.get_json(f"{_github.GITHUB_API}/rate_limit", None, 1.0)


def test_a_test_never_hears_from_hzs_own_update_address():
    """What it answers that day decided what a test of the signed release list saw."""
    with pytest.raises(OSError, match="asked updates"):
        _channel_file._own_address(5.0)


def test_the_mac_apps_own_reader_is_refused_too(monkeypatch):
    monkeypatch.setattr(_desktop_release.time, "sleep", lambda _seconds: None)
    with pytest.raises(Exception, match="GitHub") as refused:
        _desktop_release._api("branches/main")
    assert "the suite stays offline" in str(refused.value.__cause__ or refused.value.__context__)


@pytest.mark.parametrize("host", ["api.github.com", "updates.heinzel.team", "photon.komoot.io"])
def test_a_process_with_the_fixture_on_its_path_is_refused(host):
    asked = f"import urllib.request as u; u.urlopen('https://{host}/x', timeout=1)"
    env = os.environ | {"PYTHONPATH": str(REPO / "tests/fixtures/github_offline")}
    done = subprocess.run(
        [sys.executable, "-c", asked], env=env, capture_output=True, text=True, check=False, timeout=scaled(20)
    )
    assert done.returncode == 1
    assert f"the suite stays offline: an hz started by a test asked {host}" in done.stderr


def test_an_hz_started_with_plugins_of_its_own_is_refused_too(tmp_path):
    # `hz system channel` asked GitHub up to five times this way, in every run of command_start_test.
    done = Site(tmp_path).python("-c", "import socket; socket.getaddrinfo('api.github.com', 443)")
    assert "an hz started by a test asked api.github.com" in done.stderr


@pytest.mark.parametrize("_again", [1, 2])
def test_the_refusing_gh_is_on_the_path_once_also_after_a_test_that_set_its_own(monkeypatch, tmp_path, _again):
    folders = [folder for folder in os.environ["PATH"].split(os.pathsep) if "hz-no-real-gh-" in folder]
    assert folders == os.environ["PATH"].split(os.pathsep)[:1]
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)


def test_a_unit_test_that_starts_the_machines_gh_fails_and_names_the_call(tmp_path):
    def ask(path):
        command = ["sh", "-c", "gh api user"]  # as a script of the repository would, without a HOME
        return subprocess.run(command, env={"PATH": path}, cwd=tmp_path, check=False, timeout=process_hang()).returncode

    refused = pytest.raises(pytest.fail.Exception, match=r"put a stub first on its PATH:\ngh api user\n")
    with refused, no_real_gh(tmp_path):
        assert ask(os.environ["PATH"]) == 1
    assert sorted(path.name for path in tmp_path.iterdir()) == ["gh"]  # no `.local/state/gh/device-id`
    own = tmp_path / "own"
    own.mkdir()
    (own / "gh").write_text("#!/bin/sh\nexit 0\n")
    (own / "gh").chmod(0o755)
    with no_real_gh(tmp_path):
        assert ask(f"{own}{os.pathsep}{os.environ['PATH']}") == 0
