"""The background repair (`hz system doctor heal`): each broken state is repaired by itself or escalated exactly once.

The daemon is the real `LifecycleRepair` mixin over a temporary state folder and a faked launchctl; the walk is the
real `hz system doctor fix --yes` walk. Nothing touches the machine's launchd.
"""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, __version__
from heinzel.kernel._lifecycle_repair import LifecycleRepair as Repair
from heinzel.kernel._lifecycle_repair import RepairFinding
from heinzel.modules.system._repair import journals
from heinzel.modules.system.daemon import _lifecycle_repair
from heinzel.modules.system.daemon._heal_note import background_repair, with_note
from heinzel.modules.system.daemon._lifecycle_repair import LifecycleRepair
from heinzel.modules.system.daemon._manager_commands import (
    LAUNCHCTL,
    LOGIN_ITEMS_PANE,
    install_incomplete,
    refuse_unconfirmed_load,
    require_manager_change,
)
from heinzel.modules.system.daemon._models import DaemonStatus
from heinzel.modules.system.daemon._ownership import ManagerState
from heinzel.modules.system.daemon._status_item import status_item
from heinzel.modules.system.daemon._units import LABEL
from heinzel.modules.system.doctor import _self_heal
from heinzel.modules.system.doctor._repair_walk import FixStep, Walk
from heinzel.modules.system.doctor._self_heal import BACKOFF, RECENT, Healer

pytestmark = pytest.mark.unit

START = datetime(2026, 12, 8, 8, 12, tzinfo=UTC)
DOMAIN = "gui/501"


class Launchd:
    """A faked launchctl for one label: absent, registered but not running, or running; and a background block."""

    def __init__(self, state: str = "running", *, blocked: bool = False) -> None:
        self.state, self.blocked = state, blocked
        self.ran: list[str] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.ran.append(" ".join(command[1:]))
        verb = command[1]
        if verb == "print-disabled":
            return subprocess.CompletedProcess(command, 0, f'\t"{LABEL}" => enabled\n', "")
        if verb == "print":
            code = 0 if self.state != "absent" else 113
            return subprocess.CompletedProcess(command, code, "", "" if code == 0 else "Could not find service")
        if verb == "bootout":
            self.state = "absent"
        if verb == "bootstrap":
            if self.blocked:  # Background Task Management: the bootstrap is refused, launchd does not list it
                return subprocess.CompletedProcess(command, 5, "", "Bootstrap failed: 5: Input/output error")
            self.state = "running"
        return subprocess.CompletedProcess(command, 0, "", "")


