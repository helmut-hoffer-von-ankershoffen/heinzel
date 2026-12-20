"""A refused daemon registration change names launchd's own words and the fix, and replaces a still-loaded label."""

import subprocess

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.daemon import _manager_commands
from heinzel.modules.system.daemon._manager_commands import launchd_disabled, require_manager_change
from heinzel.modules.system.daemon._units import LABEL, STOP_SECONDS, THROTTLE_SECONDS

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(_manager_commands, "BOOTOUT_POLL_SECONDS", 0.0)


DOMAIN = "gui/501"
SERVICE = f"{DOMAIN}/{LABEL}"
BOOTSTRAP = ["/bin/launchctl", "bootstrap", DOMAIN, "/fixture/daemon.plist"]


@pytest.mark.parametrize(
    ("arguments", "extra_seconds"),
    [
        (["kickstart", "-k", SERVICE], STOP_SECONDS + THROTTLE_SECONDS),
        (["kickstart", SERVICE], THROTTLE_SECONDS),
        (["kickstart", "-k", f"gui/502/{LABEL}"], 0),
        (["kickstart", "-k", f"{DOMAIN}/other"], 0),
        (["print", SERVICE], 0),
        (["bootout", SERVICE], 0),
    ],
)
def test_owned_resident_handover_allows_the_configured_stop_and_respawn(monkeypatch, arguments, extra_seconds):
    monkeypatch.setattr(_manager_commands.os, "getuid", lambda: 501)
    monkeypatch.setattr(_manager_commands.time, "monotonic", lambda: 100.0)
    deadline = _manager_commands._manager_deadline(["/bin/launchctl", *arguments])
    assert deadline == 100.0 + _manager_commands.MANAGER_TIMEOUT + extra_seconds


class Launchd:
    """Answers per verb; `bootstrap` answers from a queue, so a retry can succeed."""

    def __init__(self, *, bootstraps, loaded=False, disabled="", bootout=0, lingers=2):
        self.bootstraps = list(bootstraps)
        self.loaded, self.disabled, self.bootout = loaded, disabled, bootout
        self.lingers = lingers
        """How many `print`s still list the label after a bootout succeeded: launchd returns before the job is gone."""
        self.calls = []

    def __call__(self, command):
        self.calls.append(command[1])
        verb = command[1]
        if verb == "bootstrap":
            code, stderr = self.bootstraps.pop(0)
            return subprocess.CompletedProcess(command, code, "", stderr)
        if verb == "print":
            if self.loaded and self.lingers is not None and self.calls.count("bootout") and self.bootout == 0:
                self.lingers -= 1
                self.loaded = self.lingers >= 0
            return subprocess.CompletedProcess(command, 0 if self.loaded else 113, "", "")
        if verb == "bootout":
            return subprocess.CompletedProcess(command, self.bootout, "", "Boot-out failed: 5: Input/output error\n")
        if verb == "print-disabled":
            return subprocess.CompletedProcess(command, 0, f"disabled services = {{\n{self.disabled}}}\n", "")
        raise AssertionError(command)


def test_an_accepted_change_asks_nothing_more():
    launchd = Launchd(bootstraps=[(0, "")])
    require_manager_change(launchd, BOOTSTRAP)
    assert launchd.calls == ["bootstrap"]


def test_a_still_loaded_label_is_booted_out_and_bootstrapped_once_more():
    launchd = Launchd(bootstraps=[(5, "Bootstrap failed: 5: Input/output error\n"), (0, "")], loaded=True)
    require_manager_change(launchd, BOOTSTRAP)
    assert launchd.calls == ["bootstrap", "print", "bootout", "print", "print", "print", "bootstrap"]


def test_a_label_still_listed_after_its_bootout_is_not_bootstrapped(monkeypatch):
    monkeypatch.setattr(_manager_commands, "BOOTOUT_SECONDS", 0.0)
    launchd = Launchd(bootstraps=[(5, "Bootstrap failed: 5: Input/output error\n")], loaded=True, lingers=None)
    with pytest.raises(HeinzelError, match=r"still lists the daemon 0 seconds after its bootout \(.*exit 5\)"):
        require_manager_change(launchd, BOOTSTRAP)
    assert launchd.calls.count("bootstrap") == 1


def test_a_still_loaded_label_that_will_not_go_names_both_refusals():
    launchd = Launchd(bootstraps=[(5, "Bootstrap failed: 5: Input/output error\n")], loaded=True, bootout=5)
    with pytest.raises(HeinzelError, match=r"still had the daemon loaded .*Input/output error, exit 5; then .*exit 5"):
        require_manager_change(launchd, BOOTSTRAP)


@pytest.mark.parametrize("value", ["disabled", "true"])
def test_a_disabled_label_names_launchctl_enable(value):
    launchd = Launchd(
        bootstraps=[(5, "Bootstrap failed: 5: Input/output error\n")], disabled=f'\t"{LABEL}" => {value}\n'
    )
    with pytest.raises(HeinzelError) as raised:
        require_manager_change(launchd, BOOTSTRAP)
    assert f"Run `launchctl enable {SERVICE}`" in str(raised.value)
    assert "Input/output error, exit 5" in str(raised.value)


def test_another_refusal_names_the_words_and_the_login_items_switch():
    launchd = Launchd(
        bootstraps=[(1, "Bootstrap failed: 1: Operation not permitted\n")], disabled=f'\t"{LABEL}" => enabled\n'
    )
    with pytest.raises(HeinzelError) as raised:
        require_manager_change(launchd, BOOTSTRAP)
    assert "Operation not permitted, exit 1" in str(raised.value)
    assert "Login Items" in str(raised.value)
    assert launchd.calls == ["bootstrap", "print", "print-disabled"]


def test_a_systemd_refusal_names_its_words():
    def systemctl(command):
        return subprocess.CompletedProcess(command, 1, "", "Failed to connect to bus: No medium found\n")

    with pytest.raises(HeinzelError, match=r"refused the daemon change \(Failed to connect to bus: No medium found"):
        require_manager_change(systemctl, ["/usr/bin/systemctl", "--user", "daemon-reload"])


def test_only_the_daemons_own_label_counts_as_disabled():
    assert not launchd_disabled('\t"com.example.other" => disabled\n')
    assert launchd_disabled(f'\t"{LABEL}" => disabled\n')
