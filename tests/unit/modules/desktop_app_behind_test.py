"""What Doctor says about a desktop app that stayed behind, and who does something about it."""

import time
from pathlib import Path

import pytest

from heinzel import Check, Status
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failed
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from heinzel.services.core._desktop_update_settled import settle_desktop_update

pytestmark = pytest.mark.unit
IN_APP = "Update the app under Settings, Updates"


def behind(home: Path, version: str = "1.0.0", **how: bool) -> Check:
    path = home / "Applications" / "Heinzel.app"
    path.mkdir(parents=True, exist_ok=True)
    app = DesktopApp(path=str(path), variant="native", bundle_id="team.heinzel.apple", version=version)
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


@pytest.mark.parametrize("automatic", [True, False])
def test_an_app_that_did_not_start_is_the_persons_and_the_next_version_is_promised_only_if_it_comes(
    tmp_path, automatic
):
    settle_desktop_update(tmp_path, "1.0.1", "It did not start.", left="It is in the Trash.\nOpen it again.")
    check = behind(tmp_path, automatic=automatic)
    assert (check.by_itself, check.remedy) == (None, "Try it again under Settings, Updates")
    assert ("by itself" in check.detail) is automatic
    new = behind(tmp_path, "1.0.1", automatic=automatic)  # it is the one here: no button brings another
    assert (new.detail, new.by_itself) == ("It is in the Trash. Open it again.", None)
    assert new.remedy == "Open it again from the Applications folder"


def test_an_app_that_waits_for_a_newer_macos_is_no_problem(tmp_path, monkeypatch):
    monkeypatch.setattr("platform.mac_ver", lambda: ("14.6", ("", "", ""), "arm64"))
    settle_desktop_update(tmp_path, "1.0.1", "It needs macOS 15.0 or newer.", macos="15.0")
    check = behind(tmp_path)
    assert (check.status, check.cause, check.remedy) == (Status.UP, None, None)
    assert check.detail.endswith("(it is updated once macOS is)")
    assert behind(tmp_path, automatic=False).detail.endswith("macOS 15.0 or newer.")