class Daemon(LifecycleRepair):
    """The daemon's repair mixin over a temporary state folder and a faked launchctl."""

    def __init__(self, state: Path, launchd: Launchd) -> None:
        self.state_dir = state / "daemon"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.unit = state / f"{LABEL}.plist"
        self.unit.write_text("plist")
        self._platform, self._uid = "darwin", lambda: 501
        self._clock = lambda: START
        self._quiescence_installation = SimpleNamespace(prefix=state / "tool")
        self.launchd = launchd
        self.write("install.json", {"version": __version__, "installed_at": (START - timedelta(days=1)).isoformat()})
        self.restarts = 0

    def write(self, name: str, data: dict[str, str | int]) -> None:
        (self.state_dir / name).write_text(json.dumps(data))

    def _read_state(self, name: str) -> dict[str, str | int]:
        try:
            return json.loads((self.state_dir / name).read_text())
        except FileNotFoundError:
            return {}

    @property
    def paused(self) -> bool:
        return False

    def lifecycle_busy(self) -> bool:
        return False

    def _unit_paths(self) -> list[Path]:
        return [self.unit]

    def _shim(self, *, dry_run: bool) -> Path:
        return Path("/fixture/bin/hz")

    def owned_manager_command(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        return self.launchd(command)

    def owned_manager_state(self, binary: Path) -> ManagerState:
        registered = self.launchd.state != "absent"
        return ManagerState(registered=registered, active=self.launchd.state == "running", enabled=True)

    def restart(self):
        """What `hz system daemon restart` does on launchd since the load fix: boot out, bootstrap, verify."""
        self.restarts += 1
        run = self.owned_manager_command
        if self.launchd.state != "absent":
            run([LAUNCHCTL, "bootout", f"{DOMAIN}/{LABEL}"])
        try:
            require_manager_change(run, [LAUNCHCTL, "bootstrap", DOMAIN, str(self.unit)])
            if self.launchd.state != "running":
                refuse_unconfirmed_load(run, "darwin", 501)
        except HeinzelError as exc:
            raise install_incomplete(exc, "Nothing was left loaded.") from exc
        self.write("install.json", {"version": __version__, "installed_at": START.isoformat()})
        return SimpleNamespace(restarted=True, version=__version__)

    def _recover_abandoned_mutation(self) -> Path | None:
        (self.state_dir / "mutation-pending.json").unlink()
        return self.state_dir / "archived"


@pytest.fixture(autouse=True)
def host_gate(monkeypatch):
    from heinzel.modules.system.daemon import _lifecycle_repair

    monkeypatch.setattr(_lifecycle_repair, "host_maintenance_gate", lambda prefix: prefix.parent / "host-gate")


class World:
    """A temporary state folder with one daemon, a web launcher journal, a clock and the healer over them."""

    def __init__(self, tmp_path: Path, launchd: Launchd) -> None:
        self.state = tmp_path / "state"
        self.daemon = Daemon(self.state, launchd)
        self.now = START
        self.slept: list[float] = []

    def transition(self) -> Path:
        return self.state / "ui" / "launcher-transition.json"

    def web(self) -> RepairFinding | None:
        journal = self.transition()
        if not journal.exists():
            return None

        def finish() -> str:
            journal.unlink()
            return "finished the launcher migration"

        return RepairFinding(
            check="web launcher", problem="stopped half way", action="Finish it", apply=finish, automatic=True
        )

    def watch(self) -> list[str]:
        problem = self.daemon.watch_problem()
        return [*([problem] if problem else []), *journals(self.state)]

    def repair(self) -> Repair:
        return Repair(
            checks=(
                ("daemon gates", self.daemon.gate_finding),
                ("daemon", self.daemon.load_finding),
                ("web launcher", self.web),
            ),
            needs={"daemon": ("daemon gates",)},
            watch=self.watch,
        )

    def healer(self) -> Healer:
        walk = Walk(SimpleNamespace(), dry_run=False, guided=False, automatic=True)
        return Healer(self.repair(), self.daemon.state_dir, walk.run, clock=lambda: self.now, sleep=self.slept.append)

    def run(self, after: timedelta = _self_heal.INTERVAL):
        self.now += after
        return self.healer().run()

    def status(self) -> DaemonStatus:
        bare = DaemonStatus(
            platform="darwin",
            installed=True,
            loaded=self.daemon.launchd.state == "running",
            paused=False,
            interval_minutes=5,
            executable=None,
            last_tick=self.now - timedelta(minutes=1),
            jobs=1,
            failing=[],
            version=__version__,
            installed_version=__version__,
        )
        return with_note(bare, self.daemon.state_dir)


def assert_quietly_repaired(world: World, report) -> None:
    assert report.outcome == "repaired"
    assert world.watch() == []
    item = status_item(world.status(), world.now)
    local = world.now.astimezone().strftime("%H:%M")
    assert f"Background service repaired at {local}" in [line.text for line in item.detail]
    assert all("Allow" not in action.label for action in item.actions)


@pytest.mark.parametrize("state", ["registered-not-running", "absent"])
def test_an_unloaded_or_absent_daemon_is_loaded_again_by_itself(tmp_path, state):
    world = World(tmp_path, Launchd("absent" if state == "absent" else "unloaded"))
    report = world.run()
    assert report.problems == ["The background service is installed but its service manager does not run it."]
    assert world.slept == [_self_heal.SETTLE_SECONDS]  # looked twice before acting
    assert world.daemon.restarts == 1
    assert world.daemon.launchd.state == "running"
    assert_quietly_repaired(world, report)


def test_a_daemon_on_other_code_is_restarted_into_the_installed_version(tmp_path):
    world = World(tmp_path, Launchd())
    world.daemon.write("heartbeat.json", {"version": "0.9.1", "last_tick": START.isoformat()})
    report = world.run()
    assert report.problems == [f"The background service runs hz 0.9.1, not hz {__version__}."]
    assert world.daemon.restarts == 1
    assert_quietly_repaired(world, report)
    assert world.run().outcome == "healthy"  # the old heartbeat predates the new load: no second restart
    assert world.daemon.restarts == 1


def test_an_install_record_of_other_code_is_restarted(tmp_path):
    world = World(tmp_path, Launchd())
    world.daemon.write("install.json", {"version": "0.9.1", "installed_at": START.isoformat()})
    assert world.run().outcome == "repaired"
    assert world.daemon.restarts == 1


@pytest.mark.parametrize("journal", ["daemon/mutation-pending.json", "ui/launcher-transition.json"])
def test_a_leftover_lifecycle_journal_is_finished_by_itself(tmp_path, journal):
    world = World(tmp_path, Launchd())
    path = world.state / journal
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    report = world.run()
    assert report.problems == [f"{path.name} remained from a change that did not finish."]
    assert not path.exists()
    assert_quietly_repaired(world, report)


def test_a_blocked_background_permission_escalates_exactly_once_and_clears_by_itself(tmp_path):
    launchd = Launchd("absent", blocked=True)
    world = World(tmp_path, launchd)
    first = world.run()
    assert (first.outcome, first.escalated) == ("blocked", True)
    item = status_item(world.status(), world.now)
    assert item.text == "Background service blocked by macOS"
    assert [action.label for action in item.actions] == ["Allow in the Background"]
    assert item.actions[0].effect.operation == "allow-background"
    assert world.status().blocked_page == LOGIN_ITEMS_PANE
    later = [world.run() for _ in range(3)]
    assert [(report.outcome, report.escalated) for report in later] == [("blocked", False)] * 3
    assert world.daemon.restarts == 4  # it keeps trying at each check: the block ends when the person allows it
    launchd.blocked = False
    report = world.run()
    assert report.outcome == "repaired"
    assert world.status().blocked_page is None
    assert_quietly_repaired(world, report)


def test_a_repair_that_fails_backs_off_exponentially(tmp_path):
    world = World(tmp_path, Launchd("absent"))
    world.daemon.restart = lambda: (_ for _ in ()).throw(HeinzelError("launchd said no"))
    first = world.run()
    assert (first.outcome, first.retry_at) == ("failed", world.now + BACKOFF)
    assert "launchd said no" in first.detail
    assert world.run(after=BACKOFF / 2).outcome == "waiting"
    second = world.run(after=BACKOFF / 2)
    assert (second.outcome, second.retry_at) == ("failed", world.now + 2 * BACKOFF)
    assert world.run().outcome == "waiting"
    assert world.status().blocked_page is None  # a failure is never shown as an instruction


def test_a_change_that_heinzel_still_ends_by_itself_is_looked_at_again_at_the_usual_time(tmp_path, monkeypatch):
    """It said "It clears this up from 09:30 on", and a wait that counted as a failure put that off by up to 6 hours."""
    world = World(tmp_path, Launchd())
    world.daemon.write("mutation-pending.json", {})
    until = START + timedelta(minutes=30)
    monkeypatch.setattr(
        _lifecycle_repair, "held_until", lambda _state, _evidence, _now: until if world.now < until else None
    )
    while world.now + _self_heal.INTERVAL < until:
        report = world.run()
        assert (report.outcome, report.retry_at) == ("waiting", None)
        assert f"It clears this up from {until.astimezone():%H:%M} on." in report.detail
    assert_quietly_repaired(world, world.run())
    assert world.now == until


def test_a_failure_beside_something_that_goes_on_still_backs_off(tmp_path):
    world = World(tmp_path, Launchd("absent"))
    steps = [FixStep(check="daemon gates", outcome="waiting"), FixStep(check="web", outcome="failed", detail="no")]
    healer = world.healer()
    healer.walk = lambda _repair: steps
    report = healer.run()
    assert (report.outcome, report.retry_at) == ("failed", world.now + BACKOFF)


def test_a_healthy_look_needs_no_pause_and_a_second_watcher_is_skipped(tmp_path):
    world = World(tmp_path, Launchd())
    assert world.run().outcome == "healthy"
    assert world.slept == []
    assert world.run(after=RECENT / 2).outcome == "recent"
    assert world.daemon.launchd.ran.count("print-disabled gui/501") == 0


def test_a_problem_gone_on_the_second_look_is_left_alone(tmp_path):
    world = World(tmp_path, Launchd("unloaded"))
    healer = world.healer()
    healer.sleep = lambda _seconds: setattr(world.daemon.launchd, "state", "running")
    assert healer.run().outcome == "healthy"
    assert world.daemon.restarts == 0


def test_a_run_while_another_holds_the_lock_is_busy(tmp_path):
    world = World(tmp_path, Launchd("unloaded"))
    with _self_heal._try_lock(world.daemon.state_dir / "self-heal.lock") as held:
        assert held
        assert world.run().outcome == "busy"
    assert world.daemon.restarts == 0


def test_nothing_to_watch_is_healthy(tmp_path):
    healer = Healer(Repair(checks=()), tmp_path / "daemon", lambda repair: [])
    assert healer.run().outcome == "healthy"
    assert not (tmp_path / "daemon").exists()


def test_an_unreadable_watch_counts_as_a_problem(tmp_path):
    world = World(tmp_path, Launchd())

    def broken() -> list[str]:
        msg = "no answer"
        raise HeinzelError(msg)

    healer = Healer(
        Repair(checks=(), watch=broken), world.daemon.state_dir, lambda repair: [], clock=lambda: START, sleep=print
    )
    report = healer.run()
    assert (report.outcome, report.problems) == ("failed", ["The background services can't be inspected: no answer"])


def test_an_old_repair_line_is_no_longer_shown(tmp_path):
    world = World(tmp_path, Launchd("unloaded"))
    world.run()
    item = status_item(world.status(), world.now + timedelta(days=2))
    assert not [line for line in item.detail if "repaired" in line.text]


def test_ticks_whose_order_against_the_load_is_unknown_prove_nothing(tmp_path):
    daemon = World(tmp_path, Launchd()).daemon
    daemon.write("heartbeat.json", {"version": "0.9.1", "last_tick": "2026-12-08T08:00:00"})
    assert daemon.other_version() is None
    daemon.write("heartbeat.json", {"version": "0.9.1", "last_tick": "not a time"})
    assert daemon.other_version() is None
    daemon.write("heartbeat.json", {"version": __version__, "last_tick": START.isoformat()})
    assert daemon.other_version() is None


def test_a_note_shows_nothing_without_a_readable_file_or_an_installed_daemon(tmp_path):
    world = World(tmp_path, Launchd())
    assert world.status().repaired_at is None
    (world.daemon.state_dir / "self-heal.json").write_text('{"blocked": true, "settings_page": "x-apple.other"}')
    (world.daemon.state_dir / "self-heal.json").chmod(0o600)
    assert world.status().blocked_page is None  # only the Login Items page is ever offered
    (world.daemon.state_dir / "self-heal.json").write_text("[]")
    assert world.status().blocked_page is None
    bare = DaemonStatus(
        platform="darwin",
        installed=False,
        loaded=False,
        paused=False,
        interval_minutes=None,
        executable=None,
        last_tick=None,
        jobs=0,
        failing=[],
    )
    assert with_note(bare, world.daemon.state_dir) == bare


def test_doctor_says_the_repair_tries_only_while_one_has_looked_lately(tmp_path):
    """Its card promises "Heinzel tries to start it again by itself": true only where something looks (shsrv)."""
    launchd = Launchd("unloaded")
    world = World(tmp_path, launchd)
    assert background_repair(world.daemon.state_dir, world.now) is None  # nobody has ever looked
    world.run()
    assert background_repair(world.daemon.state_dir, world.now + _self_heal.INTERVAL) == "tries"
    assert background_repair(world.daemon.state_dir, world.now + 4 * _self_heal.INTERVAL) is None
    world.now += _self_heal.INTERVAL
    world.daemon.restart = lambda: (_ for _ in ()).throw(HeinzelError("launchd said no"))
    launchd.state = "absent"
    assert world.run().outcome == "failed"
    assert background_repair(world.daemon.state_dir, world.now) == "failed"
    note = world.daemon.state_dir / _self_heal.STATE
    note.write_text(note.read_text(encoding="utf-8").replace('"blocked": false', '"blocked": true'), encoding="utf-8")
    assert background_repair(world.daemon.state_dir, world.now) == "blocked"
    note.write_text("[]", encoding="utf-8")
    assert background_repair(world.daemon.state_dir, world.now) is None


def test_allow_background_opens_exactly_the_login_items_page():
    from heinzel.modules.system.daemon._heal_note import open_background_settings

    opened: list[list[str]] = []
    result = open_background_settings("darwin", opened.append)
    assert opened == [["/usr/bin/open", LOGIN_ITEMS_PANE]]
    assert result.opened
    assert not open_background_settings("linux", opened.append).opened
    assert len(opened) == 1


def test_a_person_step_carries_its_settings_page():
    from heinzel.kernel._lifecycle_repair import PersonAction

    finding = RepairFinding(check="daemon", problem="p", action="a", person=PersonAction("allow it", LOGIN_ITEMS_PANE))
    step = Walk(SimpleNamespace(), dry_run=False, guided=False, automatic=True).check("daemon", lambda: finding)
    assert (step.outcome, step.settings_page) == ("needs-you", LOGIN_ITEMS_PANE)


@pytest.mark.parametrize(
    ("status", "problems"),
    [
        ({"installed": False, "loaded": False, "ready": False}, []),
        ({"installed": True, "loaded": True, "ready": False}, ["The web service is installed but does not answer."]),
        ({"installed": True, "loaded": True, "ready": True, "version": __version__}, []),
        (
            {"installed": True, "loaded": True, "ready": True, "version": "0.9.1"},
            [f"The web service runs hz 0.9.1, not hz {__version__}."],
        ),
    ],
)
def test_the_web_service_is_watched_for_readiness_and_version(status, problems):
    from heinzel.modules.system._repair import web_problems
    from heinzel.modules.system.lifecycle._web_models import WebStatus

    assert web_problems(SimpleNamespace(status=lambda: WebStatus(**status))) == problems


def test_a_web_service_that_cannot_be_inspected_is_a_problem():
    from heinzel.modules.system._repair import web_problems

    def broken():
        msg = "foreign"
        raise HeinzelError(msg)

    assert web_problems(SimpleNamespace(status=broken)) == ["The web service can't be inspected: foreign"]
