"""One backend per machine: apps attach to the owned web service, and doctor compares its version."""

import itertools
from pathlib import Path

import pytest

from heinzel import HeinzelError, Status
from heinzel.heads.web import _browser_bridge
from heinzel.modules.system.lifecycle import _web_support
from heinzel.modules.system.lifecycle._runtime import runtime_checks
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.modules.system.lifecycle._web_models import WebStatus

pytestmark = [pytest.mark.unit, pytest.mark.timeout(10)]


class _Attachable(WebService):
    """A WebService with its OS seams replaced: installing, loading and readiness are scripted."""

    def __init__(
        self,
        tmp_path: Path,
        statuses: list[WebStatus],
        *,
        installed: bool = True,
        platform: str = "darwin",
        runner=None,
    ) -> None:
        self.manager = runner
        super().__init__(
            tmp_path / "state",
            tmp_path / "home",
            tmp_path / "bin/hz",
            platform=platform,
            profile={},
            prefix=tmp_path / "tool",
            which=lambda name: f"/usr/bin/{name}",
            **({"runner": runner} if runner is not None else {}),
            clock=lambda: float(len(self.calls)),
            sleep=lambda _seconds: self.calls.append("sleep"),
        )
        self.statuses = statuses
        self.calls: list[str] = []
        if installed:
            self.marker.parent.mkdir(parents=True)
            self.marker.write_text("{}")

    def install(self, port: int, *, dry_run: bool = False):  # type: ignore[override]
        self.calls.append(f"install {port}")
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.write_text("{}")

    def status(self) -> WebStatus:
        self.calls.append("status")
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]

    def _load(self) -> None:
        self.calls.append("load")
        if self.manager is not None:
            super()._load()

    def open_local(self) -> str | None:
        self.calls.append("open")
        return "http://127.0.0.1:8737/#token=" + "t" * 43

    def _record(self):
        return {"port": 8737}

    def _control(self, _record, pid, command):
        self.calls.append(f"control {pid} {command.split()[0]}")
        return {"bridge": command == "bridge " + "b" * 40}


READY = WebStatus(installed=True, loaded=True, ready=True, port=8737, pid=41850)


def test_attach_opens_the_running_service_and_starts_nothing(tmp_path):
    web = _Attachable(tmp_path, [READY])
    assert web.attach(8737).startswith("http://127.0.0.1:8737/#token=")
    assert web.calls == ["status", "open"]


def test_attach_installs_the_service_on_first_launch_then_waits_for_it(tmp_path):
    starting = WebStatus(installed=True, loaded=True, ready=False, port=8737)
    web = _Attachable(tmp_path, [starting, READY], installed=False)
    web.attach(8737)
    assert web.calls == ["install 8737", "status", "sleep", "status", "open"]


def test_attach_loads_a_service_its_manager_lost_once(tmp_path):
    unloaded = WebStatus(installed=True, loaded=False, ready=False, port=8737)
    web = _Attachable(tmp_path, [unloaded, unloaded, READY])
    web.attach(8737)
    assert web.calls.count("load") == 1
    assert web.calls[-1] == "open"


def test_attach_fails_with_one_reason_and_never_serves(tmp_path):
    stuck = WebStatus(installed=True, loaded=True, ready=False, problem="The owned job has not reported ready.")
    web = _Attachable(tmp_path, [stuck])
    with pytest.raises(HeinzelError, match="not reported ready"):
        web.attach(8737)
    assert "open" not in web.calls


def test_a_slow_update_keeps_the_app_waiting_instead_of_restarting_the_service(tmp_path):
    busy = WebStatus(installed=True, loaded=True, ready=False, pid=41850, problem=_web_support.UNANSWERED)
    web = _Attachable(tmp_path, [busy])
    record = tmp_path / "state/auto-update/before-update"
    record.parent.mkdir()
    record.touch()
    with pytest.raises(HeinzelError, match="Waiting for an update or its recovery"):
        web.attach(8737)
    assert "open" not in web.calls
    record.unlink()
    with pytest.raises(HeinzelError, match="matching ready web server"):
        web.attach(8737)
    web.statuses = [READY]
    assert web.attach(8737).startswith("http://127.0.0.1:8737/")


def test_attach_registers_the_bridge_token_over_the_control_socket(tmp_path):
    web = _Attachable(tmp_path, [READY])
    web.attach(8737, bridge="b" * 40)
    assert web.calls[-1] == "control 41850 bridge"
    with pytest.raises(HeinzelError, match="browser bridge"):
        _Attachable(tmp_path / "other", [READY]).attach(8737, bridge="x" * 40)


def test_attach_asks_again_while_a_desktop_that_just_quit_still_holds_the_bridge(tmp_path, monkeypatch):
    monkeypatch.setattr(_web_support, "BRIDGE_RETRY_SECONDS", 100.0)  # the fake clock counts calls
    # The server refuses a new token while the old app's socket is still open; it closes a moment later.
    answers = iter([False, False, True])

    class _Busy(_Attachable):
        def _control(self, _record, pid, command):
            self.calls.append(f"control {pid} {command.split()[0]}")
            return {"bridge": next(answers)}

    web = _Busy(tmp_path, [READY])
    web.attach(8737, bridge="b" * 40)
    assert web.calls.count("control 41850 bridge") == 3


