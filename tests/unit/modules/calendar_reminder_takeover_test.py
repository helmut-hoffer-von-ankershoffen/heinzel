"""Reminders move into the resident background service (ADR 0169); the old unit is classified, retired or reported.

Every path is under the test's own home; no launchd or systemd command runs (uninstall is replaced).
"""

from pathlib import Path

import pytest

from heinzel import HeinzelError, JobInactive, NothingDue, Status
from heinzel.modules import org
from heinzel.modules.org import _reminder_reads as reads
from heinzel.modules.org import _reminder_service as service
from heinzel.modules.org._steady import LastGood

pytestmark = pytest.mark.unit

PROFILE = service.Profile({"HZ_CONFIG_HOME": "/c", "HZ_CONFIG": "", "HZ_STATE_DIR": "/s"})


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(service.Profile, "selected", classmethod(lambda _cls: PROFILE))
    shim = tmp_path / "bin/hz"
    monkeypatch.setattr(service, "_shim", lambda: shim)
    return tmp_path


def _write(home: Path, platform: str, executable: Path) -> Path:
    path = service.path_for(platform, home, PROFILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(service.definition(platform, executable, PROFILE))
    return path


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_the_unit_is_classified_without_changing_it(home, platform):
    assert service.unit_state(PROFILE, platform) == "not installed"
    path = _write(home, platform, home / "bin/hz")
    assert service.unit_state(PROFILE, platform) == "installed"
    path.write_text(service.definition(platform, home / "elsewhere/hz", PROFILE))
    assert service.unit_state(PROFILE, platform) == "unverified"
    path.write_text(path.read_text() + "# edited\n")
    assert service.unit_state(PROFILE, platform) == "changed"
    target = home / "other"
    target.write_text(service.definition(platform, home / "bin/hz", PROFILE))
    path.unlink()
    path.symlink_to(target)
    assert service.unit_state(PROFILE, platform) == "changed"


def test_an_unverifiable_installation_leaves_the_unit_unverified(home, monkeypatch):
    _write(home, "darwin", home / "bin/hz")

    def unverified():
        msg = "not the standard installation"
        raise service.HeinzelError(msg)

    monkeypatch.setattr(service, "_shim", unverified)
    assert service.unit_state(PROFILE, "darwin") == "unverified"


def test_retire_removes_only_an_unchanged_unit(home, monkeypatch):
    monkeypatch.setattr(service.sys, "platform", "darwin")
    removed = []
    monkeypatch.setattr(service, "uninstall", lambda: removed.append(True) or "removed")
    assert service.retire(PROFILE) == "absent"
    path = _write(home, "darwin", home / "bin/hz")
    assert service.retire(PROFILE) == "removed"
    assert removed == [True]
    path.write_text(path.read_text() + "<!-- mine -->\n")
    assert service.retire(PROFILE) == "changed"
    assert path.exists()
    assert removed == [True]


class Served:
    def __init__(self, adapter: str | None = "google") -> None:
        self._adapter = adapter

    def serves(self, _capability):
        return self._adapter, None


class Notifications:
    def __init__(self, enabled: bool) -> None:
        self._enabled = enabled

    def enabled(self, _kind) -> bool:
        return self._enabled

    def switched_off(self, _kind) -> bool:
        return self.readable and not self._enabled

    def countdown_push_ready(self) -> bool:
        return False

    readable = True


def _remind(**given):
    return org.calendar_reminders(kernel=None, last=LastGood(None), **given)


def test_the_resident_task_waits_while_reminders_are_off(monkeypatch):
    monkeypatch.setattr(org, "retire", lambda _p: pytest.fail("retired while off"))
    result = org.calendar_reminders(
        kernel=None, notifications=Notifications(enabled=False), view=Served(), last=LastGood(None)
    )
    assert result == NothingDue(result=JobInactive(reason="Calendar reminders are off."))  # until a setting changes


def test_reminders_that_only_seem_off_are_looked_at_again_soon(monkeypatch):
    """Settings that can't be read now, and an iPhone that may be registered later, change no settings file."""
    unread = Notifications(enabled=False)
    unread.readable = False
    off = JobInactive(reason="Calendar reminders are off.")
    assert org.calendar_reminders(kernel=None, notifications=unread, view=Served(), last=LastGood(None)) == off
    phone = Notifications(enabled=False)
    assert org.countdown_enabled()
    asked = org.calendar_reminders(kernel=None, notifications=phone, view=Served(), last=LastGood(None))
    assert asked == NothingDue(result=off), "without the preview of the pushes no iPhone can come"
    monkeypatch.setenv("HZ_FEATURES", "push_notices")
    assert org.calendar_reminders(kernel=None, notifications=phone, view=Served(), last=LastGood(None)) == off


def test_unreadable_settings_never_say_that_reminders_are_off(monkeypatch):
    def unreadable(_cls, _cwd):
        msg = "config.toml can't be read"
        raise HeinzelError(msg)

    monkeypatch.setattr(reads.Config, "load", classmethod(unreadable))
    assert not reads.reminders_off(Notifications(enabled=False))


def test_the_resident_task_waits_without_a_calendar(monkeypatch):
    monkeypatch.setattr(org, "retire", lambda _p: pytest.fail("retired without a calendar"))
    result = org.calendar_reminders(
        kernel=None, notifications=Notifications(enabled=True), view=Served(None), last=LastGood(None)
    )
    assert isinstance(result, JobInactive)
    assert result.reason == "No calendar is connected."


def test_the_resident_task_leaves_a_changed_worker_alone_and_delivers_nothing(home, monkeypatch):
    monkeypatch.setattr(org, "retire", lambda _p: "changed")
    monkeypatch.setattr(org, "run_reminders", lambda *_a: pytest.fail("would remind twice"))
    result = org.calendar_reminders(
        kernel=None, notifications=Notifications(enabled=True), view=Served(), last=LastGood(None)
    )
    assert isinstance(result, JobInactive)
    assert "changed outside Heinzel" in result.reason


def test_the_resident_task_retires_the_worker_then_runs_the_cycle(home, monkeypatch):
    order = []
    monkeypatch.setattr(org, "retire", lambda _p: order.append("retire") or "removed")
    monkeypatch.setattr(org, "run_reminders", lambda *_a: order.append("run"))
    assert (
        org.calendar_reminders(
            kernel=None, notifications=Notifications(enabled=True), view=Served(), last=LastGood(None)
        )
        is None
    )
    assert order == ["retire", "run"]


class Kernel:
    def __init__(self, attestation) -> None:
        self._attestation = attestation

    def provides(self, _kind) -> bool:
        return self._attestation is not None

    def resolve(self, _kind):
        return self._attestation


class Attestation:
    def __init__(self, *, running: bool = False, paused: bool = False) -> None:
        self._running, self._paused = running, paused

    def task_running(self, task: str) -> bool:
        return self._running and task == "org:calendar-reminders"

    def paused(self) -> bool:
        return self._paused


@pytest.mark.parametrize(
    ("attestation", "worker", "expected"),
    [
        (Attestation(running=True), "not installed", ("running", "daemon", None)),
        (Attestation(paused=True), "not installed", ("paused", "daemon", None)),
        (Attestation(), "running", ("running", "worker", None)),
        (None, "not installed", ("not installed", None, None)),
    ],
)
def test_reminder_status_says_who_delivers_them(monkeypatch, home, attestation, worker, expected):
    monkeypatch.setattr(org, "reminder_service_status", lambda: worker)
    status = org.calendar_reminders_status(Notifications(enabled=True), Kernel(attestation))
    assert (status.service, status.owner, status.unit) == expected


def test_reminder_status_and_doctor_name_a_changed_unit(monkeypatch, home):
    monkeypatch.setattr(service.sys, "platform", "darwin")
    path = _write(home, "darwin", home / "bin/hz")
    path.write_text(path.read_text() + "<!-- mine -->\n")
    monkeypatch.setattr(org, "reminder_service_status", lambda: "changed")
    status = org.calendar_reminders_status(Notifications(enabled=True), Kernel(Attestation()))
    shown = f"~/Library/LaunchAgents/{PROFILE.label}.plist"
    assert (status.service, status.unit) == ("changed", shown)
    (check,) = org._reminder_unit_checks()
    assert check.status is Status.DEGRADED
    assert check.detail == f"{shown} was changed outside Heinzel, so Heinzel leaves it alone"
    assert check.fix is not None
    assert f"launchctl bootout gui/$(id -u) {shown}" in check.fix


def test_doctor_is_silent_without_a_leftover_unit(home, monkeypatch):
    monkeypatch.setattr(service.sys, "platform", "darwin")
    assert org._reminder_unit_checks() == []
