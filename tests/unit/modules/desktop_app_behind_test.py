"""What Doctor says about a desktop app that stayed behind, and who does something about it."""

import time
from pathlib import Path

import pytest

from heinzel import Check
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failed
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks

pytestmark = pytest.mark.unit
IN_APP = "Update the app under Settings, Updates"


def behind(home: Path, **how: bool) -> Check:
    path = home / "Applications" / "Heinzel.app"
    path.mkdir(parents=True, exist_ok=True)
    app = DesktopApp(path=str(path), variant="native", bundle_id="team.heinzel.apple", version="1.0.0")
    [check] = desktop_app_checks("1.0.1", app, home, **how)
    return check


def test_an_app_heinzel_updates_again_by_itself_is_the_persons_after_three_tries(tmp_path):
    for left_to_heinzel in (True, True, False, False):
        desktop_update_failed(tmp_path, "1.0.1", "GitHub did not answer.", time.time(), touched=False)
        check = behind(tmp_path)
        assert (check.by_itself or "").startswith("Heinzel tries again by itself after ") is left_to_heinzel
        assert check.remedy == (None if left_to_heinzel else IN_APP)
        assert "hz tries again on its own after" in check.detail


def test_nothing_is_said_to_happen_by_itself_with_automatic_updates_off(tmp_path):
    desktop_update_failed(tmp_path, "1.0.1", "GitHub did not answer.", time.time(), touched=False)
    check = behind(tmp_path, automatic=False)
    assert (check.by_itself, check.remedy) == (None, IN_APP)
    assert check.detail.endswith("GitHub did not answer.")