def test_a_kept_bridge_does_not_fail_attach_it_carries_the_link_and_one_short_line(tmp_path):
    class _Held(_Attachable):
        def _control(self, _record, pid, command):
            self.calls.append(f"control {pid} {command.split()[0]}")
            return {"bridge": False}

    with pytest.raises(_web_support.BridgeRefusedError) as refused:
        _Held(tmp_path, [READY]).attach(8737, bridge="b" * 40)
    assert refused.value.url == "http://127.0.0.1:8737/#token=" + "t" * 43  # the workspace still opens
    assert str(refused.value) == "Another program holds the browser bridge, so the built-in browser is off."
    assert len(str(refused.value)) < 80
    assert "\n" not in str(refused.value)


@pytest.mark.parametrize(("prefix", "waits"), [("", 3.0), ("cookies:", 6.0)], ids=["desktop app", "Mac app"])
def test_attach_asks_for_the_bridge_for_a_few_seconds_then_gives_up(prefix, waits):
    now = [0.0]
    asked: list[float] = []

    def control(_line):
        asked.append(now[0])
        return {"bridge": False}

    def sleep(seconds):
        now[0] += seconds

    with pytest.raises(_web_support.BridgeRefusedError):
        _web_support.register_bridge(control, prefix + "b" * 40, "http://x/", (lambda: now[0], sleep))
    assert waits > (_browser_bridge.COMES_BACK if prefix else 0), "longer than a restarted service keeps the place"
    assert asked[0] == 0.0
    assert waits <= asked[-1] < waits + 2 * _web_support.BRIDGE_POLL_SECONDS
    assert all(later - earlier == pytest.approx(0.1) for earlier, later in itertools.pairwise(asked))


def _doctor(observed: WebStatus, *, installed: str = "0.9.66"):
    checks = runtime_checks(lambda: observed, installed)
    return [(check.name, check.status) for check in checks], checks


def test_doctor_runtime_is_up_with_one_backend_serving_the_installed_version():
    found, _ = _doctor(READY.model_copy(update={"version": "0.9.66"}))
    assert found == [("runtime: one backend", Status.UP)]


def test_doctor_runtime_shows_a_stale_served_version():
    found, checks = _doctor(READY.model_copy(update={"version": "0.9.51"}))
    assert found == [("runtime: one backend", Status.DEGRADED)]
    assert "0.9.51" in checks[0].detail
    assert "hz ui restart" in checks[0].fix


def test_doctor_runtime_without_a_service_is_not_a_finding():
    absent = WebStatus(installed=False, loaded=False, ready=False)
    assert _doctor(absent)[0] == [("runtime: one backend", Status.UP)]
    stuck = WebStatus(installed=True, loaded=True, ready=False)
    assert _doctor(stuck)[0][0] == ("runtime: one backend", Status.DEGRADED)


class _Systemctl:
    """A user systemd that records its commands and refuses with its own words when asked to."""

    def __init__(self, refusal: str | None = None) -> None:
        self.commands: list[list[str]] = []
        self.refusal = refusal

    def __call__(self, command):
        import subprocess

        self.commands.append(list(command))
        if self.refusal is not None:
            return subprocess.CompletedProcess(command, 1, "", f"{self.refusal}\n")
        return subprocess.CompletedProcess(command, 0, "", "")


def test_on_linux_attach_starts_a_unit_its_manager_lost_with_systemctl_user_start(tmp_path):
    unloaded = WebStatus(installed=True, loaded=False, ready=False, port=8737)
    systemd = _Systemctl()
    web = _Attachable(tmp_path, [unloaded, READY], platform="linux", runner=systemd)
    web.attach(8737)
    assert systemd.commands == [["/usr/bin/systemctl", "--user", "start", "hz-web.service"]]
    assert web.calls[-1] == "open"


def test_on_linux_a_refused_start_names_the_managers_reason_at_once(tmp_path):
    unloaded = WebStatus(installed=True, loaded=False, ready=False, port=8737)
    refusal = "Failed to connect to bus: No medium found"
    web = _Attachable(tmp_path, [unloaded], platform="linux", runner=_Systemctl(refusal))
    with pytest.raises(HeinzelError, match="No medium found"):
        web.attach(8737)
    assert "sleep" not in web.calls  # no readiness wait: the reason is known
    assert "open" not in web.calls


def test_a_nonzero_load_of_a_job_that_is_loaded_after_all_is_no_refusal(tmp_path):
    unloaded = WebStatus(installed=True, loaded=False, ready=False, port=8737)
    loaded = WebStatus(installed=True, loaded=True, ready=False, port=8737)
    systemd = _Systemctl("Service already loaded")
    web = _Attachable(tmp_path, [unloaded, loaded, READY], platform="darwin", runner=systemd)
    assert web.attach(8737).startswith("http://127.0.0.1:8737/")
    assert systemd.commands[0][:2] == ["/usr/bin/launchctl", "bootstrap"]
