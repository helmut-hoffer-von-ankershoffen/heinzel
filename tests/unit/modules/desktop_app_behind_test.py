"""What Doctor says about a desktop app that stayed behind, and who does something about it."""

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import Check, HeinzelError, Status
from heinzel.kernel import Installation
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.kernel._desktop_update_failure import desktop_update_failed
from heinzel.kernel._desktop_update_promise import promise_update_on_quit
from heinzel.modules import ui
from heinzel.modules.system.lifecycle._runtime import desktop_app_checks
from heinzel.services.core._desktop_update_settled import settle_desktop_update
from heinzel.services.install._receipt_pins import RELEASE_WHEEL_PREFIX, CorePin

pytestmark = pytest.mark.unit
IN_APP = "Update the app under Settings, Updates"


def app_at(home: Path, version: str) -> DesktopApp:
    path = home / "Applications" / "Heinzel.app"
    path.mkdir(parents=True, exist_ok=True)
    return DesktopApp(path=str(path), variant="native", bundle_id="team.heinzel.apple", version=version)


def behind(home: Path, version: str = "1.0.0", **how: bool) -> Check:
    [check] = desktop_app_checks("1.0.1", app_at(home, version), home, **how)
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


FILE = CorePin(
    "local", "heinzel @ file:///made-up/heinzel-1.0.1-py3-none-any.whl", "/made-up/heinzel-1.0.1-py3-none-any.whl"
)
INDEX = CorePin("index", "heinzel")


@pytest.fixture
def doctor(tmp_path, monkeypatch):
    """What Doctor says of the app at `version`, with hz 1.0.1 installed from `pin`."""

    def says(version: str, pin: CorePin | None, **settings: object) -> list[str]:
        monkeypatch.setattr(ui, "desktop_app_here", lambda: app_at(tmp_path, version))
        chosen = {"update_check": True, "auto_update": True, "update_channel": "stable", "state_dir": tmp_path}
        kernel = SimpleNamespace(
            fresh_settings=lambda: SimpleNamespace(**(chosen | settings)),
            resolve=lambda wanted: SimpleNamespace(core_pin=lambda: pin) if wanted is Installation else no_service(),
        )
        return [check.detail for check in ui.runtime(kernel) if check.name == "runtime: desktop app"]

    def no_service() -> None:
        msg = "no service"
        raise HeinzelError(msg)

    monkeypatch.setattr(ui, "__version__", "1.0.1")
    monkeypatch.setattr(ui.Path, "home", lambda: tmp_path)
    return says


@pytest.mark.parametrize(
    ("pin", "why"),
    [
        (FILE, "installed from a file or folder"),
        (CorePin("index", "heinzel==1.0.1", "==1.0.1"), "pinned"),
        (
            CorePin("commit", "heinzel @ git+https://example.com/h@abcdef0", "abcdef0", git="https://example.com/h"),
            "pinned",
        ),
    ],
)
@pytest.mark.parametrize("auto_update", [True, False])
def test_an_app_beside_a_pinned_hz_is_said_to_stay_behind(doctor, pin, why, auto_update):
    [detail] = doctor("1.0.0", pin, auto_update=auto_update)
    assert detail == f"the desktop app is still 1.0.0, not 1.0.1: this hz is {why}, so nothing updates its app"


def test_what_brings_the_app_of_a_pinned_hz_along_is_named(tmp_path):
    [check] = desktop_app_checks("1.0.1", app_at(tmp_path, "1.0.0"), tmp_path, automatic=False, pin=FILE)
    assert (check.status, check.by_itself, check.remedy) == (Status.DEGRADED, None, IN_APP)
    assert "`hz app install --restart`" in (check.fix or "")
    assert "`hz system update`" in (check.fix or "")


@pytest.mark.parametrize("version", ["1.0.1", "1.0.2", "not a version"])
def test_only_an_older_app_is_behind_a_pinned_hz(doctor, version):
    assert doctor(version, FILE) == []


def test_an_app_that_follows_by_itself_or_when_it_is_quit_is_not_left_behind(doctor, tmp_path):
    release = CorePin("release", "heinzel @ git+https://example.com/h@v1.0.1", "v1.0.1", git="https://example.com/h")
    assert [doctor("1.0.0", pin) for pin in (INDEX, release, None)] == [[], [], []]
    assert doctor("1.0.0", FILE, update_channel="main") == []
    promise_update_on_quit(tmp_path, "1.0.1")
    assert doctor("1.0.0", FILE) == []


def test_no_next_try_is_promised_for_the_app_of_a_pinned_hz(doctor, tmp_path):
    desktop_update_failed(tmp_path, "1.0.1", "GitHub did not answer.", time.time(), touched=False)
    assert ["tries again" in detail for detail in doctor("1.0.0", INDEX) + doctor("1.0.0", FILE)] == [True, False]


def test_a_release_wheel_is_a_pin_only_when_a_person_chose_it(doctor):
    url = f"{RELEASE_WHEEL_PREFIX}1.0.1/heinzel-1.0.1-py3-none-any.whl"
    wheel = CorePin("url", f"heinzel @ {url}", url)
    assert len(doctor("1.0.0", wheel)) == 1
    assert doctor("1.0.0", wheel, update_channel="beta") == []  # Beta installs it itself
